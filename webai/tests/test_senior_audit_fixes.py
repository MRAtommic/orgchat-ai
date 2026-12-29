# -*- coding: utf-8 -*-
"""Real behavioral regression tests for Senior Audit Remediation Plan (S-1 to S-12)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WEBAI = Path(__file__).resolve().parent.parent


def test_senior_audit_remediation_behaviors():
    script = r"""
import os, sys, json, types
from pathlib import Path
from unittest.mock import patch, MagicMock

WEBAI = Path(os.environ["WEBAI_DIR"])
sys.path.insert(0, str(WEBAI))

import database
import app_server
import rag_engine
import kb_cleanup
import browser_agent as ba_mod
import routes.auth as auth_mod
import routes.shared as shared_mod
import db.org_features as org_features

app = app_server.app
app.config["TESTING"] = True
auth_mod._limiter.enabled = False
H = {"User-Agent": "senior-audit-test"}

def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL {name}: {detail}")
        raise SystemExit(1)
    print(f"PASS {name}")

def login_client(username, password):
    c = app.test_client()
    r = c.post("/api/login", json={"username": username, "password": password}, headers=H)
    check(f"login {username}", r.status_code == 200 and r.get_json().get("ok"), str(r.get_json()))
    csrf = c.get("/api/csrf-token", headers=H).get_json()["csrf_token"]
    return c, dict(H, **{"X-CSRF-Token": csrf})

# ── Seed users & orgs via signup_create_user_and_org (also tests S-12) ──
oid_a, _ = database.signup_create_user_and_org("owner_a", "Pass12345!", "Owner A", "Alpha Corp")
check("S-12a signup_create_user_and_org sets owner_username", database.is_org_owner(oid_a, "owner_a"))
oms_a = database.get_user_setting("owner_a", org_id=oid_a)
check("S-12b signup_create_user_and_org seeds org_member_settings",
      oms_a.get("department") == "ผู้บริหาร" and bool(oms_a.get("can_view_financial")) and bool(oms_a.get("can_manage_sales")),
      str(oms_a))

# Upgrade org A plan so we can add multiple members
conn = database._get_conn()
conn.execute("UPDATE organizations SET plan='business', max_users=50 WHERE id=?", (oid_a,))
conn.commit()
conn.close()

# Create password-only victim admin with NO email (S-1 target)
database.admin_create_user("victim_admin", "Pass12345!", role="user", email=None)
database.add_org_member(oid_a, "victim_admin", role="admin", invited_by="owner_a")
# Create second non-owner admin (S-4 / S-6 target)
database.admin_create_user("sub_admin", "Pass12345!", role="user", email="sub@alpha.test")
database.add_org_member(oid_a, "sub_admin", role="admin", invited_by="owner_a")
# Create regular member with can_manage_sales=1, can_use_ai=0 (S-2 / S-7 target)
database.admin_create_user("sales_no_ai", "Pass12345!", role="user", email="sales@alpha.test")
database.add_org_member(oid_a, "sales_no_ai", role="member", invited_by="owner_a")
database.admin_update_user("sales_no_ai", org_id=oid_a, can_manage_sales=True, can_use_ai=False)

# ── S-1: Google Sign-In MUST NOT hijack existing password-only account with empty email ──
with app.test_request_context("/", headers=H):
    res_dict, err_msg, status = auth_mod._resolve_and_login_google_email("victim_admin@attacker.test", "Attacker")
check("S-1a _resolve_and_login_google_email allocates distinct username",
      err_msg is None and res_dict and res_dict.get("user") != "victim_admin" and res_dict.get("user", "").startswith("victim_admin_"),
      f"res={res_dict} err={err_msg}")
victim_st = database.get_user_setting("victim_admin")
check("S-1b victim_admin email was NOT overwritten by attacker",
      not (victim_st.get("email") or "").strip(),
      str(victim_st))

# Also verify allocated username handles repeated collision cleanly
u_same, is_bound = auth_mod._allocate_google_username("victim_admin@attacker.test")
check("S-1c bound email resolves back to attacker's own allocated account",
      is_bound and u_same == res_dict.get("user"),
      f"u_same={u_same} is_bound={is_bound}")

# ── S-2: Browser Agent blocks HTTP 302 redirect to 127.0.0.1 AND enforces can_use_ai ──
c_sales, h_sales = login_client("sales_no_ai", "Pass12345!")
r_ba = c_sales.post("/api/browser-agent/execute", json={"task": "https://example.com"}, headers=h_sales)
check("S-2a /api/browser-agent/execute blocks can_use_ai=0 with 403", r_ba.status_code == 403, f"{r_ba.status_code} {r_ba.get_json()}")

