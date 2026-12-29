# -*- coding: utf-8 -*-
"""
RAG Query Rewriting Helper for OrgChat AI.
Handles conversational follow-up questions (e.g. "ทำไมจะไม่มีไปเช็คดู", "แล้วอีเมลล่ะ", "อันนั้นเท่าไหร่")
by expanding search queries with context from recent user turns, ensuring Chroma/vector search
retrieves the relevant documents even when follow-up queries lack standalone keywords.
"""

import re
import logging

logger = logging.getLogger("rag_query")

# Connective words and reference markers in Thai/English that strongly signal a follow-up query
_FOLLOWUP_PREFIXES = (
    "แล้ว", "แล้วถ้า", "แล้วมี", "แล้วของ", "แล้วอัน", "แล้วเรื่อง",
    "ทำไม", "ทำไมจะไม่มี", "ทำไมไม่มี", "ทำไมถึง",
    "แล้วใคร", "ใครเป็น", "แล้วทำไม", "แล้วที่ไหน",
    "อันนั้น", "อันนี้", "สิ่งนั้น", "ข้อนั้น",
    "เช็คดู", "เช็กดู", "ไปดู", "ลองดู", "ตรวจดู",
    "ไหน", "ตรงไหน", "ที่ไหน", "มีไหม", "มีมั้ย", "มีป่าว",
    "เท่าไหร่", "กี่วัน", "ยังไง", "อย่างไร",
    "why", "what about", "how about", "and", "then", "which one", "who is",
)

_FOLLOWUP_SUFFIXES = (
    "ล่ะ", "ละ", "ด้วย", "เหมือนกัน", "นั้น", "นี้", "หละ", "บ้าง",
)

# Requests asking to elaborate/detail whatever was just mentioned in previous turns
_DETAIL_FOLLOWUP_MARKERS = (
    "รายละเอียด", "รายระเอียด", "รายระเอียก", "รายระเอีย",
    "เพิ่มเติม", "ทั้งหมด", "เจาะลึก", "อธิบายเพิ่ม", "บอกเพิ่ม",
    "ขอข้อมูลเพิ่ม", "มีอะไรอีก", "สเปค", "สเปก", "spec",
    "details", "more info", "tell me more", "elaborate", "all of them",
)


def is_greeting_or_noise(text: str) -> bool:
    """Check if text is purely a greeting, polite particle, addressing words, or conversational acknowledgment."""
    if not text:
        return True
    t_clean = text.strip().lower()
    # Strip common Thai polite particles, addressing terms (พี่, น้อง, ทุกคน), trailing spaces, and emphasis symbols
    t_base = re.sub(r'(?:ครับ|ค่ะ|คะ|นะครับ|นะคะ|นะ|ค้าบ|จ้า|จ้ะ|คับ|ผมนาย|ดิฉัน|ๆ|พี่|น้อง|ทุกคน|ท่าน|ผม|หนู|\s)+$', '', t_clean).strip()
    t_base = re.sub(r'^(?:น้อง|พี่)\s*', '', t_base).strip()
    greetings = {
        "สวัสดี", "หวัดดี", "ฮัลโหล", "ฮาโหล", "มอนิ่ง", "อรุณสวัสดิ์",
        "ดี", "hello", "hi", "hey", "hi there", "hello there", "ok", "โอเค", "ครับ", "ค่ะ", "คะ",
        "ขอบคุณ", "ขอบใจ", "บาย", "ลาก่อน"
    }
    if t_base in greetings or t_clean in greetings:
        return True
    full_greetings = {
        "สวัสดีครับ", "สวัสดีค่ะ", "สวัสดีคับ", "สวัสดีคะ", "สวัสดีจ้า", "สวัสดีค่า", "สวัสดีค้าบ",
        "สวัสดีครับพี่", "สวัสดีค่ะพี่", "สวัสดีพี่ๆ", "สวัสดีทุกคน", "สวัสดีครับผม",
        "หวัดดีครับ", "หวัดดีค่ะ", "หวัดดีคับ", "หวัดดีครับพี่", "ดีครับ", "ดีค่ะ", "ดีคับ", "ดีจ้า", "ดีครับพี่",
        "ขอบคุณครับ", "ขอบคุณค่ะ", "ขอบคุณคับ", "โอเคครับ", "โอเคค่ะ",
    }
    return t_clean in full_greetings


