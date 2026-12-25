# -*- coding: utf-8 -*-
"""
Tests for Pre-configured Invite Permissions (all 4 channels: Email/Link+QR/Create/Existing),
Invite Link Usage Limits (max_uses / used_count), Privilege Escalation Prevention,
and Backwards Compatibility.
"""
import os
import sys
import pytest

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)


@pytest.fixture()
def inv_app(tmp_path, monkeypatch):
    db_file = str(tmp_path / "invite_perms_test.db")
    monkeypatch.setenv("DB_PATH", db_file)
    monkeypatch.setenv("SECRET_KEY", "test-secret-invite-perms-9876543210")
    monkeypatch.setenv("FLASK_ENV", "testing")

    import database
    import billing
    import db.connection as db_conn
    import db.orgs as db_orgs
    monkeypatch.setattr(db_conn, "DB_PATH", db_file)
    monkeypatch.setattr(db_orgs, "DB_PATH", db_file)
    monkeypatch.setattr(database, "DB_PATH", db_file)
    monkeypatch.setattr(billing, "DB_PATH", db_file)
    database.init_db()

    import app_server
    app = app_server.app
    app.config["TESTING"] = True

    org_id, _ = database.create_organization("InviteCo", owner_username="inv_owner")
    # Upgrade test org to business (Ultra, max_users=10) so member quota never blocks invite tests
    conn = database._get_conn()
    conn.execute("UPDATE organizations SET plan = 'business' WHERE id = ?", (org_id,))
    conn.commit()
    conn.close()

    for uname in ("inv_owner", "hr_admin", "joiner1", "joiner2", "joiner3", "existing_u", "gmail_u"):
        database.admin_create_user(uname, "Pass1234!", role="user", display_name=uname)

    database.add_org_member(org_id, "inv_owner", role="admin")
    database.add_org_member(org_id, "hr_admin", role="admin")
    # Restrict hr_admin: can_manage_leave=True, can_view_financial=False, can_manage_sales=False
    database.apply_org_member_permissions_preset(org_id, "hr_admin", {
        "can_view_kb": True, "can_edit_kb": False, "can_delete_kb": False,
        "can_view_financial": False, "can_manage_sales": False,
        "can_manage_leave": True, "can_issue_salary_cert": True,
        "can_broadcast_line": False, "can_manage_peak": False,
    })

    return {"app": app, "org_id": org_id}


def _sess(client, user, org_id, org_role="member"):
    with client.session_transaction() as s:
        s["user"] = user
        s["role"] = "user"
        s["org_id"] = org_id
        s["org_role"] = org_role
        s["_csrf_token"] = "csrf-inv-tok"


def test_invite_link_max_uses_and_preconfigured_permissions(inv_app):
    app, org_id = inv_app["app"], inv_app["org_id"]
    import database

    # 1. Owner creates a link limited to max_uses=2 with pre-configured sales + KB edit (KB view auto-enabled!)
    with app.test_client() as c:
        _sess(c, "inv_owner", org_id, "admin")
        r = c.post(
            "/api/org/invite-token",
            json={
                "role": "member",
                "department": "Sales",
                "expires_days": 7,
                "max_uses": 2,
                "permissions": {
                    "can_view_kb": False,
                    "can_edit_kb": True,  # hierarchy must auto-enable can_view_kb
                    "can_delete_kb": False,
                    "can_manage_sales": True,
                    "can_view_financial": False,
                },
            },
            headers={"X-CSRF-Token": "csrf-inv-tok"},
        )
        assert r.status_code == 200
        body = r.get_json()
        token = body["token"]
        assert body["max_uses"] == 2
        assert body["permissions"]["can_view_kb"] is True
        assert body["permissions"]["can_edit_kb"] is True
        assert body["permissions"]["can_manage_sales"] is True

    # 2. joiner1 joins -> succeeds (used_count=1/2) & receives exact permissions
    with app.test_client() as c:
        _sess(c, "joiner1", None, "member")
        r1 = c.post("/api/org/join-by-token", json={"code": token}, headers={"X-CSRF-Token": "csrf-inv-tok"})
        assert r1.status_code == 200
    st1 = database.get_user_setting("joiner1", org_id=org_id)
    assert bool(st1["can_view_kb"]) is True
    assert bool(st1["can_edit_kb"]) is True
    assert bool(st1["can_delete_kb"]) is False
    assert bool(st1["can_manage_sales"]) is True
    assert bool(st1["can_view_financial"]) is False

    # 3. joiner1 clicks the same link again -> already member, must NOT consume a slot!
    with app.test_client() as c:
        _sess(c, "joiner1", org_id, "member")
        r_dup = c.post("/api/org/join-by-token", json={"code": token}, headers={"X-CSRF-Token": "csrf-inv-tok"})
        assert r_dup.status_code == 200
    info_mid = database.get_org_invite_token_info(token, include_exhausted=True)
    assert info_mid["used_count"] == 1
    assert info_mid["remaining_uses"] == 1

    # 4. joiner2 joins -> succeeds (used_count=2/2)
    with app.test_client() as c:
        _sess(c, "joiner2", None, "member")
        r2 = c.post("/api/org/join-by-token", json={"code": token}, headers={"X-CSRF-Token": "csrf-inv-tok"})
        assert r2.status_code == 200

    # 5. joiner3 tries to join -> blocked (410 used_up) and /join-org shows invalid
    with app.test_client() as c:
        _sess(c, "joiner3", None, "member")
        r3 = c.post("/api/org/join-by-token", json={"code": token}, headers={"X-CSRF-Token": "csrf-inv-tok"})
        assert r3.status_code == 410
        page = c.get(f"/join-org?code={token}")
        assert page.status_code == 200
        assert "ครบตามจำนวน" in page.get_data(as_text=True)


