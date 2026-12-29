# -*- coding: utf-8 -*-
"""
Behavioral tests for Per-Org Custom Content Categories (Feed & Calendar):
- Lazy default seeding per org
- Multi-org isolation (Org A categories & deletes never affect Org B)
- Strict RBAC (member GET=200, POST/PUT/DELETE=403; org admin allowed)
- System category delete lock (`General` in feed; `Task` & `Event` in calendar)
- Atomic safe delete with reassignment (`BEGIN IMMEDIATE`): zero lost posts/schedules
- Cross-org protection on PUT/DELETE and `reassign_to`
"""
import os
import sys
import tempfile
import shutil
import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_tests_content_cats_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_content_cats.db")
os.environ["DATA_DIR"] = _TMP_DIR

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def two_orgs():
    database.init_db()
    org_a, _ = database.create_organization("Alpha Co", "alpha_owner")
    org_b, _ = database.create_organization("Beta Co", "beta_owner")
    database.add_org_member(org_a, "alpha_member", role="member", invited_by="alpha_owner")
    database.add_org_member(org_b, "beta_member", role="member", invited_by="beta_owner")
    yield org_a, org_b
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _client(username, org_id, org_role="member"):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = "user"
        sess["org_id"] = org_id
        sess["org_role"] = org_role
    tok = c.get("/api/csrf-token").get_json()["csrf_token"]
    c._csrf = tok
    return c


def _headers(client=None):
    tok = getattr(client, "_csrf", "csrf-tok")
    return {"X-CSRF-Token": tok, "Content-Type": "application/json"}


def test_lazy_seeding_and_rbac(two_orgs):
    org_a, org_b = two_orgs
    c_mem = _client("alpha_member", org_a, "member")
    r_feed = c_mem.get("/api/content-categories?scope=feed")
    assert r_feed.status_code == 200
    feed_slugs = [c["slug"] for c in r_feed.get_json()["categories"]]
    assert feed_slugs == ["General", "Meeting", "Event", "Holiday"]

    r_cal = c_mem.get("/api/content-categories?scope=calendar")
    assert r_cal.status_code == 200
    cal_slugs = [c["slug"] for c in r_cal.get_json()["categories"]]
    assert cal_slugs == ["Meeting", "Task", "Event", "Holiday"]

    # Regular member cannot create/edit/delete categories
    assert c_mem.post("/api/content-categories", json={"scope": "feed", "label": "Forbidden"}, headers=_headers(c_mem)).status_code == 403


def test_system_categories_locked_from_delete_but_can_rename(two_orgs):
    org_a, _ = two_orgs
    c_adm = _client("alpha_owner", org_a, "admin")

    feed_cats = c_adm.get("/api/content-categories?scope=feed").get_json()["categories"]
    general = next(c for c in feed_cats if c["slug"] == "General")
    assert general["is_system"] is True and general["is_default"] is True

    # Cannot delete General
    r_del = c_adm.delete(f"/api/content-categories/{general['id']}", json={}, headers=_headers(c_adm))
    assert r_del.status_code == 400

    # Can rename General (slug stays immutable 'General')
    r_put = c_adm.put(f"/api/content-categories/{general['id']}", json={"label": "ข่าวทั่วไป", "color": "#10b981"}, headers=_headers(c_adm))
    assert r_put.status_code == 200
    assert r_put.get_json()["category"]["slug"] == "General"
    assert r_put.get_json()["category"]["label"] == "ข่าวทั่วไป"

    # Calendar Task and Event are locked from delete
    cal_cats = c_adm.get("/api/content-categories?scope=calendar").get_json()["categories"]
    for locked_slug in ("Task", "Event"):
        item = next(c for c in cal_cats if c["slug"] == locked_slug)
        assert c_adm.delete(f"/api/content-categories/{item['id']}", json={}, headers=_headers(c_adm)).status_code == 400


