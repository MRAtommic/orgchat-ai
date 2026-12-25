# -*- coding: utf-8 -*-
"""
test_audit_login_history.py — Verifies:
1. Real client IP resolution (CF-Connecting-IP) in database.log_event() & auth audit logs
2. Login / Logout / Switch Org audit logging into audit_logs with accurate org_id
3. Org Audit category=auth filter isolation (org A cannot see org B logs)
4. Super Admin cross-org logs (/api/superadmin/logs) + filtering + CSV export + 403 for non-superadmin
"""
import pytest


@pytest.fixture
def audit_app(monkeypatch, tmp_path):
    db_file = tmp_path / "audit_hist.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("VECTOR_BACKEND", "python")
    monkeypatch.setenv("SKIP_SYNC", "1")

    import database
    database.init_db()
    org_a = 1
    org_b, _ = database.create_organization("Company Beta", "company-beta")

    database.admin_create_user("sa_boss", "SuperPass123!", role="superadmin")
    database.admin_create_user("alice_a", "AlicePass123!", role="user")
    database.admin_create_user("bob_b", "BobPass123!", role="user")

    database.add_org_member(org_a, "sa_boss", role="admin")
    database.add_org_member(org_a, "alice_a", role="admin")
    database.add_org_member(org_b, "bob_b", role="admin")
    database.add_org_member(org_b, "alice_a", role="member")

    from app_server import app
    app.config["TESTING"] = True
    return {"app": app, "org_a": org_a, "org_b": org_b}


def _sess(client, username, role, org_id, org_role="admin"):
    with client.session_transaction() as s:
        s["user"] = username
        s["role"] = role
        s["org_id"] = org_id
        s["org_role"] = org_role
        s["_csrf_token"] = "csrf-audit"


def test_login_logout_switch_and_real_ip(audit_app):
    app = audit_app["app"]
    cf_headers = {"CF-Connecting-IP": "203.0.113.42", "User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0", "X-CSRF-Token": "csrf-audit"}

    # 1. Password login + Switch org + Logout for alice_a
    with app.test_client() as c:
        res = c.post("/api/login", json={"username": "alice_a", "password": "AlicePass123!"}, headers=cf_headers)
        assert res.status_code == 200
        # Attach CSRF token for mutating calls
        with c.session_transaction() as s:
            s["_csrf_token"] = "csrf-audit"
        res_sw = c.post(f"/api/org/switch/{audit_app['org_b']}", headers=cf_headers)
        assert res_sw.status_code == 200
        res_out = c.post("/api/logout", headers=cf_headers)
        assert res_out.status_code == 200

    # 2. Verify audit_logs captured USER_LOGIN, ORG_SWITCH, USER_LOGOUT with real IP 203.0.113.42
    import database
    conn = database._get_conn()
    rows = conn.execute(
        "SELECT username, action, details, ip_address, org_id FROM audit_logs WHERE username = 'alice_a' ORDER BY id ASC"
    ).fetchall()
    conn.close()
    actions = [r[1] for r in rows]
    assert "USER_LOGIN" in actions
    assert "ORG_SWITCH" in actions
    assert "USER_LOGOUT" in actions
    assert all(r[3] == "203.0.113.42" for r in rows), f"Expected CF IP 203.0.113.42, got {[r[3] for r in rows]}"


def test_log_event_auto_resolves_real_ip(audit_app):
    app = audit_app["app"]
    import database
    with app.test_request_context(
        "/api/test",
        headers={"CF-Connecting-IP": "198.51.100.77"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ):
        database.log_event("Permissions updated for bob_b", user="sa_boss", org_id=audit_app["org_b"])

    conn = database._get_conn()
    row = conn.execute(
        "SELECT ip_address, org_id FROM audit_logs WHERE username = 'sa_boss' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == "198.51.100.77"
    assert row[1] == audit_app["org_b"]


def test_security_members_returns_avatar_and_sales_perm(audit_app):
    app = audit_app["app"]
    import database
    conn = database._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO user_profiles (username, display_name, avatar_url) VALUES (?, ?, ?)",
        ("alice_a", "Alice A", "https://lh3.googleusercontent.com/a/test-avatar=s96-c"),
    )
    conn.commit()
    conn.close()
    with app.test_client() as c:
        _sess(c, "alice_a", "user", audit_app["org_a"], "admin")
        r = c.get("/api/org/security/members")
        assert r.status_code == 200
        members = r.get_json()["members"]
        alice = next(m for m in members if m["username"] == "alice_a")
        assert alice["avatar_url"] == "https://lh3.googleusercontent.com/a/test-avatar=s96-c"
        assert "can_manage_sales" in alice


def test_org_audit_category_and_superadmin_cross_org_logs(audit_app):
    app = audit_app["app"]
    import database
    database.log_audit_event("alice_a", "USER_LOGIN_GOOGLE", "Google OAuth (Chrome / Windows)", "203.0.113.10", audit_app["org_a"])
    database.log_audit_event("bob_b", "USER_LOGIN_LINE", "LINE Login SSO (LINE / iOS)", "203.0.113.20", audit_app["org_b"])
    database.log_audit_event("bob_b", "FILE_UPLOAD", "Uploaded doc.pdf", "203.0.113.20", audit_app["org_b"])

    # 1. Org A admin sees ONLY Org A auth logs when filtering category=auth
    with app.test_client() as c:
        _sess(c, "alice_a", "user", audit_app["org_a"], "admin")
        r = c.get("/api/org/audit?category=auth")
        assert r.status_code == 200
        logs = r.get_json()["logs"]
        assert any(l["action"] == "USER_LOGIN_GOOGLE" for l in logs)
        assert not any(l["username"] == "bob_b" for l in logs)
        # Non-superadmin MUST be blocked from superadmin logs & export
        assert c.get("/api/superadmin/logs").status_code == 403
        assert c.get("/api/superadmin/logs/export").status_code == 403

    # 2. Super Admin sees logs across ALL organizations + filters + CSV export
    with app.test_client() as c:
        _sess(c, "sa_boss", "superadmin", audit_app["org_a"], "admin")
        r_all = c.get("/api/superadmin/logs?category=auth")
        assert r_all.status_code == 200
        data = r_all.get_json()
        users_seen = {l["username"] for l in data["logs"]}
        assert "alice_a" in users_seen and "bob_b" in users_seen
        assert any(l["org_name"] == "Company Beta" for l in data["logs"])
        assert not any(l["action"] == "FILE_UPLOAD" for l in data["logs"])

        r_org_b = c.get(f"/api/superadmin/logs?org_id={audit_app['org_b']}")
        assert r_org_b.status_code == 200
        assert all(l["org_id"] == audit_app["org_b"] for l in r_org_b.get_json()["logs"])

        r_csv = c.get("/api/superadmin/logs/export?category=auth")
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.content_type
        csv_text = r_csv.data.decode("utf-8-sig")
        assert "Company Beta" in csv_text and "USER_LOGIN_LINE" in csv_text
