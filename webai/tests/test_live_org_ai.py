# -*- coding: utf-8 -*-
"""
Tests for Phase 1 — Live Operational AI Context (RBAC, Private Kanban, Multi-Org, Disabled Modules).
"""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

WEBAI_DIR = Path(__file__).resolve().parent.parent
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

if not os.environ.get("DB_PATH"):
    _tmp = tempfile.mkdtemp(prefix="live_org_ai_test_")
    os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")
    os.environ["DATA_DIR"] = os.path.join(_tmp, "data")
    os.environ["VECTOR_BACKEND"] = "python"

import app_server
import database
import live_org_context as loc
from db import org_features, org_security
from tests.test_helpers import BaseTestCase

PW = "Passw0rd!LiveAI1"
TODAY = date(2027, 1, 15)
TODAY_STR = TODAY.strftime("%Y-%m-%d")


class TestLiveOperationalAI(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        app_server.app.config["TESTING"] = True

        database.admin_create_user("ownerA", PW, role="user", email="la_ownera@example.com", display_name="Owner Alpha")
        cls.org_a, _ = database.create_organization("Alpha Corp", "ownerA")

        database.admin_create_user("ownerB", PW, role="user", email="la_ownerb@example.com", display_name="Owner Beta")
        cls.org_b, _ = database.create_organization("Beta Corp", "ownerB")

        for u, disp in [("alice", "Alice Dev"), ("bob", "Bob Ops"), ("charlie", "Charlie Staff"), ("hr_user", "HR Lead")]:
            database.admin_create_user(u, PW, role="user", email=f"la_{u}@example.com", display_name=disp)
            database.add_org_member(cls.org_a, u, "member", "ownerA")

        # Explicitly strip sensitive permissions from regular members, grant attendance+leave to hr_user
        for u in ("alice", "bob", "charlie"):
            database.apply_org_member_permissions_preset(
                cls.org_a, u,
                {
                    "can_manage_attendance": False, "can_manage_leave": False,
                    "can_view_leave_calendar": False, "can_view_financial": False, "can_manage_sales": False,
                },
            )
        database.apply_org_member_permissions_preset(
            cls.org_a, "hr_user",
            {
                "can_manage_attendance": True, "can_manage_leave": True,
                "can_view_leave_calendar": True, "can_view_financial": False, "can_manage_sales": False,
            },
        )

        # Seed attendance on TODAY_STR in Org A
        database.record_attendance("alice", cls.org_a, "check_in", status="on_time", custom_date=TODAY_STR, custom_time="08:50:00")
        database.record_attendance("bob", cls.org_a, "check_in", status="late", custom_date=TODAY_STR, custom_time="09:42:00")

        # Seed leaves in Org A
        lv_charlie = database.create_leave_request("charlie", "ลาป่วย", TODAY_STR, TODAY_STR, "ไข้หวัด", org_id=cls.org_a)
        database.update_leave_status(lv_charlie, "approved", "ownerA", "พักผ่อนเยอะๆ")
        database.create_leave_request("bob", "ลากิจ", "2027-01-20", "2027-01-20", "ธุระส่วนตัวลับ", org_id=cls.org_a)

        # Seed expense approvals in Org A
        org_features.create_request(cls.org_a, "bob", "ค่าซื้อเซิร์ฟเวอร์ลับ", 18500.0, kind="expense")
        org_features.create_request(cls.org_a, "alice", "ค่าเดินทางหาลูกค้า", 450.0, kind="expense")

        # Seed public + private Kanban boards in Org A
        pub_cols = database.kanban_get_board(cls.org_a)
        database.kanban_add_card(
            pub_cols[0]["id"], "งานส่งลูกค้าด่วน", assignee="alice", due_date="2027-01-10", priority="high", created_by="ownerA"
        )
        priv_board = database.kanban_create_board(
            cls.org_a, "โปรเจกต์ลับสองคน", visibility="members", members=["alice", "bob"], created_by="alice"
        )
        priv_bid = priv_board["id"] if isinstance(priv_board, dict) else int(priv_board)
        priv_cols = database.kanban_get_board(cls.org_a, board_id=priv_bid)
        database.kanban_add_card(
            priv_cols[0]["id"], "แผนเปิดตัวลับสุดยอด", assignee="alice", due_date="2027-01-12", priority="high", created_by="alice"
        )

        # Seed quotation & CRM deal in Org A
        database.quotation_create(cls.org_a, {
            "type": "quotation",
            "customer_name": "บจก. ซีเคร็ตเทค",
            "status": "sent",
            "valid_until": "2027-01-18",
            "items": [{"name": "AI System", "qty": 1, "unit": "งาน", "price": 99000}],
            "created_by": "ownerA",
        })
        cid = database.crm_customer_create(cls.org_a, {"name": "คุณสมชาย", "company": "ซีเคร็ตเทค", "created_by": "ownerA"})
        database.crm_deal_create(cls.org_a, {"customer_id": cid, "title": "ดีลใหญ่ 99K", "value": 99000, "stage": "proposal", "created_by": "ownerA"})

    def tearDown(self):
        org_security.set_disabled_modules(self.org_a, [], "ownerA")

    def test_non_operational_question_skips_queries(self):
        res = loc.build_live_org_context(self.org_a, "ownerA", "สวัสดีครับ ขอสูตรกาแฟอร่อยๆ หน่อย", today=TODAY)
        self.assertFalse(res["has_data"])
        self.assertEqual(res["context_text"], "")
        self.assertEqual(res["domains"], [])

    def test_regular_member_rbac_strict_isolation(self):
        q = "วันนี้ใครยังไม่เข้างาน มีใครมาสาย ใครลา มีใบขอเบิกเงินค้างกี่บาท และยอดขายดีล CRM เท่าไหร่"
        res = loc.build_live_org_context(self.org_a, "alice", q, channel="web", today=TODAY)
        ctx = res["context_text"]
        self.assertTrue(res["has_data"])
        # Alice sees her own attendance & own expense request
        self.assertIn("08:50", ctx)
        self.assertIn("ค่าเดินทางหาลูกค้า", ctx)
        # Alice MUST NOT see Bob's late record, Bob's secret expense, Charlie's leave, or Sales/CRM data
        self.assertNotIn("Bob Ops", ctx)
        self.assertNotIn("09:42", ctx)
        self.assertNotIn("ค่าซื้อเซิร์ฟเวอร์ลับ", ctx)
        self.assertNotIn("18,500", ctx)
        self.assertNotIn("Charlie Staff", ctx)
        self.assertNotIn("บจก. ซีเคร็ตเทค", ctx)
        self.assertNotIn("99,000", ctx)
        self.assertIn("[RBAC:", ctx)

    def test_private_kanban_board_isolation(self):
        q = "งาน Kanban โปรเจกต์ต่างๆ มีงานอะไรเลยกำหนดบ้าง"
        res_alice = loc.build_live_org_context(self.org_a, "alice", q, today=TODAY)
        res_charlie = loc.build_live_org_context(self.org_a, "charlie", q, today=TODAY)

        self.assertIn("แผนเปิดตัวลับสุดยอด", res_alice["context_text"])
        self.assertIn("งานส่งลูกค้าด่วน", res_alice["context_text"])

        # Charlie is NOT a member of 'โปรเจกต์ลับสองคน' -> MUST NOT see private card or board name
        self.assertIn("งานส่งลูกค้าด่วน", res_charlie["context_text"])
        self.assertNotIn("โปรเจกต์ลับสองคน", res_charlie["context_text"])
        self.assertNotIn("แผนเปิดตัวลับสุดยอด", res_charlie["context_text"])

    def test_owner_sees_full_org_operational_snapshot(self):
        q = "สรุปภาพรวมวันนี้ ใครมาสาย ใครลา ใบเบิกค้างเท่าไหร่ Kanban เลยกำหนด และใบเสนอราคา"
        res = loc.build_live_org_context(self.org_a, "ownerA", q, channel="line", today=TODAY)
        ctx = res["context_text"]
        self.assertTrue(res["has_data"])
        self.assertIn("Bob Ops", ctx)
        self.assertIn("09:42", ctx)
        self.assertIn("Charlie Staff", ctx)
        self.assertIn("ค่าซื้อเซิร์ฟเวอร์ลับ", ctx)
        self.assertIn("18,950.00", ctx)  # 18500 + 450
        self.assertIn("งานส่งลูกค้าด่วน", ctx)
        self.assertIn("บจก. ซีเคร็ตเทค", ctx)

    def test_hr_user_sees_attendance_and_leaves_but_not_finance_or_sales(self):
        q = "วันนี้ใครมาสาย มีใบลาค้างไหม มีใบเบิกค้างกี่บาท และดีล CRM เท่าไหร่"
        res = loc.build_live_org_context(self.org_a, "hr_user", q, today=TODAY)
        ctx = res["context_text"]
        self.assertIn("Bob Ops", ctx)
        self.assertIn("ธุระส่วนตัวลับ", ctx)
        self.assertNotIn("ค่าซื้อเซิร์ฟเวอร์ลับ", ctx)
        self.assertNotIn("18,950", ctx)
        self.assertNotIn("99,000", ctx)

    def test_cross_org_isolation(self):
        q = "สรุปภาพรวมวันนี้ ใครมาสาย มีใบเบิกค้างกี่บาท งาน Kanban และดีล CRM"
        res_b = loc.build_live_org_context(self.org_b, "ownerB", q, today=TODAY)
        ctx_b = res_b["context_text"]
        self.assertNotIn("Bob Ops", ctx_b)
        self.assertNotIn("ค่าซื้อเซิร์ฟเวอร์ลับ", ctx_b)
        self.assertNotIn("งานส่งลูกค้าด่วน", ctx_b)
        self.assertNotIn("บจก. ซีเคร็ตเทค", ctx_b)

    def test_disabled_modules_are_respected(self):
        org_security.set_disabled_modules(self.org_a, ["kanban", "dashboard", "quotation", "crm"], "ownerA")
        q = "งาน Kanban และยอดเบิกเงินและใบเสนอราคาเดือนนี้"
        res = loc.build_live_org_context(self.org_a, "ownerA", q, today=TODAY)
        ctx = res["context_text"]
        self.assertNotIn("งานส่งลูกค้าด่วน", ctx)
        self.assertNotIn("ค่าซื้อเซิร์ฟเวอร์ลับ", ctx)
        self.assertNotIn("บจก. ซีเคร็ตเทค", ctx)


if __name__ == "__main__":
    unittest.main()
