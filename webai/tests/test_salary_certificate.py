# -*- coding: utf-8 -*-
"""
Unit tests for Salary Certificate (หนังสือรับรองเงินเดือน):
- RBAC: regular member is blocked (403); Org Admin / HR (can_manage_leave) allowed
- Tenant Isolation: Org A cannot see/delete Org B's certificates, and doc_no sequences SC-YYYY-XXXX are independent
- Creation with optional mocked Google Drive PDF upload
"""
import io
import json
import os
import sys
import uuid
import unittest
from pathlib import Path
from unittest.mock import patch

WEBAI_DIR = Path(__file__).parent.parent.absolute()
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

from tests.test_helpers import BaseTestCase
import database
import app_server


class TestSalaryCertificate(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        app_server.app.config["TESTING"] = True

    def setUp(self):
        super().setUp()
        self.uid = uuid.uuid4().hex[:6]
        self.admin_a = f"admin_a_{self.uid}"
        self.member_a = f"member_a_{self.uid}"
        self.hr_a = f"hr_a_{self.uid}"
        self.admin_b = f"admin_b_{self.uid}"

        _oa = database.create_organization(f"Alpha SC {self.uid}", self.admin_a)
        _ob = database.create_organization(f"Beta SC {self.uid}", self.admin_b)
        self.org_a = _oa[0] if isinstance(_oa, tuple) else int(_oa)
        self.org_b = _ob[0] if isinstance(_ob, tuple) else int(_ob)

        conn = database._get_conn()
        cur = conn.cursor()
        for u in (self.admin_a, self.member_a, self.hr_a, self.admin_b):
            cur.execute("INSERT OR IGNORE INTO user_settings (username, role, is_active) VALUES (?, 'user', 1)", (u,))
            cur.execute("INSERT OR IGNORE INTO user_profiles (username, display_name, department) VALUES (?, ?, 'HR')", (u, u.upper()))
        conn.commit()
        conn.close()

        database.add_org_member(self.org_a, self.admin_a, role="admin")
        database.add_org_member(self.org_a, self.member_a, role="member")
        database.add_org_member(self.org_a, self.hr_a, role="member")
        database.add_org_member(self.org_b, self.admin_b, role="admin")

        conn = database._get_conn()
        cur = conn.cursor()
        # hr_a has explicit can_issue_salary_cert=1; member_a has ONLY can_manage_leave=1 (must be blocked!)
        cur.execute(
            "INSERT OR REPLACE INTO org_member_settings (organization_id, username, can_manage_leave, can_issue_salary_cert, is_active) VALUES (?, ?, 0, 1, 1)",
            (self.org_a, self.hr_a),
        )
        cur.execute(
            "INSERT OR REPLACE INTO org_member_settings (organization_id, username, can_manage_leave, can_issue_salary_cert, is_active) VALUES (?, ?, 1, 0, 1)",
            (self.org_a, self.member_a),
        )
        conn.commit()
        conn.close()

    def _login(self, client, user, org_id, org_role="member"):
        with client.session_transaction() as sess:
            sess["user"] = user
            sess["role"] = "user"
            sess["org_id"] = org_id
            sess["org_role"] = org_role

    def _headers(self, client):
        tok = client.get("/api/csrf-token").get_json()["csrf_token"]
        return {"X-CSRF-Token": tok}

    def test_member_forbidden(self):
        c = app_server.app.test_client()
        self._login(c, self.member_a, self.org_a, "member")
        self.assertEqual(c.get("/api/hr/salary-certificates/next-no").status_code, 403)
        self.assertEqual(c.get("/api/hr/salary-certificates").status_code, 403)
        self.assertEqual(
            c.post(
                "/api/hr/salary-certificates",
                json={"employee_name": "Test User", "base_salary": 30000},
                headers=self._headers(c),
            ).status_code,
            403,
        )

    def test_hr_and_admin_issue_and_tenant_isolation(self):
        ca = app_server.app.test_client()
        self._login(ca, self.admin_a, self.org_a, "admin")

        r1 = ca.get("/api/hr/salary-certificates/next-no")
        self.assertEqual(r1.status_code, 200)
        d1 = r1.get_json()
        self.assertTrue(d1["ok"])
        self.assertTrue(d1["next_doc_no"].endswith("-0001"))

        create_a = ca.post(
            "/api/hr/salary-certificates",
            json={
                "doc_no": d1["next_doc_no"],
                "lang": "th",
                "issue_date": "2026-12-24",
                "employee_name": "สมชาย ใจดี",
                "position": "วิศวกรซอฟต์แวร์",
                "base_salary": 45000,
                "allowance_position": 5000,
                "purpose": "bank_loan",
            },
            headers=self._headers(ca),
        )
        self.assertEqual(create_a.status_code, 200)
        cert_a = create_a.get_json()["certificate"]
        self.assertEqual(cert_a["total_income"], 50000.0)

        ch = app_server.app.test_client()
        self._login(ch, self.hr_a, self.org_a, "member")
        lh = ch.get("/api/hr/salary-certificates")
        self.assertEqual(lh.status_code, 200)
        self.assertEqual(len(lh.get_json()["certificates"]), 1)

        cb = app_server.app.test_client()
        self._login(cb, self.admin_b, self.org_b, "admin")
        rb = cb.get("/api/hr/salary-certificates/next-no").get_json()
        self.assertTrue(rb["next_doc_no"].endswith("-0001"))
        self.assertEqual(cb.get("/api/hr/salary-certificates").get_json()["certificates"], [])

        del_cross = cb.delete(f"/api/hr/salary-certificates/{cert_a['id']}", headers=self._headers(cb))
        self.assertEqual(del_cross.status_code, 404)

    def test_drive_upload_mock_and_delete(self):
        c = app_server.app.test_client()
        self._login(c, self.admin_a, self.org_a, "admin")

        with patch("google_drive_service.google_manager.upload_file") as mock_upload:
            mock_upload.return_value = {"webViewLink": "https://drive.google.com/file/d/mock123/view"}
            res = c.post(
                "/api/hr/salary-certificates",
                data={
                    "cert_data": json.dumps({
                        "lang": "en",
                        "issue_date": "2026-12-24",
                        "employee_name": "Jane Doe",
                        "base_salary": 60000,
                        "purpose": "visa",
                        "visa_leave_start": "2027-01-10",
                        "visa_leave_end": "2027-01-20",
                        "visa_return_date": "2027-01-21",
                    }),
                    "cert_pdf": (io.BytesIO(b"%PDF-1.4 fake"), "SC-test.pdf"),
                },
                content_type="multipart/form-data",
                headers=self._headers(c),
            )
            self.assertEqual(res.status_code, 200)
            payload = res.get_json()
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["drive_file_link"], "https://drive.google.com/file/d/mock123/view")
            cert_id = payload["certificate"]["id"]
            mock_upload.assert_called_once()

        self.assertEqual(c.delete(f"/api/hr/salary-certificates/{cert_id}", headers=self._headers(c)).status_code, 200)


if __name__ == "__main__":
    unittest.main()
