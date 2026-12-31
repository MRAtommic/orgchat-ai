# -*- coding: utf-8 -*-
"""
Tests for Product Coherence & Mobile UX features (WP-1 through WP-7):
  - WP-2: /api/dashboard/data returns org office_location from attendance_settings
  - WP-3: GET /api/home/my-tasks unifies assigned open Kanban cards (excludes Done, isolates org, respects disabled_modules)
  - WP-4: POST /api/org/approvals allows plain employees to submit web expense claims (validation, RBAC, notifications)
  - WP-5: POST /api/meetings/manual creates text-only meeting notes with action items & visibility rules
"""
import os
import shutil
import sys
import tempfile

import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_coherence_tests_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "coherence.db")
os.environ["DATA_DIR"] = _TMP_DIR
os.environ["DISABLE_BACKGROUND_TASKS"] = "1"

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
from db import attendance_settings, org_security  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def env():
    org_security.invalidate()
    database.init_db()
    database.kanban_init_db()

    org_a, _ = database.create_organization("ChiangMai Co", "cm_owner")
    database.add_org_member(org_a, "cm_emp", role="member", invited_by="cm_owner", department="Ops")
    database.add_org_member(org_a, "cm_noclaim", role="member", invited_by="cm_owner", department="Ops")
    database.update_user_profile("cm_emp", display_name="Emp CM", department="Ops", org_id=org_a)
    database.admin_update_user("cm_emp", can_view_financial=False, can_claim_expense=True, org_id=org_a)
    database.admin_update_user("cm_noclaim", can_view_financial=False, can_claim_expense=False, org_id=org_a)

    org_b, _ = database.create_organization("Phuket Co", "pk_owner")
    database.add_org_member(org_b, "cm_emp", role="member", invited_by="pk_owner", department="Ops")

    app.config["TESTING"] = True
    yield {"org_a": org_a, "org_b": org_b}
    org_security.invalidate()
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _client(username, org_id, org_role="member"):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = "user"
        sess["org_id"] = org_id
        sess["org_role"] = org_role
        sess["authenticated"] = True
    tok = c.get("/api/csrf-token").get_json().get("csrf_token")
    return c, {"X-CSRF-Token": tok, "Content-Type": "application/json"}


def test_dashboard_office_location_for_weather(env):
    org_a, org_b = env["org_a"], env["org_b"]
    c_a, _ = _client("cm_emp", org_a)
    # Before configuring office coords -> Bangkok fallback
    d0 = c_a.get("/api/dashboard/data").get_json()
    assert d0["ok"] is True
    assert d0["office_location"]["configured"] is False
    assert d0["office_location"]["label"] == "กรุงเทพมหานคร"

    # Pin Chiang Mai office coordinates
    attendance_settings.save_settings(org_a, {
        "office_lat": 18.7883, "office_lng": 98.9853, "radius_m": 200, "work_start_h": 9, "work_start_m": 0
    }, "cm_owner")
    d1 = c_a.get("/api/dashboard/data").get_json()
    assert d1["office_location"]["configured"] is True
    assert abs(d1["office_location"]["lat"] - 18.7883) < 1e-4
    assert abs(d1["office_location"]["lng"] - 98.9853) < 1e-4
    assert d1["office_location"]["label"] == "พื้นที่สำนักงาน"

    # Org B remains unconfigured (isolated)
    c_b, _ = _client("pk_owner", org_b, "admin")
    d_b = c_b.get("/api/dashboard/data").get_json()
    assert d_b["office_location"]["configured"] is False