def test_invite_email_preconfigured_permissions_on_auto_join(inv_app):
    app, org_id = inv_app["app"], inv_app["org_id"]
    import database
    from routes.auth import _auto_join_whitelisted_orgs

    with app.test_client() as c:
        _sess(c, "inv_owner", org_id, "admin")
        r = c.post(
            "/api/org/invite-email",
            json={
                "email": "newbie.fin@example.com",
                "role": "member",
                "permissions": {
                    "can_view_financial": True,
                    "can_manage_sales": False,
                    "can_view_kb": True,
                },
            },
            headers={"X-CSRF-Token": "csrf-inv-tok"},
        )
        assert r.status_code == 200

    # Simulate Google OAuth first login triggering _auto_join_whitelisted_orgs
    joined, err = _auto_join_whitelisted_orgs("gmail_u", "newbie.fin@example.com")
    assert joined == 1 and err is None
    st = database.get_user_setting("gmail_u", org_id=org_id)
    assert bool(st["can_view_financial"]) is True
    assert bool(st["can_manage_sales"]) is False
    assert bool(st["can_view_kb"]) is True


def test_create_new_and_add_existing_member_with_custom_admin_permissions(inv_app):
    app, org_id = inv_app["app"], inv_app["org_id"]
    import database

    with app.test_client() as c:
        _sess(c, "inv_owner", org_id, "admin")
        # 1. Create new user as Admin WITHOUT financial & delete_kb
        r1 = c.post(
            "/api/org/members",
            json={
                "username": "ops_admin",
                "password": "Password123!",
                "display_name": "Ops Admin",
                "role": "admin",
                "permissions": {
                    "can_view_kb": True,
                    "can_edit_kb": True,
                    "can_delete_kb": False,
                    "can_view_financial": False,
                    "can_manage_sales": True,
                    "can_manage_leave": True,
                    "can_issue_salary_cert": False,
                    "can_broadcast_line": True,
                    "can_manage_peak": False,
                },
            },
            headers={"X-CSRF-Token": "csrf-inv-tok"},
        )
        assert r1.status_code == 200
        st1 = database.get_user_setting("ops_admin", org_id=org_id)
        assert bool(st1["can_view_financial"]) is False
        assert bool(st1["can_delete_kb"]) is False
        assert bool(st1["can_manage_sales"]) is True
        assert bool(st1["can_broadcast_line"]) is True

        # 2. Add existing user with specific permissions
        r2 = c.post(
            "/api/org/invite",
            json={
                "username": "existing_u",
                "role": "member",
                "permissions": {"can_manage_leave": True, "can_issue_salary_cert": True},
            },
            headers={"X-CSRF-Token": "csrf-inv-tok"},
        )
        assert r2.status_code == 200
        st2 = database.get_user_setting("existing_u", org_id=org_id)
        assert bool(st2["can_manage_leave"]) is True
        assert bool(st2["can_issue_salary_cert"]) is True
        assert bool(st2["can_view_financial"]) is False


def test_non_owner_admin_cannot_escalate_role_or_permissions_via_invite(inv_app):
    app, org_id = inv_app["app"], inv_app["org_id"]

    with app.test_client() as c:
        _sess(c, "hr_admin", org_id, "admin")

        # Blocked: non-owner Admin trying to invite as role='admin'
        r1 = c.post(
            "/api/org/invite-token",
            json={"role": "admin", "max_uses": 1},
            headers={"X-CSRF-Token": "csrf-inv-tok"},
        )
        assert r1.status_code == 403

        # Blocked: hr_admin does NOT have can_view_financial -> cannot pre-grant it
        r2 = c.post(
            "/api/org/invite-token",
            json={"role": "member", "max_uses": 1, "permissions": {"can_view_financial": True}},
            headers={"X-CSRF-Token": "csrf-inv-tok"},
        )
        assert r2.status_code == 403

        # Allowed: hr_admin CAN grant can_manage_leave (which hr_admin holds)
        r3 = c.post(
            "/api/org/invite-token",
            json={"role": "member", "max_uses": 3, "permissions": {"can_manage_leave": True}},
            headers={"X-CSRF-Token": "csrf-inv-tok"},
        )
        assert r3.status_code == 200
        assert r3.get_json()["max_uses"] == 3


def test_backwards_compatibility_null_permissions_json(inv_app):
    app, org_id = inv_app["app"], inv_app["org_id"]
    import database

    # Legacy invite token created without permissions (permissions_json=NULL, max_uses=0)
    tok = database.create_org_invite_token(org_id, "inv_owner", role="member", expires_days=7)
    info = database.get_org_invite_token_info(tok)
    assert info is not None
    assert info["max_uses"] == 0
    assert info["remaining_uses"] is None
    assert info["permissions"] is None

    with app.test_client() as c:
        _sess(c, "joiner3", None, "member")
        r = c.post("/api/org/join-by-token", json={"code": tok}, headers={"X-CSRF-Token": "csrf-inv-tok"})
        assert r.status_code == 200
    assert database.is_org_member(org_id, "joiner3")
