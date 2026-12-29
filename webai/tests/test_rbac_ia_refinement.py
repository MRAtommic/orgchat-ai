# -*- coding: utf-8 -*-
"""
Behavioral tests for PERMISSION_AND_IA_REFINEMENT_PLAN.md:
1. Wiki RBAC: /api/wiki, /api/wiki/pages (GET/POST/PUT/DELETE) strictly enforce can_view_kb / can_edit_kb / can_delete_kb
2. Meeting notes visibility ('org' / 'admins' / 'private') + PUT locked to creator or org admin/owner + save-to-wiki requires can_edit_kb
3. Financial routes: /api/org/approvals and /api/categories (+ /api/category-rules) strictly enforce can_view_financial
   - Accountant (member + can_view_financial=1) gets 200
   - Non-owner Org Admin with can_view_financial=0 gets 403
4. Attendance RBAC:
   - can_manage_attendance (HR member + perm=1) gets 200 on daily, org-summary (scope='org'), org-members-status, month summary
   - Team Lead gets 200 on org-summary (scope='team', strictly subordinates + self), 403 on daily/export/manual-record
   - Regular member gets 403 on all team attendance routes
5. Permission updates:
   - can_manage_attendance, can_use_ai, can_claim_expense round-trip via PUT /api/org/members/<user>/permissions
   - Non-owner admin cannot grant can_manage_attendance if they don't hold it
   - KB hierarchy enforced (view >= edit >= delete)
6. Org Overview / Usage Dashboard endpoint returns real stats without crashing
"""
import os
import sys
import tempfile
import shutil
import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_tests_rbac_ia_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_rbac_ia.db")
os.environ["DATA_DIR"] = _TMP_DIR

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
from db import org_features  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def env_setup():
    database.init_db()
    org_id, _ = database.create_organization("RBAC-IA Corp", "owner_u")

    users = [
        ("admin_nofin", "admin", "Ops"),
        ("hr_member", "member", "HR"),
        ("acc_member", "member", "Finance"),
        ("lead_u", "member", "Sales"),
        ("sub_u", "member", "Sales"),
        ("plain_u", "member", "Support"),
        ("kb_view_u", "member", "Ops"),
        ("kb_edit_u", "member", "Ops"),
    ]
    for uname, role, dept in users:
        database.add_org_member(org_id, uname, role=role, invited_by="owner_u", department=dept)
        database.update_user_profile(uname, display_name=uname.upper(), department=dept, org_id=org_id)

    # Non-owner admin WITHOUT financial, WITHOUT can_manage_attendance
    database.admin_update_user(
        "admin_nofin",
        can_view_financial=False,
        can_manage_attendance=False,
        can_view_kb=True,
        can_edit_kb=True,
        can_delete_kb=False,
        org_id=org_id,
    )
    # HR (member) WITH leave + attendance + salary cert, WITHOUT financial/KB
    database.admin_update_user(
        "hr_member",
        can_manage_leave=True,
        can_view_leave_calendar=True,
        can_manage_attendance=True,
        can_issue_salary_cert=True,
        can_view_financial=False,
        can_view_kb=False,
        org_id=org_id,
    )
    # Accountant (member) WITH financial, WITHOUT leave/attendance
    database.admin_update_user(
        "acc_member",
        can_view_financial=True,
        can_manage_leave=False,
        can_manage_attendance=False,
        org_id=org_id,
    )
    # KB viewer / editor
    database.admin_update_user("kb_view_u", can_view_kb=True, can_edit_kb=False, can_delete_kb=False, org_id=org_id)
    database.admin_update_user("kb_edit_u", can_view_kb=True, can_edit_kb=True, can_delete_kb=False, org_id=org_id)

    # Team Lead: sub_u reports to lead_u
    database.update_org_member_manager(org_id, "sub_u", "lead_u")

    # Seed an approval request from plain_u
    req_id = org_features.create_request(
        org_id=org_id,
        requester="plain_u",
        title="Taxi Receipt",
        amount=350.0,
        kind="expense",
    )

    # Seed attendance records for today for sub_u and plain_u
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    database.set_manual_attendance(org_id, "sub_u", today, "08:55", status="on_time", updated_by="owner_u")
    database.set_manual_attendance(org_id, "plain_u", today, "09:20", status="late", updated_by="owner_u")

    # Seed 3 meetings with different visibility
    m_org = database.meeting_note_create(org_id, {
        "title": "All Hands", "summary": "Public summary", "created_by": "owner_u", "visibility": "org",
    })
    m_adm = database.meeting_note_create(org_id, {
        "title": "Exec Strategy", "summary": "Admin only", "created_by": "owner_u", "visibility": "admins",
    })
    m_priv = database.meeting_note_create(org_id, {
        "title": "Owner Secret", "summary": "Owner only", "created_by": "owner_u", "visibility": "private",
    })

    yield {
        "org_id": org_id,
        "req_id": req_id,
        "m_org": m_org,
        "m_adm": m_adm,
        "m_priv": m_priv,
    }
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _client(username, org_id, org_role="member"):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = "user"
        sess["org_id"] = org_id
        sess["org_role"] = org_role
    tok = c.get("/api/csrf-token").get_json()["csrf_token"]
    c._hdrs = {"X-CSRF-Token": tok, "Content-Type": "application/json"}
    return c