fake_resp = MagicMock()
fake_resp.status_code = 302
fake_resp.is_redirect = True
fake_resp.is_permanent_redirect = False
fake_resp.headers = {"Location": "http://127.0.0.1:5005/health"}
with patch.object(ba_mod, "is_safe_url", side_effect=lambda u: (True, "Safe") if "public.example" in u else (False, "blocked loopback")), \
     patch.object(ba_mod.requests, "get", return_value=fake_resp):
    out_ba = ba_mod.browser_agent._browse_page_requests_fallback("https://public.example/redirect")
check("S-2b _browse_page_requests_fallback blocks 302 -> 127.0.0.1",
      not out_ba.get("ok") and "Security Block" in (out_ba.get("error") or ""),
      str(out_ba))

# ── S-3: kb_cleanup.cleanup() preserves live Wiki chunks and prunes deleted Wiki chunks ──
database.create_wiki_page("คู่มือสวัสดิการ", "สิทธิ์เบิกค่าทันตกรรม 5000 บาท", None, "owner_a", org_id=oid_a)
database.create_wiki_page("หน้าชั่วคราว", "เนื้อหาชั่วคราวที่จะถูกลบ", None, "owner_a", org_id=oid_a)
rag_engine.ingest_text("สิทธิ์เบิกค่าทันตกรรม 5000 บาท", source_name="Wiki: คู่มือสวัสดิการ", org_id=oid_a)
rag_engine.ingest_text("เนื้อหาชั่วคราวที่จะถูกลบ", source_name="Wiki: หน้าชั่วคราว", org_id=oid_a)
# Also add a real KB file on disk so valid_fids is non-empty (matches production scenario!)
p_doc = rag_engine.UPLOAD_DIR / "real_doc.txt"
p_doc.write_text("เอกสารทั่วไปของบริษัท", encoding="utf-8")
rag_engine._save_meta({
    "FID_REAL_1": {"name": "real_doc.txt", "path": str(p_doc), "type": "txt", "status": "ready", "organization_id": oid_a, "category_id": None, "chunks": 1}
})
rag_engine._get_kb().add_chunks(["เอกสารทั่วไปของบริษัท"], source_name="real_doc.txt", file_id="FID_REAL_1", metadatas=[{"organization_id": oid_a, "category_id": ""}])

kb_cleanup.cleanup()
all_after_1 = rag_engine._get_kb().collection.get(include=["metadatas"])
sources_after_1 = {m.get("source") for m in (all_after_1.get("metadatas") or [])}
check("S-3a kb_cleanup preserves live Wiki chunks on restart",
      "Wiki: คู่มือสวัสดิการ" in sources_after_1 and "Wiki: หน้าชั่วคราว" in sources_after_1 and "real_doc.txt" in sources_after_1,
      str(sources_after_1))

# Now delete one Wiki page directly in DB (simulating orphaned wiki chunk) and run cleanup
conn = database._get_conn()
conn.execute("DELETE FROM wiki_pages WHERE title = ? AND organization_id = ?", ("หน้าชั่วคราว", oid_a))
conn.commit()
conn.close()
kb_cleanup.cleanup()
all_after_2 = rag_engine._get_kb().collection.get(include=["metadatas"])
sources_after_2 = {m.get("source") for m in (all_after_2.get("metadatas") or [])}
check("S-3b kb_cleanup prunes deleted Wiki page chunk while keeping live Wiki",
      "Wiki: คู่มือสวัสดิการ" in sources_after_2 and "Wiki: หน้าชั่วคราว" not in sources_after_2,
      str(sources_after_2))

# ── S-4: Non-owner Admin CANNOT offboard another Admin ──
c_sub, h_sub = login_client("sub_admin", "Pass12345!")
r_off = c_sub.post("/api/org/members/victim_admin/offboard", json={"remove_from_org": True}, headers=h_sub)
check("S-4a non-owner admin offboarding another admin returns 403", r_off.status_code == 403, f"{r_off.status_code} {r_off.get_json()}")
check("S-4b target admin still active and in org",
      database.is_org_member(oid_a, "victim_admin") and bool(database.get_user_setting("victim_admin").get("is_active", 1)))