def test_home_my_tasks_unifies_open_kanban_cards(env):
    org_a, org_b = env["org_a"], env["org_b"]
    org_security.set_disabled_modules(org_a, [], "cm_owner")

    cols = database.kanban_get_board(org_id=org_a)
    assert len(cols) >= 2
    col_todo = cols[0]["id"]
    col_done = next((c["id"] for c in cols if "เสร็จ" in c["title"] or "done" in c["title"].lower()), cols[-1]["id"])

    database.kanban_add_card(col_todo, "Open Assigned Card", assignee="cm_emp", due_date="2027-02-10")
    database.kanban_add_card(col_done, "Finished Card", assignee="cm_emp", due_date="2027-02-10")
    database.kanban_add_card(col_todo, "Other User Card", assignee="cm_owner", due_date="2027-02-10")

    c_emp, _ = _client("cm_emp", org_a)
    res = c_emp.get("/api/home/my-tasks").get_json()
    assert res["ok"] is True
    titles = [c["title"] for c in res["kanban_cards"]]
    assert "Open Assigned Card" in titles
    assert "Finished Card" not in titles
    assert "Other User Card" not in titles

    # Org B sees zero Org A cards
    c_emp_b, _ = _client("cm_emp", org_b)
    assert c_emp_b.get("/api/home/my-tasks").get_json()["kanban_cards"] == []

    # Disabling kanban hides cards
    org_security.set_disabled_modules(org_a, ["kanban"], "cm_owner")
    assert c_emp.get("/api/home/my-tasks").get_json()["kanban_cards"] == []
    org_security.set_disabled_modules(org_a, [], "cm_owner")


def test_employee_web_expense_claim_flow(env):
    org_a = env["org_a"]
    org_security.set_disabled_modules(org_a, [], "cm_owner")

    c_emp, h_emp = _client("cm_emp", org_a)
    # Invalid amount -> 400
    bad = c_emp.post("/api/org/approvals", json={"title": "Taxi", "amount": -50}, headers=h_emp)
    assert bad.status_code == 400

    # Valid claim -> 201
    r = c_emp.post("/api/org/approvals", json={"title": "ค่าแท็กซี่พบลูกค้า", "amount": 350.5, "detail": "บิล #101"}, headers=h_emp)
    assert r.status_code == 201
    body = r.get_json()
    assert body["ok"] is True and body["id"] > 0

    # Employee immediately sees it in /api/home/my-requests
    my_req = c_emp.get("/api/home/my-requests").get_json()
    assert any(x["title"] == "ค่าแท็กซี่พบลูกค้า" and x["status"] == "pending" for x in my_req["expenses"])

    # Owner immediately sees it in /api/home/pending-approvals
    c_own, _ = _client("cm_owner", org_a, "admin")
    pend = c_own.get("/api/home/pending-approvals").get_json()
    assert any(x["title"] == "ค่าแท็กซี่พบลูกค้า" for x in pend["expenses"])

    # User with can_claim_expense=False -> 403
    c_no, h_no = _client("cm_noclaim", org_a)
    r_no = c_no.post("/api/org/approvals", json={"title": "Coffee", "amount": 80}, headers=h_no)
    assert r_no.status_code == 403

    # Disabled dashboard module -> 403
    org_security.set_disabled_modules(org_a, ["dashboard"], "cm_owner")
    r_dis = c_emp.post("/api/org/approvals", json={"title": "Taxi 2", "amount": 100}, headers=h_emp)
    assert r_dis.status_code == 403
    org_security.set_disabled_modules(org_a, [], "cm_owner")


def test_manual_meeting_notes_create_and_visibility(env):
    org_a, org_b = env["org_a"], env["org_b"]
    c_emp, h_emp = _client("cm_emp", org_a)

    # Empty summary -> 400
    r_bad = c_emp.post("/api/meetings/manual", json={"title": "Weekly", "summary": ""}, headers=h_emp)
    assert r_bad.status_code == 400

    # Non-admin requesting visibility='admins' gets downgraded safely to 'private'
    r = c_emp.post("/api/meetings/manual", json={
        "title": "สรุปประชุมวางแผน Q1",
        "meeting_date": "2027-01-05",
        "participants": "ทีม Ops",
        "visibility": "admins",
        "summary": "ตกลงส่งมอบงานสัปดาห์หน้า",
        "action_items": "- ส่งเอกสารลูกค้า\n- ตรวจสต็อกสินค้า",
    }, headers=h_emp)
    assert r.status_code == 201
    m = r.get_json()["meeting"]
    assert m["visibility"] == "private"
    assert len(m["action_items"]) == 2
    assert m["action_items"][0]["task"] == "ส่งเอกสารลูกค้า"

    # Org B cannot view Org A's meeting
    c_b, _ = _client("pk_owner", org_b, "admin")
    assert c_b.get(f"/api/meetings/{m['id']}").status_code == 404


