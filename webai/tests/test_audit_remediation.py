# -*- coding: utf-8 -*-
"""Regression tests for Audit Remediation Plan (isolated temp DB & DATA_DIR)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WEBAI = Path(__file__).resolve().parent.parent

SCRIPT = r"""
import os, sys, json
from pathlib import Path

WEBAI = Path(os.environ["WEBAI_DIR"])
sys.path.insert(0, str(WEBAI))

import app_server
import database
import rag_engine

app = app_server.app
app.config["TESTING"] = True
PW = "AuditPass123!"
H = {"Origin": "http://localhost"}

def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL {name}: {detail}")
        raise SystemExit(1)
    print(f"PASS {name}")

def login(username):
    c = app.test_client()
    r = c.post("/api/login", json={"username": username, "password": PW}, headers=H)
    assert r.status_code == 200, f"login failed for {username}: {r.get_data(as_text=True)}"
    csrf = c.get("/api/csrf-token", headers=H).get_json()["csrf_token"]
    return c, dict(H, **{"X-CSRF-Token": csrf})

# Seed 2 orgs & users
database.admin_create_user("owner1", PW, role="user", email="o1@a.com")
org1, _ = database.create_organization("Audit Org 1", "owner1")
database.admin_create_user("admin_no_perm", PW, role="user", email="anp@a.com")
database.add_org_member(org1, "admin_no_perm", "admin", "owner1")
database.admin_create_user("mem_perm", PW, role="user", email="mp@a.com")
database.add_org_member(org1, "mem_perm", "member", "owner1")
database.admin_create_user("mem_plain", PW, role="user", email="mpl@a.com")
database.add_org_member(org1, "mem_plain", "member", "owner1")

database.admin_create_user("owner2", PW, role="user", email="o2@b.com")
org2, _ = database.create_organization("Audit Org 2", "owner2")

conn = database._get_conn()
try:
    conn.execute("UPDATE organizations SET plan='business', max_users=50 WHERE id IN (?,?)", (org1, org2))
    # Revoke leave, broadcast, peak from admin_no_perm
    conn.execute(
        "INSERT OR REPLACE INTO org_member_settings (organization_id, username, can_manage_leave, can_broadcast_line, can_manage_peak, can_view_kb, can_edit_kb, can_view_financial) "
        "VALUES (?, ?, 0, 0, 0, 0, 0, 0)",
        (org1, "admin_no_perm"),
    )
    # Grant leave, broadcast, peak to mem_perm
    conn.execute(
        "INSERT OR REPLACE INTO org_member_settings (organization_id, username, can_manage_leave, can_broadcast_line, can_manage_peak, can_view_kb, can_edit_kb, can_view_financial) "
        "VALUES (?, ?, 1, 1, 1, 1, 1, 1)",
        (org1, "mem_perm"),
    )
    # Seed legacy unprefixed signature URL for org1
    conn.execute(
        "INSERT OR REPLACE INTO organization_profiles (org_id, signature_url) VALUES (?, ?)",
        (org1, "/static/uploads/signatures/legacy_sig.png"),
    )
    # Seed legacy unprefixed offline_upload_queue row for org1
    conn.execute(
        "INSERT INTO offline_upload_queue (org_id, username, original_filename, local_filepath) VALUES (?, ?, ?, ?)",
        (org1, "owner1", "legacy_rcpt.png", "uploads/receipts_backup/legacy_rcpt.png"),
    )
    conn.commit()
finally:
    conn.close()

# Create legacy files on disk
sig_dir = WEBAI / "static" / "uploads" / "signatures"
sig_dir.mkdir(parents=True, exist_ok=True)
sig_file = sig_dir / "legacy_sig.png"
created_sig = not sig_file.exists()
if created_sig:
    sig_file.write_bytes(b"\x89PNG\r\n\x1a\n")

rcpt_dir = Path(os.environ["DATA_DIR"]) / "uploads" / "receipts_backup"
rcpt_dir.mkdir(parents=True, exist_ok=True)
rcpt_file = rcpt_dir / "legacy_rcpt.png"
rcpt_file.write_bytes(b"\x89PNG\r\n\x1a\n")

