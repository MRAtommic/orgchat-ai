# -*- coding: utf-8 -*-
"""
Tests for Google Drive Storage Quota check & pre-upload warning/block:
  - get_storage_quota() thresholds (ok, warning, critical, full, unlimited, disconnected, trash hint)
  - GET /api/drive/storage-quota RBAC (403 for plain member, 200 for finance & KB editor)
  - POST /api/drive/upload blocks with HTTP 507 when Drive is full or file exceeds remaining space
"""
import io
import os
import shutil
import sys
import tempfile
from unittest.mock import MagicMock, patch

import pytest

_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_tests_drive_quota_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "test_drive_quota.db")
os.environ["DATA_DIR"] = _TMP_DIR

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
import google_drive_service  # noqa: E402
from app_server import app  # noqa: E402


@pytest.fixture(scope="module")
def quota_env():
    database.init_db()
    org_id, _ = database.create_organization("Drive Quota Corp", "dq_owner")
    for uname, role in [("dq_fin", "member"), ("dq_kbedit", "member"), ("dq_plain", "member")]:
        database.add_org_member(org_id, uname, role=role, invited_by="dq_owner", department="Ops")
    database.admin_update_user("dq_fin", can_view_financial=True, can_edit_kb=False, org_id=org_id)
    database.admin_update_user("dq_kbedit", can_view_financial=False, can_view_kb=True, can_edit_kb=True, org_id=org_id)
    database.admin_update_user("dq_plain", can_view_financial=False, can_view_kb=True, can_edit_kb=False, org_id=org_id)
    app.config["TESTING"] = True
    yield {"org_id": org_id}
    google_drive_service.invalidate_storage_quota_cache()
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _client(username, org_id, org_role="member"):
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user"] = username
        sess["role"] = "user"
        sess["org_id"] = org_id
        sess["org_role"] = org_role
        sess["authenticated"] = True
    tok = c.get("/api/csrf-token").get_json()["csrf_token"]
    c._hdrs = {"X-CSRF-Token": tok}
    return c


def _mock_drive_about(limit, usage, trash=0, email="drive@corp.test"):
    svc = MagicMock()
    sq = {"usage": str(usage), "usageInDrive": str(usage), "usageInDriveTrash": str(trash)}
    if limit is not None:
        sq["limit"] = str(limit)
    svc.about.return_value.get.return_value.execute.return_value = {
        "storageQuota": sq,
        "user": {"emailAddress": email},
    }
    return svc


@pytest.mark.parametrize(
    "limit,usage,trash,expected_status,expect_trash_hint",
    [
        (15 * 1024**3, 3 * 1024**3, 0, "ok", False),
        (15 * 1024**3, int(12.5 * 1024**3), 0, "warning", False),
        (15 * 1024**3, int(13.8 * 1024**3), 250 * 1024**2, "critical", True),
        (15 * 1024**3, int(14.9 * 1024**3), 500 * 1024**2, "full", True),
        (None, 20 * 1024**3, 0, "unlimited", False),
    ],
)
def test_storage_quota_thresholds(quota_env, limit, usage, trash, expected_status, expect_trash_hint):
    google_drive_service.invalidate_storage_quota_cache()
    svc = _mock_drive_about(limit, usage, trash)
    with patch.object(google_drive_service.google_manager, "set_context"), \
         patch.object(google_drive_service.google_manager, "clear_context"), \
         patch.object(google_drive_service.google_manager, "get_auth_error", return_value=None), \
         patch.object(type(google_drive_service.google_manager), "drive_service", new_callable=lambda: property(lambda self: svc)):
        q = google_drive_service.get_storage_quota(org_id=quota_env["org_id"], username="dq_owner", force_refresh=True)
    assert q["connected"] is True
    assert q["status"] == expected_status
    assert q["google_email"] == "drive@corp.test"
    if expect_trash_hint:
        assert "ถังขยะ" in q["warning_message"]


def test_storage_quota_endpoint_rbac(quota_env):
    org_id = quota_env["org_id"]
    c_plain = _client("dq_plain", org_id)
    c_fin = _client("dq_fin", org_id)
    c_kb = _client("dq_kbedit", org_id)

    assert c_plain.get("/api/drive/storage-quota").status_code == 403

    fake_q = {"connected": True, "status": "warning", "used_percent": 85.0, "remaining_bytes": 2 * 1024**3, "remaining_human": "2.0 GB", "limit_bytes": 15 * 1024**3, "limit_human": "15.0 GB", "usage_bytes": 13 * 1024**3, "usage_human": "13.0 GB", "warning_message": "เหลือน้อย"}
    with patch.object(google_drive_service, "get_storage_quota", return_value=fake_q):
        r_fin = c_fin.get("/api/drive/storage-quota")
        assert r_fin.status_code == 200
        assert r_fin.get_json()["status"] == "warning"

        r_kb = c_kb.get("/api/drive/storage-quota")
        assert r_kb.status_code == 200
        assert r_kb.get_json()["remaining_human"] == "2.0 GB"


def test_drive_upload_blocks_with_507_when_storage_insufficient(quota_env):
    org_id = quota_env["org_id"]
    c_fin = _client("dq_fin", org_id)

    tiny_quota = {
        "connected": True,
        "status": "critical",
        "limit_bytes": 15 * 1024**3,
        "usage_bytes": 15 * 1024**3 - 100,
        "remaining_bytes": 100,
        "remaining_human": "100 B",
        "used_percent": 99.9,
        "warning_message": "เต็มแล้ว",
    }
    with patch.object(google_drive_service, "get_storage_quota", return_value=tiny_quota):
        r = c_fin.post(
            "/api/drive/upload",
            data={"files": (io.BytesIO(b"x" * 2048), "receipt.pdf")},
            headers=c_fin._hdrs,
            content_type="multipart/form-data",
        )
    assert r.status_code == 507
    body = r.get_json()
    assert body["ok"] is False
    assert body["error"] == "drive_storage_full"
    assert "พื้นที่ Google Drive ไม่พอ" in body["message"]