def test_safe_atomic_delete_reassigns_posts_and_isolates_orgs(two_orgs):
    org_a, org_b = two_orgs
    c_a = _client("alpha_owner", org_a, "admin")
    c_b = _client("beta_owner", org_b, "admin")

    # Org A creates custom feed category "ประกาศด่วน"
    r_create = c_a.post("/api/content-categories", json={"scope": "feed", "label": "ประกาศด่วน", "color": "#ef4444"}, headers=_headers(c_a))
    assert r_create.status_code == 200
    custom_cat = r_create.get_json()["category"]
    slug_a = custom_cat["slug"]

    # Org B must NOT see Org A's custom category
    b_slugs = [c["slug"] for c in c_b.get("/api/content-categories?scope=feed").get_json()["categories"]]
    assert slug_a not in b_slugs

    # Org B cannot edit or delete Org A's category ID
    assert c_b.put(f"/api/content-categories/{custom_cat['id']}", json={"label": "Hack"}, headers=_headers(c_b)).status_code == 404
    assert c_b.delete(f"/api/content-categories/{custom_cat['id']}", json={}, headers=_headers(c_b)).status_code == 404

    # Create 2 posts in Org A under custom category, plus 1 post in Org B under Meeting
    p1 = database.add_post("Urgent A1", "alpha_owner", category=slug_a, org_id=org_a)
    p2 = database.add_post("Urgent A2", "alpha_owner", category=slug_a, org_id=org_a)
    pb = database.add_post("Meeting B1", "beta_owner", category="Meeting", org_id=org_b)

    # Org A item_count should reflect 2 posts
    a_cats = c_a.get("/api/content-categories?scope=feed").get_json()["categories"]
    found = next(c for c in a_cats if c["id"] == custom_cat["id"])
    assert found["item_count"] == 2

    # Delete custom category in Org A, reassigning to "Meeting"
    r_del = c_a.delete(f"/api/content-categories/{custom_cat['id']}", json={"reassign_to": "Meeting"}, headers=_headers(c_a))
    assert r_del.status_code == 200
    res = r_del.get_json()
    assert res["moved_count"] == 2
    assert res["reassigned_to"] == "Meeting"

    # Both posts MUST still exist and now belong to Meeting in Org A
    assert database.get_post(p1)["category"] == "Meeting"
    assert database.get_post(p2)["category"] == "Meeting"
    # Org B's post untouched, and Org A get_posts does NOT leak Org B's post
    assert database.get_post(pb)["category"] == "Meeting"
    a_post_ids = {p["id"] for p in database.get_posts(org_id=org_a)}
    assert {p1, p2}.issubset(a_post_ids)
    assert pb not in a_post_ids


def test_safe_delete_calendar_category_reassigns_schedules_and_never_reappears(two_orgs):
    org_a, org_b = two_orgs
    c_a = _client("alpha_owner", org_a, "admin")
    c_b = _client("beta_owner", org_b, "admin")

    # Seed Org B calendar categories too
    b_before = [c["slug"] for c in c_b.get("/api/content-categories?scope=calendar").get_json()["categories"]]
    assert "Holiday" in b_before

    # Create custom schedule in Org A under "Holiday"
    sid = database.add_schedule("alpha_owner", "Company Offsite", "2026-12-30", description="desc", category="Holiday", start_time="10:00", org_id=org_a)

    # Org A deletes "Holiday" without explicit reassign_to -> defaults to Event
    a_cal = c_a.get("/api/content-categories?scope=calendar").get_json()["categories"]
    hol_a = next(c for c in a_cal if c["slug"] == "Holiday")
    r_del = c_a.delete(f"/api/content-categories/{hol_a['id']}", json={}, headers=_headers(c_a))
    assert r_del.status_code == 200
    assert r_del.get_json()["moved_count"] == 1
    assert r_del.get_json()["reassigned_to"] == "Event"

    # Verify schedule moved to Event and NOT deleted
    conn = database._get_conn()
    cat_after = conn.execute("SELECT category FROM schedules WHERE id = ?", (sid,)).fetchone()[0]
    conn.close()
    assert cat_after == "Event"

    # Reloading Org A calendar categories must NOT re-seed deleted "Holiday"
    a_after = [c["slug"] for c in c_a.get("/api/content-categories?scope=calendar").get_json()["categories"]]
    assert "Holiday" not in a_after
    assert "Task" in a_after and "Event" in a_after

    # Org B STILL has its own "Holiday" category untouched!
    b_after = [c["slug"] for c in c_b.get("/api/content-categories?scope=calendar").get_json()["categories"]]
    assert "Holiday" in b_after
