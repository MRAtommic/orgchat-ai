# -*- coding: utf-8 -*-
"""Regression tests covering all 11 bugs caught in the 0aaaae2..60c037b audit."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WEBAI = Path(__file__).resolve().parent.parent


def test_all_11_regression_fixes():
    script = r"""
import os, sys, time, json, types
from pathlib import Path

WEBAI = Path(os.environ["WEBAI_DIR"])
sys.path.insert(0, str(WEBAI))

import database
import rag_engine
import app_server
import routes.auth as auth_mod
import routes.admin as admin_mod
import billing

def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL {name}: {detail}")
        raise SystemExit(1)
    print(f"PASS {name}")

app = app_server.app
app.config["TESTING"] = True
PW = "RegFixPass123!"
H = {"Origin": "http://localhost"}

def login(u):
    c = app.test_client()
    r = c.post("/api/login", json={"username": u, "password": PW}, headers=H)
    assert r.status_code == 200, r.get_data(as_text=True)
    csrf = c.get("/api/csrf-token", headers=H).get_json()["csrf_token"]
    return c, dict(H, **{"X-CSRF-Token": csrf})

# Setup 2 orgs
database.admin_create_user("rf_owner1", PW, role="user", email="rf1@test.com")
oid1, _ = database.create_organization("RF Org 1", "rf_owner1")
database.admin_create_user("rf_owner2", PW, role="user", email="rf2@test.com")
oid2, _ = database.create_organization("RF Org 2", "rf_owner2")

# ── Fix 1: Stripe checkout polling calls stripe_try_claim_event (1 arg, bool) ──
claimed_1 = database.stripe_try_claim_event("poll_sid:cs_test_123")
claimed_2 = database.stripe_try_claim_event("poll_sid:cs_test_123")
check("1a. stripe_try_claim_event returns True once then False", claimed_1 is True and claimed_2 is False)
admin_src = (WEBAI / "routes" / "admin.py").read_text(encoding="utf-8")
check("1b. admin.py uses stripe_try_claim_event instead of 2-arg stripe_mark_event_processed",
      "database.stripe_try_claim_event(_claim_key)" in admin_src
      and 'stripe_mark_event_processed(_claim_key, "checkout.session.poll")' not in admin_src)

# Functional test for /api/billing/status?session_id=...
class _FakeCS:
    payment_status = "paid"
    status = "complete"
    def __init__(self, org_id, plan="pro"):
        self._d = {"metadata": {"plan": plan, "org_id": str(org_id), "days": "30"}, "customer": "cus_rf1", "created": int(time.time())}
    def to_dict(self): return self._d
    def get(self, k, default=None): return self._d.get(k, default)

fake_stripe = types.SimpleNamespace(
    api_key="sk_test_fake",
    checkout=types.SimpleNamespace(Session=types.SimpleNamespace(retrieve=lambda sid, api_key=None: _FakeCS(oid1, "pro")))
)
sys.modules["stripe"] = fake_stripe
import payment as _pay_mod
orig_is_cfg = _pay_mod.is_configured
_pay_mod.is_configured = lambda: True
orig_secret = os.environ.get("STRIPE_SECRET_KEY")
os.environ["STRIPE_SECRET_KEY"] = "sk_test_fake"
try:
    c1, h1 = login("rf_owner1")
    r_poll = c1.get("/api/billing/status?sid=cs_live_poll_001", headers=h1)
    check("1c. billing poll upgrades org plan via stripe_try_claim_event",
          r_poll.status_code == 200 and billing.get_effective_plan(oid1) == "pro",
          f"status={r_poll.status_code} plan={billing.get_effective_plan(oid1)} body={r_poll.get_data(as_text=True)[:300]}")
    check("1d. billing poll claim recorded", database.stripe_is_event_processed("cs_fulfilled:cs_live_poll_001"))
finally:
    _pay_mod.is_configured = orig_is_cfg
    if orig_secret is None:
        os.environ.pop("STRIPE_SECRET_KEY", None)
    else:
        os.environ["STRIPE_SECRET_KEY"] = orig_secret

# 1e. billing poll releases claim if set_org_plan raises before upgrading
database.admin_create_user("rf_owner3", PW, role="user", email="rf3@test.com")
oid3, _ = database.create_organization("RF Org 3", "rf_owner3")
orig_set_plan = billing.set_org_plan
def _boom_plan(*a, **k):
    raise RuntimeError("transient db error")
