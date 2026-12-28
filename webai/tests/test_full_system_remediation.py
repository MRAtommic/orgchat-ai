# -*- coding: utf-8 -*-
"""Comprehensive regression suite verifying Waves 1-6 Full-System Audit Remediation."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WEBAI = Path(__file__).resolve().parent.parent

SCRIPT = r"""
import os, sys, json
from pathlib import Path
from datetime import datetime, timezone

WEBAI = Path(os.environ["WEBAI_DIR"])
sys.path.insert(0, str(WEBAI))

import app_server
import database
import reconciliation_service
import peak_service
import export_service
from db import org_features as OF

app = app_server.app
app.config["TESTING"] = True
PW = "FullPass123!"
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

# Seed 2 orgs + users
database.admin_create_user("owner1", PW, role="user", email="o1@org1.com")
org1, _ = database.create_organization("Alpha Corp", "owner1")
database.admin_create_user("subadmin1", PW, role="user", email="sa1@org1.com")
database.add_org_member(org1, "subadmin1", "admin", "owner1")
database.admin_create_user("mem1", PW, role="user", email="m1@org1.com")
database.add_org_member(org1, "mem1", "member", "owner1")

database.admin_create_user("owner2", PW, role="user", email="o2@org2.com")
org2, _ = database.create_organization("Beta Corp", "owner2")

conn = database._get_conn()
try:
    conn.execute("UPDATE organizations SET plan='business', max_users=50 WHERE id IN (?,?)", (org1, org2))
    conn.commit()
finally:
    conn.close()

c_o1, h_o1 = login("owner1")
c_sa1, h_sa1 = login("subadmin1")
c_m1, h_m1 = login("mem1")
c_o2, h_o2 = login("owner2")

# ── WAVE 1: Security & Multi-Tenant IDOR ────────────────────────────
# 1.1 Group chat join IDOR blocked
room1 = database.create_room("Alpha Secret Room", "owner1", ["owner1"], org_id=org1)
r_join = c_o2.post(f"/api/groups/{room1}/members", json={"members": ["owner2"]}, headers=h_o2)
check("W1.1 cross-org group join blocked", r_join.status_code in (403, 404), f"status={r_join.status_code}")

# 1.2 Wiki cross-org isolation (Org 2 wiki must NOT appear in Org 1)
pid2, slug2 = database.create_wiki_page("Beta Secret Wiki", "Secret Beta Content", "owner2", org_id=org2)
o1_wikis = database.wiki_get_all_pages(org_id=org1)
check("W1.2 wiki_pages org2 isolated from org1", all(w["id"] != pid2 for w in o1_wikis), str(o1_wikis))

# 1.3 Wiki export path traversal sanitized & returns attachment safely
pid_trav, _ = database.wiki_create_page("../../evil_traversal", "hello", "owner1", org_id=org1)
r_exp = c_o1.get(f"/api/wiki/pages/{pid_trav}/export?format=md", headers=h_o1)
check("W1.3 wiki export sanitized (200, no ..)", r_exp.status_code == 200 and ".." not in r_exp.headers.get("Content-Disposition", ""), r_exp.headers.get("Content-Disposition", ""))

# 1.4 Non-owner Admin CANNOT reset Owner password
r_rst = c_sa1.post("/api/org/members/owner1/reset-password", json={"password": "NewPassword999!"}, headers=h_sa1)
check("W1.4 non-owner admin cannot reset owner password", r_rst.status_code == 403, f"status={r_rst.status_code}")

# 1.5 Regular member CANNOT open Stripe billing portal
r_port = c_m1.post("/api/billing/portal", json={}, headers=h_m1)
check("W1.5 member cannot open billing portal", r_port.status_code == 403, f"status={r_port.status_code}")

# 1.6 Forgot-password does NOT leak dev_otp via spoofed Host: localhost
r_fp = app.test_client().post("/api/auth/forgot-password", json={"identifier": "owner1"}, headers={"Host": "localhost:5000"})
fp_json = r_fp.get_json() or {}
check("W1.6 forgot-password never leaks dev_otp via Host header", "dev_otp" not in fp_json, str(fp_json))

# 1.7 Edit expense form requires financial permission
r_ef = c_m1.get("/edit_expense_form", headers=h_m1)
check("W1.7 edit_expense_form blocks member without financial perm", r_ef.status_code == 403, f"status={r_ef.status_code}")

