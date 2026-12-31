# -*- coding: utf-8 -*-
"""
Tests for:
  1. GET /api/home/pending-approvals — RBAC (plain/HR/finance/owner), disabled_modules, cross-org isolation
  2. GET /api/search/global — RBAC (KB/Wiki/CRM/Kanban/Members), disabled_modules, cross-org isolation
"""
import os
import shutil
import sys
import tempfile

import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_tests_search_approvals_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_search_approvals.db")
os.environ["DATA_DIR"] = _TMP_DIR

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
from db import org_features, org_security  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def sa_env():
    org_security.invalidate()
    database.init_db()

    org_a, _ = database.create_organization("Alpha Corp", "a_owner")
    for uname, dept in [("a_hr", "HR"), ("a_fin", "Finance"), ("a_sales", "Sales"), ("a_kb", "Ops"), ("a_plain", "Support")]:
        database.add_org_member(org_a, uname, role="member", invited_by="a_owner", department=dept)
        database.update_user_profile(uname, display_name=f"Alpha {uname.upper()}", department=dept, org_id=org_a)

    database.admin_update_user("a_hr", can_manage_leave=True, can_view_financial=False, can_view_kb=False, can_manage_sales=False, org_id=org_a)
    database.admin_update_user("a_fin", can_manage_leave=False, can_view_financial=True, can_view_kb=False, can_manage_sales=False, org_id=org_a)
    database.admin_update_user("a_sales", can_manage_leave=False, can_view_financial=False, can_view_kb=False, can_manage_sales=True, org_id=org_a)
    database.admin_update_user("a_kb", can_manage_leave=False, can_view_financial=False, can_view_kb=True, can_manage_sales=False, org_id=org_a)
    database.admin_update_user("a_plain", can_manage_leave=False, can_view_financial=False, can_view_kb=False, can_manage_sales=False, org_id=org_a)

    org_b, _ = database.create_organization("Beta Corp", "b_owner")

    # Seed 1 pending leave + 1 pending expense in Org A
    conn = database._get_conn()
    try:
        conn.execute(
            "INSERT INTO leave_requests (org_id, username, leave_type, start_date, end_date, reason, status) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
            (org_a, "a_plain", "ลาพักร้อน", "2027-01-10", "2027-01-12", "Family trip"),
        )
        conn.execute(
            "INSERT INTO wiki_pages (org_id, title, slug, content, author) VALUES (?, ?, ?, ?, ?)",
            (org_a, "Phoenix Handbook", "phoenix-handbook", "Secret onboarding guide", "a_owner"),
        )
        conn.execute(
            "INSERT INTO kanban_cards (org_id, title, description, assignee, created_by) VALUES (?, ?, ?, ?, ?)",
            (org_a, "Phoenix Launch Task", "Prepare launch checklist", "a_plain", "a_owner"),
        )
        conn.execute(
            "INSERT INTO crm_customers (org_id, name, company, phone, email, created_by) VALUES (?, ?, ?, ?, ?, ?)",
            (org_a, "Phoenix Client", "Phoenix Co Ltd", "0812345678", "phoenix@client.test", "a_sales"),
        )
        conn.commit()
    finally:
        conn.close()

    org_features.create_request(org_a, "a_plain", "Phoenix Travel Expense", 1250.0, kind="expense")

    app.config["TESTING"] = True
    yield {"org_a": org_a, "org_b": org_b}
    org_security.invalidate()
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _client(username, org_id, org_role="member"):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = "user"
        sess["org_id"] = org_id
        sess["org_role"] = org_role
        sess["authenticated"] = True
    return c


