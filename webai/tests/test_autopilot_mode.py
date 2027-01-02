# -*- coding: utf-8 -*-
"""
Tests for Phase 2 — Autopilot Mode (Pending Escalation + Weekly Executive Digest + Dedup + RBAC).
"""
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
    _tmp = tempfile.mkdtemp(prefix="autopilot_test_")
    os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")
    os.environ["DATA_DIR"] = os.path.join(_tmp, "data")
    os.environ["VECTOR_BACKEND"] = "python"

import app_server
import autopilot_service as aps
import database
import routes.auth as RA
from db import autopilot as autopilot_db
from db import org_features
from tests.test_helpers import BaseTestCase

PW = "Passw0rd!Auto1"
HEADERS = {"User-Agent": "autopilot-test"}
BKK = timezone(timedelta(hours=7))


class TestAutopilotMode(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        RA._limiter.enabled = False
        app_server.app.config["TESTING"] = True
        cls.app = app_server.app

        database.admin_create_user("owner1", PW, role="user", email="ap_owner1@example.com", display_name="Owner One")
        cls.org_a, _ = database.create_organization("Autopilot Corp", "owner1")

        database.admin_create_user("owner2", PW, role="user", email="ap_owner2@example.com", display_name="Owner Two")
        cls.org_b, _ = database.create_organization("Other Corp", "owner2")

        for u, disp in [("emp1", "Employee 1"), ("hr1", "HR Approver"), ("caretaker1", "Backup Caretaker")]:
            database.admin_create_user(u, PW, role="user", email=f"ap_{u}@example.com", display_name=disp)
            database.add_org_member(cls.org_a, u, "member", "owner1")

        database.apply_org_member_permissions_preset(
            cls.org_a, "emp1",
            {"can_manage_leave": False, "can_view_financial": False, "can_manage_attendance": False},
        )
        database.apply_org_member_permissions_preset(
            cls.org_a, "hr1",
            {"can_manage_leave": True, "can_view_financial": True, "can_manage_attendance": True},
        )

    def _login(self, username: str):
        client = self.app.test_client()
        r = client.post("/api/login", json={"username": username, "password": PW}, headers=HEADERS)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        csrf = client.get("/api/csrf-token", headers=HEADERS).get_json()["csrf_token"]
        return client, csrf

    def test_settings_api_rbac_and_validation(self):
        # Regular employee gets 403
        c_emp, csrf_emp = self._login("emp1")
        r403 = c_emp.get("/api/org/autopilot/settings", headers=HEADERS)
        self.assertEqual(r403.status_code, 403)

        # Owner gets 200 & can update settings
        c_own, csrf_own = self._login("owner1")
        hdr = dict(HEADERS, **{"X-CSRF-Token": csrf_own})
        r_bad = c_own.post("/api/org/autopilot/settings", json={
            "escalation_remind_hours": 48, "escalation_escalate_hours": 24,
        }, headers=hdr)
        self.assertEqual(r_bad.status_code, 400)

        r_ok = c_own.post("/api/org/autopilot/settings", json={
            "escalation_enabled": True,
            "escalation_remind_hours": 24,
            "escalation_escalate_hours": 48,
            "backup_approvers": ["caretaker1", "owner2"],  # owner2 not in Org A -> must be stripped
            "weekly_digest_enabled": True,
            "weekly_digest_day": "fri",
            "weekly_digest_time": "17:30",
            "work_days": [1, 2, 3, 4, 5],
        }, headers=hdr)
        self.assertEqual(r_ok.status_code, 200, r_ok.get_data(as_text=True))
        saved = r_ok.get_json()["settings"]
        self.assertEqual(saved["backup_approvers"], ["caretaker1"])
        self.assertEqual(saved["weekly_digest_hour"], 17)
        self.assertEqual(saved["weekly_digest_minute"], 30)

        # Preview endpoint works for owner
        r_prev = c_own.get("/api/org/autopilot/weekly-digest/preview", headers=HEADERS)
        self.assertEqual(r_prev.status_code, 200)
        dig = r_prev.get_json()["digest"]
        self.assertEqual(dig["org_id"], self.org_a)
        self.assertIn("disk_free_mb", dig["system_health"])

    def test_escalation_stage1_stage2_dedup_and_quiet_hours(self):
        # Configure backup_approvers = ['caretaker1']
        clean, err = autopilot_db.validate_settings({
            "escalation_enabled": True,
            "escalation_remind_hours": 24,
            "escalation_escalate_hours": 48,
            "backup_approvers": ["caretaker1"],
        })
        self.assertIsNone(err)
        autopilot_db.save_settings(self.org_a, clean, "owner1")

        # Create 2 pending requests: 1 leave aged 26h (stage1), 1 expense aged 52h (stage2)
        now_bkk = datetime(2027, 1, 15, 10, 30, tzinfo=BKK)
        now_utc = now_bkk.astimezone(timezone.utc)
        ts_26h = (now_utc - timedelta(hours=26)).strftime("%Y-%m-%d %H:%M:%S")
        ts_52h = (now_utc - timedelta(hours=52)).strftime("%Y-%m-%d %H:%M:%S")

        lid = database.create_leave_request("emp1", "ลากิจ", "2027-01-20", "2027-01-20", "ทดสอบเตือนค้าง", org_id=self.org_a)
        eid = org_features.create_request(self.org_a, "emp1", "ค่าเดินทางค้าง 52 ชม.", 1200.0, kind="expense")
        conn = database._get_conn()
        try:
            conn.execute("UPDATE leave_requests SET timestamp = ? WHERE id = ?", (ts_26h, lid))
            conn.execute("UPDATE approval_requests SET created_at = ? WHERE id = ?", (ts_52h, eid))
            conn.commit()
        finally:
            conn.close()

        # Quiet hours check (02:00 BKK -> skipped)
        quiet_res = aps.run_pending_approval_escalation(
            org_id=self.org_a, now=datetime(2027, 1, 15, 2, 0, tzinfo=BKK), force=False,
        )
        self.assertEqual(quiet_res.get("skipped"), "outside_business_hours")

        # Business hours run -> fires stage1 for leave & stage2 (including caretaker1) for expense
        pushed = []
        def fake_push(username, title, message, flex_bubble=None, org_id=None):
            pushed.append((username, title, message, org_id))

        res1 = aps.run_pending_approval_escalation(org_id=self.org_a, now=now_bkk, push_fn=fake_push)
        self.assertEqual(res1["stage1"], 1)
        self.assertEqual(res1["stage2"], 1)
        s2_ev = [e for e in res1["events"] if e["stage"] == "stage2"][0]
        self.assertIn("caretaker1", s2_ev["recipients"])
        self.assertIn("owner1", s2_ev["recipients"])
        self.assertNotIn("emp1", s2_ev["recipients"])  # requester must never get self-escalation

        # Second run 5 minutes later -> 0 duplicates!
        pushed.clear()
        res2 = aps.run_pending_approval_escalation(
            org_id=self.org_a, now=now_bkk + timedelta(minutes=5), push_fn=fake_push,
        )
        self.assertEqual(res2["stage1"], 0)
        self.assertEqual(res2["stage2"], 0)
        self.assertEqual(pushed, [])

    def test_weekly_digest_schedule_rbac_and_dedup(self):
        # Set Friday 17:30
        clean, _ = autopilot_db.validate_settings({
            "weekly_digest_enabled": True,
            "weekly_digest_day": "fri",
            "weekly_digest_hour": 17,
            "weekly_digest_minute": 30,
        })
        autopilot_db.save_settings(self.org_a, clean, "owner1")

        pushed = []
        def fake_push(username, title, message, flex_bubble=None, org_id=None):
            pushed.append((username, title, flex_bubble, org_id))

        # Thursday -> should NOT send
        thu = datetime(2027, 1, 14, 17, 35, tzinfo=BKK)
        r_thu = aps.run_weekly_executive_digest(org_id=self.org_a, now=thu, push_fn=fake_push)
        self.assertEqual(r_thu["sent_orgs"], 0)

        # Friday 17:35 -> sends ONLY to owner1 (NOT regular employee emp1!)
        fri = datetime(2027, 1, 15, 17, 35, tzinfo=BKK)
        r_fri = aps.run_weekly_executive_digest(org_id=self.org_a, now=fri, push_fn=fake_push)
        self.assertEqual(r_fri["sent_orgs"], 1)
        sent_users = [u for u, _, _, _ in pushed]
        self.assertIn("owner1", sent_users)
        self.assertNotIn("emp1", sent_users)
        # Verify Flex Bubble structure
        self.assertEqual(pushed[0][2]["type"], "bubble")

        # Repeat 10 minutes later in same ISO week -> 0 duplicates!
        pushed.clear()
        r_dup = aps.run_weekly_executive_digest(org_id=self.org_a, now=fri + timedelta(minutes=10), push_fn=fake_push)
        self.assertEqual(r_dup["sent_orgs"], 0)
        self.assertEqual(pushed, [])


if __name__ == "__main__":
    unittest.main()
