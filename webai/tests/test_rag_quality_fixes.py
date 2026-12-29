# -*- coding: utf-8 -*-
"""
Behavioral tests for the 5 AI/RAG quality fixes:
1. Greeting / short-query guard (no longer skips 'Duit', 'phishing', 'shipping')
2. Follow-up expansion with bot-turn entity extraction ('ขอรายระเอียกทั้งหมด', 'Thumtoe ล่ะ')
3. Fuzzy / normalized filename & keyword boost ('Thumtoe' -> thumb_toe, 'สินค่า' -> สินค้า)
4. Multi-org isolation preserved during filename & keyword boost
5. No 100-chunk truncation in KB inventory / filename discovery
"""
import os
import sys
import tempfile
import shutil
import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_tests_rag_quality_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_rag_q.db")
os.environ["DATA_DIR"] = _TMP_DIR

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import rag_query  # noqa: E402
import rag_engine  # noqa: E402


class _FakeEmbeddingFn:
    def __call__(self, texts):
        # Simple deterministic 8-dim vector so PurePythonVectorStore works offline with 0 API calls
        out = []
        for t in texts:
            v = [0.0] * 8
            for idx, ch in enumerate(str(t or "").lower()):
                v[idx % 8] += (ord(ch) % 31) / 31.0
            norm = sum(x * x for x in v) ** 0.5 or 1.0
            out.append([x / norm for x in v])
        return out


@pytest.fixture(scope="module")
def fake_kb():
    store_path = os.path.join(_TMP_DIR, "chroma_db_fallback.json")
    ef = _FakeEmbeddingFn()
    col = rag_engine.PurePythonVectorStore(ef, store_path)

    # Seed 110 filler chunks for Org 2 FIRST (simulating salary.data.csv + ทก01V2.pdf > 100 chunks!)
    filler_ids, filler_docs, filler_metas = [], [], []
    for i in range(110):
        filler_ids.append(f"org2_filler_{i}")
        filler_docs.append(f"แถวเงินเดือนพนักงานคนที่ {i} แผนกบัญชี ฐานเงินเดือน 30000 บาท")
        filler_metas.append({"file_id": "f_salary", "source": "salary.data.csv", "organization_id": 2, "department": "General", "location": f"Row {i}"})
    col.upsert(ids=filler_ids, documents=filler_docs, metadatas=filler_metas)

    # Seed Org 2 product manuals AFTER chunk #110 (these were invisible before the limit=100 fix!)
    col.upsert(
        ids=["org2_duit_1", "org2_thumb_1", "org1_secret_1"],
        documents=[
            "คู่มือสินค้า duit (ดูอิท) น้ำพุแมวอัจฉริยะจากเกาหลี จุดเด่น: ไส้กรอง 3 ชั้น เงียบพิเศษ ประกันศูนย์ไทย 1 ปี ราคา 1,890 บาท",
            "คู่มือสินค้า Thumb Toe ถุงเท้าพิลาทิสกันลื่น ปุ่มซิลิโคนเต็มฝ่าเท้า ผ้าคอตตอนระบายอากาศดีเยี่ยม ราคาคู่ละ 390 บาท",
            "เอกสารลับองค์กร 1 เกี่ยวกับ duit และ Thumb Toe ของคู่แข่ง ห้ามรั่วไปองค์กร 2",
        ],
        metadatas=[
            {"file_id": "f_duit", "source": "คู่มือสินค้า_duit_น้ำพุแมว.txt", "organization_id": 2, "department": "General", "location": "Section 1"},
            {"file_id": "f_thumb", "source": "คู่มือสินค้า_thumb_toe_ถุงเท้าพิลาทิส.txt", "organization_id": 2, "department": "General", "location": "Section 1"},
            {"file_id": "f_org1", "source": "คู่มือสินค้า_duit_ลับ.txt", "organization_id": 1, "department": "General", "location": "Section 1"},
        ],
    )

    class _DummyKB:
        collection = col
        def is_key_valid(self):
            return True
        def query(self, question, n_results=5, where=None):
            res = self.collection.query(query_texts=[question], n_results=n_results, where=where)
            docs = (res.get("documents") or [[]])[0]
            metas = (res.get("metadatas") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]
            return [{"text": d, "score": max(0.0, 1.0 - dist / 1.5), **(m or {})} for d, m, dist in zip(docs, metas, dists)]

    _DummyKB.hybrid_query = rag_engine.KnowledgeBase.hybrid_query

    orig_get_kb = rag_engine._get_kb
    rag_engine._get_kb = lambda: _DummyKB()
    yield _DummyKB()
    rag_engine._get_kb = orig_get_kb
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def test_greeting_guard_does_not_skip_real_short_queries():
    assert rag_query.is_greeting_or_noise("สวัสดีครับ") is True
    assert rag_query.is_greeting_or_noise("hi") is True
    assert rag_query.is_greeting_or_noise("ขอบคุณค่ะ") is True

    # Real short/english queries that previously failed len > 5 or `"hi" in q`
    assert rag_query.is_greeting_or_noise("Duit") is False
    assert rag_query.is_greeting_or_noise("phishing") is False
    assert rag_query.is_greeting_or_noise("shipping") is False
    assert rag_query.is_greeting_or_noise("50 ทวิ") is False