def is_followup_query(question: str) -> bool:
    """
    Determine if a user question is likely a follow-up referring to earlier conversation turns.
    Returns True if:
    - Starts with connective/follow-up words (e.g., 'แล้วอีเมลล่ะ', 'ทำไมจะไม่มี')
    - Ends with reference particles ('...ล่ะ', '...ด้วย') and is relatively short (< 40 chars)
    - Is very short (< 25 chars) and doesn't contain a clear independent subject
    """
    if not question:
        return False

    q_strip = question.strip().lower()
    
    # 1. Direct prefix matches
    for prefix in _FOLLOWUP_PREFIXES:
        if q_strip.startswith(prefix):
            return True

    # 2. Suffix matches on short queries
    if len(q_strip) <= 40:
        for suffix in _FOLLOWUP_SUFFIXES:
            if q_strip.endswith(suffix):
                return True

    # 2b. Detail / elaboration follow-ups (e.g. "ขอรายละเอียดทั้งหมด", "ขอรายระเอียกทั้งหมด", "เพิ่มเติมหน่อย")
    if len(q_strip) <= 50:
        for marker in _DETAIL_FOLLOWUP_MARKERS:
            if marker in q_strip:
                return True

    # 3. Very short query (< 25 chars) without standalone context
    clean = re.sub(r'[0-9๐-๙\s\W_]', '', q_strip)
    if len(clean) < 15 and not is_greeting_or_noise(q_strip):
        return True

    return False


_BOT_ENTITY_STOPWORDS = {
    "ครับ", "ค่ะ", "คะ", "นะคะ", "นะครับ", "พี่", "พี่คะ", "น้อง", "น้องพั้นซ์", "น้องพั้น",
    "บริษัท", "ระบบ", "ข้อมูล", "เอกสาร", "แบรนด์", "สินค้า", "หลัก", "ตอนนี้", "สามารถ",
    "กรุณา", "แนะนำ", "เพิ่มเติม", "ทั้งหมด", "รายละเอียด", "ดังนี้", "ต่อไปนี้",
    "the", "and", "for", "with", "that", "this", "from", "have", "are", "was", "not",
}


def extract_recent_bot_entities(history: list, max_turns: int = 1, max_chars: int = 120) -> str:
    """
    Extract salient subject/product/entity terms from the assistant's most recent reply
    so follow-ups like 'ขอรายละเอียดทั้งหมด' or 'Thumtoe ล่ะ' carry forward the exact
    brands/topics the AI just named (e.g. 'duit', 'Thumb Toe', 'น้ำพุแมว', 'ถุงเท้าพิลาทิส').
    """
    if not history or not isinstance(history, list):
        return ""

    bot_texts = []
    for item in reversed(history):
        role = ""
        text = ""
        if isinstance(item, dict):
            role = str(item.get("role") or item.get("sender") or "")
            text = str(item.get("text") or item.get("content") or "")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            role = str(item[0])
            text = str(item[1])
        if role.lower() not in ("model", "bot", "assistant", "ai-assistant"):
            continue
        t = text.strip()
        if not t or is_greeting_or_noise(t):
            continue
        # Skip "no info found" apology replies so they don't pollute the next query
        if any(p in t for p in ("ยังไม่มีเอกสาร", "ไม่พบข้อมูล", "ยังไม่มีข้อมูล")):
            continue
        bot_texts.append(t)
        if len(bot_texts) >= max_turns:
            break

    if not bot_texts:
        return ""

    combined = " ".join(reversed(bot_texts))
    # Strip markdown links/punctuation while preserving Thai & Latin words
    terms = []
    seen = set()

    def _add(term: str):
        t = term.strip(" .,;:()[]{}\"'`*_•-")
        if len(t) < 2 or t.lower() in _BOT_ENTITY_STOPWORDS or t.lower() in seen:
            return
        seen.add(t.lower())
        terms.append(t)

    # 1. Bolded or quoted phrases in bot output (highest signal: e.g. **duit**, **Thumb Toe**)
    for m in re.findall(r'\*\*([^*]{2,40})\*\*', combined):
        _add(m)
    for m in re.findall(r'[「"“]([^」"”]{2,40})[」"”]', combined):
        _add(m)

    # 2. Latin brand/product identifiers (e.g., duit, Thumb Toe, CRM, WHT)
    for m in re.findall(r'[A-Za-z][A-Za-z0-9_.\-]{2,}(?:\s+[A-Za-z][A-Za-z0-9_.\-]{1,})?', combined):
        if m.lower() not in _BOT_ENTITY_STOPWORDS:
            _add(m)

    # 3. Parenthesized explanations often hold Thai product names, e.g., (น้ำพุแมว), (ถุงเท้าพิลาทิส)
    for m in re.findall(r'\(([^()]{2,35})\)', combined):
        _add(m)

    # 4. Fallback: meaningful Thai words via pythainlp or regex
    if len(terms) < 4:
        try:
            import pythainlp
            for tok in pythainlp.word_tokenize(combined[:300], engine="newmm"):
                tok_c = tok.strip()
                if len(tok_c) >= 3 and re.search(r'[\u0e00-\u0e7f]', tok_c):
                    _add(tok_c)
                    if len(terms) >= 8:
                        break
        except Exception:
            for m in re.findall(r'[\u0e00-\u0e7f]{3,20}', combined[:300]):
                _add(m)
                if len(terms) >= 8:
                    break

    out = " ".join(terms)
    return out[:max_chars].strip()


