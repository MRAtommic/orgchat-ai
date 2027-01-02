"""Regression test ensuring Flask-SocketIO connects cleanly with current Flask version."""

from __future__ import annotations

import os
import sys

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)


def test_socketio_connect_and_disconnect_compatible_with_flask():
    """Guard against Flask/Flask-SocketIO RequestContext.session incompatibility."""
    os.environ["SKIP_SYNC"] = "1"
    from app_server import app
    from routes.shared import socketio

    client = socketio.test_client(app)
    try:
        assert client.is_connected(), "Socket.IO test client failed to connect on namespace /"
    finally:
        client.disconnect()
        assert not client.is_connected()
