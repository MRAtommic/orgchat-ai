# -*- coding: utf-8 -*-
"""
test_sec_hardening_v2.py — Verification suite for Phase 1.1–1.3 security fixes:
1. Strict Platform Super Admin vs Org Admin RBAC isolation (no role='admin' escalation)
2. Cross-org IDOR protection on /uploads/* and /static/uploads/signatures/*
3. System persona deletion protection & chat-read room membership enforcement
"""
import os
import tempfile
from pathlib import Path
import pytest


@pytest.fixture
def sec_app(monkeypatch, tmp_path):
    db_file = tmp_path / "sec_v2_test.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("VECTOR_BACKEND", "python")
    monkeypatch.setenv("SKIP_SYNC", "1")

    import database
    database.init_db()

    # Create Org A (id=1 already exists) and Org B
    org_a = 1
    org_b, _ = database.create_organization("Company B", "company-b")

    # Users:
    # - superuser (platform superadmin)
    # - org_a_admin (org admin of Org A, user_settings.role='admin' legacy)
    # - org_b_admin (org admin of Org B, user_settings.role='user')
    # - member_a (member of Org A)
    # - member_b (member of Org B)
    database.admin_create_user("superuser", "Pass1234!", role="superadmin")
    database.admin_create_user("org_a_admin", "Pass1234!", role="admin")
    database.admin_create_user("org_b_admin", "Pass1234!", role="user")
    database.admin_create_user("member_a", "Pass1234!", role="user")
    database.admin_create_user("member_b", "Pass1234!", role="user")

    database.add_org_member(org_a, "superuser", role="admin")
    database.add_org_member(org_a, "org_a_admin", role="admin")
    database.add_org_member(org_a, "member_a", role="member")
    database.add_org_member(org_b, "org_b_admin", role="admin")
    database.add_org_member(org_b, "member_b", role="member")

    # Create chat room in Org A with member_a only
    room_a = database.create_room("Org A Secret Room", "org_a_admin", ["org_a_admin", "member_a"], org_id=org_a)

    # Create DM attachment in Org A between org_a_admin and member_a
    dm_dir = Path("uploads/dm_chat")
    dm_dir.mkdir(parents=True, exist_ok=True)
    dm_file = dm_dir / "org_a_admin_sec_test_dm.txt"
    dm_file.write_text("secret dm content", encoding="utf-8")
    database.save_dm("org_a_admin", "member_a", "see file", attachments=[{"url": "/uploads/dm_chat/org_a_admin_sec_test_dm.txt", "name": "dm.txt"}], org_id=org_a)

    # Create signature file for Org A
    sig_dir = Path("static/uploads/signatures")
    sig_dir.mkdir(parents=True, exist_ok=True)
    sig_file = sig_dir / f"org{org_a}_sec_test_sig.png"
    sig_file.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    # Create receipt file for Org A
    rec_dir = Path(f"uploads/receipts_backup/org_{org_a}/2026/12")
    rec_dir.mkdir(parents=True, exist_ok=True)
    rec_file = rec_dir / "sec_test_receipt.jpg"
    rec_file.write_bytes(b"\xff\xd8\xff\xe0fake")

    from app_server import app
    app.config["TESTING"] = True

    yield {
        "app": app,
        "org_a": org_a,
        "org_b": org_b,
        "room_a": room_a,
        "sig_name": sig_file.name,
        "dm_name": dm_file.name,
        "rec_rel": f"org_{org_a}/2026/12/{rec_file.name}",
    }

    for f in (dm_file, sig_file, rec_file):
        try:
            f.unlink(missing_ok=True)
        except Exception:
            pass


def _login_session(client, username, role, org_id, org_role="member"):
    with client.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = role
        sess["org_id"] = org_id
        sess["org_role"] = org_role
        sess["_csrf_token"] = "test-csrf-token"


def test_rbac_no_superadmin_escalation(sec_app):
    app = sec_app["app"]
    headers = {"X-CSRF-Token": "test-csrf-token"}

    # Legacy role='admin' user MUST NOT pass @superadmin_required or @admin_required
    with app.test_client() as c:
        _login_session(c, "org_a_admin", "admin", sec_app["org_a"], "admin")
        assert c.post("/api/superadmin/db/query", json={"sql": "SELECT 1"}, headers=headers).status_code == 403
        assert c.post("/api/superadmin/impersonate/superuser", headers=headers).status_code == 403
        assert c.get("/api/superadmin/orgs").status_code == 403
        assert c.get("/api/admin/users").status_code == 403

    # Platform superadmin CAN access superadmin routes
    with app.test_client() as c:
        _login_session(c, "superuser", "superadmin", sec_app["org_a"], "admin")
        assert c.get("/api/superadmin/orgs").status_code == 200


def test_system_persona_delete_blocked_for_org1_admin(sec_app):
    app = sec_app["app"]
    headers = {"X-CSRF-Token": "test-csrf-token"}
    with app.test_client() as c:
        _login_session(c, "org_a_admin", "admin", sec_app["org_a"], "admin")
        res = c.delete("/api/admin/personas/1", headers=headers)
        assert res.status_code == 403


def test_cross_org_chat_read_blocked(sec_app):
    app = sec_app["app"]
    headers = {"X-CSRF-Token": "test-csrf-token"}
    with app.test_client() as c:
        _login_session(c, "member_b", "user", sec_app["org_b"], "member")
        res = c.post("/api/chat/read", json={"type": "room", "id": sec_app["room_a"], "max_id": 1}, headers=headers)
        assert res.status_code == 403


def test_uploads_and_signatures_idor_blocked(sec_app):
    app = sec_app["app"]
    sig_url = f"/static/uploads/signatures/{sec_app['sig_name']}"
    dm_url = f"/uploads/dm_chat/{sec_app['dm_name']}"
    rec_url = f"/uploads/receipts_backup/{sec_app['rec_rel']}"

    # 1. Anonymous cannot fetch company signature
    with app.test_client() as c:
        assert c.get(sig_url).status_code == 401

    # 2. Org B member cannot fetch Org A signature, DM file, or receipt
    with app.test_client() as c:
        _login_session(c, "member_b", "user", sec_app["org_b"], "member")
        assert c.get(sig_url).status_code == 403
        assert c.get(dm_url).status_code == 403
        assert c.get(rec_url).status_code == 403

    # 3. Org A member/admin CAN fetch authorized files
    with app.test_client() as c:
        _login_session(c, "member_a", "user", sec_app["org_a"], "member")
        assert c.get(sig_url).status_code == 200
        assert c.get(dm_url).status_code == 200
        # member_a without financial permission cannot fetch Org A receipt
        assert c.get(rec_url).status_code == 403

    with app.test_client() as c:
        _login_session(c, "org_a_admin", "user", sec_app["org_a"], "admin")
        assert c.get(rec_url).status_code == 200


def test_org_personas_stored_in_db_isolated(sec_app):
    """Ensure org_personas are stored per-org in SQLite app_settings without cross-org overwrite."""
    import database
    org_a = sec_app["org_a"]
    org_b = sec_app["org_b"]
    database.set_org_persona_id(org_a, "1")
    database.set_org_persona_id(org_b, "2")
    assert database.get_org_persona_id(org_a) == "1"
    assert database.get_org_persona_id(org_b) == "2"
