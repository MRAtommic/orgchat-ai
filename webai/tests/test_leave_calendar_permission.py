# -*- coding: utf-8 -*-
"""
Behavioral tests for:
1. Leave Calendar RBAC (`can_view_leave_calendar`) + Team Lead scope (manager_username & dept head_username)
2. Privacy of leave `reason` field (hidden unless SuperAdmin / Owner / can_manage_leave / direct manager / self)
3. Admin-only attendance org summary & org members status (`/api/attendance/org-summary`, `/api/attendance/org-members-status`)
"""
import os
import sys
import tempfile
import shutil
import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_tests_leave_rbac_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_leave_rbac.db")
os.environ["DATA_DIR"] = _TMP_DIR

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def setup_org_and_users():
    database.init_db()
    org_id, _ = database.create_organization("LeaveRBAC Corp", "owner_u")

    # Create accounts in this org
    for uname, role, dept in [
        ("admin_cal_off", "admin", "HR"),
        ("member_plain", "member", "Sales"),
        ("member_with_cal", "member", "Ops"),
        ("team_lead_mgr", "member", "Sales"),
        ("sub_direct", "member", "Sales"),
        ("dept_head_u", "member", "Engineering"),
        ("sub_dept", "member", "Engineering"),
        ("other_emp", "member", "Finance"),
    ]:
        database.add_org_member(org_id, uname, role=role, invited_by="owner_u", department=dept)
        database.update_user_profile(uname, display_name=uname.upper(), department=dept, org_id=org_id)

    # Revoke can_view_leave_calendar and can_manage_leave from admin_cal_off
    database.admin_update_user(
        "admin_cal_off",
        can_view_leave_calendar=False,
        can_manage_leave=False,
        org_id=org_id,
    )
    # Grant ONLY can_view_leave_calendar (NOT can_manage_leave) to member_with_cal
    database.admin_update_user(
        "member_with_cal",
        can_view_leave_calendar=True,
        can_manage_leave=False,
        org_id=org_id,
    )
    # Set manager relationship: sub_direct -> reports to team_lead_mgr
    database.update_org_member_manager(org_id, "sub_direct", "team_lead_mgr")

    # Set department head: dept_head_u -> head of Engineering
    conn = database._get_conn()
    conn.execute(
        "INSERT INTO organization_departments (organization_id, name, head_username) VALUES (?, 'Engineering', ?)",
        (org_id, "dept_head_u"),
    )
    conn.commit()
    conn.close()

    # Seed leaves in 2026-12 for different employees with private reasons
    database.create_leave_request("sub_direct", "Sick", "2026-12-10", "2026-12-10", "Private medical direct", org_id=org_id)
    database.create_leave_request("sub_dept", "Personal", "2026-12-11", "2026-12-11", "Private family dept", org_id=org_id)
    database.create_leave_request("other_emp", "Vacation", "2026-12-12", "2026-12-12", "Secret finance trip", org_id=org_id)
    database.create_leave_request("team_lead_mgr", "Sick", "2026-12-13", "2026-12-13", "Lead own reason", org_id=org_id)

    yield org_id
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _login_client(username, org_id, role="user", org_role="member"):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = role
        sess["org_id"] = org_id
        sess["org_role"] = org_role
        sess["csrf_token"] = "test-csrf-token"
    return client


def test_regular_member_blocked_from_leave_calendar(setup_org_and_users):
    org_id = setup_org_and_users
    c = _login_client("member_plain", org_id)
    r = c.get("/api/leave/team-calendar?month=2026-12")
    assert r.status_code == 403
    data = r.get_json()
    assert data["ok"] is False

    # /api/status confirms neither can_view_leave_calendar nor is_team_lead
    st = c.get("/api/status").get_json()
    assert st["can_view_leave_calendar"] is False
    assert st["is_team_lead"] is False


def test_admin_without_permission_blocked_from_leave_calendar(setup_org_and_users):
    org_id = setup_org_and_users
    c = _login_client("admin_cal_off", org_id, org_role="admin")
    r = c.get("/api/leave/team-calendar?month=2026-12")
    assert r.status_code == 403


def test_org_owner_sees_all_leaves_and_reasons(setup_org_and_users):
    org_id = setup_org_and_users
    c = _login_client("owner_u", org_id, org_role="admin")
    r = c.get("/api/leave/team-calendar?month=2026-12")
    assert r.status_code == 200
    data = r.get_json()
    assert data["scope"] == "org"
    users = {e["username"] for e in data["events"]}
    assert {"sub_direct", "sub_dept", "other_emp", "team_lead_mgr"}.issubset(users)
    reasons = {e["username"]: e["reason"] for e in data["events"]}
    assert reasons["other_emp"] == "Secret finance trip"