try:
    c_owner1, h_owner1 = login("owner1")
    c_anp, h_anp = login("admin_no_perm")
    c_mperm, h_mperm = login("mem_perm")
    c_mplain, h_mplain = login("mem_plain")
    c_owner2, h_owner2 = login("owner2")

    # 1. Legacy signature guard (must NOT crash 500; org1=200, org2=403)
    r1 = c_owner1.get("/static/uploads/signatures/legacy_sig.png", headers=h_owner1)
    r1_status = r1.status_code
    r1.close()
    check("1a. legacy sig org1 not 500", r1_status == 200, f"status={r1_status}")
    r2 = c_owner2.get("/static/uploads/signatures/legacy_sig.png", headers=h_owner2)
    r2_status = r2.status_code
    r2.close()
    check("1b. legacy sig org2 blocked 403", r2_status == 403, f"status={r2_status}")

    # 2. Legacy receipt backup guard (must query local_filepath / original_filename)
    r_rcpt_2 = c_owner2.get("/uploads/receipts_backup/legacy_rcpt.png", headers=h_owner2)
    check("2a. legacy receipt org2 blocked 403", r_rcpt_2.status_code == 403, f"status={r_rcpt_2.status_code}")

    # 3. PEAK settings: owner1 & mem_perm = 200, admin_no_perm & mem_plain = 403
    check("3a. peak owner1 200", c_owner1.get("/api/peak/settings", headers=h_owner1).status_code == 200)
    check("3b. peak mem_perm 200", c_mperm.get("/api/peak/settings", headers=h_mperm).status_code == 200)
    check("3c. peak admin_no_perm 403", c_anp.get("/api/peak/settings", headers=h_anp).status_code == 403)
    check("3d. peak mem_plain 403", c_mplain.get("/api/peak/settings", headers=h_mplain).status_code == 403)

    # 4. LINE broadcast: admin_no_perm = 403, mem_perm = 200 (scheduled avoids real LINE call)
    b_anp = c_anp.post("/api/admin/line/broadcast", json={"text": "hi", "schedule_time": "2099-01-01T10:00"}, headers=h_anp)
    check("4a. line broadcast admin_no_perm 403", b_anp.status_code == 403, f"status={b_anp.status_code}")
    b_mp = c_mperm.post("/api/admin/line/broadcast", json={"text": "hi", "schedule_time": "2099-01-01T10:00"}, headers=h_mperm)
    check("4b. line broadcast mem_perm 200", b_mp.status_code == 200, f"status={b_mp.status_code} {b_mp.get_data(as_text=True)}")

    # 5. Org announcement with send_line=True denied for admin_no_perm
    a_anp = c_anp.post("/api/org/announcements", json={"title": "T", "content": "C", "send_line": True}, headers=h_anp)
    check("5a. org announcement send_line admin_no_perm 403", a_anp.status_code == 403, f"status={a_anp.status_code}")

    # 6. Leave approve: admin_no_perm denied (403), mem_perm allowed (200)
    leave_id = database.create_leave_request("mem_plain", "ลาป่วย", "2026-12-30", "2026-12-30", "ป่วย", org_id=org1)
    if not isinstance(leave_id, int):
        c2 = database._get_conn()
        leave_id = c2.execute("SELECT MAX(id) FROM leave_requests").fetchone()[0]
        c2.close()
    l_anp = c_anp.post("/api/admin/leave/status", json={"id": leave_id, "status": "approved"}, headers=h_anp)
    check("6a. leave status admin_no_perm 403", l_anp.status_code == 403, f"status={l_anp.status_code}")
    l_mp = c_mperm.post("/api/admin/leave/status", json={"id": leave_id, "status": "approved"}, headers=h_mperm)
    check("6b. leave status mem_perm 200", l_mp.status_code == 200, f"status={l_mp.status_code} {l_mp.get_data(as_text=True)}")

    # 7. approval_requests can_decide respects admin_no_perm revoked can_manage_leave
    from db import org_features as OF
    req_id = OF.create_request(org1, "mem_plain", "ซื้อหมึก", 500)
    req_obj = OF.get_request(req_id)
    check("7a. can_decide False for admin_no_perm", OF.can_decide(org1, "admin_no_perm", req_obj) is False)
    check("7b. can_decide True for mem_perm", OF.can_decide(org1, "mem_perm", req_obj) is True)
    check("7c. can_decide True for owner1", OF.can_decide(org1, "owner1", req_obj) is True)

    # 8. Authz gaps closed: /api/reconcile/save, /api/summary/generate, /api/kb/cleanup-stale, /api/kb/crawl-preview
    check("8a. reconcile/save mem_plain 403", c_mplain.post("/api/reconcile/save", json={}, headers=h_mplain).status_code == 403)
    check("8b. summary/generate mem_plain 403", c_mplain.post("/api/summary/generate", json={}, headers=h_mplain).status_code == 403)
    check("8c. kb/cleanup-stale mem_plain 403", c_mplain.post("/api/kb/cleanup-stale", json={}, headers=h_mplain).status_code == 403)
    check("8d. kb/crawl-preview mem_plain 403", c_mplain.post("/api/kb/crawl-preview", json={"url": "https://example.com"}, headers=h_mplain).status_code == 403)

    # 9. user-clearance cross-org protection
    uc_xorg = c_owner1.post("/api/admin/user-clearance", json={"username": "owner2", "clearance_level": "manager"}, headers=h_owner1)
    check("9a. user-clearance cross-org 403", uc_xorg.status_code == 403, f"status={uc_xorg.status_code}")
    uc_ok = c_owner1.post("/api/admin/user-clearance", json={"username": "mem_plain", "clearance_level": "manager"}, headers=h_owner1)
    check("9b. user-clearance same-org 200", uc_ok.status_code == 200, f"status={uc_ok.status_code}")

    print("ALL_AUDIT_REMEDIATION_PASSED")
finally:
    if created_sig and sig_file.exists():
        try:
            sig_file.unlink()
        except OSError:
            pass
"""


def test_audit_remediation():
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env["WEBAI_DIR"] = str(WEBAI)
        env["DB_PATH"] = str(Path(tmp) / "audit_rem.db")
        env["DATA_DIR"] = str(Path(tmp) / "data")
        env["VECTOR_BACKEND"] = "python"
        env["FLASK_SECRET_KEY"] = "audit-remediation-secret-key"
        proc = subprocess.run(
            [sys.executable, "-c", SCRIPT],
            cwd=str(WEBAI),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        assert proc.returncode == 0, f"Audit remediation script failed:\n{out[-3000:]}"
        assert "ALL_AUDIT_REMEDIATION_PASSED" in out
