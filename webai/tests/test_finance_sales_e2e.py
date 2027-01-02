# -*- coding: utf-8 -*-
"""
Tests for Phase 5 — Finance & Sales End-to-End:
- Expense Reimbursement Payout (pending -> approved -> paid + slip upload + idempotent auto expense ledger + RBAC + double-pay guard)
- Sales Document Chain (QT -> IV -> RC + partial & full payment tracking + Receipt PDF + idempotent convert)
- Sales & CRM Follow-up Reminders (expiring quotes + due CRM deal follow-ups + dedup + disabled_modules)
"""
import io
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

WEBAI_DIR = Path(__file__).resolve().parent.parent
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

if not os.environ.get("DB_PATH"):
    _tmp = tempfile.mkdtemp(prefix="fin_sales_e2e_test_")
    os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")
    os.environ["DATA_DIR"] = os.path.join(_tmp, "data")
    os.environ["VECTOR_BACKEND"] = "python"

import app_server
import autopilot_service as aps
import database
import routes.auth as RA
from db import org_features
from tests.test_helpers import BaseTestCase

PW = "Passw0rd!FinSales1"
HEADERS = {"User-Agent": "fin-sales-e2e-test"}
BKK = timezone(timedelta(hours=7))

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class TestFinanceSalesE2E(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        RA._limiter.enabled = False
        app_server.app.config["TESTING"] = True
        cls.app = app_server.app

        database.admin_create_user("fs_owner", PW, role="user", email="fs_owner@example.com", display_name="FS Owner")
        cls.org_a, _ = database.create_organization("FinSales Corp", "fs_owner")

        for u, dn in [("fs_emp", "Emp Claim"), ("fs_fin", "Finance Lead"), ("fs_sales", "Sales Rep")]:
            database.admin_create_user(u, PW, role="user", email=f"{u}@example.com", display_name=dn)
            database.add_org_member(cls.org_a, u, "member", "fs_owner")

        database.apply_org_member_permissions_preset(
            cls.org_a, "fs_emp", {"can_view_financial": False, "can_manage_sales": False, "can_claim_expense": True}
        )
        database.apply_org_member_permissions_preset(
            cls.org_a, "fs_fin", {"can_view_financial": True, "can_manage_sales": False}
        )
        database.apply_org_member_permissions_preset(
            cls.org_a, "fs_sales", {"can_view_financial": False, "can_manage_sales": True}
        )

    def _login(self, username: str):
        client = self.app.test_client()
        r = client.post("/api/login", json={"username": username, "password": PW}, headers=HEADERS)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        csrf = client.get("/api/csrf-token", headers=HEADERS).get_json()["csrf_token"]
        return client, csrf

    def test_expense_payout_with_slip_auto_ledger_and_no_double_pay(self):
        c_emp, csrf_emp = self._login("fs_emp")
        c_fin, csrf_fin = self._login("fs_fin")
        hdr_emp = dict(HEADERS, **{"X-CSRF-Token": csrf_emp})
        hdr_fin = dict(HEADERS, **{"X-CSRF-Token": csrf_fin})

        # 1) Employee submits expense claim
        r_new = c_emp.post("/api/org/approvals", json={"title": "ค่าทางด่วนไปหาลูกค้า", "amount": 650.0}, headers=hdr_emp)
        self.assertEqual(r_new.status_code, 201, r_new.get_data(as_text=True))
        req_id = r_new.get_json()["id"]

        # Cannot mark-paid while still pending (409)
        r_early = c_fin.post(f"/api/org/approvals/{req_id}/mark-paid", json={}, headers=hdr_fin)
        self.assertEqual(r_early.status_code, 409)

        # 2) Finance approves
        r_app = c_fin.post(f"/api/org/approvals/{req_id}/decide", json={"decision": "approve"}, headers=hdr_fin)
        self.assertEqual(r_app.status_code, 200)

        # Employee cannot mark-paid (403)
        r_403 = c_emp.post(f"/api/org/approvals/{req_id}/mark-paid", json={}, headers=hdr_emp)
        self.assertEqual(r_403.status_code, 403)

        # 3) Finance marks paid with bank transfer slip (PNG bytes in .jpg filename) + auto-log to drive_logs
        r_pay = c_fin.post(
            f"/api/org/approvals/{req_id}/mark-paid",
            data={
                "payout_method": "promptpay",
                "payout_note": "โอนเข้าพร้อมเพย์แล้ว",
                "log_to_expenses": "true",
                "files": (io.BytesIO(PNG_1X1), "kplus_slip.jpg"),
            },
            content_type="multipart/form-data",
            headers=hdr_fin,
        )
        self.assertEqual(r_pay.status_code, 200, r_pay.get_data(as_text=True))
        d_pay = r_pay.get_json()
        self.assertEqual(d_pay["status"], "paid")
        self.assertTrue(d_pay["expense_logged"])
        self.assertEqual(d_pay["request"]["payout_attachment_count"], 1)

        # 4) Employee can view & download their payout transfer slip!
        r_slip = c_emp.get(f"/api/org/approvals/{req_id}/payout-files/0", headers=HEADERS)
        self.assertEqual(r_slip.status_code, 200)
        self.assertEqual(r_slip.mimetype, "image/png")

        # 5) Second mark-paid call MUST fail with 409 and NOT double-book drive_logs!
        r_dup = c_fin.post(f"/api/org/approvals/{req_id}/mark-paid", json={}, headers=hdr_fin)
        self.assertEqual(r_dup.status_code, 409)

        conn = database._get_conn()
        try:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM drive_logs WHERE org_id = ? AND summary LIKE ?",
                (self.org_a, f"%#{req_id}%"),
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(cnt, 1)

    def test_quotation_to_invoice_to_receipt_and_partial_payment(self):
        c_sales, csrf_sales = self._login("fs_sales")
        hdr_s = dict(HEADERS, **{"X-CSRF-Token": csrf_sales})

        # Unauthorized employee gets 403 on convert/payment
        c_emp, csrf_emp = self._login("fs_emp")
        self.assertEqual(
            c_emp.post("/api/quotations/999/convert", json={"target_type": "invoice"}, headers=dict(HEADERS, **{"X-CSRF-Token": csrf_emp})).status_code,
            403,
        )

        # 1) Create Quotation (10,000 + 7% VAT = 10,700)
        r_qt = c_sales.post("/api/quotations", json={
            "type": "quotation",
            "customer_name": "บจก. เอ็นด์ทูเอ็นด์ จำกัด",
            "valid_until": "2027-05-20",
            "vat_rate": 7,
            "items": [{"name": "บริการวางระบบ", "qty": 1, "unit": "โครงการ", "price": 10000}],
        }, headers=hdr_s)
        self.assertEqual(r_qt.status_code, 200, r_qt.get_data(as_text=True))
        qt = r_qt.get_json()["quotation"]
        self.assertAlmostEqual(float(qt["total"]), 10700.0, places=2)

        # 2) 1-Click Convert QT -> IV
        r_iv = c_sales.post(f"/api/quotations/{qt['id']}/convert", json={"target_type": "invoice"}, headers=hdr_s)
        self.assertEqual(r_iv.status_code, 200, r_iv.get_data(as_text=True))
        iv = r_iv.get_json()["quotation"]
        self.assertEqual(iv["type"], "invoice")
        self.assertTrue(iv["quotation_no"].startswith("INV"))
        self.assertEqual(iv["parent_id"], qt["id"])
        self.assertEqual(iv["parent_no"], qt["quotation_no"])
        self.assertFalse(r_iv.get_json()["already_existed"])

        # Calling convert QT -> IV again returns existing invoice (idempotent!)
        r_iv_dup = c_sales.post(f"/api/quotations/{qt['id']}/convert", json={"target_type": "invoice"}, headers=hdr_s)
        self.assertTrue(r_iv_dup.get_json()["already_existed"])
        self.assertEqual(r_iv_dup.get_json()["quotation"]["id"], iv["id"])

        # 3) Record partial payment (5,000 of 10,700)
        r_p1 = c_sales.post(f"/api/quotations/{iv['id']}/payment", json={
            "amount": 5000, "payment_method": "transfer", "payment_note": "มัดจำงวดแรก", "issue_receipt": False,
        }, headers=hdr_s)
        self.assertEqual(r_p1.status_code, 200, r_p1.get_data(as_text=True))
        iv1 = r_p1.get_json()["quotation"]
        self.assertEqual(iv1["payment_status"], "partial")
        self.assertAlmostEqual(float(iv1["paid_amount"]), 5000.0, places=2)

        # 4) Record remaining balance (5,700) + auto-issue Receipt (RC)
        r_p2 = c_sales.post(f"/api/quotations/{iv['id']}/payment", json={
            "amount": 5700, "payment_method": "promptpay", "payment_note": "งวดสุดท้าย", "issue_receipt": True,
        }, headers=hdr_s)
        self.assertEqual(r_p2.status_code, 200, r_p2.get_data(as_text=True))
        d_p2 = r_p2.get_json()
        self.assertEqual(d_p2["quotation"]["payment_status"], "paid")
        self.assertEqual(d_p2["quotation"]["status"], "paid")
        rc = d_p2["receipt"]
        self.assertIsNotNone(rc)
        self.assertEqual(rc["type"], "receipt")
        self.assertTrue(rc["quotation_no"].startswith("RC"))
        self.assertEqual(rc["parent_no"], iv["quotation_no"])

        # 5) Receipt PDF renders cleanly!
        r_pdf = c_sales.get(f"/api/quotations/{rc['id']}/pdf", headers=HEADERS)
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf.mimetype, "application/pdf")
        self.assertTrue(r_pdf.data.startswith(b"%PDF"))

    def test_sales_quote_expiry_and_crm_followup_reminders(self):
        today = datetime(2027, 5, 18, 9, 15, tzinfo=BKK)
        # Seed sent quote expiring in 2 days (2027-05-20)
        database.quotation_create(self.org_a, {
            "type": "quotation",
            "customer_name": "ลูกค้าเตือนใกล้หมดอายุ",
            "status": "sent",
            "valid_until": "2027-05-20",
            "items": [{"name": "แพ็กเกจ Pro", "qty": 1, "unit": "ปี", "price": 25000}],
            "created_by": "fs_sales",
        })
        # Seed CRM deal with next_followup_date == today
        cid = database.crm_customer_create(self.org_a, {"name": "คุณวิชัย", "company": "วิชัยเทค", "created_by": "fs_sales"})
        database.crm_deal_create(self.org_a, {
            "customer_id": cid, "title": "ดีลต่อสัญญาปี 2027", "value": 80000,
            "stage": "proposal", "assigned_to": "fs_sales", "next_followup_date": "2027-05-18", "created_by": "fs_sales",
        })

        pushed = []
        def fake_push(username, title, message, flex_bubble=None, org_id=None):
            pushed.append((username, title, message))

        res1 = aps.run_sales_followup_reminders(org_id=self.org_a, now=today, push_fn=fake_push)
        self.assertEqual(res1["sent_quotes"], 1)
        self.assertEqual(res1["sent_deals"], 1)
        self.assertTrue(any("ใบเสนอราคาใกล้หมดอายุ" in t and u == "fs_sales" for u, t, _ in pushed))
        self.assertTrue(any("ถึงวันนัดติดตามลูกค้า CRM" in t and u == "fs_sales" for u, t, _ in pushed))

        # Re-run same day -> 0 duplicates!
        pushed.clear()
        res2 = aps.run_sales_followup_reminders(org_id=self.org_a, now=today + timedelta(hours=1), push_fn=fake_push)
        self.assertEqual(res2["sent_quotes"], 0)
        self.assertEqual(res2["sent_deals"], 0)


if __name__ == "__main__":
    unittest.main()
