# -*- coding: utf-8 -*-
"""Regression tests for Wave 7 fixes and 6110cc8 regression fixes."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WEBAI = Path(__file__).resolve().parent.parent


def test_wave7_units_and_routes():
    script = r"""
import os, sys, tempfile
from pathlib import Path

WEBAI = Path(os.environ["WEBAI_DIR"])
sys.path.insert(0, str(WEBAI))

import chart_generator
import rag_query
import tts_engine
import payment_voucher_service
import wiki_manager
import notification_db
import line_approvals
import app_server
import database

def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL {name}: {detail}")
        raise SystemExit(1)
    print(f"PASS {name}")

# 1. chart_generator pieslice fix + bad input resilience
chart_out = Path(os.environ["DATA_DIR"]) / "charts"
fn = chart_generator.generate_monthly_expense_chart({"อาหาร": 1500, "เดินทาง": 800, "bad": "abc"}, output_dir=str(chart_out))
p_chart = chart_out / fn
check("1. chart_generator renders without TypeError", p_chart.exists() and p_chart.stat().st_size > 100)

# 2. rag_query preserves Thai current question even when expanded exceeds max_len
long_hist = [{"role": "user", "content": "ก" * 260}]
q_now = "น้ำพุแมวราคาเท่าไรครับ"
exp = rag_query.build_search_query(q_now, long_hist, max_len=300)
check("2. rag_query keeps current Thai question", q_now in exp and len(exp) <= 300, f"len={len(exp)} exp={exp}")

# 3. tts_engine allowlist + lock present
check("3. tts_engine has cache lock", hasattr(tts_engine, "_CACHE_LOCK"))

# 4. payment_voucher_service handles comma amounts, unique hex suffix & gross calc
pv_path, pv_name = payment_voucher_service.generate_batch_payment_voucher_pdf(
    [{"date": "2026-12-28", "merchant": "Test", "details": "Item", "net_amount": "1,040.00", "vat_amount": "70.00", "wht_amount": "30.00"}],
    org_name="OrgTest",
)
check("4a. payment_voucher comma parse & random token filename", Path(pv_path).exists() and pv_name.count("_") >= 4, pv_name)
try:
    Path(pv_path).unlink()
except OSError:
    pass

# 5. wiki_manager handles None safely and produces unique on-disk filename
wp, wdl, werr = wiki_manager.export_page_to_file(1, None, None, None, None, "txt")
check("5. wiki_manager handles None & adds random token", wp and werr is None and Path(wp).exists() and wdl == "wiki_page_1.txt" and Path(wp).name != wdl, f"wp={wp}, wdl={wdl}")
try:
    Path(wp).unlink()
except OSError:
    pass

# 6. notification_db never broadcasts globally when org_id is missing
res_n = notification_db.notify_org_members_except(None, "alice", "test", "T", "M")
check("6. notify_org_members_except returns False on missing org_id", res_n is False)

# 7. line_approvals rejects unknown action strings
msg_unk = line_approvals.handle_decision("bogus_action", 999, "U_TEST", lambda u, t: None)
check("7. line_approvals rejects invalid action", "คำสั่งไม่ถูกต้อง" in msg_unk, msg_unk)

# 8. Celery upload task imports _process_pending_uploads_inner from routes.line_webhook
task_src = (WEBAI / "tasks" / "upload_tasks.py").read_text(encoding="utf-8")
check("8. upload_tasks imports from routes.line_webhook", "from routes.line_webhook import _process_pending_uploads_inner" in task_src)

# 9. kb_cleanup uses _get_kb()
kbc_src = (WEBAI / "kb_cleanup.py").read_text(encoding="utf-8")
check("9. kb_cleanup uses rag_engine._get_kb()", "rag_engine._kb" not in kbc_src and "rag_engine._get_kb()" in kbc_src)

# 10. Templates: line_link.html uses /api/line/login-init + csrf_token; join_org.html handles require_2fa
ll_html = (WEBAI / "templates" / "line_link.html").read_text(encoding="utf-8")
check("10a. line_link uses /api/line/login-init", "/api/line/login-init" in ll_html and "/login/line" not in ll_html)
check("10b. line_link includes csrf_token", "csrfTokenInput" in ll_html and "X-CSRF-Token" in ll_html)
jo_html = (WEBAI / "templates" / "join_org.html").read_text(encoding="utf-8")
check("10c. join_org handles require_2fa", "require_2fa" in jo_html)

# 11. Routes & permissions: broadcast-history allows can_broadcast_line; /api/org/logs blocks plain member; purpose_custom saved
app = app_server.app
app.config["TESTING"] = True
PW = "Wave7Pass123!"
H = {"Origin": "http://localhost"}

def login(u):
    c = app.test_client()
    r = c.post("/api/login", json={"username": u, "password": PW}, headers=H)
    assert r.status_code == 200, r.get_data(as_text=True)
    csrf = c.get("/api/csrf-token", headers=H).get_json()["csrf_token"]
    return c, dict(H, **{"X-CSRF-Token": csrf})

database.admin_create_user("w7owner", PW, role="user", email="w7o@test.com")
oid, _ = database.create_organization("Wave7 Org", "w7owner")
database.admin_create_user("w7broad", PW, role="user", email="w7b@test.com")
database.add_org_member(oid, "w7broad", "member", "w7owner")
database.admin_create_user("w7mem", PW, role="user", email="w7m@test.com")
database.add_org_member(oid, "w7mem", "member", "w7owner")
conn = database._get_conn()
try:
    conn.execute("INSERT OR REPLACE INTO org_member_settings (organization_id, username, can_broadcast_line) VALUES (?, ?, 1)", (oid, "w7broad"))
    conn.commit()
finally:
    conn.close()

cb, hb = login("w7broad")
cm, hm = login("w7mem")
check("11a. broadcast-history allows can_broadcast_line member", cb.get("/api/admin/line/broadcast-history", headers=hb).status_code == 200)
check("11b. broadcast-history blocks plain member", cm.get("/api/admin/line/broadcast-history", headers=hm).status_code == 403)
check("11c. /api/org/logs blocks plain member", cm.get("/api/org/logs", headers=hm).status_code == 403)

# 12. salary_certificates preserves purpose_custom
cert = database.salary_cert_create(oid, {"employee_name": "Somchai", "purpose": "custom", "purpose_custom": "ยื่นสมัครทุนการศึกษา", "base_salary": 30000})
check("12. salary_cert preserves purpose_custom", cert.get("purpose_custom") == "ยื่นสมัครทุนการศึกษา", str(cert))

print("ALL_WAVE7_PASSED")
"""
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        env["WEBAI_DIR"] = str(WEBAI)
        env["DB_PATH"] = str(Path(tmp) / "wave7.db")
        env["DATA_DIR"] = str(Path(tmp) / "data")
        env["VECTOR_BACKEND"] = "python"
        env["FLASK_SECRET_KEY"] = "wave7-secret-key"
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(WEBAI),
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        assert proc.returncode == 0, f"Wave 7 test failed:\nSTDOUT:\n{(proc.stdout or '')[-2500:]}\nSTDERR:\n{(proc.stderr or '')[-1500:]}"
        assert "ALL_WAVE7_PASSED" in out
