# -*- coding: utf-8 -*-
"""
AI Providers — รองรับ Gemini (google-genai ใหม่), Groq, Ollama
อัปเดต: เปลี่ยนจาก google-generativeai (deprecated) → google-genai
"""
import sys
import os
import json
import hashlib
import logging
import threading
import requests
import time


class StreamTruncatedError(RuntimeError):
    """Raised when an AI provider fails AFTER yielding partial streamed output."""


_GROQ_KEY_COOLDOWN_LOCK = threading.Lock()
_GROQ_KEY_COOLDOWN_UNTIL: dict[str, float] = {}
_GROQ_KEY_401_TTL = 3600
_GROQ_KEY_429_DEFAULT_TTL = 30


def _groq_key_fingerprint(api_key: str) -> str:
    return hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()[:12]


def _groq_is_key_cooling(api_key: str, now: float = None) -> bool:
    fp = _groq_key_fingerprint(api_key)
    ts = now if now is not None else time.time()
    with _GROQ_KEY_COOLDOWN_LOCK:
        until = _GROQ_KEY_COOLDOWN_UNTIL.get(fp, 0.0)
        if until and ts < until:
            return True
        if until:
            _GROQ_KEY_COOLDOWN_UNTIL.pop(fp, None)
        return False


def _groq_cooldown_key(api_key: str, seconds: float, reason: str) -> None:
    fp = _groq_key_fingerprint(api_key)
    until = time.time() + max(1.0, float(seconds))
    with _GROQ_KEY_COOLDOWN_LOCK:
        already = _GROQ_KEY_COOLDOWN_UNTIL.get(fp, 0.0) > time.time()
        _GROQ_KEY_COOLDOWN_UNTIL[fp] = max(already and _GROQ_KEY_COOLDOWN_UNTIL[fp] or 0.0, until)
    if not already:
        logger.warning(f"⏸️ Groq key [fp={fp}] cooling down for {int(seconds)}s ({reason})")

# Force UTF-8 encoding for stdout/stderr to support emojis on Windows terminals
try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

import re

logger = logging.getLogger(__name__)

CJ_STRAY_THAI_MAP = {
    '出席': 'เข้าร่วม',
    '参加': 'เข้าร่วม',
    '簽到': 'ลงชื่อเข้างาน',
    '签到': 'ลงชื่อเข้างาน',
    '打卡': 'ลงเวลา',
    '會議': 'การประชุม',
    '会议': 'การประชุม',
    '請假': 'การลา',
    '请假': 'การลา',
    '日程': 'กำหนดการ',
    '通知': 'แจ้งเตือน',
    '文件': 'เอกสาร',
    '任務': 'งานที่ต้องทำ',
    '任务': 'งานที่ต้องทำ',
    '總結': 'สรุป',
    '总结': 'สรุป',
    '今天': 'วันนี้',
    '明天': 'พรุ่งนี้',
    '昨天': 'เมื่อวาน',
    '工作': 'การทำงาน',
    '時間': 'เวลา',
    '时间': 'เวลา',
    '遲到': 'มาสาย',
    '迟到': 'มาสาย',
    '缺席': 'ขาดงาน',
    '準時': 'ตรงเวลา',
    '准时': 'ตรงเวลา',
    '呢': '',
    '吧': '',
    '嗎': '',
    '吗': '',
    '的': '',
    'контакты': 'รายชื่อผู้ติดต่อ',
}
_CJ_REGEX = re.compile('|'.join(re.escape(k) for k in sorted(CJ_STRAY_THAI_MAP.keys(), key=len, reverse=True)))

def clean_stray_cjk(text: str) -> str:
    """Replaces stray Chinese/Cyrillic characters accidentally leaked by foreign base models into Thai text."""
    if not text or not isinstance(text, str):
        return "" if text is None else text
    if re.search(r'[\u0e00-\u0e7f]', text):
        text = _CJ_REGEX.sub(lambda m: CJ_STRAY_THAI_MAP[m.group(0)], text)
        # Remove any stray Chinese characters inside Thai sentences
        text = re.sub(r'[\u4e00-\u9fff]', '', text)
    return text

def strip_think_tags(text: str) -> str:
    """Removes <think>...</think> tags and raw reasoning text from model outputs, and cleans stray Chinese characters."""
    if not text or not isinstance(text, str):
        return ""
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', text, flags=re.DOTALL)
    cleaned = re.sub(r'<think>[\s\S]*', '', cleaned, flags=re.DOTALL)
    cleaned = re.sub(r'[\s\S]*?</think>', '', cleaned, flags=re.DOTALL)
    cleaned = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)[\s\S]*?\n\n', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)\s*', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'</?think>', '', cleaned)
    cleaned = clean_stray_cjk(cleaned)
    return cleaned.strip()

def filter_think_stream(chunk_iter):
    """Filters out <think>...</think> blocks in real-time as chunks stream in."""
    inside_think = False
    buffer = ""
    tag_start = "<think>"
    tag_end = "</think>"
    first_clean_chunk = True
    just_finished_think = False

    for chunk in chunk_iter:
        if not chunk:
            continue
        buffer += chunk

        while buffer:
            if not inside_think:
                idx = buffer.find(tag_start)
                if idx != -1:
                    before = buffer[:idx]
                    buffer = buffer[idx + len(tag_start):]
                    inside_think = True
                    if before:
                        if first_clean_chunk:
                            before = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)[\s\S]*?\n\n', '', before, flags=re.IGNORECASE)
                            before = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)\s*', '', before, flags=re.IGNORECASE)
                            if not before.strip():
                                continue
                            first_clean_chunk = False
                        yield clean_stray_cjk(before)
                else:
                    if just_finished_think:
                        buffer = buffer.lstrip('\r\n ')
                        if not buffer:
                            break
                        just_finished_think = False

                    partial_len = 0
                    for i in range(1, len(tag_start)):
                        if buffer.endswith(tag_start[:i]):
                            partial_len = i
                            break
                    if partial_len > 0:
                        emit = buffer[:-partial_len]
                        buffer = buffer[-partial_len:]
                    else:
                        emit = buffer
                        buffer = ""
                    if emit:
                        if first_clean_chunk:
                            emit = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)[\s\S]*?\n\n', '', emit, flags=re.IGNORECASE)
                            emit = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)\s*', '', emit, flags=re.IGNORECASE)
                            if not emit.strip():
                                continue
                            first_clean_chunk = False
                        yield clean_stray_cjk(emit)
                    break
            else:
                idx = buffer.find(tag_end)
                if idx != -1:
                    buffer = buffer[idx + len(tag_end):].lstrip('\r\n ')
                    inside_think = False
                    just_finished_think = True
                else:
                    partial_len = 0
                    for i in range(1, len(tag_end)):
                        if buffer.endswith(tag_end[:i]):
                            partial_len = i
                            break
                    if partial_len > 0:
                        buffer = buffer[-partial_len:]
                    else:
                        buffer = ""
                    break

    if buffer and not inside_think:
        if just_finished_think:
            buffer = buffer.lstrip('\r\n ')
        if first_clean_chunk:
            buffer = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)[\s\S]*?\n\n', '', buffer, flags=re.IGNORECASE)
            buffer = re.sub(r'^(?:Here\'?s a thinking process:?|Thinking [Pp]rocess:?|Analysis:?)\s*', '', buffer, flags=re.IGNORECASE)
            buffer = buffer.strip()
        if buffer:
            yield clean_stray_cjk(buffer)

