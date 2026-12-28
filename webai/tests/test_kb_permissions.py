# -*- coding: utf-8 -*-
"""สิทธิ์คลังความรู้ตามระบบสิทธิ์รายองค์กร (org_member_settings / platform superadmin)"""
import pytest

import database
from routes import shared


@pytest.fixture()
def ctx():
    import app_server
    return app_server.app


def _with_role(app, monkeypatch, role, is_org_admin=False, **flags):
    monkeypatch.setattr(database, "get_user_setting", lambda u, org_id=None: {"role": role, **flags})
    monkeypatch.setattr(database, "is_org_member", lambda org_id, u: org_id is not None)
    monkeypatch.setattr(database, "is_org_owner", lambda org_id, u: False)
    monkeypatch.setattr(database, "is_org_admin", lambda org_id, u: is_org_admin)
    monkeypatch.setattr(shared, "get_current_org_id", lambda: 1)
    return app.test_request_context("/")


@pytest.mark.parametrize("role,expected", [("superadmin", True), ("admin", False), ("user", False)])
def test_role_grants(ctx, monkeypatch, role, expected):
    """เฉพาะ platform superadmin ที่ได้สิทธิ์อัตโนมัติโดยไม่ต้องมี org flag"""
    with _with_role(ctx, monkeypatch, role):
        from flask import session
        session["user"] = "someone"
        session["org_id"] = 1
        assert shared.can_view_knowledge_base() is expected
        assert shared.can_edit_knowledge_base() is expected
        assert shared.can_delete_knowledge_base() is expected


def test_user_flags_still_work(ctx, monkeypatch):
    with _with_role(ctx, monkeypatch, "user", can_view_kb=True):
        from flask import session
        session["user"] = "someone"
        session["org_id"] = 1
        assert shared.can_view_knowledge_base() is True
        assert shared.can_edit_knowledge_base() is False
        assert shared.can_delete_knowledge_base() is False


def test_anonymous_denied(ctx, monkeypatch):
    with _with_role(ctx, monkeypatch, "superadmin"):
        assert shared.can_view_knowledge_base() is False
