# -*- coding: utf-8 -*-
"""
Tests for Reply Assistant security, permissions, category/file scoping,
anti-hallucination / anti-internal-leak prompt guardrails, and output checks.
"""
import json
import os
import sys
import pytest

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)


@pytest.fixture()
def ra_app(tmp_path, monkeypatch):
    db_file = str(tmp_path / "ra_test.db")
    monkeypatch.setenv("DB_PATH", db_file)
    monkeypatch.setenv("SECRET_KEY", "test-secret-ra-9876543210")
    monkeypatch.setenv("FLASK_ENV", "testing")

    import database
    import billing
    import db.connection as db_conn
    import db.orgs as db_orgs
    monkeypatch.setattr(db_conn, "DB_PATH", db_file)
    monkeypatch.setattr(db_orgs, "DB_PATH", db_file)
    monkeypatch.setattr(database, "DB_PATH", db_file)
    monkeypatch.setattr(billing, "DB_PATH", db_file)
    database.init_db()

    import app_server
    app = app_server.app
    app.config["TESTING"] = True

    org_id, _ = database.create_organization("ShopTestCo", owner_username="ra_owner")
    conn = database._get_conn()
    conn.execute("UPDATE organizations SET plan = 'business' WHERE id = ?", (org_id,))
    conn.commit()
    conn.close()

    database.admin_create_user("ra_owner", "Pass1234!", role="user", display_name="Owner")
    database.admin_create_user("ra_staff", "Pass1234!", role="user", display_name="Staff")
    database.admin_create_user("ra_nokb", "Pass1234!", role="user", display_name="No KB")

    database.add_org_member(org_id, "ra_owner", role="admin")
    database.add_org_member(org_id, "ra_staff", role="member", department="Sales")
    database.add_org_member(org_id, "ra_nokb", role="member", department="Sales")

    database.apply_org_member_permissions_preset(org_id, "ra_staff", {"can_view_kb": True})
    # ra_nokb has can_view_kb = False

    # Create two restricted categories: Sales/Product (101 -> Sales) & Finance/Payroll (102 -> Finance)
    from db import org_features
    conn = database._get_conn()
    conn.execute("UPDATE user_profiles SET department = 'Sales' WHERE username = 'ra_staff'")
    conn.execute("INSERT INTO kb_categories (id, name, visibility, organization_id, created_by) VALUES (101, 'สินค้าและบริการ', 'restricted', ?, 'ra_owner')", (org_id,))
    conn.execute("INSERT INTO kb_categories (id, name, visibility, organization_id, created_by) VALUES (102, 'เงินเดือน HR', 'restricted', ?, 'ra_owner')", (org_id,))
    conn.commit()
    conn.close()
    org_features.set_category_departments(101, ["Sales"])
    org_features.set_category_departments(102, ["Finance"])

    return {"app": app, "org_id": org_id}


def _sess(client, user, org_id, org_role="member"):
    with client.session_transaction() as s:
        s["user"] = user
        s["role"] = "user"
        s["org_id"] = org_id
        s["org_role"] = org_role
        s["_csrf_token"] = "csrf-ra-tok"


def test_reply_assistant_prompt_guardrails_and_sales_no_coupon_hallucination(ra_app, monkeypatch):
    app, org_id = ra_app["app"], ra_app["org_id"]
    import rag_engine
    import ai_providers

    captured = {}

    def fake_retrieve(question, where=None, history=None, search_query=None):
        captured["where"] = where
        ctx = (
            "[เอกสารอ้างอิง 1] แหล่งที่มา: 691080_IT_Artificial_intelligence_Chatbot_for_Organization (13).pdf [Page 73]\n"
            "เนื้อหา: ปัญหา Rate Limiting และ API Webhook timeout มากกว่า 3 วินาที จากฐานข้อมูลเวกเตอร์ และ LLM\n\n"
            "[เอกสารอ้างอิง 2] แหล่งที่มา: คู่มือสินค้า_duit.txt [Document]\n"
            "เนื้อหา: น้ำพุแมว duit รับประกันปั๊ม 1 ปี"
        )
        srcs = [
            {"file_id": "f_thesis", "name": "691080_IT_Artificial_intelligence_Chatbot_for_Organization (13).pdf", "location": "Page 73"},
            {"file_id": "f_duit", "name": "คู่มือสินค้า_duit.txt", "location": "Document"},
        ]
        return ctx, srcs

    def fake_generate(prompt):
        captured["prompt"] = prompt
        return json.dumps({
            "draft": "สวัสดีค่ะ ขออภัยในความไม่สะดวกนะคะ รบกวนแจ้งหมายเลขคำสั่งซื้อเพื่อให้ทีมงานตรวจสอบสถานะการจัดส่งให้โดยด่วนค่ะ",
            "tips": "ยังไม่มีข้อมูลขนส่งเฉพาะในคลัง กรุณาเช็กเลขพัสดุก่อนตอบลูกค้า",
            "used_kb": False,
        }, ensure_ascii=False)

    monkeypatch.setattr(rag_engine, "list_files", lambda org_id=None: [
        {"file_id": "f_thesis", "name": "691080_IT_Artificial_intelligence_Chatbot_for_Organization (13).pdf", "category_id": None},
        {"file_id": "f_duit", "name": "คู่มือสินค้า_duit.txt", "category_id": 101},
    ])
    monkeypatch.setattr(rag_engine, "retrieve_context", fake_retrieve)
    monkeypatch.setattr(ai_providers, "generate_response", fake_generate)

    with app.test_client() as c:
        _sess(c, "ra_staff", org_id, "member")
        r = c.post(
            "/api/reply-assistant/generate",
            json={"query": "ทำไมส่งของช้าจัง", "tone": "sales", "scope": ""},
            headers={"X-CSRF-Token": "csrf-ra-tok"},
        )
        assert r.status_code == 200
        body = r.get_json()
        assert body["ok"] is True
        assert body["used_kb"] is False
        assert body["sources"] == []
        # Verify internal thesis file was stripped before sending to prompt
        assert "API Webhook timeout มากกว่า 3 วินาที" not in captured["prompt"]
        assert "691080_IT_Artificial_intelligence_Chatbot" not in captured["prompt"]
        assert "น้ำพุแมว duit" in captured["prompt"]
        assert "ShopTestCo" in captured["prompt"]
        assert "<customer_message>" in captured["prompt"]
        # Verify sales tone no longer instructs AI to invent coupons or 20% urgency promos
        assert "เช่น เสนอสิทธิพิเศษจำนวนจำกัดหรือคูปอง" not in captured["prompt"]
        assert "ห้ามคิดโปรโมชั่น ส่วนลด คูปอง" in captured["prompt"]
        # Verify department-aware get_rag_filter was used
        assert "$and" in captured["where"]


