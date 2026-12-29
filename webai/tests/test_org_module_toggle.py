# -*- coding: utf-8 -*-
"""
Tests for Phase 2 IA: Per-Organization Module Toggle (`disabled_modules`).
Covers:
  - Default empty disabled_modules
  - Org Admin GET/POST /api/org/modules + canonical ordering + cache invalidation
  - Core modules (home, chat, org, attendance, leave, kb) cannot be disabled (400)
  - Non-admin member cannot read/modify /api/org/modules (403)
  - Cross-org isolation (Org A toggles never leak to Org B)
  - /api/status exposes disabled_modules for current org
  - Real-time Socket.IO broadcast via notify_user_permissions_updated
"""
import os
import shutil
import sys
import tempfile
from unittest.mock import patch

import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_tests_org_modules_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_org_modules.db")
os.environ["DATA_DIR"] = _TMP_DIR

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
from db import org_security  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def mod_env():
    org_security.invalidate()
    database.init_db()

    org_a, _ = database.create_organization("Org Alpha", "owner_a")
    database.add_org_member(org_a, "member_a", role="member", invited_by="owner_a", department="Ops")
    database.update_user_profile("member_a", display_name="Member A", department="Ops", org_id=org_a)

    org_b, _ = database.create_organization("Org Beta", "owner_b")

    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    yield {
        "org_a": org_a,
        "org_b": org_b,
        "owner_a": "owner_a",
        "member_a": "member_a",
        "owner_b": "owner_b",
    }
    org_security.invalidate()
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _client_as(username, org_id, org_role="member"):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = "user"
        sess["org_id"] = org_id
        sess["org_role"] = org_role
        sess["authenticated"] = True
    tok = c.get("/api/csrf-token").get_json()["csrf_token"]
    c._hdrs = {"X-CSRF-Token": tok, "Content-Type": "application/json"}
    return c


def test_default_modules_all_enabled(mod_env):
    c = _client_as(mod_env["owner_a"], mod_env["org_a"], "admin")
    r = c.get("/api/org/modules")
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is True
    assert body["disabled_modules"] == []
    assert len(body["catalog"]) == len(org_security.TOGGLEABLE_MODULES)


def test_member_cannot_access_org_modules_api(mod_env):
    c = _client_as(mod_env["member_a"], mod_env["org_a"], "member")
    assert c.get("/api/org/modules").status_code == 403
    assert c.post("/api/org/modules", json={"disabled_modules": ["whiteboard"]}, headers=c._hdrs).status_code == 403


def test_core_modules_cannot_be_disabled(mod_env):
    c = _client_as(mod_env["owner_a"], mod_env["org_a"], "admin")
    for forbidden in ("home", "chat", "org", "attendance", "leave", "kb", "unknown_mod"):
        r = c.post("/api/org/modules", json={"disabled_modules": [forbidden]}, headers=c._hdrs)
        assert r.status_code == 400, f"Expected 400 for {forbidden}, got {r.status_code}"
        assert r.get_json()["ok"] is False
    assert org_security.get_disabled_modules(mod_env["org_a"]) == []


def test_toggle_persists_isolated_and_broadcasts_realtime(mod_env):
    c_owner_a = _client_as(mod_env["owner_a"], mod_env["org_a"], "admin")
    c_member_a = _client_as(mod_env["member_a"], mod_env["org_a"], "member")
    c_owner_b = _client_as(mod_env["owner_b"], mod_env["org_b"], "admin")

    with patch("routes.shared.notify_user_permissions_updated") as mock_notify:
        r = c_owner_a.post(
            "/api/org/modules",
            json={"disabled_modules": ["whiteboard", "crm", "dashboard", "whiteboard"]},
            headers=c_owner_a._hdrs,
        )
        assert r.status_code == 200
        data = r.get_json()
        assert data["ok"] is True
        assert data["disabled_modules"] == ["whiteboard", "crm", "dashboard"]

        # Real-time Socket.IO broadcast reached all Org A members
        assert mock_notify.called
        args, kwargs = mock_notify.call_args
        notified_users = set(args[0])
        assert {"owner_a", "member_a"}.issubset(notified_users)
        assert args[1] == mod_env["org_a"]
        assert kwargs.get("reason") == "org_modules_updated"

    # /api/status reflects disabled_modules for Member A
    st_a = c_member_a.get("/api/status").get_json()
    assert st_a["disabled_modules"] == ["whiteboard", "crm", "dashboard"]

    # Org B is 100% unaffected (multi-tenant isolation)
    st_b = c_owner_b.get("/api/status").get_json()
    assert st_b["disabled_modules"] == []
    assert c_owner_b.get("/api/org/modules").get_json()["disabled_modules"] == []

    # Re-enabling all modules works cleanly
    r2 = c_owner_a.post("/api/org/modules", json={"disabled_modules": []}, headers=c_owner_a._hdrs)
    assert r2.status_code == 200
    assert r2.get_json()["disabled_modules"] == []
    assert c_member_a.get("/api/status").get_json()["disabled_modules"] == []
