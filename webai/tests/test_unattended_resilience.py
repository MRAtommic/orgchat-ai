# -*- coding: utf-8 -*-
"""
Regression tests for Unattended 24/7 Cloud Resilience:
  - billing.check_and_increment honors DATA_DIR when DB_PATH is unset (no split-brain DB)
  - routes.admin._backup_sqlite backs up active DATA_DIR DB, verifies integrity, retains 14 copies
  - tools.backup_data.resolve_db honors DATA_DIR
  - /health exposes db, disk_free_mb, disk_low without breaking existing fields
  - app_server.cleanup_old_exports cleans stale export files and keeps recent files
"""
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import pytest

# Keep DB_PATH set during module import so dotenv.load_dotenv() never overrides it with .env
_TMP_DIR = tempfile.mkdtemp(prefix="orgchat_unattended_test_")
os.environ["DB_PATH"] = os.path.join(_TMP_DIR, "bootstrap.db")
os.environ["DATA_DIR"] = _TMP_DIR
os.environ["DISABLE_BACKGROUND_TASKS"] = "1"

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

import database  # noqa: E402
import billing  # noqa: E402
import app_server  # noqa: E402
from db import connection as db_conn  # noqa: E402
from routes.admin import _backup_sqlite, _active_db_path  # noqa: E402
from tools.backup_data import resolve_db  # noqa: E402


@pytest.fixture
def cloud_data_dir(monkeypatch):
    """Simulate Railway Cloud persistent volume: DATA_DIR set, DB_PATH unset."""
    vol = Path(tempfile.mkdtemp(prefix="orgchat_cloud_vol_"))
    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("DATA_DIR", str(vol))
    default_local_db = Path(WEBAI_DIR) / "chat_history.db"
    monkeypatch.setattr(db_conn, "DB_PATH", default_local_db)
    monkeypatch.setattr(db_conn, "_IMMUTABLE_CUSTOM_DB_PATH", None)
    database.init_db()
    billing.init_billing_tables()
    org_id, _ = database.create_organization("CloudTestOrg", "cloud_owner")
    app_server.app.config["TESTING"] = True
    try:
        yield {"org_id": org_id, "vol": vol}
    finally:
        shutil.rmtree(vol, ignore_errors=True)


def test_db_path_honors_data_dir_everywhere(cloud_data_dir):
    expected = cloud_data_dir["vol"] / "chat_history.db"
    assert Path(_active_db_path()).resolve() == expected.resolve()
    assert resolve_db().resolve() == expected.resolve()
    assert expected.exists()


def test_billing_check_and_increment_uses_data_dir_db(cloud_data_dir):
    org_id = cloud_data_dir["org_id"]
    # Free plan has finite ai_query_count limit -> enters atomic check_and_increment SQLite path
    allowed, before, limit = billing.check_and_increment(org_id, "ai_query_count")
    assert allowed is True
    assert limit > 0
    assert before == 0
    # Verify increment persisted in DATA_DIR/chat_history.db (not webai/chat_history.db!)
    conn = sqlite3.connect(str(cloud_data_dir["vol"] / "chat_history.db"))
    try:
        row = conn.execute("SELECT ai_query_count FROM usage_tracking WHERE org_id=?", (org_id,)).fetchone()
        assert row is not None and row[0] >= 1
    finally:
        conn.close()


def test_backup_sqlite_backs_up_data_dir_and_retains_14(cloud_data_dir):
    backup_dir = cloud_data_dir["vol"] / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for i in range(16):
        (backup_dir / f"chat_history_202501{i+1:02d}_020000.db").write_bytes(b"dummy")

    _backup_sqlite()

    kept = sorted(backup_dir.glob("chat_history_*.db"))
    assert len(kept) == 14
    newest = kept[-1]
    chk_conn = sqlite3.connect(str(newest))
    try:
        res = chk_conn.execute("PRAGMA integrity_check").fetchone()[0]
        assert res == "ok"
    finally:
        chk_conn.close()


def test_health_endpoint_includes_disk_metrics(cloud_data_dir):
    client = app_server.app.test_client()
    r = client.get("/health")
    assert r.status_code == 200
    d = r.get_json()
    assert d["status"] == "ok"
    assert d["db"] is True
    assert isinstance(d["disk_free_mb"], (int, float))
    assert d["disk_free_mb"] > 0
    assert isinstance(d["disk_low"], bool)


def test_cleanup_old_exports_removes_only_stale_files(cloud_data_dir):
    exports_dir = cloud_data_dir["vol"] / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    old_f = exports_dir / "stale_export.csv"
    ten_day_f = exports_dir / "ten_day_export.csv"
    fresh_f = exports_dir / "fresh_export.csv"
    old_f.write_text("old", encoding="utf-8")
    ten_day_f.write_text("keep10d", encoding="utf-8")
    fresh_f.write_text("new", encoding="utf-8")

    # 16 days old (>14d default) should be removed; 10 days old & fresh should be kept
    os.utime(old_f, (time.time() - 16 * 86400, time.time() - 16 * 86400))
    os.utime(ten_day_f, (time.time() - 10 * 86400, time.time() - 10 * 86400))

    app_server.cleanup_old_exports()

    assert not old_f.exists()
    assert ten_day_f.exists()
    assert fresh_f.exists()
