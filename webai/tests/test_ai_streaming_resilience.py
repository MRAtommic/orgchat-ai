# -*- coding: utf-8 -*-
"""Regression tests for Live QA Remediation Plan (Waves 1 & 2)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WEBAI = Path(__file__).resolve().parent.parent


def test_ai_streaming_resilience_and_qa_fixes():
    script = r"""
import os, sys, json, time, types
from pathlib import Path
from unittest.mock import patch

WEBAI = Path(os.environ["WEBAI_DIR"])
sys.path.insert(0, str(WEBAI))

import ai_providers
import app_server
import database
import routes.chat as chat_mod

def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL {name}: {detail}")
        raise SystemExit(1)
    print(f"PASS {name}")

# 1. Gemini mid-stream 503 raises StreamTruncatedError (no duplicate retry)
class _FakeChunk:
    def __init__(self, t): self.text = t

def _fake_stream_mid_fail(model, contents, config):
    yield _FakeChunk("ส่วนแรกของคำตอบ")
    raise RuntimeError("503 UNAVAILABLE high demand")

fake_models = types.SimpleNamespace(generate_content_stream=_fake_stream_mid_fail)
fake_client = types.SimpleNamespace(models=fake_models)
gp = ai_providers.GeminiProvider("fake-gem-key")
gp.client = fake_client
gp._all_keys = ["fake-gem-key"]
gp._client_pool = {"fake-gem-key": fake_client}
with patch.dict(os.environ, {"GROQ_API_KEY": "", "GEMINI_API_KEY_2": "", "GEMINI_API_KEY_3": ""}), \
     patch.object(gp, "_get_active_models", return_value=["gemini-3.5-flash-lite", "gemini-2.5-flash"]):
    gen = gp.chat_stream("สวัสดี", [], "sys")
    chunks = []
    truncated = False
    try:
        for ch in gen:
            chunks.append(ch)
    except ai_providers.StreamTruncatedError:
        truncated = True
check("1a. Gemini mid-stream 503 raises StreamTruncatedError", truncated and "".join(chunks) == "ส่วนแรกของคำตอบ", f"truncated={truncated} chunks={chunks}")

# 1b. Gemini pre-stream 503 falls back cleanly to next model
calls = []
def _fake_stream_pre_fail(model, contents, config):
    calls.append(model)
    if model == "gemini-3.5-flash-lite":
        raise RuntimeError("503 UNAVAILABLE")
    yield _FakeChunk("คำตอบจากโมเดลสำรอง")

fake_models_2 = types.SimpleNamespace(generate_content_stream=_fake_stream_pre_fail)
fake_client_2 = types.SimpleNamespace(models=fake_models_2)
gp2 = ai_providers.GeminiProvider("fake-gem-key")
gp2.client = fake_client_2
gp2._all_keys = ["fake-gem-key"]
gp2._client_pool = {"fake-gem-key": fake_client_2}
with patch.dict(os.environ, {"GROQ_API_KEY": "", "GEMINI_API_KEY_2": "", "GEMINI_API_KEY_3": ""}), \
     patch.object(gp2, "_get_active_models", return_value=["gemini-3.5-flash-lite", "gemini-2.5-flash"]):
    out = "".join(gp2.chat_stream("สวัสดี", [], "sys"))
check("1b. Gemini pre-stream 503 falls back to next model", calls == ["gemini-3.5-flash-lite", "gemini-2.5-flash"] and "คำตอบจากโมเดลสำรอง" in out, f"calls={calls} out={out}")

# 2. Groq 401 dead-key cooldown & 429 cooldown skip HTTP on 2nd call
ai_providers._GROQ_KEY_COOLDOWN_UNTIL.clear()
http_hits = []
class _FakeResp:
    def __init__(self, sc, headers=None, lines=None):
        self.status_code = sc
        self.headers = headers or {}
        self.text = f"err {sc}"
        self._lines = lines or []
    def iter_lines(self):
        return iter(self._lines)

def _fake_post(url, headers=None, json=None, stream=True, timeout=10):
    auth = (headers or {}).get("Authorization", "")
    http_hits.append(auth)
    if "KEY_DEAD_401" in auth:
        return _FakeResp(401)
    if "KEY_RL_429" in auth:
        return _FakeResp(429, headers={"Retry-After": "45"})
    return _FakeResp(500)