try:
    from google import genai
    from google.genai import types
    HAS_NEW_SDK = True
except ImportError:
    import google.generativeai as old_genai
    HAS_NEW_SDK = False

class AIProvider:
    def chat_stream(self, question: str, history: list, system_prompt: str):
        raise NotImplementedError

class GeminiProvider(AIProvider):
    _cached_models = ["gemini-3.5-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash"]
    _cache_time = time.time()

    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY_BACKUP")
        # Collect ALL available API keys for rotation chain
        self._all_keys = [self.api_key] if self.api_key else []
        for env_name in ["GEMINI_API_KEY", "GEMINI_API_KEY_BACKUP", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4"]:
            k = (os.environ.get(env_name) or "").strip()
            if k and k not in self._all_keys:
                self._all_keys.append(k)
        self.backup_key = self._all_keys[1] if len(self._all_keys) > 1 else None
        if HAS_NEW_SDK:
            self.client = genai.Client(api_key=self.api_key) if self.api_key else None
            self._client_pool = {self.api_key: self.client} if self.api_key else {}
            for k in self._all_keys[1:]:
                try:
                    self._client_pool[k] = genai.Client(api_key=k)
                except Exception as e:
                    logger.error(f"⚠️ Failed to init Gemini client for backup key: {e}")
        else:
            self._client_pool = {}
            old_genai.configure(api_key=self.api_key)

    def _get_active_models(self) -> list:
        if not HAS_NEW_SDK or not self.client:
            return []
        
        import time
        now = time.time()
        # Cache for 1 hour to prevent API overhead
        if GeminiProvider._cached_models and (now - GeminiProvider._cache_time < 3600):
            return GeminiProvider._cached_models

        try:
            models_list = list(self.client.models.list())
            fetched_ids = []
            for m in models_list:
                name = getattr(m, 'name', '') or getattr(m, 'model_id', '')
                if name:
                    if name.startswith("models/"):
                        name = name[len("models/"):]
                    fetched_ids.append(name)
            
            if fetched_ids:
                GeminiProvider._cached_models = fetched_ids
                GeminiProvider._cache_time = now
                return fetched_ids
        except Exception as e:
            print(f"⚠️ Gemini failed to fetch active models: {e}", flush=True)
        return []

    def chat_stream(self, question: str, history: list, system_prompt: str, 
                    image_data: bytes = None, mime_type: str = "image/jpeg", is_fallback: bool = False):
        def _stream():
            # 🟢 New SDK Implementation (2026 Models)
            if HAS_NEW_SDK:
                try:
                    parts = []
                    if question:
                        parts.append(types.Part.from_text(text=question))
                    else:
                        parts.append(types.Part.from_text(text="ช่วยวิเคราะห์และอธิบายรูปภาพหรือเอกสารนี้อย่างละเอียดและกระชับค่ะ"))
                    if image_data:
                        parts.append(types.Part.from_bytes(data=image_data, mime_type=mime_type))
                    
                    contents = []
                    for msg in history[-5:]:
                        r = "user" if msg.get("role") == "user" else "model"
                        contents.append(types.Content(role=r, parts=[types.Part.from_text(text=msg.get("text", ""))]))
                    contents.append(types.Content(role="user", parts=parts))
                    config = types.GenerateContentConfig(
                        system_instruction=system_prompt, 
                        temperature=0.7,
                        safety_settings=[
                            types.SafetySetting(category="HARM_CATEGORY_HARASSMENT", threshold="BLOCK_NONE"),
                            types.SafetySetting(category="HARM_CATEGORY_HATE_SPEECH", threshold="BLOCK_NONE"),
                            types.SafetySetting(category="HARM_CATEGORY_SEXUALLY_EXPLICIT", threshold="BLOCK_NONE"),
                            types.SafetySetting(category="HARM_CATEGORY_DANGEROUS_CONTENT", threshold="BLOCK_NONE"),
                        ]
                    )
                    
                    active_ids = self._get_active_models()
                    if active_ids:
                        dynamic_models = []
                        # Ranking of preferred Gemini models (prioritizing fastest, lowest-latency GA models):
                        # 1. gemini-3.5-flash-lite (Ultra-fast, lowest latency, official recommendation)
                        # 2. gemini-flash-latest / gemini-flash-lite-latest
                        # 3. gemini-3.5-flash / gemini-3.8-flash
                        # 4. gemini-3.1-flash-lite / gemini-3-flash-preview
                        # 5. gemini-2.5-flash
                        patterns = [
                            "gemini-3.5-flash-lite",
                            "gemini-flash-latest",
                            "gemini-flash-lite-latest",
                            "gemini-3.5-flash",
                            "gemini-3.8-flash",
                            "gemini-3.1-flash-lite",
                            "gemini-3-flash-preview",
                            "gemini-2.5-flash",
                            "gemini-2.0-flash",
                            "gemini-1.5-flash",
                        ]
                        deprecated_or_specialized = [
                            "embedding", "imagen", "veo", "lyria", "aqa", "audio", "tts", "image", "live", "customtools"
                        ]
                        for pattern in patterns:
                            for m in active_ids:
                                m_lower = m.lower()
                                if any(x in m_lower for x in deprecated_or_specialized):
                                    continue
                                if pattern in m_lower and m not in dynamic_models:
                                    dynamic_models.append(m)
                        
                        for m in active_ids:
                            m_lower = m.lower()
                            if any(x in m_lower for x in deprecated_or_specialized):
                                continue
                            if m not in dynamic_models:
                                dynamic_models.append(m)
                        
                        if not dynamic_models:
                            dynamic_models = ["gemini-3.5-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-2.5-flash"]
                        models = dynamic_models
                    else:
                        models = [
                            "gemini-3.5-flash-lite",
                            "gemini-flash-latest",
                            "gemini-flash-lite-latest",
                            "gemini-3.5-flash",
                            "gemini-3.8-flash",
                            "gemini-2.5-flash"
                        ]
                    # Select top models to try (support up to 6 models for resilient failover)
                    models = models[:6]
                    
                    # Build rotation chain from all available API keys using pre-warmed client pool
                    clients_to_try = []
                    pool = getattr(self, '_client_pool', {})
                    for idx, key in enumerate(self._all_keys):
                        label = "Primary" if idx == 0 else f"Key-{idx+1}"
                        client_obj = pool.get(key)
                        if not client_obj:
                            client_obj = self.client if (idx == 0 and getattr(self, 'client', None)) else genai.Client(api_key=key)
                            pool[key] = client_obj
                        clients_to_try.append((label, client_obj))

                    has_yielded = False
                    deprecated_models = set()

                    for client_name, client_obj in clients_to_try:
                        key_quota_exhausted = False
                        key_overloaded = set()
                        for model in models:
                            if model in deprecated_models or model in key_overloaded:
                                continue
                            try:
                                for chunk in client_obj.models.generate_content_stream(model=model, contents=contents, config=config):
                                    if chunk.text:
                                        has_yielded = True
                                        yield chunk.text
                                return  # Success — exit immediately
                            except Exception as e:
                                print(f"⚠️ Gemini ({client_name}) ({model}) Error: {e}", flush=True)
                                if has_yielded:
                                    print("⚠️ Mid-stream error after yielding partial content. Aborting retries to prevent corrupted duplicate output.", flush=True)
                                    raise StreamTruncatedError(str(e)) from e
                                e_str = str(e).lower()

                                # 1. Model Overload / High Demand (503 / 500 / 502 / 504)
                                if any(code in e_str for code in ["503", "500", "502", "504", "unavailable", "high demand", "overloaded", "spikes in demand"]):
                                    print(f"🔄 Model '{model}' is experiencing high demand/unavailable (503). Switching to next model on {client_name}...", flush=True)
                                    key_overloaded.add(model)
                                    continue

                                # 2. Model Deprecated / Not Found (404) — exclude across all keys
                                if any(code in e_str for code in ["404", "not_found", "no longer available", "not found"]):
                                    print(f"🚫 Model '{model}' is deprecated or not available (404). Excluding model from all keys...", flush=True)
                                    deprecated_models.add(model)
                                    continue

                                # 3. Key Quota Exceeded / Rate-limit (429) — only skip on THIS key, allow backup keys to try primary model!
                                if any(code in e_str for code in ["429", "resource_exhausted", "quota"]):
                                    if "model" in e_str or "free_tier" in e_str or "generate_content_free_tier_requests" in e_str:
                                        print(f"🔄 Model '{model}' hit model-specific quota (429). Switching to next model on {client_name}...", flush=True)
                                        key_overloaded.add(model)
                                        continue
                                    else:
                                        print(f"🔄 {client_name} hit general account quota/rate-limit on {model}. Trying next key...", flush=True)
                                        key_quota_exhausted = True
                                        break

                                # Any other unexpected error, try next model
                                continue

                        if key_quota_exhausted:
                            continue
                    logger.warning("⚠️ All Gemini keys attempted without success, proceeding to fallback...")
                except StreamTruncatedError:
                    raise
                except Exception as e:
                    logger.error(f"⚠️ New SDK Setup Error: {e}")

            if 'has_yielded' in locals() and has_yielded:
                return

            # 🟡 Old SDK Fallback — ใช้ได้เฉพาะเมื่อ New SDK ไม่ได้ติดตั้ง
            if not HAS_NEW_SDK:
                try:
                    model_name = "gemini-2.5-flash"
                    model = old_genai.GenerativeModel(model_name=model_name, system_instruction=system_prompt)
                    if image_data:
                        content = [{"mime_type": mime_type, "data": image_data}, question]
                    else:
                        content = [question]
                    response = model.generate_content(content, stream=True)
                    for chunk in response:
                        if chunk.text: yield chunk.text
                    return
                except Exception as e:
                    logger.error(f"❌ Gemini (Old SDK) Error: {e}")

            # Final fallback to Groq
            groq_key = os.environ.get("GROQ_API_KEY", "")
            if groq_key:
                groq = GroqProvider(groq_key)
                yield from groq.chat_stream(question, history, system_prompt, image_data, mime_type, is_fallback=True)
            else:
                yield "⚠️ Gemini ไม่สามารถเชื่อมต่อได้ และไม่มี GROQ_API_KEY สำรอง"

        yield from filter_think_stream(_stream())

class GroqProvider(AIProvider):
    _cached_models = []
    _cache_time = 0

    def __init__(self, api_key: str):
        self.api_key = api_key
        self.url = "https://api.groq.com/openai/v1/chat/completions"

    def _get_active_models(self, api_key: str) -> list:
        import time
        now = time.time()
        # Cache for 1 hour to prevent API overhead
        if GroqProvider._cached_models and (now - GroqProvider._cache_time < 3600):
            return GroqProvider._cached_models

        models_url = "https://api.groq.com/openai/v1/models"
        headers = {"Authorization": f"Bearer {api_key}"}
        try:
            response = requests.get(models_url, headers=headers, timeout=5)
            if response.status_code == 200:
                data = response.json().get("data", [])
                fetched_ids = [m["id"] for m in data if "id" in m]
                if fetched_ids:
                    GroqProvider._cached_models = fetched_ids
                    GroqProvider._cache_time = now
                    return fetched_ids
        except Exception as e:
            print(f"⚠️ Groq failed to fetch active models: {e}", flush=True)
        return []

    def chat_stream(self, question: str, history: list, system_prompt: str, 
                    image_data: bytes = None, mime_type: str = "image/jpeg", is_fallback: bool = False):
        def _stream():
            # 📸 Multimodal Vision Check: Groq API does not serve vision models.
            # Seamlessly delegate multimodal attachments to GeminiProvider (which has native vision & 3-key pool).
            if image_data:
                if is_fallback:
                    print("⚠️ Image attachment cannot be processed by Groq and Gemini has already failed. Aborting delegation loop.", flush=True)
                    yield "⚠️ ขออภัยค่ะ ขณะนี้ระบบ AI วิเคราะห์รูปภาพขัดข้องชั่วคราว (Gemini ทุกโมเดลและทุกคีย์กำลังใช้งานหนาแน่น) กรุณาลองส่งใหม่อีกครั้งในอีกสักครู่ค่ะ"
                    return

                gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY_2") or os.environ.get("GEMINI_API_KEY_3")
                if gemini_key:
                    print("📸 Multimodal/image attachment detected: Groq delegating to Gemini Vision...", flush=True)
                    gemini = GeminiProvider(gemini_key)
                    yield from gemini.chat_stream(question, history, system_prompt, image_data=image_data, mime_type=mime_type)
                    return

            messages = [{"role": "system", "content": system_prompt}]
            for msg in history[-5:]:
                role = "user" if msg.get("role") == "user" else "assistant"
                messages.append({"role": role, "content": msg.get("text", "")})
            
            messages.append({"role": "user", "content": question})

            # Determine keys to try (support dynamic key fallback)
            keys_to_try = []
            if self.api_key:
                keys_to_try.append(self.api_key)
            backup_key = os.environ.get("GROQ_API_KEY_BACKUP")
            if backup_key and backup_key not in keys_to_try:
                keys_to_try.append(backup_key)

            if not keys_to_try:
                gemini_key = os.environ.get("GEMINI_API_KEY")
                if gemini_key:
                    gemini = GeminiProvider(gemini_key)
                    yield from gemini.chat_stream(question, history, system_prompt, image_data=image_data, mime_type=mime_type)
                    return
                yield "❌ GROQ_API_KEY is missing."
                return

            for active_key in keys_to_try:
                if _groq_is_key_cooling(active_key):
                    logger.debug(f"⏭️ Skipping cooled-down Groq key [fp={_groq_key_fingerprint(active_key)}]")
                    continue
                # Try to get active models dynamically from the Groq API for this key
                active_ids = self._get_active_models(active_key)
                
                if active_ids:
                    dynamic_models = []
                    patterns = [
                        "openai/gpt-oss-120b",
                        "gpt-oss-120b",
                        "qwen/qwen3.8-27b",
                        "qwen3.8",
                        "llama-3.3-70b-versatile",
                        "llama-3.3-70b",
                        "openai/gpt-oss-20b",
                        "gpt-oss-20b",
                        "qwen/qwen3.6-27b",
                        "llama-3.1-8b-instant",
                        "llama-3.1-8b",
                        "qwen",
                        "mixtral",
                        "llama"
                    ]
                    for pattern in patterns:
                        for m in active_ids:
                            m_lower = m.lower()
                            if any(x in m_lower for x in ["whisper", "guard", "saudi", "arabic", "compound"]):
                                continue
                            if pattern in m_lower and m not in dynamic_models:
                                dynamic_models.append(m)
                    for m in active_ids:
                        m_lower = m.lower()
                        if any(x in m_lower for x in ["whisper", "guard", "saudi", "arabic", "compound"]):
                            continue
                        if m not in dynamic_models:
                            dynamic_models.append(m)
                    if not dynamic_models:
                        dynamic_models = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "qwen/qwen3.8-27b", "openai/gpt-oss-120b"]
                    
                    models_to_try = dynamic_models
                else:
                    models_to_try = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "qwen/qwen3.8-27b", "openai/gpt-oss-120b"]

                headers = {"Authorization": f"Bearer {active_key}", "Content-Type": "application/json"}
                key_worked = False
                
                for model in models_to_try:
                    try:
                        print(f"🌀 Attempting Groq ({model}) with key [fp={_groq_key_fingerprint(active_key)}]...", flush=True)
                        payload = {"model": model, "messages": messages, "stream": True, "temperature": 0.6, "max_tokens": 2048, "reasoning_format": "hidden"}
                        response = requests.post(self.url, headers=headers, json=payload, stream=True, timeout=10)

                        # If model doesn't support reasoning_format parameter (400 Bad Request), retry without it
                        if response.status_code == 400 and ("reasoning_format" in response.text or "extra_forbidden" in response.text):
                            payload = {"model": model, "messages": messages, "stream": True, "temperature": 0.6, "max_tokens": 2048}
                            response = requests.post(self.url, headers=headers, json=payload, stream=True, timeout=10)
                        
                        if response.status_code == 200:
                            key_worked = True
                            groq_yielded = False
                            try:
                                for line in response.iter_lines():
                                    if line:
                                        line_str = line.decode('utf-8').replace('data: ', '')
                                        if line_str == '[DONE]': break
                                        try:
                                            data = json.loads(line_str)
                                            content = data['choices'][0]['delta'].get('content', '')
                                            if content:
                                                groq_yielded = True
                                                yield content
                                        except (json.JSONDecodeError, KeyError, IndexError):
                                            continue
                            except StreamTruncatedError:
                                raise
                            except Exception as _ge:
                                if groq_yielded:
                                    logger.warning(f"⚠️ Groq mid-stream error after partial output: {_ge}")
                                    raise StreamTruncatedError(str(_ge)) from _ge
                                raise
                            return # Success
                        elif response.status_code == 429:
                            _ra_raw = (response.headers.get("Retry-After") or "").strip() if getattr(response, "headers", None) else ""
                            try:
                                _cd = max(15, min(120, int(float(_ra_raw)))) if _ra_raw else _GROQ_KEY_429_DEFAULT_TTL
                            except (ValueError, TypeError):
                                _cd = _GROQ_KEY_429_DEFAULT_TTL
                            _groq_cooldown_key(active_key, _cd, "429 rate-limit")
                            logger.warning(f"⚠️ Groq ({model}) hit 429 rate-limit, trying next key...")
                            break
                        elif response.status_code == 401:
                            _groq_cooldown_key(active_key, _GROQ_KEY_401_TTL, "401 invalid")
                            print(f"❌ Groq key [fp={_groq_key_fingerprint(active_key)}] is invalid (401). Cooling down 1h and trying next key...", flush=True)
                            break # Break inner model loop to try the next key immediately!
                        else:
                            print(f"❌ Groq {model} Error: {response.status_code} {response.text}", flush=True)
                            continue
                    except StreamTruncatedError:
                        raise
                    except Exception as e:
                        print(f"⚠️ Groq {model} Exception: {e}", flush=True)
                        continue
                
                if key_worked:
                    return

            # Fallback to Gemini if all Groq keys/models failed (and we didn't already come from Gemini)
            if not is_fallback:
                gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY_2") or os.environ.get("GEMINI_API_KEY_3")
                if gemini_key:
                    print("🔄 All Groq keys/models failed. Falling back to GeminiProvider...", flush=True)
                    try:
                        gemini = GeminiProvider(gemini_key)
                        yield from gemini.chat_stream(question, history, system_prompt, image_data=image_data, mime_type=mime_type, is_fallback=True)
                        return
                    except StreamTruncatedError:
                        raise
                    except Exception as e_fb:
                        print(f"⚠️ Gemini fallback after Groq error: {e_fb}", flush=True)

            yield "⚠️ ระบบ AI ขัดข้องชั่วคราว กรุณาลองใหม่อีกครั้งค่ะ"

        yield from filter_think_stream(_stream())