# 1.8 Audit log unsigned row is_verified=False
conn = database._get_conn()
try:
    conn.execute("INSERT INTO audit_logs (org_id, username, action, details, ip_address, hash_signature) VALUES (?,?,?,?,?,?)",
                 (org1, "owner1", "TEST_UNSIGNED", "no sig", "127.0.0.1", ""))
    conn.commit()
finally:
    conn.close()
alogs = database.get_audit_logs(org_id=org1, limit=20)
unsigned_row = next((a for a in alogs if a.get("action") == "TEST_UNSIGNED"), None)
check("W1.8 unsigned audit log is_verified is False", unsigned_row is not None and unsigned_row.get("is_verified") is False, str(unsigned_row))

# ── WAVE 2: Accounting, Tax 50 ทวิ, Quotations, HR & Permissions ────
# 2.1 Quotation monotonic numbering (no duplicate after delete) + server-side VAT/WHT + Audit Lock on paid
r_q1 = c_o1.post("/api/quotations", json={"type": "invoice", "customer_name": "Cust A", "items": [{"name": "Svc", "qty": 2, "price": 1000}], "vat_rate": 7, "wht_rate": 3, "total": 1}, headers=h_o1)
check("W2.1a quotation create 200", r_q1.status_code == 200, r_q1.get_data(as_text=True))
q1 = r_q1.get_json()["quotation"]
check("W2.1b server-side recalc ignores tampered total=1", abs(q1["subtotal"] - 2000) < 0.01 and abs(q1["vat_amount"] - 140) < 0.01 and abs(q1["wht_amount"] - 60) < 0.01 and abs(q1["total"] - 2080) < 0.01, str(q1))

r_q2 = c_o1.post("/api/quotations", json={"type": "invoice", "customer_name": "Cust B", "items": [{"name": "Svc", "qty": 1, "price": 500}]}, headers=h_o1)
q2 = r_q2.get_json()["quotation"]
c_o1.delete(f"/api/quotations/{q1['id']}", headers=h_o1)
r_q3 = c_o1.post("/api/quotations", json={"type": "invoice", "customer_name": "Cust C", "items": [{"name": "Svc", "qty": 1, "price": 500}]}, headers=h_o1)
q3 = r_q3.get_json()["quotation"]
check("W2.1c quotation_no never duplicates after delete", q3["quotation_no"] != q2["quotation_no"] and q3["quotation_no"] != q1["quotation_no"], f"q1={q1['quotation_no']} q2={q2['quotation_no']} q3={q3['quotation_no']}")

# Lock paid quotation against PUT/DELETE + block plain member PUT
check("W2.1d member PUT quotation blocked 403", c_m1.put(f"/api/quotations/{q2['id']}", json={"customer_name": "Hack"}, headers=h_m1).status_code == 403)
c_o1.post(f"/api/quotations/{q2['id']}/status", json={"status": "paid"}, headers=h_o1)
check("W2.1e paid quotation locked against PUT (409)", c_o1.put(f"/api/quotations/{q2['id']}", json={"customer_name": "Tamper"}, headers=h_o1).status_code == 409)
check("W2.1f paid quotation locked against DELETE (409)", c_o1.delete(f"/api/quotations/{q2['id']}", headers=h_o1).status_code == 409)

# 2.2 WHT 50 ทวิ excludes rejected claims
conn = database._get_conn()
try:
    conn.execute("INSERT INTO expense_claims (org_id, username, vendor_name, vendor_tax_id, amount, wht_rate, wht_amount, expense_date, status) VALUES (?,?,?,?,?,?,?,?,?)",
                 (org1, "owner1", "Vendor Rejected", "1234567890123", 10000, 3, 300, "2026-12-10", "rejected"))
    conn.execute("INSERT INTO expense_claims (org_id, username, vendor_name, vendor_tax_id, amount, wht_rate, wht_amount, expense_date, status) VALUES (?,?,?,?,?,?,?,?,?)",
                 (org1, "owner1", "Vendor Approved", "1234567890123", 10000, 0.75, 75, "2026-12-12", "approved"))
    conn.commit()
finally:
    conn.close()
r_wht = c_o1.get("/api/wht/summary?ym=2026-12", headers=h_o1)
wht_j = r_wht.get_json()
check("W2.2 WHT summary excludes rejected and includes approved 0.75%", r_wht.status_code == 200 and len(wht_j["items"]) == 1 and abs(wht_j["total_wht"] - 75.0) < 0.01, str(wht_j))