def test_wiki_pages_rbac(env_setup):
    org_id = env_setup["org_id"]
    c_plain = _client("plain_u", org_id)
    c_view = _client("kb_view_u", org_id)
    c_edit = _client("kb_edit_u", org_id)
    c_own = _client("owner_u", org_id, "admin")

    # No KB perm -> blocked on ALL wiki endpoints
    assert c_plain.get("/api/wiki").status_code == 403
    assert c_plain.get("/api/wiki/pages").status_code == 403
    assert c_plain.post("/api/wiki/pages", json={"title": "Nope", "content": "x"}, headers=c_plain._hdrs).status_code == 403

    # View-only -> GET 200, POST/PUT/DELETE 403
    assert c_view.get("/api/wiki/pages").status_code == 200
    assert c_view.post("/api/wiki/pages", json={"title": "Nope", "content": "x"}, headers=c_view._hdrs).status_code == 403

    # Editor -> POST 200, GET 200, PUT 200, DELETE 403
    r_create = c_edit.post("/api/wiki/pages", json={"title": "SOP", "content": "Step 1"}, headers=c_edit._hdrs)
    assert r_create.status_code == 200
    pid = r_create.get_json()["id"]
    assert c_view.get(f"/api/wiki/pages/{pid}").status_code == 200
    assert c_view.put(f"/api/wiki/pages/{pid}", json={"title": "SOP2", "content": "x"}, headers=c_view._hdrs).status_code == 403
    assert c_edit.put(f"/api/wiki/pages/{pid}", json={"title": "SOP2", "content": "Step 1+2"}, headers=c_edit._hdrs).status_code == 200
    assert c_edit.delete(f"/api/wiki/pages/{pid}", headers=c_edit._hdrs).status_code == 403
    assert c_plain.get(f"/api/wiki/pages/{pid}").status_code == 403

    # Owner -> DELETE 200
    assert c_own.delete(f"/api/wiki/pages/{pid}", headers=c_own._hdrs).status_code == 200


def test_meeting_visibility_and_edit_lock(env_setup):
    org_id = env_setup["org_id"]
    m_org, m_adm, m_priv = env_setup["m_org"], env_setup["m_adm"], env_setup["m_priv"]

    c_plain = _client("plain_u", org_id)
    c_adm = _client("admin_nofin", org_id, "admin")
    c_own = _client("owner_u", org_id, "admin")

    # Regular member sees only 'org' meeting
    plain_ids = {m["id"] for m in c_plain.get("/api/meetings").get_json()["meetings"]}
    assert m_org in plain_ids
    assert m_adm not in plain_ids
    assert m_priv not in plain_ids
    assert c_plain.get(f"/api/meetings/{m_adm}").status_code == 403
    assert c_plain.get(f"/api/meetings/{m_priv}").status_code == 403
    # Regular member cannot edit owner's org meeting
    assert c_plain.put(f"/api/meetings/{m_org}", json={"title": "Hacked"}, headers=c_plain._hdrs).status_code == 403
    # Regular member without can_edit_kb cannot save meeting to wiki
    assert c_plain.post(f"/api/meetings/{m_org}/save-to-wiki", json={}, headers=c_plain._hdrs).status_code == 403

    # Non-owner admin sees 'org' and 'admins', NOT 'private'
    adm_ids = {m["id"] for m in c_adm.get("/api/meetings").get_json()["meetings"]}
    assert m_org in adm_ids and m_adm in adm_ids
    assert m_priv not in adm_ids
    assert c_adm.get(f"/api/meetings/{m_priv}").status_code == 403

    # Owner sees ALL 3 and can edit
    own_ids = {m["id"] for m in c_own.get("/api/meetings").get_json()["meetings"]}
    assert {m_org, m_adm, m_priv}.issubset(own_ids)
    assert c_own.put(f"/api/meetings/{m_adm}", json={"title": "Exec Strategy Updated"}, headers=c_own._hdrs).status_code == 200