def test_member_with_leave_calendar_perm_sees_all_but_reasons_redacted(setup_org_and_users):
    org_id = setup_org_and_users
    c = _login_client("member_with_cal", org_id)
    r = c.get("/api/leave/team-calendar?month=2026-12")
    assert r.status_code == 200
    data = r.get_json()
    assert data["scope"] == "org"
    users = {e["username"] for e in data["events"]}
    assert {"sub_direct", "sub_dept", "other_emp"}.issubset(users)
    # Without can_manage_leave, other people's private reasons MUST be empty
    for ev in data["events"]:
        if ev["username"] != "member_with_cal":
            assert ev["reason"] == ""


def test_direct_manager_team_lead_sees_only_direct_subordinates_and_self(setup_org_and_users):
    org_id = setup_org_and_users
    c = _login_client("team_lead_mgr", org_id)
    st = c.get("/api/status").get_json()
    assert st["is_team_lead"] is True
    assert st["can_view_leave_calendar"] is False

    r = c.get("/api/leave/team-calendar?month=2026-12")
    assert r.status_code == 200
    data = r.get_json()
    assert data["scope"] == "team"
    users = {e["username"] for e in data["events"]}
    assert users == {"sub_direct", "team_lead_mgr"}
    assert "other_emp" not in users
    assert "sub_dept" not in users
    # Direct manager CAN see direct subordinate's reason & own reason
    reasons = {e["username"]: e["reason"] for e in data["events"]}
    assert reasons["sub_direct"] == "Private medical direct"
    assert reasons["team_lead_mgr"] == "Lead own reason"


def test_department_head_sees_only_department_members_and_self(setup_org_and_users):
    org_id = setup_org_and_users
    c = _login_client("dept_head_u", org_id)
    st = c.get("/api/status").get_json()
    assert st["is_team_lead"] is True

    r = c.get("/api/leave/team-calendar?month=2026-12")
    assert r.status_code == 200
    data = r.get_json()
    assert data["scope"] == "team"
    users = {e["username"] for e in data["events"]}
    assert users == {"sub_dept"}
    assert "other_emp" not in users
    assert "sub_direct" not in users
    assert data["events"][0]["reason"] == "Private family dept"


def test_attendance_org_summary_and_members_status_admin_only(setup_org_and_users):
    org_id = setup_org_and_users
    # Regular members (not team lead, not attendance manager) MUST be blocked with 403
    for uname in ("member_plain", "member_with_cal"):
        c = _login_client(uname, org_id, org_role="member")
        assert c.get("/api/attendance/org-summary").status_code == 403
        assert c.get("/api/attendance/org-members-status").status_code == 403

    # Team Lead gets read-only 'team' scope on org-summary, but 403 on full management route
    c_lead = _login_client("team_lead_mgr", org_id, org_role="member")
    r_tl = c_lead.get("/api/attendance/org-summary")
    assert r_tl.status_code == 200
    assert r_tl.get_json()["scope"] == "team"
    assert c_lead.get("/api/attendance/org-members-status").status_code == 403

    # Org Admin and Org Owner MUST get 200 with full 'org' scope
    for uname in ("owner_u", "admin_cal_off"):
        c = _login_client(uname, org_id, org_role="admin")
        r1 = c.get("/api/attendance/org-summary")
        assert r1.status_code == 200
        assert r1.get_json()["ok"] is True
        assert r1.get_json()["scope"] == "org"
        r2 = c.get("/api/attendance/org-members-status")
        assert r2.status_code == 200
        assert r2.get_json()["ok"] is True


def test_permission_and_role_updates_emit_realtime_socket_event(setup_org_and_users, monkeypatch):
    org_id = setup_org_and_users
    emitted = []

    import routes.shared as shared_mod
    monkeypatch.setattr(
        shared_mod.socketio,
        "emit",
        lambda event, payload=None, room=None, **kw: emitted.append((event, payload, room)),
    )

    c_owner = _login_client("owner_u", org_id, org_role="admin")
    tok = c_owner.get("/api/csrf-token").get_json()["csrf_token"]
    hdrs = {"X-CSRF-Token": tok, "Content-Type": "application/json"}

    # 1. Updating permissions emits permissions_updated to target user's personal room
    r = c_owner.put(
        "/api/org/members/member_plain/permissions",
        json={"can_view_leave_calendar": True},
        headers=hdrs,
    )
    assert r.status_code == 200
    assert any(ev == "permissions_updated" and rm == "user_member_plain" and pl.get("org_id") == org_id for ev, pl, rm in emitted)

    # Restore permission to False so other tests remain clean
    emitted.clear()
    r2 = c_owner.put(
        "/api/org/members/member_plain/permissions",
        json={"can_view_leave_calendar": False},
        headers=hdrs,
    )
    assert r2.status_code == 200
    assert any(ev == "permissions_updated" and rm == "user_member_plain" for ev, pl, rm in emitted)

    # 2. Updating manager notifies both previous & new manager rooms
    emitted.clear()
    r3 = c_owner.post(
        "/api/org/members/other_emp/manager",
        json={"manager_username": "member_with_cal"},
        headers=hdrs,
    )
    assert r3.status_code == 200
    assert any(ev == "permissions_updated" and rm == "user_member_with_cal" for ev, pl, rm in emitted)

