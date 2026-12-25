# -*- coding: utf-8 -*-
"""
Tests for Granular Admin Permissions, Admin Default Preset, Owner Protection,
and Knowledge Base Permission Hierarchy (view >= edit >= delete).
"""
import os
import sys
import pytest

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)


@pytest.fixture()
def perm_app(tmp_path, monkeypatch):
    db_file = str(tmp_path / "perm_rework_test.db")
    monkeypatch.setenv("DB_PATH", db_file)
    monkeypatch.setenv("SECRET_KEY", "test-secret-perm-rework-9876543210")
    monkeypatch.setenv("FLASK_ENV", "testing")

    import database
    import db.connection as db_conn
    monkeypatch.setattr(db_conn, "DB_PATH", db_file)
    monkeypatch.setattr(database, "DB_PATH", db_file)
    database.init_db()

    import app_server
    app = app_server.app
    app.config["TESTING"] = True

    org_id, _ = database.create_organization("PermCo", owner_username="owner_u")
    database.admin_create_user("owner_u", "Pass1234!", role="user", display_name="Owner User")
    database.admin_create_user("sub_admin", "Pass1234!", role="user", display_name="Sub Admin")
    database.admin_create_user("member_u", "Pass1234!", role="user", display_name="Regular Member")

    database.add_org_member(org_id, "owner_u", role="admin")
    database.add_org_member(org_id, "sub_admin", role="admin")
    database.add_org_member(org_id, "member_u", role="member")

    return {"app": app, "org_id": org_id}


def _sess(client, user, org_id, org_role="member"):
    with client.session_transaction() as s:
        s["user"] = user
        s["role"] = "user"
        s["org_id"] = org_id
        s["org_role"] = org_role
        s["_csrf_token"] = "csrf-perm-tok"


def test_new_admin_and_promoted_member_get_all_9_baseline_permissions(perm_app):
    app, org_id = perm_app["app"], perm_app["org_id"]
    import database

    # 1. sub_admin added directly as admin has all 9 permissions = True
    st = database.get_user_setting("sub_admin", org_id=org_id)
    for k in database.ORG_FEATURE_PERMISSIONS:
        assert bool(st.get(k)) is True, f"Expected new admin to have {k}=True"

    # 2. member_u starts with all 9 permissions = False, then promoted -> gets all 9 = True
    st_m = database.get_user_setting("member_u", org_id=org_id)
    assert not any(bool(st_m.get(k)) for k in database.ORG_FEATURE_PERMISSIONS)

    with app.test_client() as c:
        _sess(c, "owner_u", org_id, "admin")
        r = c.post(
            "/api/org/members/member_u/role",
            json={"role": "admin"},
            headers={"X-CSRF-Token": "csrf-perm-tok"},
        )
        assert r.status_code == 200

    st_after = database.get_user_setting("member_u", org_id=org_id)
    for k in database.ORG_FEATURE_PERMISSIONS:
        assert bool(st_after.get(k)) is True, f"Expected promoted admin to have {k}=True"


def test_owner_can_revoke_specific_permissions_from_admin_and_enforcement_matches(perm_app):
    app, org_id = perm_app["app"], perm_app["org_id"]

    # Owner revokes financial + sales + delete_kb from sub_admin
    with app.test_client() as c:
        _sess(c, "owner_u", org_id, "admin")
        r = c.put(
            "/api/org/members/sub_admin/permissions",
            json={
                "can_view_financial": False,
                "can_manage_sales": False,
                "can_view_kb": True,
                "can_edit_kb": True,
                "can_delete_kb": False,
            },
            headers={"X-CSRF-Token": "csrf-perm-tok"},
        )
        assert r.status_code == 200

        # /api/org/security/members AND /api/org/me must both reflect exact booleans
        sec = c.get("/api/org/security/members").get_json()["members"]
        me_list = c.get("/api/org/me").get_json()["members"]
        for lst in (sec, me_list):
            sub = next(m for m in lst if m["username"] == "sub_admin")
            assert sub["can_view_financial"] is False
            assert sub["can_manage_sales"] is False
            assert sub["can_delete_kb"] is False
            assert sub["can_view_kb"] is True
            assert sub["can_edit_kb"] is True
            assert sub["can_manage_leave"] is True

    # sub_admin is now actually blocked (403) from Finance & Sales APIs despite role=='admin'
    with app.test_client() as c:
        _sess(c, "sub_admin", org_id, "admin")
        assert c.get("/api/drive/contents").status_code == 403
        assert c.get("/api/dashboard/financial-insights").status_code == 403
        assert c.get("/api/crm/customers").status_code == 403
        st = c.get("/api/status").get_json()
        assert st["is_org_owner"] is False
        assert st["can_view_financial"] is False
        assert st["can_manage_sales"] is False
        assert st["can_delete_kb"] is False
        assert st["can_manage_leave"] is True


def test_kb_permission_hierarchy_enforced_server_side(perm_app):
    app, org_id = perm_app["app"], perm_app["org_id"]
    import database

    with app.test_client() as c:
        _sess(c, "owner_u", org_id, "admin")

        # Case A: trying to grant delete without view/edit -> auto-enables view & edit
        r1 = c.put(
            "/api/org/members/member_u/permissions",
            json={"can_view_kb": False, "can_edit_kb": False, "can_delete_kb": True},
            headers={"X-CSRF-Token": "csrf-perm-tok"},
        )
        assert r1.status_code == 200
        st1 = database.get_user_setting("member_u", org_id=org_id)
        assert bool(st1["can_view_kb"]) is True
        assert bool(st1["can_edit_kb"]) is True
        assert bool(st1["can_delete_kb"]) is True

        # Case B: revoking view -> auto-revokes edit & delete
        r2 = c.put(
            "/api/org/members/member_u/permissions",
            json={"can_view_kb": False, "can_edit_kb": False, "can_delete_kb": False},
            headers={"X-CSRF-Token": "csrf-perm-tok"},
        )
        assert r2.status_code == 200
        st2 = database.get_user_setting("member_u", org_id=org_id)
        assert bool(st2["can_view_kb"]) is False
        assert bool(st2["can_edit_kb"]) is False
        assert bool(st2["can_delete_kb"]) is False


def test_owner_always_keeps_all_permissions(perm_app):
    app, org_id = perm_app["app"], perm_app["org_id"]
    with app.test_client() as c:
        _sess(c, "owner_u", org_id, "admin")
        # Even if someone tries to uncheck owner permissions, owner retains all 9
        r = c.put(
            "/api/org/members/owner_u/permissions",
            json={"can_view_financial": False, "can_delete_kb": False},
            headers={"X-CSRF-Token": "csrf-perm-tok"},
        )
        assert r.status_code == 200
        st = c.get("/api/status").get_json()
        assert st["is_org_owner"] is True
        assert st["can_view_financial"] is True
        assert st["can_delete_kb"] is True
