# -*- coding: utf-8 -*-
"""
Tests for Product Coherence & Mobile UX features (WP-1 through WP-7):
  - WP-2: /api/dashboard/data returns org office_location from attendance_settings
  - WP-3: GET /api/home/my-tasks unifies assigned open Kanban cards (excludes Done, isolates org, respects disabled_modules)
  - WP-4: POST /api/org/approvals allows plain employees to submit web expense claims (validation, RBAC, notifications)
  - WP-5: POST /api/meetings/manual creates text-only meeting notes with action items & visibility rules
"""
import os
import shutil
import sys
import tempfile

import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_coherence_tests_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "coherence.db")
os.environ["DATA_DIR"] = _TMP_DIR
os.environ["DISABLE_BACKGROUND_TASKS"] = "1"

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
from db import attendance_settings, org_security  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def env():
    org_security.invalidate()
    database.init_db()
    database.kanban_init_db()

    org_a, _ = database.create_organization("ChiangMai Co", "cm_owner")
    database.add_org_member(org_a, "cm_emp", role="member", invited_by="cm_owner", department="Ops")
    database.add_org_member(org_a, "cm_noclaim", role="member", invited_by="cm_owner", department="Ops")
    database.update_user_profile("cm_emp", display_name="Emp CM", department="Ops", org_id=org_a)
    database.admin_update_user("cm_emp", can_view_financial=False, can_claim_expense=True, org_id=org_a)
    database.admin_update_user("cm_noclaim", can_view_financial=False, can_claim_expense=False, org_id=org_a)

    org_b, _ = database.create_organization("Phuket Co", "pk_owner")
    database.add_org_member(org_b, "cm_emp", role="member", invited_by="pk_owner", department="Ops")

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
    tok = c.get("/api/csrf-token").get_json().get("csrf_token")
    return c, {"X-CSRF-Token": tok, "Content-Type": "application/json"}


def test_dashboard_office_location_for_weather(env):
    org_a, org_b = env["org_a"], env["org_b"]
    c_a, _ = _client("cm_emp", org_a)
    # Before configuring office coords -> Bangkok fallback
    d0 = c_a.get("/api/dashboard/data").get_json()
    assert d0["ok"] is True
    assert d0["office_location"]["configured"] is False
    assert d0["office_location"]["label"] == "กรุงเทพมหานคร"

    # Pin Chiang Mai office coordinates
    attendance_settings.save_settings(org_a, {
        "office_lat": 18.7883, "office_lng": 98.9853, "radius_m": 200, "work_start_h": 9, "work_start_m": 0
    }, "cm_owner")
    d1 = c_a.get("/api/dashboard/data").get_json()
    assert d1["office_location"]["configured"] is True
    assert abs(d1["office_location"]["lat"] - 18.7883) < 1e-4
    assert abs(d1["office_location"]["lng"] - 98.9853) < 1e-4
    assert d1["office_location"]["label"] == "พื้นที่สำนักงาน"

    # Org B remains unconfigured (isolated)
    c_b, _ = _client("pk_owner", org_b, "admin")
    d_b = c_b.get("/api/dashboard/data").get_json()
    assert d_b["office_location"]["configured"] is False


def test_home_my_tasks_unifies_open_kanban_cards(env):
    org_a, org_b = env["org_a"], env["org_b"]
    org_security.set_disabled_modules(org_a, [], "cm_owner")

    cols = database.kanban_get_board(org_id=org_a)
    assert len(cols) >= 2
    col_todo = cols[0]["id"]
    col_done = next((c["id"] for c in cols if "เสร็จ" in c["title"] or "done" in c["title"].lower()), cols[-1]["id"])

    database.kanban_add_card(col_todo, "Open Assigned Card", assignee="cm_emp", due_date="2027-02-10")
    database.kanban_add_card(col_done, "Finished Card", assignee="cm_emp", due_date="2027-02-10")
    database.kanban_add_card(col_todo, "Other User Card", assignee="cm_owner", due_date="2027-02-10")

    c_emp, _ = _client("cm_emp", org_a)
    res = c_emp.get("/api/home/my-tasks").get_json()
    assert res["ok"] is True
    titles = [c["title"] for c in res["kanban_cards"]]
    assert "Open Assigned Card" in titles
    assert "Finished Card" not in titles
    assert "Other User Card" not in titles

    # Org B sees zero Org A cards
    c_emp_b, _ = _client("cm_emp", org_b)
    assert c_emp_b.get("/api/home/my-tasks").get_json()["kanban_cards"] == []

    # Disabling kanban hides cards
    org_security.set_disabled_modules(org_a, ["kanban"], "cm_owner")
    assert c_emp.get("/api/home/my-tasks").get_json()["kanban_cards"] == []
    org_security.set_disabled_modules(org_a, [], "cm_owner")