# ── S-5: Email invite /api/org/join-via-invite applies pre-configured permissions_json ──
c_own, h_own = login_client("owner_a", "Pass12345!")
r_inv = c_own.post("/api/org/invite-email", json={
    "email": "newbie@alpha.test",
    "role": "member",
    "permissions": {"can_manage_sales": True, "can_view_kb": False, "can_edit_kb": False, "can_delete_kb": False},
}, headers=h_own)
check("S-5a invite-email succeeds", r_inv.status_code == 200 and r_inv.get_json().get("ok"), str(r_inv.get_json()))
tok = auth_mod._make_invite_token("newbie@alpha.test", oid_a)
c_new = app.test_client()
r_join = c_new.post("/api/org/join-via-invite", json={
    "token": tok,
    "email": "newbie@alpha.test",
    "org_id": oid_a,
    "username": "newbie_em",
    "password": "StrongPassword123!",
    "confirm_password": "StrongPassword123!",
    "display_name": "Newbie Email",
}, headers=H)
check("S-5b join-via-invite succeeds", r_join.status_code == 200 and r_join.get_json().get("ok"), str(r_join.get_json()))
st_new = database.get_user_setting("newbie_em", org_id=oid_a)
check("S-5c email-invited user gets exact preset permissions (sales=1, kb=0)",
      bool(st_new.get("can_manage_sales")) and not bool(st_new.get("can_view_kb")) and not bool(st_new.get("can_edit_kb")) and not bool(st_new.get("can_delete_kb")),
      str(st_new))

# ── S-6: Revoking can_view_financial / can_view_kb from non-owner Admin is strictly enforced ──
database.admin_update_user("sub_admin", org_id=oid_a, can_manage_leave=False, can_view_financial=False, can_view_kb=False)
req_id = org_features.create_request(oid_a, "sales_no_ai", "ค่าเดินทาง", amount=300)
r_dec = c_sub.post(f"/api/org/approvals/{req_id}/decide", json={"decision": "approve"}, headers=h_sub)
check("S-6a non-owner admin with can_view_financial=0 cannot decide expense approval", r_dec.status_code == 403, f"{r_dec.status_code} {r_dec.get_json()}")

cat_sec = database.add_category("ลับมาก", "secret", "owner_a", "restricted", org_id=oid_a)
database.update_category_settings(cat_sec, "restricted", ["owner_a"])
f_sub = shared_mod.get_rag_filter("sub_admin", org_id=oid_a)
check("S-6b non-owner admin with can_view_kb=0 does NOT bypass restricted folder in get_rag_filter",
      f_sub != {"organization_id": oid_a} and str(cat_sec) not in json.dumps(f_sub),
      str(f_sub))

# ── S-7: Partial PUT quotation preserves items/totals & /status enforces Audit Lock ──
r_q = c_sales.post("/api/quotations", json={
    "customer_name": "Acme Co",
    "items": [{"name": "Service A", "qty": 2, "price": 5000}],
    "vat_rate": 7,
}, headers=h_sales)
check("S-7a create quotation", r_q.status_code == 200 and r_q.get_json().get("ok"), str(r_q.get_json()))
qid = r_q.get_json()["id"]
r_put = c_sales.put(f"/api/quotations/{qid}", json={"notes": "Updated note only"}, headers=h_sales)
check("S-7b partial PUT succeeds", r_put.status_code == 200, str(r_put.get_json()))
q_after = database.quotation_get(qid, oid_a)
check("S-7c partial PUT preserved items and total (10700.0)",
      len(q_after["items"]) == 1 and abs(float(q_after["total"]) - 10700.0) < 0.01 and q_after["notes"] == "Updated note only",
      str(q_after))

r_paid = c_sales.post(f"/api/quotations/{qid}/status", json={"status": "paid"}, headers=h_sales)
check("S-7d mark quotation paid", r_paid.status_code == 200)
r_unlock = c_sales.post(f"/api/quotations/{qid}/status", json={"status": "draft"}, headers=h_sales)
check("S-7e non-owner cannot revert paid -> draft (409)", r_unlock.status_code == 409, f"{r_unlock.status_code} {r_unlock.get_json()}")
r_unlock_own = c_own.post(f"/api/quotations/{qid}/status", json={"status": "draft"}, headers=h_own)
check("S-7f org owner can explicitly unlock paid -> draft (200)", r_unlock_own.status_code == 200, f"{r_unlock_own.status_code} {r_unlock_own.get_json()}")