def test_financial_approvals_and_categories_strict_rbac(env_setup):
    org_id = env_setup["org_id"]
    req_id = env_setup["req_id"]

    c_plain = _client("plain_u", org_id)
    c_adm_nofin = _client("admin_nofin", org_id, "admin")
    c_acc = _client("acc_member", org_id, "member")

    # Plain member blocked
    assert c_plain.get("/api/org/approvals").status_code == 403
    assert c_plain.get("/api/categories").status_code == 403
    assert c_plain.post("/api/categories", json={"category_name": "Hack"}, headers=c_plain._hdrs).status_code == 403
    assert c_plain.get("/api/category-rules").status_code == 403

    # Non-owner admin WITHOUT can_view_financial MUST be blocked too (no backdoor via org_admin)
    assert c_adm_nofin.get("/api/org/approvals").status_code == 403
    assert c_adm_nofin.post(f"/api/org/approvals/{req_id}/decide", json={"decision": "approve"}, headers=c_adm_nofin._hdrs).status_code == 403
    assert c_adm_nofin.get("/api/categories").status_code == 403
    assert c_adm_nofin.post("/api/categories", json={"category_name": "Hack"}, headers=c_adm_nofin._hdrs).status_code == 403

    # Accountant (member + can_view_financial=1) gets full access without being Org Admin!
    assert c_acc.get("/api/org/approvals").status_code == 200
    r_cat = c_acc.post("/api/categories", json={"category_name": "ค่าน้ำมัน"}, headers=c_acc._hdrs)
    assert r_cat.status_code == 200
    cat_id = r_cat.get_json()["category_id"]
    assert c_acc.get("/api/categories").status_code == 200
    assert c_acc.delete(f"/api/categories/{cat_id}", headers=c_acc._hdrs).status_code == 200

    r_dec = c_acc.post(f"/api/org/approvals/{req_id}/decide", json={"decision": "approve"}, headers=c_acc._hdrs)
    assert r_dec.status_code == 200
    assert r_dec.get_json()["status"] == "approved"


def test_attendance_manager_and_team_lead_scope(env_setup):
    org_id = env_setup["org_id"]
    c_plain = _client("plain_u", org_id)
    c_lead = _client("lead_u", org_id)
    c_hr = _client("hr_member", org_id)

    # Regular member blocked everywhere
    assert c_plain.get("/api/attendance/org-summary").status_code == 403
    assert c_plain.get("/api/admin/attendance/daily").status_code == 403
    assert c_plain.get("/api/attendance/org-members-status").status_code == 403
    assert c_plain.get("/api/org/attendance/summary").status_code == 403

    # Team Lead: Read-only 'team' scope on org-summary ONLY (sub_u + lead_u; NOT plain_u)
    r_lead = c_lead.get("/api/attendance/org-summary")
    assert r_lead.status_code == 200
    d_lead = r_lead.get_json()
    assert d_lead["scope"] == "team"
    seen_users = {r["username"] for r in d_lead["records"]}
    assert "sub_u" in seen_users
    assert "plain_u" not in seen_users
    # Team Lead CANNOT access full org management routes
    assert c_lead.get("/api/admin/attendance/daily").status_code == 403
    assert c_lead.get("/api/attendance/org-members-status").status_code == 403
    assert c_lead.get("/api/org/attendance/summary").status_code == 403

    # HR (member + can_manage_attendance=1): full org access without being Org Admin!
    r_hr = c_hr.get("/api/attendance/org-summary")
    assert r_hr.status_code == 200
    assert r_hr.get_json()["scope"] == "org"
    hr_users = {r["username"] for r in r_hr.get_json()["records"]}
    assert {"sub_u", "plain_u"}.issubset(hr_users)
    assert c_hr.get("/api/admin/attendance/daily").status_code == 200
    assert c_hr.get("/api/attendance/org-members-status").status_code == 200
    assert c_hr.get("/api/org/attendance/summary").status_code == 200


def test_new_permissions_roundtrip_and_escalation_block(env_setup):
    org_id = env_setup["org_id"]
    c_adm_nofin = _client("admin_nofin", org_id, "admin")
    c_own = _client("owner_u", org_id, "admin")

    # Non-owner admin WITHOUT can_manage_attendance cannot grant it
    r_esc = c_adm_nofin.put(
        "/api/org/members/plain_u/permissions",
        json={"can_manage_attendance": True},
        headers=c_adm_nofin._hdrs,
    )
    assert r_esc.status_code == 403

    # Owner can toggle can_manage_attendance, can_use_ai, can_claim_expense
    r_ok = c_own.put(
        "/api/org/members/plain_u/permissions",
        json={"can_manage_attendance": True, "can_use_ai": False, "can_claim_expense": False},
        headers=c_own._hdrs,
    )
    assert r_ok.status_code == 200
    st = _client("plain_u", org_id).get("/api/status").get_json()
    assert st["can_manage_attendance"] is True
    assert st["can_use_ai"] is False
    assert st["can_claim_expense"] is False

    # Restore plain_u
    c_own.put(
        "/api/org/members/plain_u/permissions",
        json={"can_manage_attendance": False, "can_use_ai": True, "can_claim_expense": True},
        headers=c_own._hdrs,
    )


def test_org_overview_and_usage_dashboard(env_setup):
    org_id = env_setup["org_id"]
    c_own = _client("owner_u", org_id, "admin")
    assert c_own.get("/api/org/overview").status_code == 200
    r_u = c_own.get("/api/org/usage-dashboard?days=30")
    assert r_u.status_code == 200
    assert r_u.get_json()["ok"] is True
    assert "totals" in r_u.get_json()