DOC_CATEGORIES = (
    "Slip",
    "Receipt",
    "Invoice",
    "WHT",
    "Statement",
    "Quotation",
    "PaymentVoucher",
    "ID_Card",
    "Petty_Cash",
    "General_Expense",
    "Other",
)

_CATEGORY_CANONICAL_ALIASES = {
    "slip": "Slip",
    "transfer": "Slip",
    "bank_slip": "Slip",
    "สลิปโอนเงิน": "Slip",
    "receipt": "Receipt",
    "tax_invoice": "Receipt",
    "ใบเสร็จ": "Receipt",
    "ใบเสร็จรับเงิน": "Receipt",
    "ใบเสร็จ/ใบกำกับภาษี": "Receipt",
    "ใบเสร็จ_ใบกำกับ": "Receipt",
    "invoice": "Invoice",
    "ใบแจ้งหนี้": "Invoice",
    "wht": "WHT",
    "withholding_tax": "WHT",
    "50tawi": "WHT",
    "ใบหัก ณ ที่จ่าย": "WHT",
    "ใบหักณที่จ่าย": "WHT",
    "statement": "Statement",
    "สเตตเมนต์": "Statement",
    "quotation": "Quotation",
    "ใบเสนอราคา": "Quotation",
    "paymentvoucher": "PaymentVoucher",
    "payment_voucher": "PaymentVoucher",
    "voucher": "PaymentVoucher",
    "ใบสำคัญจ่าย": "PaymentVoucher",
    "id_card": "ID_Card",
    "idcard": "ID_Card",
    "บัตรประชาชน": "ID_Card",
    "petty_cash": "Petty_Cash",
    "petty cash": "Petty_Cash",
    "เงินสดย่อย": "Petty_Cash",
    "general_expense": "General_Expense",
    "expense": "General_Expense",
    "บันทึกค่าใช้จ่าย": "General_Expense",
    "other": "Other",
    "unknown": "Other",
    "เอกสารอื่นๆ": "Other",
}

