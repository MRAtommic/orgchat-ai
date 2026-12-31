# -*- coding: utf-8 -*-
"""
Regression and integration tests for Kanban board permission controls:
- Edit modes: all, assignee, selected, admin
- Card create / edit / drag-move / delete enforcement (HTTP 403)
- Column management & permission config restriction to org/super admins
- Cross-org admin isolation
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

WEBAI_DIR = Path(__file__).resolve().parent.parent
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

if not os.environ.get("DB_PATH"):
    _tmp = tempfile.mkdtemp(prefix="kanban_perm_test_")
    os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")
    os.environ["DATA_DIR"] = os.path.join(_tmp, "data")
    os.environ["VECTOR_BACKEND"] = "python"

import app_server
import database
import routes.auth as RA
from tests.test_helpers import BaseTestCase

PW = "Passw0rd!Kanban1"
HEADERS = {"User-Agent": "kanban-perm-test"}


class TestKanbanPermissions(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        RA._limiter.enabled = False
        app_server.app.config["TESTING"] = True
        cls.app = app_server.app

        database.admin_create_user("ownerA", PW, role="user", email="ownera@example.com", display_name="Owner A")
        cls.org_a, _ = database.create_organization("Kanban Org A", "ownerA")
        database.admin_create_user("ownerB", PW, role="admin", email="ownerb@example.com", display_name="Owner B")
        cls.org_b, _ = database.create_organization("Kanban Org B", "ownerB")

        for u, disp in [("alice", "Alice"), ("bob", "Bob"), ("charlie", "Charlie")]:
            database.admin_create_user(u, PW, role="user", email=f"{u}@example.com", display_name=disp)
            database.add_org_member(cls.org_a, u, "member", "ownerA")

        # Global role='admin' who is only a regular member in Org A must NOT control Org A permissions.
        database.add_org_member(cls.org_a, "ownerB", "member", "ownerA")

        conn = database._get_conn()
        try:
            conn.execute("UPDATE organizations SET plan='business', max_users=50 WHERE id IN (?, ?)", (cls.org_a, cls.org_b))
            conn.commit()
        finally:
            conn.close()

        cols = database.kanban_get_board(cls.org_a)
        cls.col1_id = cols[0]["id"]
        cls.col2_id = cols[1]["id"]
        cls.board_admin_card = database.kanban_add_card(cls.col1_id, "Admin Card", created_by="ownerA", assignee="")
        cls.board_alice_card = database.kanban_add_card(cls.col1_id, "Alice Assigned Card", created_by="ownerA", assignee="alice")
        cls.board_bob_created = database.kanban_add_card(cls.col1_id, "Bob Created Card", created_by="bob", assignee="")

    def _login(self, username: str):
        client = self.app.test_client()
        r = client.post("/api/login", json={"username": username, "password": PW}, headers=HEADERS)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        csrf = client.get("/api/csrf-token", headers=HEADERS).get_json()["csrf_token"]
        # Ensure active org points cleanly at Org A when user belongs to Org A.
        sw = client.post(
            f"/api/org/switch/{self.org_a}",
            headers=dict(HEADERS, **{"X-CSRF-Token": csrf}),
        )
        self.assertEqual(sw.status_code, 200, sw.get_data(as_text=True))
        return client, csrf

    def _req(self, session, method: str, path: str, body=None):
        client, csrf = session
        hdrs = dict(HEADERS, **{"X-CSRF-Token": csrf})
        fn = getattr(client, method.lower())
        return fn(path, json=body, headers=hdrs) if body is not None else fn(path, headers=hdrs)

    def setUp(self):
        database.kanban_set_permissions(
            self.org_a, "all", [], allow_member_create=True, updated_by="test",
            delete_mode="admin", delete_allowed_users=[],
        )
        database.kanban_set_permissions(
            self.org_b, "all", [], allow_member_create=True, updated_by="test",
            delete_mode="admin", delete_allowed_users=[],
        )

    def test_permissions_validation_and_org_isolation(self):
        with self.assertRaises(ValueError):
            database.kanban_set_permissions(self.org_a, "invalid_mode")

        saved = database.kanban_set_permissions(
            self.org_a, "selected", ["Alice", "alice", "bob", ""], allow_member_create=False, updated_by="ownerA"
        )
        self.assertEqual(saved["edit_mode"], "selected")
        self.assertEqual(saved["allowed_users"], ["Alice", "bob"])
        self.assertFalse(saved["allow_member_create"])
        # Org B stays independent
        self.assertEqual(database.kanban_get_permissions(self.org_b)["edit_mode"], "all")

    def test_only_org_admin_can_change_permissions(self):
        alice = self._login("alice")
        owner_b = self._login("ownerB")
        owner_a = self._login("ownerA")

        # Grant alice selected card rights — she still cannot change board policy
        res = self._req(owner_a, "PUT", "/api/kanban/permissions", {
            "edit_mode": "selected", "allowed_users": ["alice"], "allow_member_create": True
        })
        self.assertEqual(res.status_code, 200)

        for non_admin in (alice, owner_b):
            r = self._req(non_admin, "PUT", "/api/kanban/permissions", {"edit_mode": "all"})
            self.assertEqual(r.status_code, 403, f"Non-org-admin should get 403, got {r.status_code}")

    def test_mode_all_and_create_toggle(self):
        alice = self._login("alice")
        owner_a = self._login("ownerA")

        board = self._req(alice, "GET", "/api/kanban/board").get_json()
        self.assertTrue(board["can_create_card"])
        self.assertTrue(board["can_manage_columns"])
        self.assertFalse(board["can_manage_permissions"])

        r_edit = self._req(alice, "PUT", f"/api/kanban/cards/{self.board_admin_card}", {"title": "Admin Card v2"})
        self.assertEqual(r_edit.status_code, 200)

        r_move = self._req(alice, "POST", f"/api/kanban/cards/{self.board_admin_card}/move", {"column_id": self.col2_id, "position": 0})
        self.assertEqual(r_move.status_code, 200)

        # Restrict card creation only while allowing drag/edit in 'all' mode
        self._req(owner_a, "PUT", "/api/kanban/permissions", {
            "edit_mode": "all", "allowed_users": [], "allow_member_create": False
        })
        board2 = self._req(alice, "GET", "/api/kanban/board").get_json()
        self.assertFalse(board2["can_create_card"])
        self.assertEqual(self._req(alice, "POST", "/api/kanban/cards", {"column_id": self.col1_id, "title": "Nope"}).status_code, 403)
        self.assertEqual(self._req(alice, "POST", f"/api/kanban/cards/{self.board_admin_card}/move", {"column_id": self.col1_id, "position": 0}).status_code, 200)

    def test_mode_admin_only_locks_members_out(self):
        owner_a = self._login("ownerA")
        alice = self._login("alice")

        r_set = self._req(owner_a, "PUT", "/api/kanban/permissions", {"edit_mode": "admin"})
        self.assertEqual(r_set.status_code, 200)

        board = self._req(alice, "GET", "/api/kanban/board").get_json()
        self.assertFalse(board["can_create_card"])
        self.assertFalse(board["can_manage_columns"])
        for col in board["columns"]:
            self.assertFalse(col["can_manage"])
            for card in col["cards"]:
                self.assertFalse(card["can_edit"])
                self.assertFalse(card["can_delete"])

        self.assertEqual(self._req(alice, "POST", "/api/kanban/cards", {"column_id": self.col1_id, "title": "X"}).status_code, 403)
        self.assertEqual(self._req(alice, "PUT", f"/api/kanban/cards/{self.board_alice_card}", {"title": "Hijack"}).status_code, 403)
        self.assertEqual(self._req(alice, "POST", f"/api/kanban/cards/{self.board_alice_card}/move", {"column_id": self.col2_id, "position": 0}).status_code, 403)
        self.assertEqual(self._req(alice, "POST", "/api/kanban/columns", {"title": "Rogue Col"}).status_code, 403)
        self.assertEqual(self._req(alice, "POST", "/api/kanban/columns/reorder", {"order": [{"id": self.col2_id, "position": 0}]}).status_code, 403)

        # Admin retains full access
        self.assertEqual(self._req(owner_a, "POST", f"/api/kanban/cards/{self.board_alice_card}/move", {"column_id": self.col2_id, "position": 0}).status_code, 200)

    def test_mode_assignee_permissions(self):
        owner_a = self._login("ownerA")
        alice = self._login("alice")
        bob = self._login("bob")
        charlie = self._login("charlie")

        self._req(owner_a, "PUT", "/api/kanban/permissions", {
            "edit_mode": "assignee", "allow_member_create": True
        })

        alice_board = self._req(alice, "GET", "/api/kanban/board").get_json()
        self.assertTrue(alice_board["can_create_card"])
        self.assertFalse(alice_board["can_manage_columns"])
        cards_by_id = {c["id"]: c for col in alice_board["columns"] for c in col["cards"]}

        # Alice can edit/drag card assigned to her, cannot touch admin_card or bob_created
        self.assertTrue(cards_by_id[self.board_alice_card]["can_edit"])
        self.assertFalse(cards_by_id[self.board_admin_card]["can_edit"])
        self.assertFalse(cards_by_id[self.board_bob_created]["can_edit"])

        self.assertEqual(self._req(alice, "PUT", f"/api/kanban/cards/{self.board_alice_card}", {"description": "Alice updated"}).status_code, 200)
        self.assertEqual(self._req(alice, "POST", f"/api/kanban/cards/{self.board_alice_card}/move", {"column_id": self.col2_id, "position": 0}).status_code, 200)
        self.assertEqual(self._req(alice, "PUT", f"/api/kanban/cards/{self.board_admin_card}", {"title": "Fail"}).status_code, 403)
        self.assertEqual(self._req(alice, "POST", f"/api/kanban/cards/{self.board_bob_created}/move", {"column_id": self.col2_id, "position": 0}).status_code, 403)

        # Bob can edit/move card he created even without assignee
        self.assertEqual(self._req(bob, "PUT", f"/api/kanban/cards/{self.board_bob_created}", {"title": "Bob Updated"}).status_code, 200)
        # Unrelated charlie is locked from all three
        self.assertEqual(self._req(charlie, "POST", f"/api/kanban/cards/{self.board_alice_card}/move", {"column_id": self.col1_id, "position": 0}).status_code, 403)

    def test_mode_selected_permissions(self):
        owner_a = self._login("ownerA")
        alice = self._login("alice")
        bob = self._login("bob")

        self._req(owner_a, "PUT", "/api/kanban/permissions", {
            "edit_mode": "selected", "allowed_users": ["Alice"]
        })

        alice_board = self._req(alice, "GET", "/api/kanban/board").get_json()
        self.assertTrue(alice_board["can_create_card"])
        bob_board = self._req(bob, "GET", "/api/kanban/board").get_json()
        self.assertFalse(bob_board["can_create_card"])

        # Alice (selected) can create and drag cards
        r_new = self._req(alice, "POST", "/api/kanban/cards", {"column_id": self.col1_id, "title": "Selected Alice Work"})
        self.assertEqual(r_new.status_code, 200)
        new_id = r_new.get_json()["id"]
        self.assertEqual(self._req(alice, "POST", f"/api/kanban/cards/{new_id}/move", {"column_id": self.col2_id, "position": 0}).status_code, 200)

        # Bob (not selected) is read-only even on card he previously created
        self.assertEqual(self._req(bob, "POST", "/api/kanban/cards", {"column_id": self.col1_id, "title": "Blocked"}).status_code, 403)
        self.assertEqual(self._req(bob, "PUT", f"/api/kanban/cards/{self.board_bob_created}", {"title": "Blocked Edit"}).status_code, 403)
        self.assertEqual(self._req(bob, "POST", f"/api/kanban/cards/{self.board_bob_created}/move", {"column_id": self.col2_id, "position": 0}).status_code, 403)

        # Clean up created card as admin
        self.assertEqual(self._req(owner_a, "DELETE", f"/api/kanban/cards/{new_id}").status_code, 200)

    def test_delete_permission_requires_explicit_grant(self):
        owner_a = self._login("ownerA")
        alice = self._login("alice")
        bob = self._login("bob")

        # Create a disposable card by bob
        r_new = self._req(bob, "POST", "/api/kanban/cards", {"column_id": self.col1_id, "title": "Bob Delete Test"})
        self.assertEqual(r_new.status_code, 200)
        cid = r_new.get_json()["id"]

        # Default delete_mode='admin': even card creator (bob) and alice cannot delete
        self.assertEqual(self._req(bob, "DELETE", f"/api/kanban/cards/{cid}").status_code, 403)
        self.assertEqual(self._req(alice, "DELETE", f"/api/kanban/cards/{cid}").status_code, 403)

        # Grant delete right explicitly to alice via delete_mode='selected'
        r_perm = self._req(owner_a, "PUT", "/api/kanban/permissions", {
            "edit_mode": "all",
            "allow_member_create": True,
            "delete_mode": "selected",
            "delete_allowed_users": ["alice"],
        })
        self.assertEqual(r_perm.status_code, 200)
        self.assertEqual(self._req(bob, "DELETE", f"/api/kanban/cards/{cid}").status_code, 403)
        self.assertEqual(self._req(alice, "DELETE", f"/api/kanban/cards/{cid}").status_code, 200)

        # Switch to delete_mode='creator': bob can delete his own card, alice cannot
        r_new2 = self._req(bob, "POST", "/api/kanban/cards", {"column_id": self.col1_id, "title": "Bob Creator Delete"})
        cid2 = r_new2.get_json()["id"]
        self._req(owner_a, "PUT", "/api/kanban/permissions", {
            "edit_mode": "all", "delete_mode": "creator", "delete_allowed_users": [],
        })
        self.assertEqual(self._req(alice, "DELETE", f"/api/kanban/cards/{cid2}").status_code, 403)
        self.assertEqual(self._req(bob, "DELETE", f"/api/kanban/cards/{cid2}").status_code, 200)

    def test_private_project_board_isolation_checklists_comments_and_notifications(self):
        owner_a = self._login("ownerA")
        alice = self._login("alice")
        bob = self._login("bob")
        charlie = self._login("charlie")

        # 1. Alice creates a private 2-person project board for Alice + Bob
        r_b = self._req(alice, "POST", "/api/kanban/boards", {
            "title": "โปรเจกต์ลับ 2 คน",
            "description": "อัปเดตงานเฉพาะ Alice กับ Bob",
            "visibility": "members",
            "members": ["alice", "bob"],
        })
        self.assertEqual(r_b.status_code, 201, r_b.get_data(as_text=True))
        board = r_b.get_json()["board"]
        bid = board["id"]
        self.assertEqual(board["visibility"], "members")

        # Bob received in-app notification for being added to the project
        bob_notifs = self._req(bob, "GET", "/api/notifications").get_json()["notifications"]
        self.assertTrue(any("โปรเจกต์ลับ 2 คน" in (n.get("message") or "") for n in bob_notifs))

        # 2. Alice, Bob, and Org Admin see the board; Charlie does NOT
        alice_boards = self._req(alice, "GET", "/api/kanban/boards").get_json()["boards"]
        bob_boards = self._req(bob, "GET", "/api/kanban/boards").get_json()["boards"]
        owner_boards = self._req(owner_a, "GET", "/api/kanban/boards").get_json()["boards"]
        charlie_boards = self._req(charlie, "GET", "/api/kanban/boards").get_json()["boards"]
        self.assertTrue(any(b["id"] == bid for b in alice_boards))
        self.assertTrue(any(b["id"] == bid for b in bob_boards))
        self.assertTrue(any(b["id"] == bid for b in owner_boards))
        self.assertFalse(any(b["id"] == bid for b in charlie_boards))
        self.assertEqual(self._req(charlie, "GET", f"/api/kanban/board?board_id={bid}").status_code, 403)

        # 3. Create card inside private board with checklist & assignee=bob
        b_view = self._req(alice, "GET", f"/api/kanban/board?board_id={bid}").get_json()
        p_col_id = b_view["columns"][0]["id"]
        r_card = self._req(alice, "POST", "/api/kanban/cards", {
            "column_id": p_col_id,
            "title": "SecretLaunchTask999",
            "assignee": "bob",
            "priority": "high",
            "checklist": [
                {"text": "เตรียมสไลด์", "done": True},
                {"text": "ส่งให้ลูกค้า", "done": False},
            ],
        })
        self.assertEqual(r_card.status_code, 200)
        cid = r_card.get_json()["id"]

        # Bob received Kanban task assignment notification
        bob_notifs2 = self._req(bob, "GET", "/api/notifications").get_json()["notifications"]
        self.assertTrue(any("SecretLaunchTask999" in (n.get("message") or "") for n in bob_notifs2))

        # 4. Charlie cannot create card in private column, view/post comments, or find card in Global Search
        self.assertEqual(self._req(charlie, "POST", "/api/kanban/cards", {"column_id": p_col_id, "title": "Hack"}).status_code, 403)
        self.assertEqual(self._req(charlie, "GET", f"/api/kanban/cards/{cid}/comments").status_code, 404)
        self.assertEqual(self._req(charlie, "POST", f"/api/kanban/cards/{cid}/comments", {"content": "Spy"}).status_code, 404)
        c_search = self._req(charlie, "GET", "/api/command-search?q=SecretLaunchTask999").get_json()
        self.assertEqual(c_search["kanban"], [])
        b_search = self._req(bob, "GET", "/api/command-search?q=SecretLaunchTask999").get_json()
        self.assertTrue(any(k["id"] == cid for k in b_search["kanban"]))

        # 5. Bob posts progress update comment -> Alice gets notified & comment_count == 1
        r_cmt = self._req(bob, "POST", f"/api/kanban/cards/{cid}/comments", {"content": "ส่งไฟล์ร่างแรกแล้วครับ"})
        self.assertEqual(r_cmt.status_code, 201)
        b_view2 = self._req(alice, "GET", f"/api/kanban/board?board_id={bid}").get_json()
        card_out = b_view2["columns"][0]["cards"][0]
        self.assertEqual(card_out["checklist_total"], 2)
        self.assertEqual(card_out["checklist_done"], 1)
        self.assertEqual(card_out["comment_count"], 1)
        alice_notifs = self._req(alice, "GET", "/api/notifications").get_json()["notifications"]
        self.assertTrue(any("ส่งไฟล์ร่างแรกแล้วครับ" in (n.get("message") or "") for n in alice_notifs))

        # 6. Alice cannot delete board without delete permission; ownerA can
        self.assertEqual(self._req(alice, "DELETE", f"/api/kanban/boards/{bid}").status_code, 403)
        self.assertEqual(self._req(owner_a, "DELETE", f"/api/kanban/boards/{bid}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