billing.set_org_plan = _boom_plan
_pay_mod.is_configured = lambda: True
os.environ["STRIPE_SECRET_KEY"] = "sk_test_fake"
fake_stripe.checkout.Session.retrieve = lambda sid, api_key=None: _FakeCS(oid3, "pro")
try:
    c3, h3 = login("rf_owner3")
    c3.get("/api/billing/status?sid=cs_live_poll_fail_001", headers=h3)
    check("1e. billing poll releases claim when set_org_plan fails",
          not database.stripe_is_event_processed("cs_fulfilled:cs_live_poll_fail_001"))
finally:
    billing.set_org_plan = orig_set_plan
    _pay_mod.is_configured = orig_is_cfg
    if orig_secret is None:
        os.environ.pop("STRIPE_SECRET_KEY", None)
    else:
        os.environ["STRIPE_SECRET_KEY"] = orig_secret

# ── Fix 2: superadmin.html openEditRowModal / submitEditRow no rowEscaped ref ──
sa_html = (WEBAI / "templates" / "superadmin.html").read_text(encoding="utf-8")
check("2a. superadmin.html has no undefined rowEscaped reference", "rowEscaped" not in sa_html)
check("2b. superadmin.html stores _editingDbRow and escHtml(val)", "window._editingDbRow = row;" in sa_html and 'value="${escHtml(val)}"' in sa_html)

# ── Fix 3: delete_by_source accepts org_id and deletes only target org chunks ──
kb = rag_engine._get_kb()
kb.add_chunks(["secret wiki org1"], source_name="Wiki: SharedTitle", file_id="wiki_test_1", metadatas=[{"source": "Wiki: SharedTitle", "organization_id": oid1, "type": "wiki"}])
kb.add_chunks(["secret wiki org2"], source_name="Wiki: SharedTitle", file_id="wiki_test_2", metadatas=[{"source": "Wiki: SharedTitle", "organization_id": oid2, "type": "wiki"}])
kb.delete_by_source("Wiki: SharedTitle", org_id=oid1)
rem_1 = kb.collection.get(where={"$and": [{"source": "Wiki: SharedTitle"}, {"organization_id": oid1}]}).get("ids", [])
rem_2 = kb.collection.get(where={"$and": [{"source": "Wiki: SharedTitle"}, {"organization_id": oid2}]}).get("ids", [])
check("3a. delete_by_source removes org1 chunks only", len(rem_1) == 0 and len(rem_2) == 1, f"rem_1={rem_1}, rem_2={rem_2}")
social_src = (WEBAI / "routes" / "social.py").read_text(encoding="utf-8")
check("3b. social.py no longer swallows TypeError on delete_by_source", "except TypeError:\n            pass" not in social_src)

# 3c. ingest_text scopes file_id/chunk IDs by org_id so same-title wikis never overwrite across orgs
rag_engine.ingest_text("Org 1 handbook content", source_name="Wiki: SameHandbook", org_id=oid1)
rag_engine.ingest_text("Org 2 handbook content", source_name="Wiki: SameHandbook", org_id=oid2)
same_1 = kb.collection.get(where={"$and": [{"source": "Wiki: SameHandbook"}, {"organization_id": oid1}]}).get("ids", [])
same_2 = kb.collection.get(where={"$and": [{"source": "Wiki: SameHandbook"}, {"organization_id": oid2}]}).get("ids", [])
check("3c. ingest_text same-title wiki keeps both orgs' chunks", len(same_1) == 1 and len(same_2) == 1 and same_1[0] != same_2[0], f"same_1={same_1}, same_2={same_2}")

# ── Fix 4: 2FA challenge unified for Google Login, LINE Callback & /login?require_2fa=1 ──
import pyotp
secret_2fa = pyotp.random_base32()
conn = database._get_conn()
conn.execute("UPDATE user_settings SET totp_enabled=1, totp_type='authenticator', totp_secret=? WHERE username=?", (secret_2fa, "rf_owner1"))
conn.commit()
conn.close()

# Fake Google verify_oauth2_token
orig_google_avail = auth_mod.GOOGLE_AUTH_AVAILABLE
orig_google_cid = os.environ.get("GOOGLE_CLIENT_ID")
orig_verify = getattr(auth_mod, "id_token", None)
auth_mod.GOOGLE_AUTH_AVAILABLE = True
os.environ["GOOGLE_CLIENT_ID"] = "fake-client-id.apps.googleusercontent.com"
class _FakeIdToken:
    @staticmethod
    def verify_oauth2_token(token, req, cid, **kwargs):
        return {"email": "rf1@test.com", "email_verified": True, "name": "RF1"}