AUTO_FILE_CONFIDENCE_THRESHOLD = 0.55


def _build_ocr_response_schema() -> dict:
    """Strict JSON schema for Gemini Structured Output — locks category to DOC_CATEGORIES enum."""
    return {
        "type": "object",
        "required": ["category", "confidence", "doc_title_seen", "reason", "smart_name", "extracted_data", "summary"],
        "properties": {
            "category": {
                "type": "string",
                "enum": list(DOC_CATEGORIES),
                "description": "Strict document category from the closed enum only.",
            },
            "confidence": {
                "type": "number",
                "description": "Classification confidence score between 0.0 and 1.0.",
            },
            "doc_title_seen": {
                "type": "string",
                "description": "Exact Thai/English document header printed on the document, or '-' if none.",
            },
            "reason": {
                "type": "string",
                "description": "Short Thai explanation of visual/text evidence used to classify the document.",
            },
            "is_suspicious": {
                "type": "boolean",
                "description": "True only if slip shows signs of tampering, parody, or meme/fake names.",
            },
            "smart_name": {"type": "string"},
            "summary": {"type": "string"},
            "extracted_data": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "time": {"type": "string"},
                    "sender": {"type": "string"},
                    "receiver": {"type": "string"},
                    "sender_bank": {"type": "string"},
                    "receiver_bank": {"type": "string"},
                    "gross_amount": {"type": "number"},
                    "discount_amount": {"type": "number"},
                    "vat_amount": {"type": "number"},
                    "wht_amount": {"type": "number"},
                    "net_amount": {"type": "number"},
                    "total_amount": {"type": "number"},
                    "wht_rate": {"type": "number"},
                    "vendor_tax_id": {"type": "string"},
                    "tax_id": {"type": "string"},
                    "memo": {"type": "string"},
                    "ref_number": {"type": "string"},
                    "appr_code": {"type": "string"},
                    "qr_payload": {"type": "string"},
                    "branch": {"type": "string"},
                    "sender_address": {"type": "string"},
                    "receiver_address": {"type": "string"},
                    "contact": {"type": "string"},
                    "phone": {"type": "string"},
                    "email": {"type": "string"},
                    "id_number": {"type": "string"},
                    "first_name_th": {"type": "string"},
                    "last_name_th": {"type": "string"},
                    "first_name_en": {"type": "string"},
                    "last_name_en": {"type": "string"},
                    "birth_date": {"type": "string"},
                    "gender": {"type": "string"},
                    "expiry_date": {"type": "string"},
                    "address": {"type": "string"},
                    "laser_id": {"type": "string"},
                    "income_type": {"type": "string"},
                    "wht_type": {"type": "string"},
                    "is_etax": {"type": "boolean"},
                    "transactions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "date": {"type": "string"},
                                "time": {"type": "string"},
                                "description": {"type": "string"},
                                "details": {"type": "string"},
                                "withdrawal": {"type": "number"},
                                "deposit": {"type": "number"},
                                "balance": {"type": "number"},
                                "channel": {"type": "string"},
                                "ref_number": {"type": "string"},
                                "counterparty": {"type": "string"},
                            },
                        },
                    },
                },
            },
        },
    }