def extract_recent_user_turns(history: list, max_turns: int = 2) -> list[str]:
    """
    Extract the most recent user queries from conversation history.
    Supports formats:
    - [{'role': 'user', 'text': '...'}, ...]
    - [{'role': 'user', 'content': '...'}, ...]
    - [{'sender': 'username', 'text': '...'}, ...]
    - [('user', 'text'), ...]
    """
    if not history or not isinstance(history, list):
        return []

    user_texts = []
    # Traverse backwards to get the most recent turns
    for item in reversed(history):
        text = ""
        role = ""
        if isinstance(item, dict):
            role = item.get("role") or item.get("sender") or ""
            text = item.get("text") or item.get("content") or ""
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            role = str(item[0])
            text = str(item[1])

        # Skip assistant / system turns
        if role.lower() in ("model", "bot", "assistant", "ai-assistant", "system"):
            continue

        text_clean = text.strip()
        if not text_clean:
            continue

        # Skip pure greetings or very short commands
        if is_greeting_or_noise(text_clean):
            continue

        user_texts.append(text_clean)
        if len(user_texts) >= max_turns:
            break

    # Return in chronological order
    user_texts.reverse()
    return user_texts


def build_search_query(question: str, history: list = None, max_len: int = 300) -> str:
    """
    Construct an enriched search query for RAG retrieval.
    If the question is standalone and comprehensive, returns it unchanged.
    If it is a conversational follow-up, appends context from recent user questions.
    
    Guarantees:
    - Never throws an exception
    - Never mutates input arguments
    - Bounded length (<= max_len)
    """
    if not question:
        return ""

    q_clean = question.strip()
    if not history:
        return q_clean[:max_len]

    # Check if query needs expansion
    if not is_followup_query(q_clean):
        return q_clean[:max_len]

    recent_turns = extract_recent_user_turns(history, max_turns=2)
    bot_entities = extract_recent_bot_entities(history, max_turns=1)
    if not recent_turns and not bot_entities:
        return q_clean[:max_len]

    # Combine recent user context + bot-mentioned entities with current follow-up question
    combined_parts = []
    seen = set()

    for t in recent_turns:
        # Don't duplicate if current question already contains previous text
        if t.lower() not in seen and t.lower() not in q_clean.lower():
            combined_parts.append(t)
            seen.add(t.lower())

    if bot_entities and bot_entities.lower() not in seen and bot_entities.lower() not in q_clean.lower():
        combined_parts.append(bot_entities)
        seen.add(bot_entities.lower())

    if q_clean.lower() not in seen:
        combined_parts.append(q_clean)

    expanded_query = " ".join(combined_parts).strip()

    # Cap total length while ALWAYS preserving the current question (critical for Thai without spaces)
    if len(expanded_query) > max_len:
        if len(q_clean) >= max_len:
            expanded_query = q_clean[:max_len]
        else:
            budget = max_len - len(q_clean) - 1
            hist_text = " ".join(p for p in combined_parts if p != q_clean).strip()
            if budget > 10 and hist_text:
                expanded_query = f"{hist_text[-budget:].strip()} {q_clean}"
            else:
                expanded_query = q_clean

    logger.debug(f"[RAG Query] Expanded query: '{q_clean}' -> '{expanded_query}'")
    return expanded_query

