# -*- coding: utf-8 -*-
"""Regression tests for real bugs & security leaks caught by ruff/bandit static audit."""
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)

_TMP = tempfile.mkdtemp(prefix="orgchat_sec_audit_fix_")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["DATA_DIR"] = os.path.join(_TMP, "data")
os.environ["VECTOR_BACKEND"] = "python"
os.environ["SKIP_SYNC"] = "1"
os.environ["SKIP_BG_INIT"] = "1"
os.environ["TESTING"] = "1"

import app_server
import database
import routes.features as RF
import routes.line_webhook as RLW
import routes.shared as RS
import tts_engine


class TestStaticAuditFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app_server.app.config["TESTING"] = True

    def test_01_features_has_threading_and_spawns_without_nameerror(self):
        self.assertTrue(hasattr(RF, "threading"), "routes.features must import threading")
        started = []
        class FakeThread:
            def __init__(self, target=None, args=(), kwargs=None, daemon=None):
                started.append((target, args, kwargs, daemon))
            def start(self):
                pass
        with patch.object(RF.threading, "Thread", FakeThread):
            t = RF.threading.Thread(target=lambda: None, daemon=True)
            t.start()
        self.assertEqual(len(started), 1)

    def test_02_line_webhook_edit_session_no_unbound_local_time(self):
        replies = []
        fake_session = {"timestamp": time.time() - 900, "sheet": "S1", "row": 2, "field": "amount", "display": "จำนวนเงิน"}
        event = {
            "type": "message",
            "replyToken": "rt_test",
            "source": {"userId": "U_test_1234"},
            "message": {"type": "text", "text": "500"},
        }
        with patch.object(RLW.RedisManager, "get_active_edit_session", return_value=fake_session), \
             patch.object(RLW.RedisManager, "clear_active_edit_session"), \
             patch.object(RLW, "reply_to_line", side_effect=lambda rt, msg: replies.append(msg)):
            RLW.process_line_event(event)
        self.assertTrue(replies, "Expected expired edit session reply without UnboundLocalError")
        self.assertIn("หมดเวลา", replies[0])

    def test_03_get_line_config_fails_closed_on_db_error(self):
        with patch.object(database, "get_org_line_config", side_effect=RuntimeError("db down")):
            cfg = RLW.get_line_config(org_id=99)
        self.assertEqual(cfg.get("channel_access_token"), "")
        self.assertEqual(cfg.get("error"), "org_line_config_unavailable")

    def test_04_get_current_org_id_fails_closed_on_db_error(self):
        with app_server.app.test_request_context("/api/me"):
            from flask import session
            session["user"] = "alice"
            session["org_id"] = 42
            with patch.object(database, "_get_conn", side_effect=RuntimeError("db down")):
                res = RS.get_current_org_id()
            self.assertIsNone(res)

    def test_05_tts_cache_key_works_with_usedforsecurity_false(self):
        k1 = tts_engine._get_cache_key("สวัสดี", "th-TH-PremwadeeNeural", "+0%", "+0Hz")
        k2 = tts_engine._get_cache_key("สวัสดี", "th-TH-PremwadeeNeural", "+0%", "+0Hz")
        self.assertEqual(k1, k2)
        self.assertEqual(len(k1), 32)


if __name__ == "__main__":
    unittest.main(verbosity=2)
