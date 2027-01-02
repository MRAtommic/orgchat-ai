# -*- coding: utf-8 -*-
"""Regression & E2E tests for Notification System Overhaul + Voice Mode polish."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_notif_test_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test.db")
os.environ["DATA_DIR"] = os.path.join(_TMP_DIR, "data")
os.environ["VECTOR_BACKEND"] = "python"
os.environ["SKIP_SYNC"] = "1"
os.environ["SKIP_BG_INIT"] = "1"
os.environ["TESTING"] = "1"

import app_server
import autopilot_service
import database
import notification_db


class TestNotificationsOverhaul(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app_server.app.config["TESTING"] = True
        cls.pw = "TestPass!2027"
        database.admin_create_user("boss_u", cls.pw, role="admin", email="boss@t.local", display_name="คุณบอส ผู้บริหาร")
        database.admin_create_user("staff_u", cls.pw, role="user", email="staff@t.local", display_name="สมชาย ฝ่ายขาย")
        database.admin_create_user("newbie_u", cls.pw, role="user", email="newbie@t.local", display_name="น้องใหม่ เพิ่งเข้า")
        cls.org_id, _ = database.create_organization("Notif QA Corp", "boss_u")
        database.add_org_member(cls.org_id, "staff_u", "member", "boss_u")
        database.apply_org_member_permissions_preset(
            cls.org_id, "staff_u",
            {"can_manage_sales": True, "can_view_financial": True, "can_claim_expense": True, "can_manage_leave": False},
        )
        conn = database._get_conn()
        try:
            conn.execute("UPDATE organizations SET plan='business', max_users=50 WHERE id=?", (cls.org_id,))
            conn.commit()
        finally:
            conn.close()

    def _as(self, username, role="member", with_org=True):
        c = app_server.app.test_client()
        with c.session_transaction() as sess:
            sess["user"] = username
            if with_org:
                sess["org_id"] = self.org_id
                sess["org_role"] = role
            sess["role"] = "admin" if role == "admin" else "user"
        tok = (c.get("/api/csrf-token").get_json() or {}).get("csrf_token", "")
        c._csrf_hdr = {"X-CSRF-Token": tok}
        return c

    def _notifs_for(self, username):
        return notification_db.get_notifications(username, limit=50, org_id=self.org_id)

    def test_01_expense_uses_display_name_and_expense_type(self):
        c = self._as("staff_u", "member")
        r = c.post(
            "/api/org/approvals",
            json={"title": "ค่าแท็กซี่พบลูกค้า", "amount": 350, "detail": "ไปสีลม"},
            headers=c._csrf_hdr,
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        boss_notifs = [n for n in self._notifs_for("boss_u") if n.get("title") == "คำขอเบิกเงินใหม่"]
        self.assertTrue(boss_notifs, "Expected expense notification for boss")
        latest = boss_notifs[0]
        self.assertEqual(latest["type"], "expense")
        self.assertIn("สมชาย ฝ่ายขาย", latest["message"])
        self.assertNotIn("staff_u", latest["message"])

    def test_02_leave_comment_has_context_and_valid_link(self):
        today = datetime.now(timezone(timedelta(hours=7))).strftime("%Y-%m-%d")
        lid = database.create_leave_request("staff_u", "Sick", today, today, "ปวดหัว", org_id=self.org_id)
        c_emp = self._as("staff_u", "member")
        r1 = c_emp.post("/api/leave/comment", json={"leave_id": lid, "comment": "แนบใบรับรองแพทย์แล้วครับ"}, headers=c_emp._csrf_hdr)
        self.assertEqual(r1.status_code, 200, r1.get_data(as_text=True))
        adm_n = [n for n in self._notifs_for("boss_u") if n.get("type") == "leave_comment"]
        self.assertTrue(adm_n)
        self.assertEqual(adm_n[0]["link"], "#org-leave")
        self.assertIn("ลาป่วย", adm_n[0]["title"])
        self.assertIn("สมชาย ฝ่ายขาย", adm_n[0]["message"])

        c_boss = self._as("boss_u", "admin")
        r2 = c_boss.post("/api/leave/comment", json={"leave_id": lid, "comment": "รับทราบ พักผ่อนให้หายนะครับ"}, headers=c_boss._csrf_hdr)
        self.assertEqual(r2.status_code, 200, r2.get_data(as_text=True))
        emp_n = [n for n in self._notifs_for("staff_u") if n.get("type") == "leave_comment"]
        self.assertTrue(emp_n)
        self.assertEqual(emp_n[0]["link"], "#leave")
        self.assertIn("ลาป่วย", emp_n[0]["title"])
        self.assertIn("คุณบอส ผู้บริหาร", emp_n[0]["message"])

    def test_03_kanban_move_done_and_due_date_change_notify(self):
        cols = database.kanban_get_board(self.org_id)
        todo_col = cols[0]
        done_col = next((c for c in cols if "เสร็จ" in (c.get("title") or "") or "done" in (c.get("title") or "").lower()), cols[-1])
        cid = database.kanban_add_card(todo_col["id"], "ส่งเอกสารปิดงบ", assignee="staff_u", due_date="2027-01-10", created_by="boss_u")

        c_emp = self._as("staff_u", "member")
        r_upd = c_emp.put(f"/api/kanban/cards/{cid}", json={"due_date": "2027-01-15"}, headers=c_emp._csrf_hdr)
        self.assertEqual(r_upd.status_code, 200, r_upd.get_data(as_text=True))
        due_notifs = [n for n in self._notifs_for("boss_u") if "เปลี่ยนวันกำหนดส่งงาน" in (n.get("title") or "")]
        self.assertTrue(due_notifs, "Expected due-date change notification for creator")
        self.assertIn("2027-01-15", due_notifs[0]["message"])
        self.assertIn("สมชาย ฝ่ายขาย", due_notifs[0]["message"])

        r_mv = c_emp.post(f"/api/kanban/cards/{cid}/move", json={"column_id": done_col["id"], "position": 0, "is_done": 1}, headers=c_emp._csrf_hdr)
        self.assertEqual(r_mv.status_code, 200, r_mv.get_data(as_text=True))
        done_notifs = [n for n in self._notifs_for("boss_u") if "งานเสร็จสมบูรณ์แล้ว" in (n.get("title") or "")]
        self.assertTrue(done_notifs, "Expected Done-column completion notification for creator")
        self.assertIn("สมชาย ฝ่ายขาย", done_notifs[0]["message"])

    def test_04_invoice_payment_and_overdue_reminder(self):
        today = datetime.now(timezone(timedelta(hours=7))).date()
        yest = (today - timedelta(days=2)).strftime("%Y-%m-%d")
        iv_id = database.quotation_create(self.org_id, {
            "type": "invoice",
            "customer_name": "บจก. ทดสอบการเงิน",
            "status": "sent",
            "valid_until": yest,
            "vat_rate": 0,
            "items": [{"name": "ค่าบริการรายเดือน", "qty": 1, "unit": "เดือน", "price": 10000}],
            "created_by": "boss_u",
        })
        res_rem = autopilot_service.run_sales_followup_reminders(org_id=self.org_id, force=True)
        self.assertGreaterEqual(res_rem.get("sent_invoices", 0), 1)
        overdue_n = [n for n in self._notifs_for("boss_u") if "ใบแจ้งหนี้เกินกำหนดชำระ" in (n.get("title") or "")]
        self.assertTrue(overdue_n)
        self.assertEqual(overdue_n[0]["type"], "invoice")

        c_emp = self._as("staff_u", "member")
        r_pay = c_emp.post(
            f"/api/quotations/{iv_id}/payment",
            json={"amount": 10000, "payment_method": "transfer", "issue_receipt": True},
            headers=c_emp._csrf_hdr,
        )
        self.assertEqual(r_pay.status_code, 200, r_pay.get_data(as_text=True))
        paid_n = [n for n in self._notifs_for("boss_u") if "รับชำระเงินครบแล้ว" in (n.get("title") or "")]
        self.assertTrue(paid_n)
        self.assertIn("สมชาย ฝ่ายขาย", paid_n[0]["message"])

    def test_05_member_join_role_change_and_salary_cert_notify(self):
        tok = database.create_org_invite_token(self.org_id, created_by="boss_u", role="member", max_uses=5)
        code = tok["code"] if isinstance(tok, dict) else tok
        c_new = self._as("newbie_u", "member", with_org=False)
        r_join = c_new.post("/api/org/join-by-token", json={"code": code}, headers=c_new._csrf_hdr)
        self.assertEqual(r_join.status_code, 200, r_join.get_data(as_text=True))
        join_n = [n for n in self._notifs_for("boss_u") if n.get("type") == "member"]
        self.assertTrue(join_n, "Expected admin notification on new member join")
        self.assertIn("น้องใหม่ เพิ่งเข้า", join_n[0]["message"])

        c_boss = self._as("boss_u", "admin")
        r_role = c_boss.post("/api/org/members/newbie_u/role", json={"role": "admin"}, headers=c_boss._csrf_hdr)
        self.assertEqual(r_role.status_code, 200, r_role.get_data(as_text=True))
        role_n = [n for n in self._notifs_for("newbie_u") if n.get("type") == "role"]
        self.assertTrue(role_n, "Expected role-change notification for target user")
        self.assertIn("คุณบอส ผู้บริหาร", role_n[0]["message"])

        r_sc = c_boss.post(
            "/api/hr/salary-certificates",
            json={"employee_name": "สมชาย ฝ่ายขาย", "employee_username": "staff_u", "position": "Sales", "base_salary": 35000},
            headers=c_boss._csrf_hdr,
        )
        self.assertIn(r_sc.status_code, (200, 201), r_sc.get_data(as_text=True))
        sc_n = [n for n in self._notifs_for("staff_u") if n.get("type") == "salary_cert"]
        self.assertTrue(sc_n, "Expected salary certificate notification for employee")
        self.assertIn("คุณบอส ผู้บริหาร", sc_n[0]["message"])

    def test_06_voice_mode_injects_concise_spoken_prompt(self):
        captured = {}

        class FakeProvider:
            def chat_stream(self, q, h, sp, image_data=None, mime_type=None):
                captured["system_prompt"] = sp
                yield "รับทราบครับ วันนี้ไม่มีงานค้างครับ"

        c = self._as("boss_u", "admin")
        with patch("ai_providers.get_provider", return_value=FakeProvider()):
            r = c.post("/api/chat", json={"message": "วันนี้มีงานอะไรบ้าง", "history": [], "voice_mode": True}, headers=c._csrf_hdr)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIn("[Voice Call Mode", captured.get("system_prompt", ""))
        self.assertIn("ห้ามใส่อีโมจิ", captured.get("system_prompt", ""))

    def test_07_salary_cert_employee_request_and_self_only_isolation(self):
        # Employee submits salary certificate request -> HR (boss_u) notified
        c_emp = self._as("staff_u", "member")
        r_req = c_emp.post(
            "/api/hr/salary-certificates/requests",
            json={"lang": "th", "purpose": "bank_loan", "addressee": "ธนาคารกสิกรไทย", "note": "ขอใช้ยื่นกู้บ้าน"},
            headers=c_emp._csrf_hdr,
        )
        self.assertEqual(r_req.status_code, 201, r_req.get_data(as_text=True))
        req_id = r_req.get_json()["request"]["id"]
        hr_notifs = [n for n in self._notifs_for("boss_u") if n.get("title") == "คำขอหนังสือรับรองเงินเดือนใหม่"]
        self.assertTrue(hr_notifs, "Expected HR notification for employee salary cert request")
        self.assertIn("สมชาย ฝ่ายขาย", hr_notifs[0]["message"])

        # HR issues cert for staff_u linked to req_id AND another cert for boss_u
        c_boss = self._as("boss_u", "admin")
        r_iss = c_boss.post(
            "/api/hr/salary-certificates",
            json={
                "employee_name": "สมชาย ฝ่ายขาย",
                "employee_username": "staff_u",
                "position": "Sales",
                "base_salary": 35000,
                "request_id": req_id,
            },
            headers=c_boss._csrf_hdr,
        )
        self.assertIn(r_iss.status_code, (200, 201), r_iss.get_data(as_text=True))
        c_boss.post(
            "/api/hr/salary-certificates",
            json={"employee_name": "คุณบอส ผู้บริหาร", "employee_username": "boss_u", "base_salary": 99000},
            headers=c_boss._csrf_hdr,
        )

        # Employee hits /mine -> sees ONLY their own cert + request marked 'issued', NEVER boss_u's salary!
        r_mine = c_emp.get("/api/hr/salary-certificates/mine")
        self.assertEqual(r_mine.status_code, 200)
        mine = r_mine.get_json()
        self.assertFalse(mine["can_issue"])
        self.assertTrue(all(x["employee_username"] == "staff_u" for x in mine["certificates"]))
        self.assertFalse(any(x["employee_username"] == "boss_u" for x in mine["certificates"]))
        matched_req = next((x for x in mine["requests"] if x["id"] == req_id), None)
        self.assertIsNotNone(matched_req)
        self.assertEqual(matched_req["status"], "issued")

        # Employee still blocked from HR-only full list (403)
        self.assertEqual(c_emp.get("/api/hr/salary-certificates").status_code, 403)

    def test_08_system_health_alerts_disk_and_drive(self):
        # Create a Platform Super Admin (Dev) distinct from regular customer org admin (boss_u)
        database.admin_create_user("dev_sa", self.pw, role="superadmin", email="dev_sa@t.local", display_name="Dev SuperAdmin")
        fake_quota = {
            "connected": True,
            "limit_bytes": 10 * (1024 ** 3),
            "usage_bytes": int(9.1 * (1024 ** 3)),
            "used_percent": 91.0,
            "warning_msg": "พื้นที่ Google Drive ใกล้เต็ม (91.0%)",
        }
        with patch("google_drive_service.get_storage_quota", return_value=fake_quota):
            res = autopilot_service.run_system_health_alerts(
                org_id=self.org_id, force=True, disk_warn_mb=10_000_000.0, drive_warn_pct=85.0
            )
        self.assertGreaterEqual(res["sent_disk"], 1)
        self.assertGreaterEqual(res["sent_drive"], 1)
        # Regular org admin gets Org Google Drive alert ONLY — NEVER server disk alert!
        boss_titles = [n.get("title", "") for n in self._notifs_for("boss_u")]
        self.assertTrue(any("Google Drive" in t for t in boss_titles))
        self.assertFalse(any("พื้นที่ดิสก์" in t for t in boss_titles), "Regular Org Admin must NOT receive server disk alerts")
        # Platform Super Admin (Dev) gets server disk alert linking to #super-admin
        sa_notifs = self._notifs_for("dev_sa")
        disk_sa = [n for n in sa_notifs if "พื้นที่ดิสก์" in (n.get("title") or "")]
        self.assertTrue(disk_sa, "Platform Super Admin should receive server disk alert")
        self.assertEqual(disk_sa[0]["link"], "#super-admin")

    def test_09_rbac_hardening_attendance_alerts_kb_and_sc_names(self):
        c_emp = self._as("staff_u", "member")
        c_boss = self._as("boss_u", "admin")

        # 1) Regular employee blocked from /api/admin/attendance & /api/admin/system-alerts & dismiss-alert
        self.assertEqual(c_emp.get("/api/admin/attendance").status_code, 403)
        self.assertEqual(c_emp.get("/api/admin/system-alerts").status_code, 403)
        self.assertEqual(c_emp.post("/api/admin/dismiss-alert", json={}, headers=c_emp._csrf_hdr).status_code, 403)

        # Org admin allowed on /api/admin/attendance & /api/admin/system-alerts
        self.assertEqual(c_boss.get("/api/admin/attendance").status_code, 200)
        self.assertEqual(c_boss.get("/api/admin/system-alerts").status_code, 200)

        # 2) Employee without can_view_kb gets empty recent_files on /api/dashboard/data
        database.apply_org_member_permissions_preset(self.org_id, "staff_u", {"can_view_kb": False})
        with patch("rag_engine.list_files", return_value=[{"id": 1, "name": "secret_hr.pdf", "category_id": ""}]):
            r_dash = c_emp.get("/api/dashboard/data")
            self.assertEqual(r_dash.status_code, 200)
            dash = r_dash.get_json()
            self.assertEqual(dash["recent_files"], [])
            self.assertEqual(dash["stats"]["total_files"], 0)

        # 3) Salary cert list enriches issued_by_name with display_name (not raw username)
        r_list = c_boss.get("/api/hr/salary-certificates")
        self.assertEqual(r_list.status_code, 200)
        certs = r_list.get_json().get("certificates") or []
        self.assertTrue(certs)
        self.assertEqual(certs[0].get("issued_by_name"), "คุณบอส ผู้บริหาร")


if __name__ == "__main__":
    unittest.main(verbosity=2)