def _extract_pdf_text_preview(content_data: bytes, max_pages: int = 3, max_chars: int = 3500) -> str:
    """Extract embedded text from digital PDFs via PyMuPDF to boost classification & number accuracy."""
    if not content_data:
        return ""
    try:
        import fitz
        doc = fitz.open(stream=content_data, filetype="pdf")
        parts = []
        for i in range(min(max_pages, len(doc))):
            txt = (doc[i].get_text("text") or "").strip()
            if txt:
                parts.append(txt)
        doc.close()
        return "\n".join(parts)[:max_chars].strip()
    except Exception:
        return ""


def _keyword_classify_text(text: str) -> tuple[str, float, str]:
    """Deterministic Thai/English header & keyword classifier for fallback and cross-verification."""
    low = (text or "").lower()
    if not low.strip():
        return "Other", 0.2, "ไม่พบข้อความในเอกสาร"

    if any(k in low for k in ("หนังสือรับรองการหักภาษี", "มาตรา 50 ทวิ", "50 ทวิ", "withholding tax certificate", "ภ.ง.ด.3", "ภ.ง.ด.53")):
        return "WHT", 0.92, "พบข้อความหนังสือรับรองการหักภาษี ณ ที่จ่าย / 50 ทวิ"
    if any(k in low for k in ("บัตรประจำตัวประชาชน", "identification card", "กรมการปกครอง")):
        return "ID_Card", 0.90, "พบหัวข้อบัตรประจำตัวประชาชน"
    if any(k in low for k in ("ใบสำคัญจ่าย", "payment voucher")):
        return "PaymentVoucher", 0.88, "พบหัวเอกสารใบสำคัญจ่าย"
    if any(k in low for k in ("ใบเสนอราคา", "quotation")) and not any(k in low for k in ("ใบเสร็จรับเงิน", "ใบกำกับภาษี", "tax invoice")):
        return "Quotation", 0.88, "พบหัวเอกสารใบเสนอราคา"
    if any(k in low for k in ("statement", "รายการเดินบัญชี", "บัญชีออมทรัพย์", "account statement")) and any(k in low for k in ("ถอน", "ฝาก", "คงเหลือ", "withdrawal", "deposit", "balance")):
        return "Statement", 0.88, "พบโครงสร้างรายการเดินบัญชี (Statement)"
    if any(k in low for k in ("ใบกำกับภาษี", "ใบเสร็จรับเงิน", "tax invoice", "receipt")):
        return "Receipt", 0.85, "พบหัวเอกสารใบเสร็จรับเงิน/ใบกำกับภาษี"
    if any(k in low for k in ("ใบแจ้งหนี้", "ใบวางบิล", "billing note")):
        return "Invoice", 0.82, "พบหัวเอกสารใบแจ้งหนี้/ใบวางบิล"
    if any(k in low for k in ("โอนเงินสำเร็จ", "ชำระบิลสำเร็จ", "เติมเงินสำเร็จ", "รหัสอ้างอิง", "ค่าธรรมเนียม")) and any(k in low for k in ("กสิกร", "ไทยพาณิชย์", "กรุงไทย", "กรุงเทพ", "กรุงศรี", "ttb", "scb", "kbank", "ktb", "promptpay", "พร้อมเพย์")):
        return "Slip", 0.82, "พบข้อความยืนยันการโอนเงินและชื่อธนาคาร"
    if any(k in low for k in ("petty cash", "เงินสดย่อย")):
        return "Petty_Cash", 0.82, "พบข้อความเงินสดย่อย (Petty Cash)"
    return "Other", 0.35, "ไม่พบคำสำคัญชี้ขาดประเภทเอกสาร"