def test_reply_assistant_kb_permission_and_category_isolation(ra_app, monkeypatch):
    app, org_id = ra_app["app"], ra_app["org_id"]
    import rag_engine
    import ai_providers

    monkeypatch.setattr(rag_engine, "list_files", lambda org_id=None: [
        {"file_id": "f_sales", "name": "สินค้า.txt", "category_id": 101},
        {"file_id": "f_hr_secret", "name": "salary_2026.csv", "category_id": 102},
    ])
    monkeypatch.setattr(rag_engine, "retrieve_context", lambda q, where=None: ("สินค้าพร้อมส่ง", [{"file_id": "f_sales", "name": "สินค้า.txt", "location": "Doc"}]))
    monkeypatch.setattr(ai_providers, "generate_response", lambda p: json.dumps({"draft": "สินค้าพร้อมส่งค่ะ", "tips": "ok", "used_kb": True}))

    # 1. User without can_view_kb blocked from KB search, allowed in __none__ mode
    with app.test_client() as c:
        _sess(c, "ra_nokb", org_id, "member")
        assert c.post("/api/reply-assistant/generate", json={"query": "ส่งกี่วัน", "scope": ""}, headers={"X-CSRF-Token": "csrf-ra-tok"}).status_code == 403
        assert c.post("/api/reply-assistant/generate", json={"query": "ส่งกี่วัน", "scope": "__none__"}, headers={"X-CSRF-Token": "csrf-ra-tok"}).status_code == 200

    # 2. Sales staff cannot access restricted Finance/HR file or category
    with app.test_client() as c:
        _sess(c, "ra_staff", org_id, "member")
        assert c.post("/api/reply-assistant/generate", json={"query": "เงินเดือน", "scope": "f_hr_secret"}, headers={"X-CSRF-Token": "csrf-ra-tok"}).status_code == 403
        assert c.post("/api/reply-assistant/generate", json={"query": "เงินเดือน", "scope": "cat:102"}, headers={"X-CSRF-Token": "csrf-ra-tok"}).status_code == 403
        # Allowed category succeeds and returns sources
        r_ok = c.post("/api/reply-assistant/generate", json={"query": "มีของไหม", "scope": "cat:101"}, headers={"X-CSRF-Token": "csrf-ra-tok"})
        assert r_ok.status_code == 200
        assert r_ok.get_json()["used_kb"] is True
        assert r_ok.get_json()["sources"][0]["name"] == "สินค้า.txt"


def test_reply_assistant_leak_warning_flagged_on_jargon(ra_app, monkeypatch):
    app, org_id = ra_app["app"], ra_app["org_id"]
    import ai_providers

    monkeypatch.setattr(ai_providers, "generate_response", lambda p: json.dumps({
        "draft": "ขออภัยค่ะ ระบบ OrgChat AI เกิด Rate Limiting ชั่วคราว โทร 02-xxxx-xxxx",
        "tips": "ตรวจสอบ",
        "used_kb": False,
    }))

    with app.test_client() as c:
        _sess(c, "ra_owner", org_id, "admin")
        r = c.post(
            "/api/reply-assistant/generate",
            json={"query": "ส่งของช้า", "scope": "__none__"},
            headers={"X-CSRF-Token": "csrf-ra-tok"},
        )
        assert r.status_code == 200
        body = r.get_json()
        assert "⚠️" in body["warning"]