def test_followup_expansion_extracts_bot_entities_on_detail_request():
    history = [
        {"role": "user", "text": "ขอชื่อสินค้า"},
        {"role": "bot", "text": "พี่คะ สินค้าหลักของบริษัทเรามี 2 แบรนด์ คือ **duit** (น้ำพุแมว) และ **Thumb Toe** (ถุงเท้าพิลาทิส) ค่ะ"},
    ]
    assert rag_query.is_followup_query("ขอรายระเอียกทั้งหมด") is True
    expanded = rag_query.build_search_query("ขอรายระเอียกทั้งหมด", history)
    assert "duit" in expanded.lower()
    assert "thumb toe" in expanded.lower()
    assert "ขอรายระเอียกทั้งหมด" in expanded


def test_retrieve_short_brand_and_typo_queries_beyond_100_chunks(fake_kb):
    where_org2 = {"organization_id": 2}

    # 1. Short query "Duit" (4 chars) -> retrieves duit manual despite being after chunk 110
    ctx1, src1 = rag_engine.retrieve_context("Duit", where=where_org2)
    assert "น้ำพุแมวอัจฉริยะ" in ctx1
    assert any("duit" in s["name"].lower() for s in src1)
    assert "องค์กร 1" not in ctx1

    # 2. Typo query "Thumtoe ล่ะ" -> fuzzy matches thumb_toe manual
    ctx2, src2 = rag_engine.retrieve_context("Thumtoe ล่ะ", where=where_org2)
    assert "ถุงเท้าพิลาทิสกันลื่น" in ctx2
    assert any("thumb_toe" in s["name"].lower() for s in src2)
    assert "องค์กร 1" not in ctx2

    # 3. Thai typo "เกี่ยวกับสินค่า" -> fuzzy matches สินค้า in both product manuals
    ctx3, src3 = rag_engine.retrieve_context("เกี่ยวกับสินค่า", where=where_org2)
    assert "น้ำพุแมว" in ctx3 or "ถุงเท้าพิลาทิส" in ctx3
    assert "องค์กร 1" not in ctx3

    # 4. Follow-up "ขอรายระเอียกทั้งหมด" after bot listed duit & Thumb Toe -> retrieves BOTH manuals!
    history = [
        {"role": "user", "text": "ขอชื่อสินค้า"},
        {"role": "bot", "text": "สินค้าหลักมี 2 แบรนด์ คือ **duit** (น้ำพุแมว) และ **Thumb Toe** (ถุงเท้าพิลาทิส)"},
    ]
    ctx4, src4 = rag_engine.retrieve_context("ขอรายระเอียกทั้งหมด", where=where_org2, history=history)
    assert "น้ำพุแมวอัจฉริยะ" in ctx4
    assert "ถุงเท้าพิลาทิสกันลื่น" in ctx4
    assert "องค์กร 1" not in ctx4