auth_mod.id_token = _FakeIdToken
auth_mod.google_requests = types.SimpleNamespace(Request=lambda: None)
try:
    cg = app.test_client()
    rg = cg.post("/api/login/google", json={"credential": "fake-jwt"}, headers=H)
    dg = rg.get_json()
    check("4a. Google login with 2FA returns pre_auth_token", rg.status_code == 200 and dg.get("require_2fa") is True and bool(dg.get("pre_auth_token")), str(dg))
    # Also /login?require_2fa=1 renders window._pending2FA with that token (no URL leak!)
    r_login = cg.get("/login?require_2fa=1", headers=H)
    html_login = r_login.get_data(as_text=True)
    check("4b. /login?require_2fa=1 embeds pending_2fa_challenge in page",
          r_login.status_code == 200 and dg["pre_auth_token"] in html_login and "window._pending2FA =" in html_login)
    # Completing /api/2fa/verify with the token actually logs user in
    code = pyotp.TOTP(secret_2fa).now()
    rv = cg.post("/api/2fa/verify", json={"pre_auth_token": dg["pre_auth_token"], "code": code}, headers=H)
    dv = rv.get_json()
    check("4c. /api/2fa/verify accepts pre_auth_token from Google 2FA", rv.status_code == 200 and dv.get("ok") is True and dv.get("user") == "rf_owner1", str(dv))
finally:
    auth_mod.GOOGLE_AUTH_AVAILABLE = orig_google_avail
    if orig_google_cid is None:
        os.environ.pop("GOOGLE_CLIENT_ID", None)
    else:
        os.environ["GOOGLE_CLIENT_ID"] = orig_google_cid
    if orig_verify is not None:
        auth_mod.id_token = orig_verify

# Check LINE routes no longer write unused pending_2fa_user
auth_src = (WEBAI / "routes" / "auth.py").read_text(encoding="utf-8")
check("4d. auth.py uses _issue_2fa_challenge (no orphan pending_2fa_user)", "pending_2fa_user" not in auth_src and auth_src.count("_issue_2fa_challenge(") >= 4)
chat_js = (WEBAI / "static" / "js" / "chat.js").read_text(encoding="utf-8")
check("4e. chat.js Google login checks require_2fa and resumes _pending2FA", "if (data.requires_2fa || data.require_2fa)" in chat_js and "window._pending2FA" in chat_js)

# ── Fix 5: line-oa.js uses valid pane key 'broadcast' ──
line_js = (WEBAI / "static" / "js" / "line-oa.js").read_text(encoding="utf-8")
check("5. line-oa.js calls switchLineSubTab('broadcast')", "switchLineSubTab('broadcast')" in line_js and "switchLineSubTab('send')" not in line_js)

# ── Fix 6: core.js AutoSessionLockManager does not lock login screen ──
core_js = (WEBAI / "static" / "js" / "core.js").read_text(encoding="utf-8")
check("6. core.js requires window._userAuthed === true and hidden loginOverlay",
      "window._userAuthed === true" in core_js and "document.getElementById('view-chat')" not in core_js)

# ── Fix 7: wht_summary and wht_pdf tolerate malformed expense_date ──
conn = database._get_conn()
conn.execute("INSERT INTO expense_claims (org_id, username, amount, wht_amount, expense_date, status, vendor_name, description) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
             (oid2, "rf_owner2", 1000, 30, "12/xx/2026", "approved", "BadDateVendor", "bad"))
conn.execute("INSERT INTO expense_claims (org_id, username, amount, wht_amount, expense_date, status, vendor_name, description) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
             (oid2, "rf_owner2", 2000, 60, "05/12/2569", "approved", "ThaiBEVendor", "ok"))
conn.commit()
conn.close()
c2, h2 = login("rf_owner2")
rw = c2.get("/api/wht/summary?month=2026-12", headers=h2)
dw = rw.get_json()
check("7a. wht_summary skips malformed date and matches Thai BE date",
      rw.status_code == 200 and dw.get("ok") is True and len(dw.get("items", [])) == 1 and dw["items"][0]["vendor_name"] == "ThaiBEVendor", str(dw))
rwp = c2.post("/api/wht/pdf", json={"year_month": "2026-12"}, headers=h2)
check("7b. wht_pdf returns 200 PDF despite malformed row", rwp.status_code == 200 and rwp.mimetype == "application/pdf", f"status={rwp.status_code} mime={rwp.mimetype}")