# 2.3 Cross-year leave balance clips to target year & filters by org_id
lid_cross = database.create_leave_request("mem1", "ลาพักร้อน", "2025-12-30", "2026-01-02", "ปีใหม่", org_id=org1)
if not isinstance(lid_cross, int):
    c_tmp = database._get_conn()
    lid_cross = c_tmp.execute("SELECT MAX(id) FROM leave_requests").fetchone()[0]
    c_tmp.close()
database.update_leave_status(lid_cross, "approved", "owner1")
bal_2025 = database.get_user_leave_balance("mem1", org_id=org1, year=2025)
bal_2026 = database.get_user_leave_balance("mem1", org_id=org1, year=2026)
check("W2.3 cross-year leave clipped (2 days in 2025, 2 days in 2026)", bal_2025["quotas"]["vacation"]["used"] == 2 and bal_2026["quotas"]["vacation"]["used"] == 2, f"2025={bal_2025['quotas']['vacation']['used']}, 2026={bal_2026['quotas']['vacation']['used']}")

# 2.4 Attendance debounce works on UTC+7 (created_at UTC vs now_utc)
r_ci1 = c_m1.post("/api/attendance/clock", json={"lat": 13.75, "lng": 100.5}, headers=h_m1)
r_ci2 = c_m1.post("/api/attendance/clock", json={"lat": 13.75, "lng": 100.5}, headers=h_m1)
check("W2.4 rapid double-click attendance debounced", r_ci1.status_code == 200 and r_ci2.get_json().get("debounced") is True, str(r_ci2.get_json()))

# ── WAVE 4 & 6: PEAK isolation, Export dict sources, Demotion & Ghost Approval ──
# 4.1 PEAK credentials isolated across orgs
peak_service.save_credentials("CID1", "PW1", "TOK1", org_id=1)
creds_org2 = peak_service.get_credentials(org_id=org2)
check("W4.1 PEAK org2 does not inherit org1 credentials", creds_org2["connect_id"] == "", str(creds_org2))

# 4.2 Demoting admin -> member resets admin permissions
database.update_org_member_role(org1, "subadmin1", "member")
st_demoted = database.get_user_setting("subadmin1", org_id=org1)
check("W6.1 demoted admin has can_view_financial=0 and can_manage_peak=0", not st_demoted.get("can_view_financial") and not st_demoted.get("can_manage_peak"), str(st_demoted))

# 4.3 Removed ex-member cannot approve requests (no ghost approval)
database.update_org_member_manager(org1, "mem1", "subadmin1")
req_id = OF.create_request(org1, "mem1", "เบิกค่าเดินทาง", 300)
req_obj = OF.get_request(req_id)
check("W6.2a manager can_decide before removal", OF.can_decide(org1, "subadmin1", req_obj) is True)
database.remove_org_member(org1, "subadmin1")
check("W6.2b removed ex-member CANNOT decide approval", OF.can_decide(org1, "subadmin1", req_obj) is False)

# ── WAVE 5: Frontend-Backend Wiring static checks ──
fd_js = (WEBAI / "static" / "js" / "financial-dashboard.js").read_text(encoding="utf-8")
check("W5.1 financial-dashboard.js has no undefined _ta", "||_ta||" not in fd_js)
core_js = (WEBAI / "static" / "js" / "core.js").read_text(encoding="utf-8")
check("W5.2 core.js AutoSessionLockManager requires _userAuthed === true", "window._userAuthed === true" in core_js and "document.getElementById('view-chat')" not in core_js and "chatArea" not in core_js)

print("ALL_FULL_REMEDIATION_PASSED")
"""


def test_full_system_remediation():
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env["WEBAI_DIR"] = str(WEBAI)
        env["DB_PATH"] = str(Path(tmp) / "full_rem.db")
        env["DATA_DIR"] = str(Path(tmp) / "data")
        env["VECTOR_BACKEND"] = "python"
        env["FLASK_SECRET_KEY"] = "full-remediation-secret-key"
        proc = subprocess.run(
            [sys.executable, "-c", SCRIPT],
            cwd=str(WEBAI),
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        assert proc.returncode == 0, f"Full remediation test failed:\n{out[-3500:]}"
        assert "ALL_FULL_REMEDIATION_PASSED" in out