# ── S-8: Stripe polling and webhook share cs_fulfilled:{sid} claim key (fulfilled once) ──
oid_free, _ = database.create_organization("Free Org", "owner_a")
conn = database._get_conn()
conn.execute("UPDATE organizations SET plan='free' WHERE id=?", (oid_free,))
conn.commit()
conn.close()
c_own.post(f"/api/org/switch/{oid_free}", headers=h_own)
fake_cs = MagicMock()
fake_cs.payment_status = "paid"
fake_cs.status = "complete"
fake_cs.to_dict.return_value = {"id": "cs_test_shared_99", "metadata": {"org_id": str(oid_free), "plan": "pro", "days": "30", "payment_type": "promptpay"}}
fake_cs.get.side_effect = lambda k, d=None: {"created": 0, "customer": "cus_1", "subscription": None}.get(k, d)
set_plan_calls = []
import billing as billing_mod
orig_set_plan = billing_mod.set_org_plan
def _track_set_plan(*a, **kw):
    set_plan_calls.append(a)
    return orig_set_plan(*a, **kw)

with patch("payment.is_configured", return_value=True), \
     patch("stripe.checkout.Session.retrieve", return_value=fake_cs), \
     patch("billing.set_org_plan", side_effect=_track_set_plan):
    r_poll = c_own.get("/api/billing/status?sid=cs_test_shared_99", headers=h_own)
    check("S-8a polling upgrades org once", r_poll.status_code == 200 and len(set_plan_calls) == 1, f"calls={len(set_plan_calls)}")
    # Now simulate Stripe webhook arriving for the SAME checkout session id with a brand new event.id
    fake_event = {
        "id": "evt_new_webhook_99",
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": "cs_test_shared_99",
            "customer": "cus_1",
            "subscription": None,
            "metadata": {"org_id": str(oid_free), "plan": "pro", "days": "30", "payment_type": "promptpay"},
        }},
    }
    class _Evt(dict):
        id = "evt_new_webhook_99"
    with patch("stripe.Webhook.construct_event", return_value=_Evt(fake_event)), \
         patch.dict(os.environ, {"STRIPE_WEBHOOK_SECRET": "whsec_test"}):
        r_wh = app.test_client().post("/api/billing/webhook", data=b"{}", headers={"Stripe-Signature": "t=1,v1=sig"})
    check("S-8b webhook skips already-fulfilled session (no double set_org_plan)",
          r_wh.status_code == 200 and len(set_plan_calls) == 1,
          f"wh={r_wh.status_code} calls={len(set_plan_calls)}")

# ── S-10: SuperAdmin DB Explorer handles invalid offset gracefully (no 500) ──
database.admin_update_user("owner_a", role="superadmin")
c_sa, h_sa = login_client("owner_a", "Pass12345!")
r_db = c_sa.get("/api/superadmin/db/table/organizations?offset=notanumber", headers=h_sa)
check("S-10 DB Explorer handles invalid offset without 500", r_db.status_code == 200 and r_db.get_json().get("ok"), str(r_db.get_json()))

# ── S-11: Document compare returns 503 JSON on StreamTruncatedError ──
import ai_providers
class _TruncProvider:
    def chat_stream(self, *a, **kw):
        yield "ส่วนแรก"
        raise ai_providers.StreamTruncatedError("mid-stream drop")

with patch.object(rag_engine, "get_file_content", return_value="เนื้อหาเอกสารทดสอบ"), \
     patch.object(rag_engine, "list_files", return_value=[
         {"file_id": "F1", "organization_id": oid_free, "category_id": None},
         {"file_id": "F2", "organization_id": oid_free, "category_id": None},
     ]), \
     patch.object(ai_providers, "get_provider", return_value=_TruncProvider()):
    r_cmp = c_sa.post("/api/kb/compare", json={"file1_id": "F1", "file2_id": "F2"}, headers=h_sa)
check("S-11 /api/kb/compare catches StreamTruncatedError cleanly (503)",
      r_cmp.status_code == 503 and r_cmp.get_json().get("truncated") is True,
      f"{r_cmp.status_code} {r_cmp.get_json()}")

print("ALL_SENIOR_AUDIT_TESTS_PASSED")
"""
    with tempfile.TemporaryDirectory(prefix="orgchat_tests_senior_") as tmp:
        env = os.environ.copy()
        env["WEBAI_DIR"] = str(WEBAI)
        env["DB_PATH"] = os.path.join(tmp, "orgchat_tests_senior.db")
        env["DATA_DIR"] = tmp
        env["ORGCHAT_SKIP_BG"] = "1"
        env["VECTOR_BACKEND"] = "python"
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        res = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(WEBAI),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