def test_expense_claim_multi_attachments_and_rbac(env):
    import io

    org_a, org_b = env["org_a"], env["org_b"]
    org_security.set_disabled_modules(org_a, [], "cm_owner")

    c_emp, h_emp_json = _client("cm_emp", org_a)
    h_emp_mp = {"X-CSRF-Token": h_emp_json["X-CSRF-Token"]}

    # Minimal valid PNG & PDF payloads
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 16
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"

    # 1. Disallowed extension (.html) -> 400
    r_bad_ext = c_emp.post(
        "/api/org/approvals",
        data={
            "title": "Bad file",
            "amount": "100",
            "files": [(io.BytesIO(b"<html><script>alert(1)</script></html>"), "evil.html")],
        },
        headers=h_emp_mp,
        content_type="multipart/form-data",
    )
    assert r_bad_ext.status_code == 400

    # 2. Spoofed magic bytes (EXE renamed to .png) -> 400
    r_spoof = c_emp.post(
        "/api/org/approvals",
        data={
            "title": "Spoof PNG",
            "amount": "100",
            "files": [(io.BytesIO(b"MZ\x90\x00fake-exe"), "slip.png")],
        },
        headers=h_emp_mp,
        content_type="multipart/form-data",
    )
    assert r_spoof.status_code == 400

    # 3. Exceeds max 5 files -> 400
    r_too_many = c_emp.post(
        "/api/org/approvals",
        data={
            "title": "Too many files",
            "amount": "100",
            "files": [(io.BytesIO(png_bytes), f"r{i}.png") for i in range(6)],
        },
        headers=h_emp_mp,
        content_type="multipart/form-data",
    )
    assert r_too_many.status_code == 400

    # 3b. Real-world phone/bank slip edge cases:
    #     - genuine .jpg (\xff\xd8\xff)
    #     - PNG bytes saved with .jpg filename (common on Thai bank apps & LINE)
    #     - WebP bytes saved with .jpeg filename
    #     - iPhone .heic photo
    #     - extensionless mobile camera upload ("image") with JPEG bytes
    jpg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    webp_bytes = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00" + b"\x00" * 12
    heic_bytes = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
    r_phone_imgs = c_emp.post(
        "/api/org/approvals",
        data={
            "title": "สลิปมือถือหลายรูปแบบ",
            "amount": "550",
            "files": [
                (io.BytesIO(jpg_bytes), "photo.jpg"),
                (io.BytesIO(png_bytes), "kplus_slip.jpg"),
                (io.BytesIO(webp_bytes), "line_receipt.jpeg"),
                (io.BytesIO(heic_bytes), "IMG_1024.HEIC"),
                (io.BytesIO(jpg_bytes), "image"),
            ],
        },
        headers=h_emp_mp,
        content_type="multipart/form-data",
    )
    assert r_phone_imgs.status_code == 201, r_phone_imgs.get_data(as_text=True)
    phone_req = r_phone_imgs.get_json()["request"]
    assert phone_req["attachment_count"] == 5
    # kplus_slip.jpg (actually PNG) gets served with true image/png MIME
    assert phone_req["attachments"][1]["mime"] == "image/png"
    assert phone_req["attachments"][2]["mime"] == "image/webp"
    assert phone_req["attachments"][4]["is_image"] is True

    # Still blocks disguised SVG/HTML XSS renamed to .jpg -> 400
    r_svg_jpg = c_emp.post(
        "/api/org/approvals",
        data={
            "title": "Evil SVG",
            "amount": "100",
            "files": [(io.BytesIO(b"<svg onload=alert(1)></svg>"), "fake.jpg")],
        },
        headers=h_emp_mp,
        content_type="multipart/form-data",
    )
    assert r_svg_jpg.status_code == 400

    # 4. Valid multi-file upload (PNG slip + PDF invoice) -> 201
    r_ok = c_emp.post(
        "/api/org/approvals",
        data={
            "title": "ค่าเดินทางสัมมนา (มีใบเสร็จ)",
            "amount": "4545",
            "detail": "ใบเสร็จ Grab + ใบกำกับภาษีโรงแรม",
            "files": [
                (io.BytesIO(png_bytes), "grab_slip.png"),
                (io.BytesIO(pdf_bytes), "hotel_invoice.pdf"),
            ],
        },
        headers=h_emp_mp,
        content_type="multipart/form-data",
    )
    assert r_ok.status_code == 201
    body = r_ok.get_json()
    req_id = body["id"]
    req_data = body["request"]
    assert req_data["attachment_count"] == 2
    assert len(req_data["attachments"]) == 2
    assert req_data["attachments"][0]["name"] == "grab_slip.png"
    assert req_data["attachments"][0]["is_image"] is True
    assert req_data["attachments"][1]["name"] == "hotel_invoice.pdf"
    assert req_data["attachments"][1]["is_pdf"] is True
    # Ensure internal disk filename is never exposed
    assert all("stored_name" not in a for a in req_data["attachments"])
    # Requester cannot self-approve
    assert req_data["can_decide"] is False

    # 5. Home endpoints reflect attachment_count == 2
    my_req = c_emp.get("/api/home/my-requests").get_json()
    matched_my = [x for x in my_req["expenses"] if x["id"] == req_id]
    assert matched_my and matched_my[0]["attachment_count"] == 2

    c_own, h_own = _client("cm_owner", org_a, "admin")
    pend = c_own.get("/api/home/pending-approvals").get_json()
    matched_pend = [x for x in pend["expenses"] if x["id"] == req_id]
    assert matched_pend and matched_pend[0]["attachment_count"] == 2

    # 6. Requester & Owner can view detail + files with nosniff header
    for client_u, expected_can_decide in ((c_emp, False), (c_own, True)):
        det = client_u.get(f"/api/org/approvals/{req_id}")
        assert det.status_code == 200
        det_j = det.get_json()["request"]
        assert det_j["can_decide"] is expected_can_decide
        assert det_j["attachment_count"] == 2

        f0 = client_u.get(f"/api/org/approvals/{req_id}/files/0")
        assert f0.status_code == 200
        assert f0.data == png_bytes
        assert f0.headers.get("X-Content-Type-Options") == "nosniff"

        f1 = client_u.get(f"/api/org/approvals/{req_id}/files/1")
        assert f1.status_code == 200
        assert f1.data == pdf_bytes
        assert f1.headers.get("X-Content-Type-Options") == "nosniff"

    # 7. Unrelated plain member in same org -> 403 on detail & file
    c_other, _ = _client("cm_noclaim", org_a)
    assert c_other.get(f"/api/org/approvals/{req_id}").status_code == 403
    assert c_other.get(f"/api/org/approvals/{req_id}/files/0").status_code == 403

    # 8. User in Org B -> 404 on detail & file (strict tenant isolation)
    c_b, _ = _client("pk_owner", org_b, "admin")
    assert c_b.get(f"/api/org/approvals/{req_id}").status_code == 404
    assert c_b.get(f"/api/org/approvals/{req_id}/files/0").status_code == 404

    # 9. Out-of-range file index -> 404
    assert c_own.get(f"/api/org/approvals/{req_id}/files/99").status_code == 404

    # 10. Owner approves with note -> reflected in detail + requester receives notification
    r_dec = c_own.post(
        f"/api/org/approvals/{req_id}/decide",
        json={"decision": "approve", "note": "ตรวจใบเสร็จครบถ้วนแล้ว"},
        headers=h_own,
    )
    assert r_dec.status_code == 200
    det_after = c_emp.get(f"/api/org/approvals/{req_id}").get_json()["request"]
    assert det_after["status"] == "approved"
    assert det_after["note"] == "ตรวจใบเสร็จครบถ้วนแล้ว"
    assert det_after["can_decide"] is False
    emp_notifs = c_emp.get("/api/notifications").get_json()["notifications"]
    assert any(
        "อนุมัติคำขอเบิกเงินแล้ว" in (n.get("title") or "")
        and "ตรวจใบเสร็จครบถ้วนแล้ว" in (n.get("message") or "")
        and int(n.get("org_id") or 0) == int(org_a)
        for n in emp_notifs
    )