def verify_and_normalize_classification(
    result: dict,
    raw_text: str = "",
    qr_decoded: dict | None = None,
    custom_rules: list | None = None,
) -> dict:
    """Enforce closed-enum category, apply deterministic QR/header/org-rule verification, and compute manual-review gate."""
    if not isinstance(result, dict):
        result = {"category": "Other", "extracted_data": {}, "summary": "ไม่สามารถวิเคราะห์เอกสารได้"}

    ext = result.get("extracted_data")
    if not isinstance(ext, dict):
        ext = {}
        result["extracted_data"] = ext

    raw_cat = str(result.get("category") or "Other").strip()
    if raw_cat in DOC_CATEGORIES:
        cat = raw_cat
    else:
        mapped = _CATEGORY_CANONICAL_ALIASES.get(raw_cat.lower())
        cat = mapped if mapped in DOC_CATEGORIES else "Other"

    # Parse and clamp confidence
    try:
        conf = float(result.get("confidence")) if result.get("confidence") is not None else (0.75 if cat != "Other" else 0.30)
    except (ValueError, TypeError):
        conf = 0.70 if cat != "Other" else 0.30
    conf = max(0.0, min(1.0, conf))
    if raw_cat not in DOC_CATEGORIES and raw_cat.lower() not in _CATEGORY_CANONICAL_ALIASES:
        # AI hallucinated an out-of-enum category -> force low confidence so user confirms
        conf = min(conf, 0.35)

    doc_title = str(result.get("doc_title_seen") or "").strip()
    reason = str(result.get("reason") or "").strip()
    is_suspicious = bool(result.get("is_suspicious"))

    # 1. Valid QR slip verification (strongest deterministic signal for Thai bank slips)
    has_valid_slip_qr = bool(
        isinstance(qr_decoded, dict) and (
            qr_decoded.get("is_valid_emvco")
            or qr_decoded.get("is_valid_slip")
            or qr_decoded.get("transaction_id")
            or qr_decoded.get("sending_bank_id")
        )
    )
    if has_valid_slip_qr and not is_suspicious:
        if cat in ("Other", "Receipt", "Invoice", "General_Expense"):
            cat = "Slip"
            reason = reason or "ตรวจพบ Thai Mini QR / PromptPay ของสลิปโอนเงิน"
        conf = max(conf, 0.92)

    # 2. Deterministic legal document header cross-check (title + PDF/OCR text)
    combined_signal_text = " ".join(
        p for p in [doc_title, raw_text, str(result.get("summary") or "")] if p and p != "-"
    )
    kw_cat, kw_conf, kw_reason = _keyword_classify_text(combined_signal_text)
    if kw_cat == "WHT" and not has_valid_slip_qr:
        cat = "WHT"
        conf = max(conf, kw_conf)
        reason = kw_reason
    elif kw_cat == "Quotation" and cat in ("Invoice", "Receipt", "Other") and not has_valid_slip_qr:
        cat = "Quotation"
        conf = max(conf, kw_conf)
        reason = reason or kw_reason
    elif kw_cat == "PaymentVoucher" and cat in ("Receipt", "Invoice", "Other") and not has_valid_slip_qr:
        cat = "PaymentVoucher"
        conf = max(conf, kw_conf)
        reason = reason or kw_reason
    elif cat == "Other" and kw_cat != "Other" and kw_conf >= 0.82:
        cat = kw_cat
        conf = max(conf, kw_conf)
        reason = kw_reason

    # 3. Organization custom category rules (deterministic keyword match)
    if custom_rules:
        haystack = " ".join([
            combined_signal_text,
            str(ext.get("sender") or ""),
            str(ext.get("receiver") or ""),
            str(ext.get("memo") or ""),
        ]).lower()
        for rule in custom_rules:
            kw = str(rule.get("keyword") or "").strip().lower()
            target_rule_cat = str(rule.get("category_name") or "").strip()
            if kw and target_rule_cat and kw in haystack:
                mapped_rule = _CATEGORY_CANONICAL_ALIASES.get(target_rule_cat.lower())
                if mapped_rule in DOC_CATEGORIES:
                    cat = mapped_rule
                else:
                    result["custom_folder_override"] = target_rule_cat
                conf = max(conf, 0.90)
                reason = f"ตรงกฎองค์กร '{rule.get('keyword')}' → {target_rule_cat}"
                break

    # 4. Consistency guard: reject low-evidence Slip guesses so user picks folder instead of false error
    if cat == "Slip" and not has_valid_slip_qr and not is_suspicious:
        amt = 0.0
        for ak in ("net_amount", "total_amount", "gross_amount"):
            try:
                v = float(str(ext.get(ak) or 0).replace(",", "").strip())
                if v > amt:
                    amt = v
            except (ValueError, TypeError):
                pass
        has_bank_or_ref = any(
            str(ext.get(k) or "").strip() not in ("", "-", "None")
            for k in ("sender_bank", "receiver_bank", "ref_number", "qr_payload")
        )
        if amt <= 0 and not has_bank_or_ref:
            conf = min(conf, 0.45)
            reason = reason or "ไม่พบยอดเงิน ชื่อธนาคาร หรือ QR สลิปที่ยืนยันได้"

    needs_manual = bool(
        (cat == "Other" and not result.get("custom_folder_override"))
        or conf < AUTO_FILE_CONFIDENCE_THRESHOLD
    )

    result["category"] = cat
    result["confidence"] = round(conf, 2)
    result["doc_title_seen"] = doc_title or "-"
    result["reason"] = reason or "-"
    result["classification_reason"] = result["reason"]
    result["needs_manual_folder"] = needs_manual
    return result


def _optimize_image_for_fast_ocr(content_data: bytes, mime_type: str) -> tuple[bytes, str]:
    """Fix EXIF orientation and optimize large smartphone camera photos to max 1800px JPEG while keeping Thai digits crisp."""
    if not content_data or not mime_type.startswith("image/"):
        return content_data, mime_type
    try:
        import io
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(content_data))
        exif = img.getexif() if hasattr(img, "getexif") else None
        orientation = exif.get(274, 1) if exif else 1
        needs_transpose = orientation != 1
        if len(content_data) < 250 * 1024 and not needs_transpose:
            return content_data, mime_type
        img = ImageOps.exif_transpose(img)
        w, h = img.size
        max_dim = 1800
        if max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        if img.mode != "RGB":
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=88, optimize=True)
        opt_bytes = out.getvalue()
        if needs_transpose or len(opt_bytes) < len(content_data):
            logger.info(f"⚡ [Fast-OCR] Image prepared ({len(content_data)/1024:.1f}KB -> {len(opt_bytes)/1024:.1f}KB, rot={orientation})")
            return opt_bytes, "image/jpeg"
    except Exception as e_opt:
        logger.debug(f"Image optimization skipped: {e_opt}")
    return content_data, mime_type