def test_pending_approvals_rbac_and_isolation(sa_env):
    org_a, org_b = sa_env["org_a"], sa_env["org_b"]
    org_security.set_disabled_modules(org_a, [], "a_owner")

    # Plain member: hidden
    r_plain = _client("a_plain", org_a).get("/api/home/pending-approvals").get_json()
    assert r_plain["ok"] is True
    assert r_plain["show"] is False
    assert r_plain["total_count"] == 0

    # HR: leaves only
    r_hr = _client("a_hr", org_a).get("/api/home/pending-approvals").get_json()
    assert r_hr["show"] is True
    assert r_hr["leave_count"] == 1
    assert r_hr["expense_count"] == 0
    assert r_hr["expenses"] == []

    # Finance: expenses only
    r_fin = _client("a_fin", org_a).get("/api/home/pending-approvals").get_json()
    assert r_fin["show"] is True
    assert r_fin["leave_count"] == 0
    assert r_fin["expense_count"] == 1
    assert r_fin["leaves"] == []

    # Owner: sees a_plain's leave + expense (2), and must NOT see own self-submitted pending leave
    conn = database._get_conn()
    try:
        conn.execute(
            "INSERT INTO leave_requests (org_id, username, leave_type, start_date, end_date, reason, status) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
            (org_a, "a_owner", "Sick", "2027-02-01", "2027-02-01", "Owner own leave"),
        )
        conn.commit()
    finally:
        conn.close()
    r_own = _client("a_owner", org_a, "admin").get("/api/home/pending-approvals").get_json()
    assert r_own["total_count"] == 2
    assert r_own["leave_count"] == 1
    assert r_own["expense_count"] == 1
    assert all(l["username"] != "a_owner" for l in r_own["leaves"])

    # Org B Owner: zero leakage from Org A
    r_b = _client("b_owner", org_b, "admin").get("/api/home/pending-approvals").get_json()
    assert r_b["total_count"] == 0

    # Disabling dashboard hides expenses even for Owner
    org_security.set_disabled_modules(org_a, ["dashboard"], "a_owner")
    r_own_dis = _client("a_owner", org_a, "admin").get("/api/home/pending-approvals").get_json()
    assert r_own_dis["leave_count"] == 1
    assert r_own_dis["expense_count"] == 0
    org_security.set_disabled_modules(org_a, [], "a_owner")


def test_global_search_rbac_modules_and_isolation(sa_env):
    org_a, org_b = sa_env["org_a"], sa_env["org_b"]
    org_security.set_disabled_modules(org_a, [], "a_owner")

    # Plain member (no KB, no CRM): sees Kanban only
    r_plain = _client("a_plain", org_a).get("/api/command-search?q=Phoenix").get_json()
    assert len(r_plain["kanban"]) == 1
    assert r_plain["wiki"] == []
    assert r_plain["crm"] == []

    # KB viewer: sees Wiki + Kanban, NOT CRM
    r_kb = _client("a_kb", org_a).get("/api/command-search?q=Phoenix").get_json()
    assert len(r_kb["wiki"]) == 1
    assert r_kb["crm"] == []

    # Sales member: sees CRM + Kanban, NOT Wiki
    r_sales = _client("a_sales", org_a).get("/api/command-search?q=Phoenix").get_json()
    assert len(r_sales["crm"]) == 1
    assert r_sales["wiki"] == []

    # Member lookup works within Org A
    r_mem = _client("a_plain", org_a).get("/api/command-search?q=A_HR").get_json()
    assert any(m["username"] == "a_hr" for m in r_mem["members"])

    # Org B Owner sees ZERO items from Org A
    r_b = _client("b_owner", org_b, "admin").get("/api/command-search?q=Phoenix").get_json()
    assert r_b["wiki"] == [] and r_b["kanban"] == [] and r_b["crm"] == [] and r_b["files"] == []

    # Disabling kanban & crm hides them even from Owner
    org_security.set_disabled_modules(org_a, ["kanban", "crm"], "a_owner")
    r_dis = _client("a_owner", org_a, "admin").get("/api/command-search?q=Phoenix").get_json()
    assert r_dis["kanban"] == []
    assert r_dis["crm"] == []
    assert len(r_dis["wiki"]) == 1
    org_security.set_disabled_modules(org_a, [], "a_owner")