def test_leave_and_expense_notifications_scoped_to_non_default_org(env):
    """Regression test: organizations with org_id != 1 MUST receive leave_request,
    leave_status (single & batch), and expense decision notifications in their own org."""
    org_a, org_b = env["org_a"], env["org_b"]
    assert org_b != 1

    c_emp_b, h_emp_b = _client("cm_emp", org_b)
    c_own_b, h_own_b = _client("pk_owner", org_b, "admin")
    c_emp_a, _ = _client("cm_emp", org_a)

    # 1. Employee applies for Sick leave in org_b (org_id != 1)
    r_apply = c_emp_b.post(
        "/api/leave/request",
        json={"type": "Sick", "start_date": "2027-02-15", "end_date": "2027-02-15", "reason": "ไข้ขึ้น"},
        headers=h_emp_b,
    )
    assert r_apply.status_code == 200
    leave_id = r_apply.get_json()["id"]

    # Owner in org_b sees leave_request notification in org_b
    own_notifs = c_own_b.get("/api/notifications").get_json()["notifications"]
    assert any(
        n.get("type") == "leave_request" and int(n.get("org_id") or 0) == int(org_b)
        for n in own_notifs
    )

    # 2. Owner approves leave in org_b -> Employee sees leave_status notification in org_b
    r_app = c_own_b.post(
        "/api/admin/leave/status",
        json={"id": leave_id, "status": "approved", "note": "พักผ่อนให้หายไวๆ"},
        headers=h_own_b,
    )
    assert r_app.status_code == 200
    emp_b_notifs = c_emp_b.get("/api/notifications").get_json()["notifications"]
    assert any(
        n.get("type") == "leave_status"
        and "อนุมัติคำขอลาป่วยแล้ว" in (n.get("title") or "")
        and "พักผ่อนให้หายไวๆ" in (n.get("message") or "")
        and int(n.get("org_id") or 0) == int(org_b)
        for n in emp_b_notifs
    )

    # Must NOT leak into org_a
    emp_a_notifs = c_emp_a.get("/api/notifications").get_json()["notifications"]
    assert not any(
        "พักผ่อนให้หายไวๆ" in (n.get("message") or "")
        for n in emp_a_notifs
    )

    # 3. Batch reject another leave in org_b -> Employee sees rejection notification in org_b
    r_apply2 = c_emp_b.post(
        "/api/leave/request",
        json={"type": "Personal", "start_date": "2027-02-20", "end_date": "2027-02-20", "reason": "ธุระ"},
        headers=h_emp_b,
    )
    assert r_apply2.status_code == 200
    leave_id2 = r_apply2.get_json()["id"]

    r_batch = c_own_b.post(
        "/api/admin/leave/batch-status",
        json={"ids": [leave_id2], "status": "rejected", "note": "ติดประชุมใหญ่"},
        headers=h_own_b,
    )
    assert r_batch.status_code == 200
    emp_b_notifs2 = c_emp_b.get("/api/notifications").get_json()["notifications"]
    assert any(
        n.get("type") == "leave_status"
        and "ไม่อนุมัติคำขอลากิจ" in (n.get("title") or "")
        and "ติดประชุมใหญ่" in (n.get("message") or "")
        and int(n.get("org_id") or 0) == int(org_b)
        for n in emp_b_notifs2
    )