def test_employee_web_expense_claim_flow(env):
    org_a = env["org_a"]
    org_security.set_disabled_modules(org_a, [], "cm_owner")

    c_emp, h_emp = _client("cm_emp", org_a)
    # Invalid amount -> 400
    bad = c_emp.post("/api/org/approvals", json={"title": "Taxi", "amount": -50}, headers=h_emp)
    assert bad.status_code == 400

    # Valid claim -> 201
    r = c_emp.post("/api/org/approvals", json={"title": "ค่าแท็กซี่พบลูกค้า", "amount": 350.5, "detail": "บิล #101"}, headers=h_emp)
    assert r.status_code == 201
    body = r.get_json()
    assert body["ok"] is True and body["id"] > 0

    # Employee immediately sees it in /api/home/my-requests
    my_req = c_emp.get("/api/home/my-requests").get_json()
    assert any(x["title"] == "ค่าแท็กซี่พบลูกค้า" and x["status"] == "pending" for x in my_req["expenses"])

    # Owner immediately sees it in /api/home/pending-approvals
    c_own, _ = _client("cm_owner", org_a, "admin")
    pend = c_own.get("/api/home/pending-approvals").get_json()
    assert any(x["title"] == "ค่าแท็กซี่พบลูกค้า" for x in pend["expenses"])

    # User with can_claim_expense=False -> 403
    c_no, h_no = _client("cm_noclaim", org_a)
    r_no = c_no.post("/api/org/approvals", json={"title": "Coffee", "amount": 80}, headers=h_no)
    assert r_no.status_code == 403

    # Disabled dashboard module -> 403
    org_security.set_disabled_modules(org_a, ["dashboard"], "cm_owner")
    r_dis = c_emp.post("/api/org/approvals", json={"title": "Taxi 2", "amount": 100}, headers=h_emp)
    assert r_dis.status_code == 403
    org_security.set_disabled_modules(org_a, [], "cm_owner")


def test_manual_meeting_notes_create_and_visibility(env):
    org_a, org_b = env["org_a"], env["org_b"]
    c_emp, h_emp = _client("cm_emp", org_a)

    # Empty summary -> 400
    r_bad = c_emp.post("/api/meetings/manual", json={"title": "Weekly", "summary": ""}, headers=h_emp)
    assert r_bad.status_code == 400

    # Non-admin requesting visibility='admins' gets downgraded safely to 'private'
    r = c_emp.post("/api/meetings/manual", json={
        "title": "สรุปประชุมวางแผน Q1",
        "meeting_date": "2027-01-05",
        "participants": "ทีม Ops",
        "visibility": "admins",
        "summary": "ตกลงส่งมอบงานสัปดาห์หน้า",
        "action_items": "- ส่งเอกสารลูกค้า\n- ตรวจสต็อกสินค้า",
    }, headers=h_emp)
    assert r.status_code == 201
    m = r.get_json()["meeting"]
    assert m["visibility"] == "private"
    assert len(m["action_items"]) == 2
    assert m["action_items"][0]["task"] == "ส่งเอกสารลูกค้า"

    # Org B cannot view Org A's meeting
    c_b, _ = _client("pk_owner", org_b, "admin")
    assert c_b.get(f"/api/meetings/{m['id']}").status_code == 404
