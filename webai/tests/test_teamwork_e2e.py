# -*- coding: utf-8 -*-
"""
Tests for Phase 3 — Teamwork & Kanban E2E:
- Kanban deadline reminders (tomorrow, today, overdue, dedup, private board privacy)
- 1-Click Chat-to-Kanban (/api/kanban/from-message + room/DM/org access enforcement)
- Meeting Action Items -> Kanban (/api/meetings/<id>/push-to-kanban + idempotency + member mapping)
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
    _tmp = tempfile.mkdtemp(prefix="teamwork_e2e_test_")
    os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")
    os.environ["DATA_DIR"] = os.path.join(_tmp, "data")
    os.environ["VECTOR_BACKEND"] = "python"

import app_server
import autopilot_service as aps
import database
import routes.auth as RA
from tests.test_helpers import BaseTestCase

PW = "Passw0rd!Team1"
HEADERS = {"User-Agent": "teamwork-e2e-test"}
BKK = timezone(timedelta(hours=7))


class TestTeamworkE2E(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        RA._limiter.enabled = False
        app_server.app.config["TESTING"] = True
        cls.app = app_server.app

        database.admin_create_user("tw_owner", PW, role="user", email="tw_owner@example.com", display_name="Team Owner")
        cls.org_a, _ = database.create_organization("Teamwork Org A", "tw_owner")

        database.admin_create_user("tw_other", PW, role="user", email="tw_other@example.com", display_name="Other Owner")
        cls.org_b, _ = database.create_organization("Teamwork Org B", "tw_other")

        for u, dn in [("tw_alice", "Alice Dev"), ("tw_bob", "Bob Designer"), ("tw_charlie", "Charlie QA")]:
            database.admin_create_user(u, PW, role="user", email=f"{u}@example.com", display_name=dn)
            database.add_org_member(cls.org_a, u, "member", "tw_owner")

    def _login(self, username: str):
        client = self.app.test_client()
        r = client.post("/api/login", json={"username": username, "password": PW}, headers=HEADERS)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        csrf = client.get("/api/csrf-token", headers=HEADERS).get_json()["csrf_token"]
        return client, csrf

    def test_kanban_deadline_reminders_privacy_and_dedup(self):
        today = datetime(2027, 2, 10, 8, 45, tzinfo=BKK)
        pub_cols = database.kanban_get_board(self.org_a)
        database.kanban_add_card(pub_cols[0]["id"], "งานส่งพรุ่งนี้", assignee="tw_alice", due_date="2027-02-11", created_by="tw_owner")
        database.kanban_add_card(pub_cols[0]["id"], "งานเลยกำหนดสาธารณะ", assignee="tw_bob", due_date="2027-02-05", created_by="tw_owner")

        # Private board (only alice & bob; tw_owner & charlie are NOT members)
        priv_b = database.kanban_create_board(
            self.org_a, "บอร์ดลับ 2 คน", visibility="members", members=["tw_alice", "tw_bob"], created_by="tw_alice"
        )
        priv_cols = database.kanban_get_board(self.org_a, board_id=priv_b["id"])
        database.kanban_add_card(priv_cols[0]["id"], "การ์ดลับเลยกำหนด", assignee="tw_bob", due_date="2027-02-01", created_by="tw_alice")

        pushed = []
        def fake_push(username, title, message, flex_bubble=None, org_id=None):
            pushed.append((username, title, message, org_id))

        res1 = aps.run_kanban_deadline_reminders(org_id=self.org_a, now=today, push_fn=fake_push)
        self.assertEqual(res1["sent_cards"], 3)

        # Private overdue card MUST notify ONLY alice & bob, NEVER tw_owner or tw_charlie!
        priv_msgs = [u for (u, _, msg, _) in pushed if "การ์ดลับเลยกำหนด" in msg]
        self.assertIn("tw_bob", priv_msgs)
        self.assertIn("tw_alice", priv_msgs)
        self.assertNotIn("tw_owner", priv_msgs)
        self.assertNotIn("tw_charlie", priv_msgs)

        # Public overdue card notifies bob AND org owner
        pub_over = [u for (u, _, msg, _) in pushed if "งานเลยกำหนดสาธารณะ" in msg]
        self.assertIn("tw_bob", pub_over)
        self.assertIn("tw_owner", pub_over)

        # Re-run on same day -> 0 duplicates
        pushed.clear()
        res2 = aps.run_kanban_deadline_reminders(org_id=self.org_a, now=today + timedelta(hours=2), push_fn=fake_push)
        self.assertEqual(res2["sent_cards"], 0)
        self.assertEqual(pushed, [])

    def test_chat_to_kanban_permissions_and_creation(self):
        # Create a room in Org A with alice + bob (charlie is NOT a room member)
        conn = database._get_conn()
        try:
            cur = conn.cursor()
            cur.execute("INSERT INTO chat_rooms (name, owner, organization_id) VALUES (?, ?, ?)", ("ทีมพัฒนา", "tw_alice", self.org_a))
            room_id = cur.lastrowid
            cur.execute("INSERT INTO room_members (room_id, username) VALUES (?, ?), (?, ?)", (room_id, "tw_alice", room_id, "tw_bob"))
            cur.execute("INSERT INTO room_messages (room_id, username, text) VALUES (?, ?, ?)", (room_id, "tw_bob", "ฝากแก้หน้าล็อกอินภายในวันศุกร์"))
            msg_id = cur.lastrowid
            conn.commit()
        finally:
            conn.close()

        # Charlie (not in room) MUST get 403
        c_ch, csrf_ch = self._login("tw_charlie")
        r403 = c_ch.post("/api/kanban/from-message", json={
            "source_type": "room", "message_id": msg_id, "title": "แอบดึงข้อความ",
        }, headers=dict(HEADERS, **{"X-CSRF-Token": csrf_ch}))
        self.assertEqual(r403.status_code, 403)

        # Other org owner MUST get 404
        c_oth, csrf_oth = self._login("tw_other")
        r404 = c_oth.post("/api/kanban/from-message", json={
            "source_type": "room", "message_id": msg_id,
        }, headers=dict(HEADERS, **{"X-CSRF-Token": csrf_oth}))
        self.assertEqual(r404.status_code, 404)

        # Alice (room member) creates Kanban card successfully
        c_al, csrf_al = self._login("tw_alice")
        r_ok = c_al.post("/api/kanban/from-message", json={
            "source_type": "room",
            "message_id": msg_id,
            "assignee": "tw_bob",
            "due_date": "2027-02-20",
            "priority": "high",
        }, headers=dict(HEADERS, **{"X-CSRF-Token": csrf_al}))
        self.assertEqual(r_ok.status_code, 200, r_ok.get_data(as_text=True))
        card_id = r_ok.get_json()["id"]
        card = database.kanban_get_card(card_id)
        self.assertIsNotNone(card)
        self.assertIn("ฝากแก้หน้าล็อกอิน", card["title"])
        self.assertIn("ทีมพัฒนา", card["description"])
        self.assertEqual(card["assignee"], "tw_bob")

    def test_meeting_push_to_kanban_idempotent(self):
        mid = database.meeting_note_create(self.org_a, {
            "title": "ประชุม Sprint Q1",
            "summary": "สรุปแผนเปิดตัว",
            "meeting_date": "2027-02-10",
            "action_items": [
                {"task": "ออกแบบหน้าหลักใหม่", "assignee": "Bob Designer", "due": "2027-02-18"},
                {"task": "เขียน API สรุปรายเดือน", "assignee": "tw_alice", "due": "2027-02-19"},
            ],
            "created_by": "tw_owner",
            "visibility": "org",
        })

        c_own, csrf_own = self._login("tw_owner")
        hdr = dict(HEADERS, **{"X-CSRF-Token": csrf_own})

        # First push creates 2 cards and maps "Bob Designer" -> "tw_bob"
        r1 = c_own.post(f"/api/meetings/{mid}/push-to-kanban", json={}, headers=hdr)
        self.assertEqual(r1.status_code, 200, r1.get_data(as_text=True))
        d1 = r1.get_json()
        self.assertEqual(d1["created_count"], 2)
        self.assertEqual(d1["skipped"], 0)

        first_card = database.kanban_get_card(d1["created"][0]["card_id"])
        self.assertEqual(first_card["assignee"], "tw_bob")
        self.assertEqual(first_card["due_date"], "2027-02-18")

        # Second push MUST skip both (idempotent, no duplicate cards!)
        r2 = c_own.post(f"/api/meetings/{mid}/push-to-kanban", json={}, headers=hdr)
        self.assertEqual(r2.status_code, 200)
        d2 = r2.get_json()
        self.assertEqual(d2["created_count"], 0)
        self.assertEqual(d2["skipped"], 2)


if __name__ == "__main__":
    unittest.main()