with patch.dict(os.environ, {"GROQ_API_KEY_BACKUP": "KEY_DEAD_401", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": "", "GEMINI_API_KEY_3": ""}), \
     patch.object(ai_providers.GroqProvider, "_get_active_models", return_value=["llama-test"]), \
     patch("ai_providers.requests.post", side_effect=_fake_post):
    gr = ai_providers.GroqProvider("KEY_RL_429")
    _ = "".join(gr.chat_stream("hi", [], "sys"))
    hits_first = len(http_hits)
    _ = "".join(gr.chat_stream("hi again", [], "sys"))
    hits_second = len(http_hits) - hits_first
check("2a. Groq 401/429 keys hit once then skipped during cooldown", hits_first == 2 and hits_second == 0, f"first={hits_first} second={hits_second}")
check("2b. Raw Groq API key never stored in cooldown dict",
      all("KEY_DEAD_401" not in k and "KEY_RL_429" not in k for k in ai_providers._GROQ_KEY_COOLDOWN_UNTIL))

# 2c. Groq mid-stream error raises StreamTruncatedError (not swallowed!)
ai_providers._GROQ_KEY_COOLDOWN_UNTIL.clear()
class _FakeMidFailResp:
    status_code = 200
    headers = {}
    def iter_lines(self):
        yield b'data: {"choices":[{"delta":{"content":"chunk1"}}]}'
        raise ConnectionError("socket reset")

with patch.dict(os.environ, {"GROQ_API_KEY_BACKUP": "", "GEMINI_API_KEY": "", "GEMINI_API_KEY_2": "", "GEMINI_API_KEY_3": ""}), \
     patch.object(ai_providers.GroqProvider, "_get_active_models", return_value=["llama-test"]), \
     patch("ai_providers.requests.post", return_value=_FakeMidFailResp()):
    gr2 = ai_providers.GroqProvider("KEY_MID_FAIL")
    got = []
    tr = False
    try:
        for ch in gr2.chat_stream("hi", [], "sys"):
            got.append(ch)
    except ai_providers.StreamTruncatedError:
        tr = True
check("2c. Groq mid-stream error raises StreamTruncatedError", tr and got == ["chunk1"], f"tr={tr} got={got}")

# 3. /api/chat emits truncated:true + exact notice + audit status="partial"
app = app_server.app
app.config["TESTING"] = True
PW = "StreamQAPass123!"
H = {"Origin": "http://localhost"}

database.admin_create_user("sq_o1", PW, role="user", email="sq1@test.com")
oid1, _ = database.create_organization("SQ Org 1", "sq_o1")
database.admin_create_user("sq_o2", PW, role="user", email="sq2@test.com")
oid2, _ = database.create_organization("SQ Org 2", "sq_o2")

def login(u):
    c = app.test_client()
    r = c.post("/api/login", json={"username": u, "password": PW}, headers=H)
    assert r.status_code == 200, r.get_data(as_text=True)
    csrf = c.get("/api/csrf-token", headers=H).get_json()["csrf_token"]
    return c, dict(H, **{"X-CSRF-Token": csrf})

c1, h1 = login("sq_o1")
c2, h2 = login("sq_o2")

class _TruncProvider:
    def chat_stream(self, *a, **k):
        yield "ข้อความบางส่วน"
        raise ai_providers.StreamTruncatedError("simulated 503")

with patch.object(chat_mod.ai_providers, "get_provider", return_value=_TruncProvider()), \
     patch.dict(os.environ, {"GROQ_API_KEY": "fake", "AI_PROVIDER": "groq"}):
    rc = c1.post("/api/chat", json={"message": "ทดสอบสตรีมขาด"}, headers=h1)
body = rc.get_data(as_text=True)
events = []
for ln in body.splitlines():
    if ln.startswith("data: "):
        events.append(json.loads(ln[6:]))
trunc_ev = next((e for e in events if e.get("truncated")), None)
check("3a. /api/chat emits truncated:true with exact Thai notice & done:true",
      trunc_ev is not None
      and trunc_ev.get("done") is True
      and trunc_ev.get("message") == "การเชื่อมต่อ AI ขัดข้องชั่วคราว คำตอบอาจไม่ครบ กรุณากดลองใหม่อีกครั้งค่ะ",
      str(events))
conn = database._get_conn()
al = conn.execute("SELECT action, details FROM audit_logs WHERE org_id=? AND action='ai_chat' ORDER BY id DESC LIMIT 1", (oid1,)).fetchone()
conn.close()
check("3b. /api/chat logs audit [status=partial, truncated] on truncated stream",
      al is not None and "status=partial" in (al[1] or "") and "truncated" in (al[1] or ""), str(al))

# 4. CRM cross-org PUT/DELETE return HTTP 404 (not 200 ok:false)
rcust = c1.post("/api/crm/customers", json={"name": "Cust One"}, headers=h1)
cid = rcust.get_json()["id"]
rdeal = c1.post("/api/crm/deals", json={"customer_id": cid, "title": "Deal One", "value": 1000}, headers=h1)
did = rdeal.get_json()["id"]
check("4a. PUT /api/crm/customers/<id> cross-org returns 404",
      c2.put(f"/api/crm/customers/{cid}", json={"name": "Hack"}, headers=h2).status_code == 404)
check("4b. PUT /api/crm/deals/<id> cross-org returns 404",
      c2.put(f"/api/crm/deals/{did}", json={"title": "Hack"}, headers=h2).status_code == 404)
check("4c. DELETE /api/crm/deals/<id> cross-org returns 404",
      c2.delete(f"/api/crm/deals/{did}", headers=h2).status_code == 404)
check("4d. Owner PUT/DELETE CRM still return 200",
      c1.put(f"/api/crm/customers/{cid}", json={"name": "Cust Updated"}, headers=h1).status_code == 200
      and c1.delete(f"/api/crm/deals/{did}", headers=h1).status_code == 200)

# 5. BASE_URL passed in env is preserved across load_dotenv(override=True)
check("5. BASE_URL preserved across load_dotenv", os.environ.get("BASE_URL") == "http://127.0.0.1:5299", os.environ.get("BASE_URL"))

print("ALL_AI_STREAM_AND_QA_FIXES_PASSED")
"""
    with tempfile.TemporaryDirectory(prefix="orgchat_tests_") as tmp:
        env = dict(os.environ)
        env["WEBAI_DIR"] = str(WEBAI)
        env["DB_PATH"] = str(Path(tmp) / "qa_fixes.db")
        env["DATA_DIR"] = str(Path(tmp) / "data")
        env["VECTOR_BACKEND"] = "python"
        env["FLASK_SECRET_KEY"] = "qa-fixes-secret-key"
        env["BASE_URL"] = "http://127.0.0.1:5299"
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(WEBAI),
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        assert proc.returncode == 0, f"Test failed:\nSTDOUT:\n{(proc.stdout or '')[-2500:]}\nSTDERR:\n{(proc.stderr or '')[-2000:]}"
        assert "ALL_AI_STREAM_AND_QA_FIXES_PASSED" in out