# ── Fix 8: superadmin_delete_org cleans org_invite_tokens & org_announcements ──
database.admin_create_user("rf_del_owner", PW, role="user", email="rfd@test.com")
oid_del, _ = database.create_organization("RF Del Org", "rf_del_owner")
conn = database._get_conn()
conn.execute("INSERT INTO org_invite_tokens (organization_id, token, created_by, role) VALUES (?, ?, ?, ?)",
             (oid_del, "tok_del_check_1", "rf_del_owner", "member"))
conn.execute("INSERT INTO org_announcements (organization_id, title, content, created_by) VALUES (?, ?, ?, ?)",
             (oid_del, "DelTitle", "DelContent", "rf_del_owner"))
conn.commit()
conn.close()
check("8a. superadmin_delete_org returns True", database.superadmin_delete_org(oid_del) is True)
conn = database._get_conn()
cnt_inv = conn.execute("SELECT COUNT(*) FROM org_invite_tokens WHERE organization_id=?", (oid_del,)).fetchone()[0]
cnt_ann = conn.execute("SELECT COUNT(*) FROM org_announcements WHERE organization_id=?", (oid_del,)).fetchone()[0]
conn.close()
check("8b. invite tokens and announcements deleted with org", cnt_inv == 0 and cnt_ann == 0, f"inv={cnt_inv}, ann={cnt_ann}")

# ── Fix 9: quotation_update recalculates totals server-side ──
qid = database.quotation_create(oid2, {
    "customer_name": "Cust",
    "items": [{"name": "Item A", "qty": 2, "price": 100}],
    "discount": 0, "vat_rate": 7, "wht_rate": 0,
})
updated = database.quotation_update(qid, oid2, {
    "customer_name": "Cust",
    "items": [{"name": "Item A", "qty": 2, "price": 100}],
    "subtotal": 1, "discount": 0, "vat_rate": 7, "vat_amount": 0, "wht_rate": 0, "wht_amount": 0, "total": 1,
})
q_after = database.quotation_get(qid, oid2)
check("9. quotation_update ignores tampered client totals",
      updated is True and q_after["subtotal"] == 200.0 and q_after["vat_amount"] == 14.0 and q_after["total"] == 214.0,
      str(q_after))

# ── Fix 10: /line/link_magic server-renders csrf_token in hidden input ──
database.line_link_create("magic_tok_rf1", "U_MAGIC_RF1")
r_magic = app.test_client().get("/line/link_magic?token=magic_tok_rf1")
html_magic = r_magic.get_data(as_text=True)
import re as _re
m_tok = _re.search(r'id="csrfTokenInput"\s+value="([^"]+)"', html_magic)
check("10a. /line/link_magic renders non-empty server-side csrf_token", r_magic.status_code == 200 and m_tok and len(m_tok.group(1)) >= 16, f"match={m_tok}")
ll_tpl = (WEBAI / "templates" / "line_link.html").read_text(encoding="utf-8")
check("10b. line_link.html force-refreshes CSRF token for Google button", "_getLineLinkCsrf(true)" in ll_tpl)

# ── Fix 11: plans-modal.js never silently hijacks PromptPay error into Stripe Portal ──
pm_js = (WEBAI / "static" / "js" / "plans-modal.js").read_text(encoding="utf-8")
check("11. plans-modal.js shows explicit portal button instead of auto-redirect",
      "location.href = (await apiSend('/api/b/p', 'POST')).url;" in pm_js
      and pm_js.count("location.href = (await apiSend('/api/b/p', 'POST')).url;") == 1
      and "จัดการแพ็กเกจเดิม" in pm_js)

print("ALL_11_REGRESSIONS_PASSED")
"""
    with tempfile.TemporaryDirectory(prefix="orgchat_tests_") as tmp:
        env = dict(os.environ)
        env["WEBAI_DIR"] = str(WEBAI)
        env["DB_PATH"] = str(Path(tmp) / "reg11.db")
        env["DATA_DIR"] = str(Path(tmp) / "data")
        env["VECTOR_BACKEND"] = "python"
        env["FLASK_SECRET_KEY"] = "reg11-secret-key"
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(WEBAI),
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        assert proc.returncode == 0, (
            f"Regression fixes 11 test failed:\nSTDOUT:\n{(proc.stdout or '')[-3000:]}\nSTDERR:\n{(proc.stderr or '')[-2000:]}"
        )
        assert "ALL_11_REGRESSIONS_PASSED" in out
