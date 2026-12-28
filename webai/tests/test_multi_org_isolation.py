# -*- coding: utf-8 -*-
"""
webai/tests/test_multi_org_isolation.py — Regression & isolation tests for
Multi-Workspace (1 Email = Multiple Organizations):
  - Per-org permissions, role, and department isolation (org_member_settings)
  - Post-login org picker (1 org = instant enter, >=2 orgs = requires_org_selection)
  - Creating a new org by an existing member or admin using the same email
  - Strict notification & data isolation when switching organizations
  - Safe member removal & password reset protection for multi-org users
  - LINE org badge ONLY for users belonging to >= 2 orgs + LINE DM org switching
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

WEBAI_DIR = Path(__file__).parent.parent.absolute()
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

from tests.test_helpers import BaseTestCase
import database
import notification_db
import app_server
from routes import line_webhook


class TestMultiOrgIsolation(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        app_server.app.config["TESTING"] = True

    def setUp(self):
        super().setUp()
        import uuid
        self.uid = uuid.uuid4().hex[:6]
        self.client = app_server.app.test_client()
        self.owner_a = f"owner_a_{self.uid}"
        self.shared_u = f"shared_u_{self.uid}"
        self.single_u = f"single_u_{self.uid}"
        self.shared_email = f"shared_{self.uid}@example.com"
        self.single_email = f"single_{self.uid}@example.com"
        self.org_a_name = f"Alpha Corp {self.uid}"

        # Create org A + shared-email user + single-org user
        self.org_a, _ = database.create_organization(self.org_a_name, self.owner_a)
        database.admin_create_user(
            self.shared_u, "StrongPass123!", role="user",
            display_name="Shared User", can_view_kb=False, can_edit_kb=False,
            department="Accounting", email=self.shared_email
        )
        database.add_org_member(self.org_a, self.shared_u, role="member", invited_by=self.owner_a, department="Accounting")

        database.admin_create_user(
            self.single_u, "StrongPass123!", role="user",
            display_name="Single Org User", department="Sales", email=self.single_email
        )
        database.add_org_member(self.org_a, self.single_u, role="member", invited_by=self.owner_a, department="Sales")

    def _login(self, username, password="StrongPass123!"):
        return self.client.post("/api/login", json={"username": username, "password": password})

    def _csrf_headers(self):
        r = self.client.get("/api/csrf-token")
        tok = (r.get_json() or {}).get("csrf_token", "")
        return {"X-CSRF-Token": tok}

    def test_single_org_login_enters_directly_without_picker(self):
        with mock.patch("routes.chat.send_line_push_notification"):
            res = self._login(self.single_email)
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["has_org"])
        self.assertFalse(body["requires_org_selection"])
        self.assertEqual(body["org_id"], self.org_a)

    def test_member_creates_own_second_org_and_permissions_stay_isolated(self):
        with mock.patch("routes.chat.send_line_push_notification"):
            res = self._login(self.shared_email)
        self.assertEqual(res.status_code, 200)

        # Regular Member in Alpha Corp creates their own Beta Studio org using the same account/email
        create_res = self.client.post(
            "/api/org/create-for-user",
            json={"org_name": f"Beta Studio {self.uid}"},
            headers=self._csrf_headers(),
        )
        self.assertEqual(create_res.status_code, 200)
        c_data = create_res.get_json()
        self.assertTrue(c_data["ok"])
        org_b = c_data["org_id"]
        self.assertNotEqual(org_b, self.org_a)
        self.assertEqual(c_data["org_role"], "admin")

        # Verify role & permissions in Org B (Owner/Admin, full KB) vs Org A (Member, no KB, Accounting)
        self.assertTrue(database.is_org_admin(org_b, self.shared_u))
        self.assertFalse(database.is_org_admin(self.org_a, self.shared_u))

        st_a = database.get_user_setting(self.shared_u, org_id=self.org_a)
        st_b = database.get_user_setting(self.shared_u, org_id=org_b)
        self.assertFalse(st_a["can_edit_kb"])
        self.assertTrue(st_b["can_edit_kb"])

        prof_a = database.get_user_profile(self.shared_u, org_id=self.org_a)
        prof_b = database.get_user_profile(self.shared_u, org_id=org_b)
        self.assertEqual(prof_a["department"], "Accounting")
        self.assertEqual(prof_b["department"], "ผู้บริหาร")

        # Updating permissions in Org A must NOT affect Org B
        database.admin_update_user(self.shared_u, can_view_financial=True, department="Audit", org_id=self.org_a)
        self.assertEqual(database.get_user_profile(self.shared_u, org_id=self.org_a)["department"], "Audit")
        self.assertEqual(database.get_user_profile(self.shared_u, org_id=org_b)["department"], "ผู้บริหาร")

    def test_multi_org_login_triggers_picker_and_notifications_are_isolated(self):
        org_b, _ = database.create_organization(f"Beta Corp {self.uid}", self.shared_u)

        # Seed distinct notifications in Org A and Org B for the SAME user
        notification_db.add_notification(self.shared_u, "system", "Alpha Notice", "Only in Alpha", org_id=self.org_a)
        notification_db.add_notification(self.shared_u, "system", "Beta Notice", "Only in Beta", org_id=org_b)

        with mock.patch("routes.chat.send_line_push_notification"):
            res = self._login(self.shared_email)
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["requires_org_selection"])
        self.assertEqual(len(body["orgs"]), 2)

        # Before selecting an org, /api/me reports pending_org_select=True
        me_before = self.client.get("/api/me").get_json()
        self.assertTrue(me_before["pending_org_select"])

        # Select Org A -> see ONLY Alpha Notice
        sw_a = self.client.post(f"/api/org/switch/{self.org_a}", headers=self._csrf_headers()).get_json()
        self.assertTrue(sw_a["ok"])
        me_a = self.client.get("/api/me").get_json()
        self.assertFalse(me_a["pending_org_select"])
        self.assertEqual(me_a["org_id"], self.org_a)
        self.assertEqual(me_a["org_role"], "member")

        notifs_a = self.client.get("/api/notifications").get_json()["notifications"]
        titles_a = [n["title"] for n in notifs_a]
        self.assertIn("Alpha Notice", titles_a)
        self.assertNotIn("Beta Notice", titles_a)

        # Switch to Org B -> see ONLY Beta Notice and org_role == admin
        sw_b = self.client.post(f"/api/org/switch/{org_b}", headers=self._csrf_headers()).get_json()
        self.assertTrue(sw_b["ok"])
        me_b = self.client.get("/api/me").get_json()
        self.assertEqual(me_b["org_id"], org_b)
        self.assertEqual(me_b["org_role"], "admin")

        notifs_b = self.client.get("/api/notifications").get_json()["notifications"]
        titles_b = [n["title"] for n in notifs_b]
        self.assertIn("Beta Notice", titles_b)
        self.assertNotIn("Alpha Notice", titles_b)

    def test_safe_member_removal_and_password_reset_for_multi_org_user(self):
        # Owner of Org B invites shared_u; then Org B admin tries to reset password & remove shared_u
        owner_b = f"owner_b_{self.uid}"
        database.admin_create_user(owner_b, "StrongPass123!", role="user", email=f"ownerb_{self.uid}@example.com")
        org_b, _ = database.create_organization(f"Gamma Corp {self.uid}", owner_b)
        database.add_org_member(org_b, self.shared_u, role="member", invited_by=owner_b)

        with mock.patch("routes.chat.send_line_push_notification"):
            login_res = self._login(owner_b)
            self.assertEqual(login_res.status_code, 200)

        hdrs = self._csrf_headers()
        # Password reset across shared multi-org user must be blocked (403)
        rp = self.client.post(f"/api/org/members/{self.shared_u}/reset-password", json={"password": "NewPassword999!"}, headers=hdrs)
        self.assertEqual(rp.status_code, 403)

        # Removing shared_u from Org B must NOT delete their account or Org A membership
        rm = self.client.delete(f"/api/org/members/{self.shared_u}", headers=hdrs)
        self.assertEqual(rm.status_code, 200)
        self.assertFalse(rm.get_json()["purged"])
        self.assertFalse(database.is_org_member(org_b, self.shared_u))
        self.assertTrue(database.is_org_member(self.org_a, self.shared_u))
        self.assertTrue(database.user_exists(self.shared_u))

    def test_line_org_badge_only_for_multi_org_users_and_dm_org_switch(self):
        org_b_name = f"Delta Corp {self.uid}"
        org_b, _ = database.create_organization(org_b_name, self.shared_u)
        shared_lid = f"U_SHARED_{self.uid}"
        single_lid = f"U_SINGLE_{self.uid}"
        database.link_line_user(self.shared_u, shared_lid)
        database.link_line_user(self.single_u, single_lid)

        # 1. Single-org user gets NO org label
        self.assertIsNone(line_webhook._get_multi_org_label(self.single_u, self.org_a))
        # 2. Multi-org user gets exact org label
        self.assertEqual(line_webhook._get_multi_org_label(self.shared_u, org_b), org_b_name)
        self.assertEqual(line_webhook._get_multi_org_label(self.shared_u, self.org_a), self.org_a_name)

        # 3. Verify send_line_push_notification payload for single vs multi-org user
        sent_payloads = []

        def _fake_post(url, headers=None, json=None, timeout=10):
            sent_payloads.append(json)
            return mock.MagicMock(status_code=200, text="ok")

        with mock.patch.object(line_webhook, "get_channel_access_token", return_value="tok"), \
                mock.patch.object(line_webhook.requests, "post", side_effect=_fake_post):
            line_webhook.send_line_push_notification(self.single_u, "อนุมัติลา", "ผ่านแล้ว", org_id=self.org_a)
            line_webhook.send_line_push_notification(self.shared_u, "อนุมัติลา", "ผ่านแล้ว", org_id=org_b)
            line_webhook.send_line_push_notification(
                self.shared_u, "แจ้งเตือนงาน", "มีงานใหม่",
                fields={"งาน": "ตรวจเอกสาร"}, org_id=org_b
            )

        self.assertEqual(len(sent_payloads), 3)
        # Single-org plain text has NO [Alpha Corp] prefix
        self.assertNotIn(f"[{self.org_a_name}]", sent_payloads[0]["messages"][0]["text"])
        # Multi-org plain text HAS [Delta Corp] prefix
        self.assertIn(f"[{org_b_name}]", sent_payloads[1]["messages"][0]["text"])
        # Multi-org Flex card altText HAS [Delta Corp]
        self.assertIn(f"[{org_b_name}]", sent_payloads[2]["messages"][0]["altText"])

        # 4. LINE DM active org switching
        self.assertTrue(database.set_user_active_line_org(self.shared_u, org_b))
        self.assertEqual(database.get_org_id_by_line_user(shared_lid), org_b)
        self.assertTrue(database.set_user_active_line_org(self.shared_u, self.org_a))
        self.assertEqual(database.get_org_id_by_line_user(shared_lid), self.org_a)


if __name__ == "__main__":
    unittest.main()