def analyze_media_contents(
    content_data: bytes,
    mime_type: str = "image/jpeg",
    org_id: int | None = None,
    qr_decoded: dict | None = None,
):
    """ใช้ AI วิเคราะห์เนื้อหา (OCR สำหรับรูปภาพ/PDF หรือ STT สำหรับเสียง) พร้อม Structured Output ล็อก Enum และ Hybrid Verification"""
    
    is_audio = mime_type.startswith("audio/")
    is_pdf = mime_type == "application/pdf"
    if not is_audio and content_data:
        content_data, mime_type = _optimize_image_for_fast_ocr(content_data, mime_type)

    pdf_text = _extract_pdf_text_preview(content_data) if is_pdf else ""
    
    # Resolve org_id explicitly (safe in background threads without Flask session)
    effective_org_id = org_id
    if not effective_org_id:
        try:
            from routes.shared import get_current_org_id
            effective_org_id = get_current_org_id() or 1
        except Exception:
            effective_org_id = 1

    # Load organization custom category rules if available
    custom_rules = []
    custom_rules_str = ""
    try:
        import database
        custom_rules = database.get_ai_category_rules(effective_org_id) or []
        if custom_rules:
            rule_texts = "\n".join([f"- If text/merchant contains '{r['keyword']}', categorize as '{r['category_name']}'" for r in custom_rules])
            custom_rules_str = f"\n\nORGANIZATION CUSTOM CATEGORY RULES:\n{rule_texts}\n"
    except Exception as e_rule:
        logger.warning(f"Could not load custom AI rules: {e_rule}")

    if is_audio:
        prompt = """คุณคือ 'พั้น' ผู้ช่วยอัจฉริยะ สกัดข้อมูลจากข้อความเสียงบันทึกค่าใช้จ่าย
ฟังเสียงและ EXTRACT JSON ONLY.
{
  "category": "Receipt | Slip | Statement | ID_Card | Invoice | Quotation | General_Expense",
  "smart_name": "ประเภท_วันที่_คำอธิบาย_ยอดเงิน.mp3",
  "extracted_data": {
    "date": "DD/MM/YYYY", "time": "HH:MM",
    "net_amount": 0.00,
    "memo": "สรุปสิ่งที่พูดในเสียง",
    "receiver": "ชื่อทางการเต็มของร้านค้า/ผู้รับเงิน รวม บริษัท/จำกัด ครบถ้วน (ถ้ามี)",
    "income_type": "ประเภทค่าใช้จ่าย"
  },
  "summary": "Thai summary of the voice message"
}
RULES:
1. If the user says "บันทึกค่า...", set category to "General_Expense" or the most relevant one.
2. Extract exact amount mentioned.
3. Use "-" for missing string, 0 for missing numbers. No conversational text.""" + custom_rules_str
    else:
        prompt = """คุณคือ 'พั้น' ผู้ช่วยอัจฉริยะ สกัดข้อมูลและจำแนกประเภทเอกสารด้วยความแม่นยำสูง
เลือก category จากรายการปิดเท่านั้น: Slip | Receipt | Invoice | WHT | Statement | Quotation | PaymentVoucher | ID_Card | Petty_Cash | General_Expense | Other
ให้ระบุ confidence (0.0-1.0), doc_title_seen (หัวเอกสารที่เห็นจริงบนภาพ), reason (เหตุผลสั้นๆ ภาษาไทย), smart_name (ประเภท_วันที่_ผู้ส่ง_ยอดเงิน.jpg), summary และ extracted_data

DISAMBIGUATION RULES (ห้ามมั่วหมวดหมู่เด็ดขาด):
- Slip: สลิปโอนเงิน/เติมเงิน/ชำระบิลจากแอปธนาคารหรือ E-Wallet ที่มีโลโก้ธนาคาร/คำว่าโอนเงินสำเร็จ/QR ตรวจสอบสลิป
- WHT: หนังสือรับรองการหักภาษี ณ ที่จ่าย (มาตรา 50 ทวิ / ภ.ง.ด.3 / ภ.ง.ด.53) มีตารางประเภทเงินได้พึงประเมิน
- Receipt: ใบเสร็จรับเงิน / ใบกำกับภาษี / Tax Invoice / ใบเสร็จรับเงินอย่างย่อที่มีการรับชำระเงินแล้ว
- Invoice: ใบแจ้งหนี้ / ใบวางบิล (ยังไม่มีหลักฐานการรับชำระเงิน)
- Quotation: ใบเสนอราคา (Quotation) ยังไม่มีการจ่ายเงิน
- PaymentVoucher: ใบสำคัญจ่าย (PV / Payment Voucher)
- Statement: รายการเดินบัญชีธนาคาร (มีหลายบรรทัด ถอน/ฝาก/ยอดคงเหลือ)
- ID_Card: บัตรประจำตัวประชาชนไทย
- Petty_Cash: ใบเบิกเงินสดย่อย / ใบสำคัญรับเงินสดย่อย
- Other: ภาพถ่ายทั่วไป แคปหน้าจอแชท/เว็บ โบรชัวร์ หรือเอกสารที่ไม่ใช่เอกสารการเงิน/ไม่แน่ใจ ให้ตั้ง confidence ต่ำ (< 0.50)

RULES:
0. COMPANY NAME RULE (CRITICAL — applies to ALL document types):
   - `sender` and `receiver` MUST be the FULL OFFICIAL registered name exactly as it appears on the document.
   - Thai company: MUST include prefix "บริษัท" / "ห้างหุ้นส่วนจำกัด" / "ห้างหุ้นส่วนสามัญ" AND suffix "จำกัด" / "จำกัด (มหาชน)" as printed.
   - Individual: MUST include title prefix (นาย / นาง / นางสาว / ดร. / etc.) + full name.
   - NEVER abbreviate, shorten, or omit any part of the company name.
   - Example WRONG: "บอกบุญ 888" → CORRECT: "บริษัท บอกบุญ 888 จำกัด"
   - Example WRONG: "อิมแพ็ค" → CORRECT: "บริษัท อิมแพ็ค เอ็กซิบิชั่น แมเนจเม้นท์ จำกัด"
1. Bank Slip (สลิปโอนเงิน / เติมเงิน / ชำระบิล):
   - CRITICAL: Extract the EXACT transfer/payment amount into BOTH `net_amount` AND `total_amount` (e.g. 50.00).
   - If the slip is for a top-up, promptpay, wallet (G-Wallet/TrueMoney), or bill payment, extract the transaction amount into `net_amount` and `total_amount`. NEVER leave `net_amount` as 0 if an amount is shown.
   - Extract exact sender_bank/receiver_bank in English. Check logos. For Bill Payment, E-Wallet, or PromptPay without receiver bank logo, set receiver_bank="-".
2. Receipt/Invoice/PaymentVoucher/WHT:
   - `vendor_tax_id` and `tax_id` = เลขที่ภาษี 13 หลักของ **ผู้รับเงิน/ผู้ขาย** เท่านั้น (ห้ามใส่เลขของผู้จ่ายเงิน/บริษัทที่ออกเอกสาร).
   - PaymentVoucher (ใบสำคัญจ่าย): ผู้รับเงิน = บุคคลหรือบริษัทที่อยู่ใต้หัวข้อ "ผู้ขาย" หรือ "ผู้รับเงิน" → ใช้เลขภาษีของคนนั้น ไม่ใช่บริษัทที่ออกเอกสาร.
   - บุคคลธรรมดา → ใช้เลขบัตรประชาชน 13 หลัก.
   - `gross_amount` = ยอดก่อน VAT (pre-VAT subtotal).
   - `total_amount` = ยอดรวม VAT (gross_amount + vat_amount = จำนวนเงินทั้งสิ้น).
   - `net_amount` = ยอดที่จ่ายจริง หลังหัก WHT (total_amount - wht_amount).
   - `wht_amount`, `vat_amount` are critical! WHT=หัก ณ ที่จ่าย.
   - `sender_address` = ที่อยู่จริงของผู้ขาย (ถนน/ตำบล/จังหวัด) ONLY — ห้ามใส่ชื่อบุคคล/เบอร์/อีเมล.
   - ชื่อผู้ติดต่อ → `contact`. เบอร์โทร → `phone`. อีเมล → `email`. ห้ามปนกับ address.
3. Statement: Extract ALL rows into `transactions` (date, time, description, details, withdrawal, deposit, balance, channel, ref_number, counterparty).
4. ID Card: Extract `id_number`, names (TH/EN), `birth_date`, `gender`, `address`, `laser_id`.
5. ALWAYS extract `appr_code` (Auth Code/Approval Code) to prevent duplicates.
6. QR Code Slip Verification: Extract raw EMVCo string payload (usually starts with '000201') into 'qr_payload', or '-' if not visible.
7. Use "-" for missing strings, 0 for missing numbers. Output JSON ONLY.
8. SLIP FRAUD & TAMPER DETECTION:
   - If ANY sign of tampering/parody/meme slip (e.g. Warren Buffett, Elon Musk, Batman, edited fonts): set `is_suspicious`: true and explain in `summary`. Otherwise set `is_suspicious`: false.""" + custom_rules_str
        if pdf_text:
            prompt += f"\n\nEMBEDDED PDF TEXT (extracted directly from PDF for accuracy):\n{pdf_text}\n"
    
    # 🚀 Primary: Gemini Structured Output (JSON Schema + Locked Enum, temperature=0.0)
    # Note: do NOT call load_dotenv(override=True) here (breaks tz_fix & runtime env overrides)
    full_response = ""
    if HAS_NEW_SDK:
        direct_keys = []
        for env_k in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_BACKUP"):
            k_val = (os.environ.get(env_k) or "").strip()
            if k_val and k_val not in direct_keys:
                direct_keys.append(k_val)

        structured_models = ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-flash-latest", "gemini-3.5-flash"]
        schema = _build_ocr_response_schema()
        for d_key in direct_keys:
            try:
                d_client = genai.Client(api_key=d_key, http_options=types.HttpOptions(timeout=25000))
            except Exception:
                continue
            for d_model in structured_models:
                try:
                    contents_parts = [types.Part.from_text(text=prompt)]
                    if content_data:
                        contents_parts.append(types.Part.from_bytes(data=content_data, mime_type=mime_type))
                    cfg_kwargs = {
                        "system_instruction": "You are a strict Thai accounting document OCR and classification engine. Follow the JSON schema exactly.",
                        "temperature": 0.0,
                        "response_mime_type": "application/json",
                        "response_json_schema": schema,
                    }
                    if "gemini-3" in d_model or "latest" in d_model:
                        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="MINIMAL")
                    cfg = types.GenerateContentConfig(**cfg_kwargs)
                    res_obj = d_client.models.generate_content(
                        model=d_model,
                        contents=contents_parts,
                        config=cfg,
                    )
                    if res_obj and res_obj.text and "{" in res_obj.text:
                        full_response = res_obj.text
                        logger.info(f"✅ Structured OCR succeeded with {d_model}")
                        break
                except Exception as e_struct:
                    err_s = str(e_struct).lower()
                    logger.warning(f"⚠️ Structured OCR {d_model} failed: {e_struct}")
                    # If this key hit quota/auth failure, rotate immediately to the next API key
                    if any(tok in err_s for tok in ("429", "resource_exhausted", "quota", "api_key_invalid", "403")):
                        break
                    continue
            if "{" in full_response and "}" in full_response:
                break

    # Fallback 1: Legacy streaming provider (in case Structured Output failed or SDK unavailable)
    if not ("{" in full_response and "}" in full_response):
        try:
            gemini = GeminiProvider()
            for chunk in gemini.chat_stream(prompt, [], "You are a professional accounting AI. Output JSON only.", image_data=content_data, mime_type=mime_type):
                full_response += chunk
        except Exception as e:
            logger.warning(f"⚠️ Streaming Gemini fallback failed: {e}")

    logger.debug(f"AI Raw Response ({len(full_response)} chars): {full_response[:500]}...")

    # Helper to attach local OCR text when AI completely failed
    local_ocr_text = pdf_text
    if not ("{" in full_response and "}" in full_response) and not is_audio:
        try:
            import ocr_service
            if mime_type.startswith("image/") and content_data:
                import io
                from PIL import Image
                local_ocr_text = ocr_service.ocr_image(Image.open(io.BytesIO(content_data))) or local_ocr_text
        except Exception as _ocr_e:
            logger.debug(f"Local Tesseract fallback skipped: {_ocr_e}")

    import re
    parsed_result = None
    try:
        cleaned_resp = full_response.strip()
        if cleaned_resp.startswith("```json"):
            cleaned_resp = cleaned_resp[7:].strip()
        if cleaned_resp.endswith("```"):
            cleaned_resp = cleaned_resp[:-3].strip()

        start_idx = cleaned_resp.find('{')
        end_idx = cleaned_resp.rfind('}')
        json_str = cleaned_resp[start_idx:end_idx + 1] if (start_idx != -1 and end_idx != -1) else (cleaned_resp[start_idx:] if start_idx != -1 else "")

        if json_str:
            try:
                parsed_result = json.loads(json_str, strict=False)
            except Exception:
                cleaned = re.sub(r'```json\s*', '', json_str)
                cleaned = re.sub(r'```\s*', '', cleaned)
                try:
                    parsed_result = json.loads(cleaned, strict=False)
                except Exception:
                    parsed_result = None

        if parsed_result is None:
            # Regex fallback (never guesses category from smart_name prefix!)
            parsed_result = {
                "category": "Other",
                "confidence": 0.40,
                "extracted_data": {},
                "summary": "สแกนเอกสารด้วยโหมดสำรอง (กรุณาตรวจสอบหมวดหมู่และยอดเงิน)",
            }
            search_target = json_str or full_response
            cat_match = re.search(r'"category"\s*:\s*"([^"]+)"', search_target)
            if cat_match:
                parsed_result["category"] = cat_match.group(1)
            amt_match = re.search(r'"(?:net_amount|total_amount|amount|gross_amount|transfer_amount)"\s*:\s*([\d.]+)', search_target)
            if amt_match:
                try:
                    amt_val = float(amt_match.group(1))
                    if amt_val > 0:
                        parsed_result["extracted_data"]["net_amount"] = amt_val
                except (ValueError, TypeError):
                    pass
            if not parsed_result["extracted_data"].get("net_amount"):
                sum_text = local_ocr_text or search_target
                sum_m = re.search(r'(?:จำนวน|ยอดเงิน|ยอดโอน|ยอดสุทธิ|ยอดรวม|เป็นเงิน)?\s*([\d,]+(?:\.\d{1,2})?)\s*(?:บาท|THB)', sum_text)
                if sum_m:
                    try:
                        s_amt = float(sum_m.group(1).replace(',', '').strip())
                        if s_amt > 0:
                            parsed_result["extracted_data"]["net_amount"] = s_amt
                    except (ValueError, TypeError):
                        pass
            for fld in ("sender", "receiver", "date", "ref_number"):
                fm = re.search(rf'"{fld}"\s*:\s*"([^"]+)"', search_target)
                if fm:
                    parsed_result["extracted_data"][fld] = fm.group(1)
            sum_match = re.search(r'"summary"\s*:\s*"([^"]+)"', search_target)
            if sum_match:
                parsed_result["summary"] = sum_match.group(1)
    except Exception as e:
        parsed_result = {
            "category": "Other",
            "confidence": 0.0,
            "extracted_data": {},
            "summary": f"❌ JSON Parse Error: {str(e)}",
        }

    return verify_and_normalize_classification(
        parsed_result,
        raw_text=local_ocr_text,
        qr_decoded=qr_decoded,
        custom_rules=custom_rules,
    )


def get_provider():
    """Returns the configured AI provider based on environment variables."""
    provider_type = os.environ.get("AI_PROVIDER", "groq").lower()
    api_key = os.environ.get("GEMINI_API_KEY")
    groq_key = os.environ.get("GROQ_API_KEY")

    if provider_type == "gemini" and api_key:
        return GeminiProvider(api_key)
    elif provider_type == "groq" and groq_key:
        return GroqProvider(groq_key)
    return GeminiProvider(api_key or "dummy")

def generate_response(question: str, history: list = None, system_prompt: str = "") -> str:
    """Helper to get a full response (non-streaming) from the configured provider."""
    provider = get_provider()
    history = history or []
    full_response = ""
    try:
        for chunk in provider.chat_stream(question, history, system_prompt):
            full_response += chunk
    except StreamTruncatedError as ste:
        logger.warning(f"⚠️ generate_response truncated after {len(full_response)} chars: {ste}")
        raise
    return strip_think_tags(full_response)

generate_chat_response = generate_response

