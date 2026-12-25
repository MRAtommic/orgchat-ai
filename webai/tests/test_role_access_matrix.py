# -*- coding: utf-8 -*-
"""
test_role_access_matrix.py — Verifies 4-role access control matrix within an org:
1. Regular Member (no special perms) -> blocked (403) from Drive, Sheets, WHT, Financial AI, Recon, Quotations, CRM
2. Sales Member (can_manage_sales=1) -> allowed Quotations & CRM, blocked (403) from Drive, Sheets, WHT, Financial
3. Finance Member (can_view_financial=1) -> allowed Drive, Sheets, WHT, Financial, blocked (403) from Quotations & CRM
4. Org Admin -> allowed all of the above
"""
import pytest


@pytest.fixture
def matrix_app(monkeypatch, tmp_path):
    db_file = tmp_path / "role_matrix.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("VECTOR_BACKEND", "python")
    monkeypatch.setenv("SKIP_SYNC", "1")

    import database
    database.init_db()
    org_id = 1
    # Set org plan to business so billing plan gates don't mask permission checks
    conn = database._get_conn()
    conn.execute("UPDATE organizations SET plan = 'business' WHERE id = ?", (org_id,))
    conn.commit()
    conn.close()

    # Create 4 users in org 1
    for uname in ("reg_member", "sales_member", "fin_member", "org_boss"):
        database.admin_create_user(uname, "Pass1234!", role="user")
        database.add_org_member(org_id, uname, role="admin" if uname == "org_boss" else "member")

    database.admin_update_user("reg_member", org_id=org_id, can_view_financial=False, can_manage_sales=False, can_claim_expense=False)
    database.admin_update_user("sales_member", org_id=org_id, can_view_financial=False, can_manage_sales=True)
    database.admin_update_user("fin_member", org_id=org_id, can_view_financial=True, can_manage_sales=False)

    from app_server import app
    app.config["TESTING"] = True
    return app


def _login(client, username, org_role="member"):
    with client.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = "user"
        sess["org_id"] = 1
        sess["org_role"] = org_role
        sess["_csrf_token"] = "csrf-tok"


HEADERS = {"X-CSRF-Token": "csrf-tok"}


def test_regular_member_blocked_from_finance_drive_and_sales(matrix_app):
    with matrix_app.test_client() as c:
        _login(c, "reg_member", "member")
        # Financial & Drive & Sheets & WHT & Recon
        assert c.get("/api/drive/contents").status_code == 403
        assert c.get("/api/google/folders").status_code == 403
        assert c.post("/api/drive/upload", headers=HEADERS).status_code == 403
        assert c.get("/api/sheets/tabs").status_code == 403
        assert c.get("/api/sheets/data?tab_name=Sheet1").status_code == 403
        assert c.post("/api/sheets/update-cell", json={"tab_name": "Sheet1"}, headers=HEADERS).status_code == 403
        assert c.post("/api/sheets/add-row", json={"tab_name": "Sheet1"}, headers=HEADERS).status_code == 403
        assert c.get("/api/wht/summary").status_code == 403
        assert c.post("/api/wht/pdf", json={}, headers=HEADERS).status_code == 403
        assert c.post("/api/dashboard/wht-export", json={}, headers=HEADERS).status_code == 403
        assert c.post("/api/dashboard/ai-insight", json={}, headers=HEADERS).status_code == 403
        assert c.get("/api/dashboard/financial-insights").status_code == 403
        assert c.post("/api/reconciliation/download-filtered", json={}, headers=HEADERS).status_code == 403
        assert c.post("/api/reconciliation/move-row", json={}, headers=HEADERS).status_code == 403
        assert c.post("/api/receipt-replacement/scan", headers=HEADERS).status_code == 403
        # Sales & CRM
        assert c.get("/api/quotations").status_code == 403
        assert c.post("/api/quotations", json={"title": "Q1"}, headers=HEADERS).status_code == 403
        assert c.get("/api/crm/customers").status_code == 403
        assert c.get("/api/crm/deals").status_code == 403


def test_sales_member_allowed_sales_blocked_finance(matrix_app):
    with matrix_app.test_client() as c:
        _login(c, "sales_member", "member")
        assert c.get("/api/quotations").status_code == 200
        assert c.get("/api/crm/customers").status_code == 200
        assert c.get("/api/crm/deals").status_code == 200
        # Blocked from financial/Drive/Sheets/WHT
        assert c.get("/api/drive/contents").status_code == 403
        assert c.get("/api/sheets/tabs").status_code == 403
        assert c.get("/api/wht/summary").status_code == 403
        assert c.get("/api/dashboard/financial-insights").status_code == 403


def test_finance_member_allowed_finance_blocked_sales(matrix_app):
    with matrix_app.test_client() as c:
        _login(c, "fin_member", "member")
        # Passes permission gate on financial/WHT/Drive/Sheets (not 403)
        assert c.get("/api/wht/summary").status_code != 403
        assert c.get("/api/drive/contents").status_code != 403
        assert c.get("/api/sheets/tabs").status_code != 403
        assert c.get("/api/dashboard/financial-insights").status_code == 200
        # Blocked from Sales & CRM
        assert c.get("/api/quotations").status_code == 403
        assert c.get("/api/crm/customers").status_code == 403
        assert c.get("/api/crm/deals").status_code == 403


def test_org_admin_allowed_both_finance_and_sales(matrix_app):
    with matrix_app.test_client() as c:
        _login(c, "org_boss", "admin")
        assert c.get("/api/quotations").status_code == 200
        assert c.get("/api/crm/customers").status_code == 200
        assert c.get("/api/wht/summary").status_code != 403
        assert c.get("/api/drive/contents").status_code != 403
        assert c.get("/api/sheets/tabs").status_code != 403
        assert c.get("/api/dashboard/financial-insights").status_code == 200