def test_home_my_requests_status_and_isolation(sa_env):
    org_a, org_b = sa_env["org_a"], sa_env["org_b"]
    org_security.set_disabled_modules(org_a, [], "a_owner")

    # Seed an upcoming approved leave, past decided leaves (must be excluded!), and another user's leave
    conn = database._get_conn()
    try:
        conn.execute(
            "INSERT INTO leave_requests (org_id, username, leave_type, start_date, end_date, reason, status, approved_by, approver_note) "
            "VALUES (?, ?, ?, ?, ?, ?, 'approved', 'a_hr', 'Approved OK')",
            (org_a, "a_plain", "Sick", "2099-01-05", "2099-01-05", "Upcoming fever"),
        )
        conn.execute(
            "INSERT INTO leave_requests (org_id, username, leave_type, start_date, end_date, reason, status, approved_by, approver_note) "
            "VALUES (?, ?, ?, ?, ?, ?, 'approved', 'a_hr', 'Old approved')",
            (org_a, "a_plain", "Sick", "2025-08-15", "2025-08-15", "Expired old leave"),
        )
        conn.execute(
            "INSERT INTO leave_requests (org_id, username, leave_type, start_date, end_date, reason, status, approved_by, approver_note) "
            "VALUES (?, ?, ?, ?, ?, ?, 'rejected', 'a_hr', 'Old rejected')",
            (org_a, "a_plain", "Personal", "2025-07-31", "2025-08-03", "Expired rejected"),
        )
        conn.execute(
            "INSERT INTO leave_requests (org_id, username, leave_type, start_date, end_date, reason, status, approved_by, approver_note) "
            "VALUES (?, ?, ?, ?, ?, ?, 'rejected', 'a_hr', 'Peak period')",
            (org_a, "a_sales", "Personal", "2099-01-20", "2099-01-20", "Errand"),
        )
        conn.execute(
            "INSERT INTO approval_requests (org_id, kind, requester, title, amount, status, approver, decided_at, created_at) "
            "VALUES (?, 'expense', 'a_plain', 'Old Paid Claim', 500, 'approved', 'a_owner', '2025-08-01 10:00:00', '2025-08-01 09:00:00')",
            (org_a,),
        )
        conn.commit()
    finally:
        conn.close()

    # a_plain sees ONLY active/upcoming items (1 pending + 1 upcoming approved leave + 1 pending expense)
    # Expired past leaves (2025-08-15, 2025-07-31) and old approved expense (2025-08-01) MUST be hidden!
    r_plain = _client("a_plain", org_a).get("/api/home/my-requests").get_json()
    assert r_plain["ok"] is True
    assert r_plain["show"] is True
    assert r_plain["pending_count"] == 2
    assert len(r_plain["leaves"]) == 2
    assert all(l["reason"] not in ("Expired old leave", "Expired rejected") for l in r_plain["leaves"])
    assert len(r_plain["expenses"]) == 1
    assert all(e["title"] != "Old Paid Claim" for e in r_plain["expenses"])
    approved_leaves = [l for l in r_plain["leaves"] if l["status"] == "approved"]
    assert len(approved_leaves) == 1
    assert approved_leaves[0]["approver_name"] == "Alpha A_HR"
    assert approved_leaves[0]["note"] == "Approved OK"
    # Pending items come first in unified items list
    assert r_plain["items"][0]["status"] == "pending"

    # a_hr (who submitted nothing) sees show=False (card stays hidden!)
    r_hr = _client("a_hr", org_a).get("/api/home/my-requests").get_json()
    assert r_hr["ok"] is True
    assert r_hr["show"] is False
    assert r_hr["items"] == []

    # Multi-org user: add a_plain to Org B and switch to Org B -> must see ZERO requests from Org A
    database.add_org_member(org_b, "a_plain", role="member", invited_by="b_owner", department="Ops")
    r_other_org = _client("a_plain", org_b).get("/api/home/my-requests").get_json()
    assert r_other_org["show"] is False
    assert r_other_org["items"] == []

    # Disabling dashboard hides expense requests from my-requests while keeping leave requests
    org_security.set_disabled_modules(org_a, ["dashboard"], "a_owner")
    r_dis = _client("a_plain", org_a).get("/api/home/my-requests").get_json()
    assert r_dis["expenses"] == []
    assert len(r_dis["leaves"]) == 2
    org_security.set_disabled_modules(org_a, [], "a_owner")
