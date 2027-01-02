# -*- coding: utf-8 -*-
"""
Authentication Blueprint — Login, Logout, OAuth2, QR Login, LINE Magic Link, Password Reset, Org Signup
"""
from flask import Blueprint, request, jsonify, render_template, send_from_directory, send_file, abort, redirect, session, Response, current_app
from werkzeug.utils import secure_filename
import os
from pathlib import Path
import sys
import io
import uuid
import time
import sqlite3
import threading
import urllib.parse
import re
import hmac
import hashlib
import base64
import json
import secrets as _sec
from datetime import datetime, timedelta
from functools import wraps
import logging

import database
import billing
import payment
from google_drive_service import google_manager, GoogleWorkspaceManager

from routes.shared import (
    VERSION, socketio, _limiter, login_required, admin_required,
    is_platform_superadmin, is_effective_org_admin,
    PENDING_LINE_LINKS, _OAUTH_STATES, _store_oauth_state, _pop_oauth_state,
    send_push_notification, batch_send_push_notification,
    get_weather_context, THAI_HOLIDAYS_2026, get_current_time,
    VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_CLAIMS,
    OAUTH2_AVAILABLE, oauth2_service,
    GOOGLE_AUTH_AVAILABLE, id_token, google_requests,
    _set_session_org, get_current_org_id,
    _get_gemini_api_key, _configure_gemini,
    USERS, get_client_ip, get_ua_fingerprint,
)

logger = logging.getLogger("OrgChatAI.Auth")


def _stamp_session_ua():
    """Bind current request's UA fingerprint into session immediately upon login/switch."""
    try:
        fp = get_ua_fingerprint(request)
        if fp:
            session["_ua_hash"] = fp
    except Exception:
        pass


def _short_ua_label() -> str:
    """Summarize User-Agent into a concise browser/OS label for login history."""
    try:
        ua = (request.headers.get("User-Agent") or "").strip()
        if not ua:
            return "Unknown device"
        low = ua.lower()
        browser = "LINE" if "line/" in low else ("Edge" if "edg/" in low else ("Chrome" if "chrome/" in low else ("Firefox" if "firefox/" in low else ("Safari" if "safari/" in low else "Browser"))))
        os_name = "iOS" if any(x in low for x in ("iphone", "ipad")) else ("Android" if "android" in low else ("Windows" if "windows" in low else ("macOS" if "mac os" in low else ("Linux" if "linux" in low else "Device"))))
        return f"{browser} / {os_name}"
    except Exception:
        return "Browser"


def _log_auth_audit(username: str, action: str, details: str = "", org_id=None) -> None:
    """Record authentication/login event to audit_logs with real client IP, device summary, and accurate org_id."""
    try:
        oid = org_id or session.get("org_id")
        if not oid and username:
            try:
                oid = database.get_user_primary_org_id(username)
            except Exception:
                oid = None
        if not oid:
            oid = 1
        ip = get_client_ip()
        ua = _short_ua_label()
        full_details = f"{details} ({ua})" if details else ua
        database.log_audit_event(username or "Unknown", action, full_details, ip, int(oid))
    except Exception as e:
        logger.warning(f"Failed to record auth audit ({action}): {e}")

auth_bp = Blueprint('auth', __name__)

from redis_manager import RedisManager
from db import org_security
import secret_vault

_qr_tokens = {}  # legacy — superseded by DB-backed qr_* functions in database.py

# ─── 🛡️ Distributed / Multi-Worker 2FA State Helpers via RedisManager ──────────
def _2fa_pre_auth_set(token: str, user: str, expires_in: int = 300):
    RedisManager.set_json(f"2fa_pre_auth:{token}", {"user": user, "expires": time.time() + expires_in}, expire=expires_in)

def _2fa_pre_auth_get(token: str) -> dict | None:
    data = RedisManager.get_json(f"2fa_pre_auth:{token}")
    if data and data.get("expires", 0) > time.time():
        return data
    return None

def _2fa_pre_auth_pop(token: str) -> dict | None:
    data = _2fa_pre_auth_get(token)
    RedisManager.delete(f"2fa_pre_auth:{token}")
    return data

def _issue_2fa_challenge(settings: dict, fallback_username: str) -> dict:
    """Issue a pre_auth_token payload matching /api/2fa/verify and handle2FAChallenge()."""
    user_orig = (settings or {}).get("username_original") or fallback_username
    pre_auth_token = _sec.token_urlsafe(32)
    _2fa_pre_auth_set(pre_auth_token, user_orig, expires_in=300)
    email = ((settings or {}).get("email") or "").strip()
    email_masked = (email[:2] + "***@" + email.split("@")[-1]) if "@" in email else ""
    return {
        "ok": True,
        "require_2fa": True,
        "requires_2fa": True,
        "pre_auth_token": pre_auth_token,
        "totp_type": (settings or {}).get("totp_type") or "authenticator",
        "has_email": bool(email),
        "email_masked": email_masked,
        "has_org": True,
    }

def _2fa_setup_secret_set(username: str, secret: str, expires_in: int = 600):
    RedisManager.set_json(f"2fa_setup:{username}", secret, expire=expires_in)

def _2fa_setup_secret_get(username: str) -> str | None:
    return RedisManager.get_json(f"2fa_setup:{username}")

def _2fa_setup_secret_pop(username: str) -> str | None:
    secret = _2fa_setup_secret_get(username)
    RedisManager.delete(f"2fa_setup:{username}")
    return secret

def _2fa_email_otp_set(username: str, otp: str, expires_in: int = 300):
    RedisManager.set_json(f"2fa_email_otp:{username}", {"otp": otp, "expires": time.time() + expires_in}, expire=expires_in)

def _2fa_email_otp_get(username: str) -> dict | None:
    data = RedisManager.get_json(f"2fa_email_otp:{username}")
    if data and data.get("expires", 0) > time.time():
        return data
    return None

def _2fa_email_otp_pop(username: str) -> dict | None:
    data = _2fa_email_otp_get(username)
    RedisManager.delete(f"2fa_email_otp:{username}")
    return data

@auth_bp.route("/api/auth/google/debug-uri")
def auth_google_debug_uri():
    """แสดง redirect_uri ที่ app จะส่งไปให้ Google — P1-4: จำกัดเฉพาะ non-production หรือ superadmin"""
    from routes.shared import is_production, is_superadmin_user
    user = session.get("user")
    if is_production() and not is_superadmin_user(user):
        abort(404)
    return jsonify({
        "redirect_uri_in_use": oauth2_service.redirect_uri if OAUTH2_AVAILABLE else "OAuth2 not available",
        "env_OAUTH2_REDIRECT_URI": os.environ.get("OAUTH2_REDIRECT_URI", "(ไม่ได้ตั้งค่า — ใช้ default localhost)"),
    })


@auth_bp.route("/api/auth/google/start")
def auth_google_start():
    """
    Initiate Google OAuth2 login flow.
    ?mode=org  → เชื่อมต่อระดับบริษัท (เฉพาะ admin) ทุกคนในบริษัทใช้ร่วมกัน
    ?mode=personal (default) → เชื่อมต่อส่วนตัว
    """
    if not OAUTH2_AVAILABLE or not oauth2_service.is_configured:
        return jsonify({"ok": False, "error": "ระบบ Google OAuth2 ยังไม่ได้ตั้งค่า กรุณาติดต่อผู้ดูแลระบบ"}), 503

    username = session.get("user")
    if not username:
        return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนเชื่อมต่อ Google"}), 401

    mode = request.args.get("mode", "personal")  # 'org' or 'personal'

    if mode == "org":
        # Live-query DB to prevent stale session cookie issues
        settings = database.get_user_setting(username)
        user_role = settings.get("role", "user") if settings else "user"
        org_id = get_current_org_id() or session.get("org_id", 1)
        org_role = "member"
        if org_id:
            try:
                conn = database._get_conn()
                row = conn.execute(
                    "SELECT role FROM organization_members WHERE organization_id=? AND username=? COLLATE NOCASE",
                    (org_id, username)
                ).fetchone()
                if row:
                    org_role = row[0]
            except Exception as e:
                logger.error(f"Error checking org role for OAuth: {e}")
            finally:
                conn.close()
        if not is_effective_org_admin(org_id, username):
            return jsonify({"ok": False, "error": "เฉพาะ Admin เท่านั้นที่เชื่อมต่อ Google ระดับองค์กรได้"}), 403
        if not billing.has_feature(org_id, "google_sheets"):
            plan = billing.get_effective_plan(org_id)
            return jsonify({
                "ok": False,
                "error": "upgrade_required",
                "message": "การเชื่อมต่อ Google Sheets ต้องการ Plan Pro ขึ้นไป",
                "current_plan": plan,
            }), 403
    else:
        org_id = None

    try:
        redirect_uri = oauth2_service.redirect_uri
        if request.url_root and request.url_root.startswith("http"):
            redirect_uri = f"{request.url_root.rstrip('/')}/api/auth/google/callback"
        import secrets as _sec
        state_token = _sec.token_urlsafe(32)

        authorization_url, _, code_verifier = oauth2_service.get_authorization_url(
            redirect_uri=redirect_uri,
            state=state_token
        )

        # เก็บ state บน server (ไม่พึ่ง session cookie — แก้ปัญหา Cloudflare Tunnel)
        _store_oauth_state(state_token, {
            "username": username,
            "mode": mode,
            "org_id": org_id,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        })

        return redirect(authorization_url)
    except Exception as e:
        logger.error(f"OAuth2 start error: {e}")
        return jsonify({"ok": False, "error": "ไม่สามารถเชื่อมต่อ Google ได้ กรุณาลองใหม่"}), 500


def _google_failed(text, back="/"):
    return render_template("message.html", mood="no", title="เชื่อม Google ไม่สำเร็จ", text=text, links=[("กลับไปลองใหม่", back)])


_GOOGLE_RESERVED_USERNAMES = frozenset({
    "admin", "root", "system", "support", "api", "null", "undefined",
    "test", "guest", "owner", "superadmin", "staff", "bot", "service",
    "help", "info", "mail", "billing", "account", "security",
})


def _allocate_google_username(email: str) -> tuple[str, bool]:
    """Resolve an existing bound user by verified Google email, or allocate a brand-new unique username.
    SECURITY: Never attaches a Google email to an existing password-only account that happens to have
    an empty email (prevents pre-account takeover). Existing accounts must explicitly link via /api/user/bind-google.
    Returns (username, is_bound_existing).
    """
    bound_user = database.get_user_by_email(email)
    if bound_user and bound_user.get("username"):
        return bound_user["username"], True

    base_uname = re.sub(r'[^a-z0-9_]', '_', email.split('@')[0].lower())[:28]
    if not base_uname or base_uname in _GOOGLE_RESERVED_USERNAMES:
        base_uname = f"{base_uname or 'user'}_g"[:30]

    if not database.user_exists(base_uname):
        return base_uname, False

    domain_hash = hashlib.sha256(email.lower().encode()).hexdigest()[:6]
    candidate = f"{base_uname[:23]}_{domain_hash}"
    suffix = 2
    while database.user_exists(candidate):
        suffix_str = f"_{suffix}"
        candidate = f"{base_uname[:max(1, 23 - len(suffix_str))]}_{domain_hash}{suffix_str}"
        suffix += 1
    logger.info(f"[GoogleLogin] username '{base_uname}' already exists — allocated new '{candidate}' for {email}")
    return candidate, False


def _resolve_and_login_google_email(email: str, display_name: str = "") -> tuple[dict | None, str | None, int]:
    """Resolve an OrgChat user by verified Google email, auto-join whitelisted orgs, and create session.
    Returns (result_dict, error_msg, http_status).
    """
    email = (email or "").strip()
    if not email:
        return None, "ไม่พบอีเมลจาก Google Account", 400

    username, _is_bound = _allocate_google_username(email)

    display_name = (display_name or email.split('@')[0]).strip()
    _auto_join_whitelisted_orgs(username, email)

    try:
        conn = database._get_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT OR IGNORE INTO user_settings (username, role, is_active, email) VALUES (?, 'user', 1, ?)",
            (username, email)
        )
        cur.execute(
            "INSERT OR IGNORE INTO user_profiles (username, display_name, department) VALUES (?, ?, 'General')",
            (username, display_name)
        )
        conn.commit()
        conn.close()
    except Exception as _seed_err:
        logger.warning(f"[GoogleLogin] seed user data failed for '{username}': {_seed_err}")

    _m_ok, _m_err = org_security.login_method_allowed(username, "google")
    if not _m_ok:
        return None, _m_err, 403
    settings = database.get_user_setting(username)
    if settings and not settings.get("is_active", 1):
        return None, "บัญชีนี้ถูกระงับโดยผู้ดูแลระบบ", 403

    session.clear()
    session.permanent = True
    session["user"] = username
    session["role"] = settings.get("role", "user") if settings else "user"
    session["session_version"] = database.get_user_session_version(username)
    _stamp_session_ua()
    _org_ctx = _finalize_login_orgs(username)
    _log_auth_audit(username, "USER_LOGIN_GOOGLE", f"Google OAuth ({email})", org_id=_org_ctx.get("org_id"))
    return {
        "ok": True,
        "user": username,
        "role": session["role"],
        "email": email,
        **_org_ctx,
    }, None, 200


@auth_bp.route("/api/auth/google/login-init", methods=["GET"])
def auth_google_login_init():
    """Fast same-tab OAuth2 redirect login with Google (no about:blank popup, no 3P cookie stall)."""
    if not OAUTH2_AVAILABLE or not oauth2_service or not oauth2_service.client_id or not oauth2_service.client_secret:
        return _google_failed("ระบบยังไม่ได้ตั้งค่า Google OAuth2 สำหรับเข้าสู่ระบบ"), 503

    base_url = (os.environ.get("BASE_URL") or os.environ.get("PUBLIC_URL") or "").strip().rstrip("/")
    if base_url:
        redirect_uri = f"{base_url}/api/auth/google/callback"
    elif request.url_root and request.url_root.startswith("http"):
        redirect_uri = f"{request.url_root.rstrip('/')}/api/auth/google/callback"
    else:
        redirect_uri = oauth2_service.redirect_uri

    state_token = f"glogin_{_sec.token_urlsafe(24)}"
    _store_oauth_state(state_token, {
        "mode": "google_login",
        "redirect_uri": redirect_uri,
        "created_at": time.time(),
    })

    params = {
        "client_id": oauth2_service.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state_token,
        "prompt": "select_account",
    }
    return redirect(f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(params)}")


@auth_bp.route("/api/auth/google/callback")
def auth_google_callback():
    """Handle Google OAuth2 callback — supports both fast redirect login and Drive/Sheets linking."""
    if not OAUTH2_AVAILABLE:
        return _google_failed("ระบบยังไม่เปิดใช้การเชื่อม Google"), 503

    # Verify state — อ่านจาก server-side store ไม่พึ่ง session cookie
    state = request.args.get('state')
    state_data = _pop_oauth_state(state) if state else None
    if not state_data:
        return _google_failed("ลิงก์หมดอายุแล้ว กลับไปกดเข้าสู่ระบบใหม่อีกครั้ง"), 400

    # ── Fast Same-Tab Google Login Flow ──
    if state_data.get("mode") == "google_login":
        error = request.args.get("error")
        if error:
            return redirect("/?google_cancelled=1" if error == "access_denied" else "/?google_error=1")
        code = request.args.get("code")
        if not code:
            return _google_failed("Google ไม่ได้ส่งรหัสยืนยันกลับมา ลองเข้าสู่ระบบใหม่อีกครั้ง"), 400
        try:
            redirect_uri = state_data.get("redirect_uri", oauth2_service.redirect_uri)
            http_s = _get_line_http_session()
            tok_res = http_s.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": oauth2_service.client_id,
                    "client_secret": oauth2_service.client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
                timeout=(4.0, 8.0),
            )
            tok_data = tok_res.json()
            if tok_res.status_code != 200:
                err_msg = tok_data.get("error_description") or tok_data.get("error") or "Token exchange failed"
                logger.warning(f"[GoogleRedirectLogin] Token error: {err_msg}")
                return _google_failed(f"เข้าสู่ระบบด้วย Google ไม่สำเร็จ ({err_msg})"), 400

            email = ""
            display_name = ""
            raw_id_token = tok_data.get("id_token")
            if raw_id_token:
                payload = _decode_jwt_payload_unverified(raw_id_token)
                email = payload.get("email") or ""
                display_name = payload.get("name") or ""
            if not email and tok_data.get("access_token"):
                ui_res = http_s.get(
                    "https://www.googleapis.com/oauth2/v3/userinfo",
                    headers={"Authorization": f"Bearer {tok_data['access_token']}"},
                    timeout=(4.0, 8.0),
                )
                if ui_res.status_code == 200:
                    ui = ui_res.json()
                    email = ui.get("email") or ""
                    display_name = ui.get("name") or ""

            result, err_msg, status = _resolve_and_login_google_email(email, display_name)
            if err_msg:
                return _google_failed(err_msg), status
            database.oauth_state_delete(state)
            if not result.get("has_org") and not result.get("org_role"):
                return redirect("/onboarding")
            return redirect("/")
        except Exception as e:
            logger.error(f"[GoogleRedirectLogin] Error: {e}", exc_info=True)
            return _google_failed("เข้าสู่ระบบด้วย Google ไม่สำเร็จ กรุณาลองใหม่อีกครั้ง"), 500

    username = state_data.get("username") or session.get("user")
    if not username:
        return _google_failed("เข้าสู่ระบบ OrgChat ก่อน แล้วเชื่อมต่ออีกครั้ง"), 401
    if not database.user_exists(username):
        return _google_failed("ไม่พบบัญชีนี้ในระบบ"), 404

    # Ensure session is restored/persisted so the user does not get logged out or blocked by loginOverlay
    session["user"] = username
    # (เดิมเรียก database.get_user ซึ่งไม่มีอยู่จริง → AttributeError ทุกครั้ง → ผู้ใช้เห็น JSON "internal_error" หลังกดอนุญาตที่ Google)
    user_info = database.get_user_setting(username) or {}
    session["role"] = user_info.get("role", "user")
    effective_org_id = state_data.get("org_id") or session.get("org_id")
    if not effective_org_id:
        _set_session_org(username)               # หา org จริงของผู้ใช้ ไม่ใช้ org 1 เป็นค่าเริ่มต้น (กันข้ามตรวจโควตา/whitelist)
        effective_org_id = session.get("org_id")
    else:
        session["org_id"] = effective_org_id
    if effective_org_id and database.is_org_admin(effective_org_id, username):
        session["org_role"] = "admin"
    elif effective_org_id:
        session["org_role"] = session.get("org_role") or "member"
    try:
        session["session_version"] = database.get_user_session_version(username)
    except Exception:
        pass
    session.permanent = True

    target_hash = "#admin" if state_data.get("mode") == 'org' else ""

    # Check for error from Google
    error = request.args.get('error')
    if error:
        if error == 'access_denied':
            # User pressed cancel — redirect back, previously connected email is still saved
            return redirect(f'/?google_cancelled=1{target_hash}')
        return redirect(f'/?google_error=1{target_hash}')

    authorization_code = request.args.get('code')
    if not authorization_code:
        return _google_failed("Google ไม่ได้ส่งสิทธิ์กลับมา ลองเชื่อมต่อใหม่อีกครั้ง", f"/?google_error=1{target_hash}"), 400

    try:
        redirect_uri = state_data.get("redirect_uri", oauth2_service.redirect_uri)
        mode = state_data.get("mode", "personal")
        org_id = state_data.get("org_id") or effective_org_id

        # Exchange the code for tokens
        token_result = oauth2_service.exchange_code_for_token(
            authorization_code,
            redirect_uri=redirect_uri,
            code_verifier=state_data.get("code_verifier")
        )

        google_email = token_result.get('email', '')
        google_name  = token_result.get('name', '')

        if mode == 'org' and org_id:
            # บันทึกโทเค็นระดับบริษัท — ทุกคนในบริษัทใช้ร่วมกัน
            database.save_org_google_token(
                org_id=org_id,
                google_email=google_email,
                access_token=token_result.get('access_token'),
                refresh_token=token_result.get('refresh_token'),
                token_expiry=token_result.get('token_expiry'),
                connected_by=username
            )
            setup_ok = oauth2_service.setup_org_workspace(org_id, google_email, connected_by=username)
            scope_label = "ทุกคนในองค์กร"
        else:
            # บันทึกโทเค็นส่วนตัว
            database.save_google_token(
                username=username,
                google_email=google_email,
                access_token=token_result.get('access_token'),
                refresh_token=token_result.get('refresh_token'),
                token_expiry=token_result.get('token_expiry')
            )
            # Update profile with Google avatar if not set
            profile = database.get_user_profile(username)
            if not profile.get('avatar_url'):
                database.update_user_profile(username, display_name=google_name,
                                             avatar_url=token_result.get('picture'))
            setup_ok = oauth2_service.setup_user_workspace(username, google_email)
            scope_label = "เฉพาะคุณ"

        GoogleWorkspaceManager.invalidate_user_cache(username)
        if org_id:
            GoogleWorkspaceManager.invalidate_org_cache(org_id)
            google_manager.clear_auth_error(org_id)
        google_manager.clear_auth_error()

        return_url = f"/?google_connected=1{target_hash}"

        facts = [("บัญชี Google", google_email), ("ใช้กับ", scope_label)]
        if setup_ok:
            return render_template("message.html", title="เชื่อม Google แล้ว", text="สร้าง Google Sheets และโฟลเดอร์ใน Drive ให้แล้ว",
                                   facts=facts, links=[("ไปต่อ", return_url)], go=return_url)
        return render_template("message.html", mood="busy", title="เชื่อม Google แล้ว แต่ยังไม่ครบ", facts=facts,
                               text="สร้าง Google Sheets หรือโฟลเดอร์ใน Drive ไม่สำเร็จ ยกเลิกการเชื่อมต่อแล้วลองใหม่", links=[("กลับไปตั้งค่า", return_url)])

    except Exception as e:
        logger.error(f"OAuth2 callback error: {e}")
        return _google_failed(str(e)), 500


@auth_bp.route("/api/auth/google/status")
def auth_google_status():
    """Check if the current user has connected their Google account."""
    username = session.get("user")
    if not username:
        return jsonify({"ok": False, "error": "Not logged in"}), 401

    if not OAUTH2_AVAILABLE:
        return jsonify({
            "ok": True,
            "oauth2_available": False,
            "connected": False,
            "message": "ระบบ OAuth2 ไม่พร้อมใช้งาน"
        })

    org_id   = session.get("org_id", 1)
    user_role = session.get("role", "user")

    # Org-level status
    org_info = oauth2_service.get_org_connection_info(org_id)
    # Personal status
    personal_info = oauth2_service.get_user_connection_info(username)

    # Effective connection = org first, then personal
    effective = org_info if org_info['connected'] else personal_info
    effective_source = 'org' if org_info['connected'] else ('personal' if personal_info['connected'] else 'none')

    def _sheet_url(sid):
        return f"https://docs.google.com/spreadsheets/d/{sid}/edit" if sid else None
    def _drive_url(fid):
        return f"https://drive.google.com/drive/folders/{fid}" if fid else None

    return jsonify({
        "ok": True,
        "oauth2_available": oauth2_service.is_configured,
        "is_admin": user_role == "admin",
        "effective_source": effective_source,
        "connected": effective['connected'],
        "email": effective.get('email'),
        "spreadsheet_id": effective.get('spreadsheet_id'),
        "spreadsheet_url": _sheet_url(effective.get('spreadsheet_id')),
        "drive_folder_url": _drive_url(effective.get('drive_folder_id')),
        "org": {
            "connected": org_info['connected'],
            "email": org_info.get('email'),
            "connected_by": org_info.get('connected_by'),
            "spreadsheet_url": _sheet_url(org_info.get('spreadsheet_id')),
            "drive_folder_url": _drive_url(org_info.get('drive_folder_id')),
        },
        "personal": {
            "connected": personal_info['connected'],
            "needs_reconnect": personal_info.get('needs_reconnect', False),
            "email": personal_info.get('email'),
            "spreadsheet_url": _sheet_url(personal_info.get('spreadsheet_id')),
            "drive_folder_url": _drive_url(personal_info.get('drive_folder_id')),
        }
    })


@auth_bp.route("/api/auth/google/disconnect", methods=["POST"])
@login_required
def auth_google_disconnect():
    """
    Disconnect Google account.
    ?scope=org  → ยกเลิกระดับบริษัท (admin only)
    ?scope=personal → ยกเลิกส่วนตัว (default)
    """
    username = session.get("user")
    if not username:
        return jsonify({"ok": False, "error": "Not logged in"}), 401

    if not OAUTH2_AVAILABLE:
        return jsonify({"ok": False, "error": "OAuth2 not available"}), 503

    scope = request.args.get("scope", "personal")

    if scope == "org":
        # superadmin / admin ระดับระบบ / เจ้าหรือแอดมินขององค์กร ยกเลิกได้ (เดิมตรวจ role == "admin" เท่านั้น → superadmin และเจ้าขององค์กรถูกปฏิเสธ)
        org_id = get_current_org_id() or session.get("org_id")
        user_role = session.get("role", "user")
        is_allowed = user_role in ("admin", "superadmin") or bool(org_id and database.is_org_admin(org_id, username))
        if not is_allowed:
            return jsonify({"ok": False, "error": "เฉพาะ Admin เท่านั้นที่ยกเลิกการเชื่อมต่อระดับบริษัทได้"}), 403
        if not org_id:
            return jsonify({"ok": False, "error": "ไม่พบองค์กรของคุณ"}), 400
        oauth2_service.disconnect_org(org_id)
        google_manager.set_context(username=None, org_id=org_id)
        return jsonify({"ok": True, "message": "ยกเลิกการเชื่อมต่อ Google ระดับบริษัทสำเร็จ"})

    oauth2_service.disconnect_user(username)
    GoogleWorkspaceManager.invalidate_user_cache(username)
    return jsonify({"ok": True, "message": "ยกเลิกการเชื่อมต่อ Google ส่วนตัวสำเร็จ"})


def render_link_error(error, title=None, is_login=True):
    return render_template("message.html", mood="no", text=error,
                           title=title or ("เข้าสู่ระบบด้วย LINE ไม่สำเร็จ" if is_login else "เชื่อม LINE ไม่สำเร็จ"),
                           links=[("ลองอีกครั้ง", "/api/line/login-init"), ("เข้าสู่ระบบด้วยวิธีอื่น", "/")] if is_login else [("กลับหน้าหลัก", "/")])


def render_success_page(username):
    return render_template("message.html", title="เชื่อม LINE แล้ว", facts=[("บัญชี", username)],
                           text="กลับไปที่แชท LINE แล้วส่งสลิปหรือไฟล์ได้เลย ระบบจะเก็บเข้า Drive และ Sheets ให้")


def render_login_page(token, error=None):
    """หน้าเข้าสู่ระบบเพื่อผูก LINE · ปุ่ม Google มีไว้ให้คนที่สมัครด้วย Google ซึ่งไม่มีรหัสผ่าน"""
    from routes.shared import get_or_create_csrf_token
    line_cfg = _get_line_login_config()
    return render_template("line_link.html", token=token, error_text=error,
                           csrf_token=get_or_create_csrf_token(),
                           google_client_id=GOOGLE_AUTH_AVAILABLE and os.environ.get("GOOGLE_CLIENT_ID", "").strip(),
                           line_login=line_cfg and line_cfg.get("channel_id") not in (None, "", "2000000000"))


@auth_bp.route("/line/link_magic/google", methods=["POST"])
@_limiter.limit("10 per minute; 30 per hour")
def line_link_magic_google():
    """ผูก LINE บอท (จากโทเค็นในลิงก์) กับบัญชีที่พิสูจน์ตัวตนด้วย Google — สำหรับผู้ที่ไม่มีรหัสผ่านเว็บ จับคู่เฉพาะบัญชีที่มีอยู่แล้ว ไม่สร้างบัญชีใหม่"""
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    credential = (data.get("credential") or "").strip()
    confirm_move = bool(data.get("confirm_move"))
    if not token or not credential:
        return jsonify({"ok": False, "error": "ข้อมูลไม่ครบ"}), 400
    link_data = database.line_link_get(token)
    if link_data and time.time() > link_data.get("expires_at", 0):
        database.line_link_delete(token)
        link_data = None
    if not link_data:
        _mem = PENDING_LINE_LINKS.get(token)
        if _mem and time.time() - _mem.get("timestamp", 0) <= 600:
            link_data = {"line_user_id": _mem["line_user_id"]}
    if not link_data:
        return jsonify({"ok": False, "error": "ลิงก์หมดอายุหรือไม่ถูกต้อง กรุณาส่ง /link ให้บอทใหม่ค่ะ"}), 400
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    if not client_id or not GOOGLE_AUTH_AVAILABLE:
        return jsonify({"ok": False, "error": "ระบบยังไม่เปิดใช้ล็อกอินด้วย Google"}), 503
    try:
        idinfo = id_token.verify_oauth2_token(credential, google_requests.Request(), client_id, clock_skew_in_seconds=60)
    except Exception:
        return jsonify({"ok": False, "error": "ตรวจสอบบัญชี Google ไม่สำเร็จ กรุณาลองใหม่"}), 400
    email = (idinfo.get("email") or "").strip()
    if not email or idinfo.get("email_verified") is False:
        return jsonify({"ok": False, "error": "บัญชี Google นี้ไม่มีอีเมลที่ยืนยันแล้ว"}), 400
    acc = database.get_user_by_email(email)
    username = (acc or {}).get("username")
    if not username:
        return jsonify({"ok": False, "error": f"ไม่พบบัญชี OrgChat ที่ใช้อีเมล {email} — หากยังไม่มีบัญชี กดปุ่ม 'สมัครสมาชิกใหม่' ด้านล่างได้เลยค่ะ"}), 404
    st = database.get_user_setting(username) or {}
    if not st.get("is_active", 1):
        return jsonify({"ok": False, "error": "บัญชีนี้ถูกระงับการใช้งาน"}), 403
    m_ok, m_err = org_security.login_method_allowed(username, "google")
    if not m_ok:
        return jsonify({"ok": False, "error": m_err}), 403
    line_user_id = link_data["line_user_id"]
    other = _line_owner_conflict(username, line_user_id)
    if other and not confirm_move:
        return jsonify({"ok": False, "needs_confirm": True, "owner": other,
                        "error": f"LINE นี้ผูกกับบัญชี {other} อยู่แล้ว"}), 409
    if other:
        database.log_event(f"Moved LINE account from '{other}' to '{username}' (confirmed via Google)", user=username, org_id=1)
    if not database.link_line_user(username, line_user_id):
        return jsonify({"ok": False, "error": "บันทึกไม่สำเร็จ"}), 500
    database.line_link_delete_for_line_user(line_user_id)
    PENDING_LINE_LINKS.pop(token, None)
    database.log_event(f"Bound LINE bot ID via Google proof ({email})", user=username, org_id=1)
    return jsonify({"ok": True})


@auth_bp.route("/line/link_magic", methods=['GET', 'POST'])
def line_link_magic():
    token = request.args.get('token')
    if not token:
        return render_link_error("ลิงก์หมดอายุแล้ว พิมพ์ /link ในแชท LINE เพื่อขอลิงก์ใหม่", is_login=False), 400

    # อ่านจาก DB (multi-worker safe) พร้อม fallback memory เผื่อ migration
    link_data = database.line_link_get(token)
    if not link_data:
        # Fallback: เช็ค in-memory dict เผื่อมี token ที่สร้างก่อน migration
        _mem = PENDING_LINE_LINKS.get(token)
        if _mem:
            link_data = {"line_user_id": _mem["line_user_id"],
                         "expires_at": _mem.get("timestamp", 0) + 600}
        else:
            return render_link_error("ลิงก์หมดอายุแล้ว พิมพ์ /link ในแชท LINE เพื่อขอลิงก์ใหม่", is_login=False), 400

    if time.time() > link_data.get("expires_at", 0):
        database.line_link_delete(token)
        PENDING_LINE_LINKS.pop(token, None)
        return render_link_error("ลิงก์หมดอายุแล้ว พิมพ์ /link ในแชท LINE เพื่อขอลิงก์ใหม่", is_login=False), 400

    line_user_id = link_data["line_user_id"]

    if request.method == 'GET':
        username = session.get("user")
        if username:
            database.link_line_user(username, line_user_id)
            database.line_link_delete(token)
            PENDING_LINE_LINKS.pop(token, None)
            return render_success_page(username)
        return render_login_page(token)

    elif request.method == 'POST':
        username_raw = request.form.get("username", "").strip()
        username_lower = username_raw.lower()
        password = request.form.get("password", "")

        settings = database.get_user_setting(username_raw)
        authenticated = False
        resolved_username = username_raw

        if settings.get("custom_password") and database.check_password(password, settings["custom_password"]):
            if not settings.get("is_active", 1):
                return render_login_page(token, error="บัญชีผู้ใช้ของคุณถูกระงับการใช้งานชั่วคราวค่ะ")
            resolved_username = settings.get("username_original", username_raw)
            authenticated = True
        elif username_lower in USERS and hmac.compare_digest(USERS[username_lower], password):
            if not settings.get("is_active", 1):
                return render_login_page(token, error="บัญชีผู้ใช้ของคุณถูกระงับการใช้งานชั่วคราวค่ะ")
            resolved_username = username_raw.capitalize()
            authenticated = True

        if authenticated:
            resolved_settings = database.get_user_setting(resolved_username) or {}
            if not resolved_settings.get("is_active", 1):
                return render_login_page(token, error="บัญชีผู้ใช้ของคุณถูกระงับการใช้งานชั่วคราวค่ะ")
            if resolved_settings.get("totp_enabled"):
                return render_login_page(token, error="บัญชีนี้เปิดใช้งานยืนยันตัวตน 2 ชั้น (2FA) กรุณาเข้าสู่ระบบบนเว็บหลักแล้วกดเชื่อมต่อ LINE ในหน้าตั้งค่าบัญชีค่ะ")
            session.clear()  # ป้องกัน session fixation
            session.permanent = True
            session["user"] = resolved_username
            session["role"] = resolved_settings.get("role", "user")
            session["session_version"] = database.get_user_session_version(resolved_username)
            _stamp_session_ua()
            _set_session_org(resolved_username)
            database.link_line_user(resolved_username, line_user_id)
            database.line_link_delete(token)
            PENDING_LINE_LINKS.pop(token, None)
            _log_auth_audit(resolved_username, "USER_LOGIN_LINE_LINK", "LINE Magic Link login", org_id=get_current_org_id())
            return render_success_page(resolved_username)

        else:
            return render_login_page(token, error="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้องค่ะ")


def _notify_org_admins_member_joined(org_id: int, username: str, role: str = "member", dept: str = "", via_label: str = "ลิงก์เชิญ"):
    """Notify org admins (In-App + Web Push + LINE) when a new member joins the organization."""
    if not org_id or not username:
        return
    try:
        import notification_db
        from routes.shared import send_push_notification
        from routes.line_webhook import send_line_push_notification
        prof = database.get_user_profile(username, org_id=org_id) or {}
        member_name = prof.get("display_name") or username
        role_th = "ผู้ดูแล" if str(role or "").lower() == "admin" else "สมาชิก"
        dept_part = f" · แผนก {dept}" if str(dept or "").strip() else ""
        n_title = "สมาชิกใหม่เข้าร่วมองค์กร"
        n_body = f"{member_name} เข้าร่วมองค์กรผ่าน{via_label} (สิทธิ์: {role_th}{dept_part})"
        org_members = database.get_org_members(org_id) or []
        admins = [
            m["username"] for m in org_members
            if m.get("role") == "admin" and str(m.get("username") or "").lower() != username.lower()
        ]
        for adm in admins[:10]:
            notification_db.add_notification(adm, "member", n_title, n_body, link="#org", org_id=org_id)
            try:
                send_push_notification(adm, n_title, n_body, url="/#org")
            except Exception:
                pass
            try:
                threading.Thread(
                    target=send_line_push_notification,
                    args=(adm, "👋 สมาชิกใหม่เข้าร่วมองค์กร", n_body),
                    kwargs={"org_id": org_id},
                    daemon=True,
                ).start()
            except Exception:
                pass
    except Exception as _jne:
        logger.debug(f"_notify_org_admins_member_joined skipped: {_jne}")


def _auto_join_whitelisted_orgs(username: str, email: str) -> tuple[int, str | None]:
    """Auto-join a user into ALL organizations where their email is whitelisted (multi-org safe).
    Returns (joined_count, error_if_all_blocked).
    """
    email_clean = (email or "").strip().lower()
    if not username or not email_clean:
        return 0, None
    try:
        allowed_orgs = database.get_email_whitelisted_organizations(email_clean) or []
    except Exception as e:
        logger.error(f"Error checking email whitelisted organizations for {email_clean}: {e}")
        return 0, None
    if not allowed_orgs:
        return 0, None

    existing_ids = {o["id"] for o in (database.get_user_orgs(username) or [])}
    joined = 0
    last_quota_err = None
    for entry in allowed_orgs:
        worg_id = entry["organization_id"]
        if worg_id in existing_ids:
            continue
        wrole = entry.get("role", "member")
        winvited_by = entry.get("added_by", "system")
        try:
            wplan = billing.get_effective_plan(worg_id)
            wmax = billing.get_plan_config(wplan)["limits"]["max_users"]
            ok, reason = database.add_org_member_with_quota(
                worg_id, username, role=wrole, invited_by=winvited_by, max_users=wmax
            )
            if ok:
                wperms = entry.get("permissions")
                if wperms:
                    database.apply_org_member_permissions_preset(worg_id, username, wperms)
                joined += 1
                existing_ids.add(worg_id)
                logger.info(f"[WhitelistAutoJoin] user='{username}' joined org={worg_id} (role={wrole})")
                _notify_org_admins_member_joined(worg_id, username, role=wrole, via_label="อีเมลที่อนุมัติไว้")
            elif reason == "quota_exceeded":
                last_quota_err = "องค์กรนี้มีสมาชิกเต็มโควต้าแล้ว กรุณาติดต่อผู้ดูแลองค์กรเพื่อขอสิทธิ์"
        except Exception as we:
            logger.warning(f"[WhitelistAutoJoin] failed for user='{username}' org={worg_id}: {we}")

    # Clean up Default Org (id=1) only if user joined at least one real org and had Default Org implicitly
    if joined > 0 and 1 in existing_ids and any(oid != 1 for oid in existing_ids):
        try:
            database.remove_org_member(1, username)
        except Exception:
            pass

    if joined == 0 and not existing_ids and last_quota_err:
        return 0, last_quota_err
    return joined, None


def _finalize_login_orgs(username: str) -> dict:
    """Resolve user's orgs after authentication and set session flags cleanly.
    - 0 orgs: has_org=False (redirect to /onboarding)
    - 1 org : enters that org immediately
    - >=2 orgs: marks pending_org_select=True so UI displays the post-login Workspace Picker
    """
    orgs = database.get_user_orgs(username) or []
    if not orgs:
        session["org_id"] = None
        session["org_role"] = None
        session.pop("pending_org_select", None)
        return {
            "has_org": False,
            "requires_org_selection": False,
            "orgs": [],
            "org_id": None,
            "org_role": None,
        }
    if len(orgs) == 1:
        session["org_id"] = orgs[0]["id"]
        session["org_role"] = orgs[0]["role"]
        session.pop("pending_org_select", None)
        return {
            "has_org": True,
            "requires_org_selection": False,
            "orgs": orgs,
            "org_id": orgs[0]["id"],
            "org_role": orgs[0]["role"],
        }
    # Multiple orgs -> keep first org as safe fallback until user clicks one in Workspace Picker
    session["org_id"] = orgs[0]["id"]
    session["org_role"] = orgs[0]["role"]
    session["pending_org_select"] = True
    return {
        "has_org": True,
        "requires_org_selection": True,
        "orgs": orgs,
        "org_id": orgs[0]["id"],
        "org_role": orgs[0]["role"],
    }


@auth_bp.route("/api/login", methods=["POST"])
@_limiter.limit("5 per minute; 20 per hour")
def api_login():
    data = request.json or {}
    username_raw = (data.get("username") or "").strip()
    password = data.get("password") or ""

    if not username_raw or not password:
        return jsonify({"ok": False, "error": "กรุณากรอกชื่อผู้ใช้และรหัสผ่าน"}), 400

    # ── Resolve Email or Username to Canonical Account ──
    # If the user entered an email address or if their input matches an account email,
    # resolve to the canonical username so login by username or email accesses the SAME account.
    resolved_username = username_raw
    if "@" in username_raw:
        user_by_email = database.get_user_by_email(username_raw)
        if user_by_email and user_by_email.get("username"):
            resolved_username = user_by_email["username"]
            logger.info(f"🔑 [Login] Resolved email '{username_raw}' to user '{resolved_username}'")
    else:
        user_by_email = database.get_user_by_email(username_raw)
        if user_by_email and user_by_email.get("username"):
            target_set = database.get_user_setting(username_raw)
            if not target_set or not target_set.get("custom_password"):
                resolved_username = user_by_email["username"]

    # 🛡️ Account Lockout Check (Check both resolved username and raw input)
    is_locked, rem_seconds = database.is_account_locked(resolved_username)
    if not is_locked and resolved_username != username_raw:
        is_locked, rem_seconds = database.is_account_locked(username_raw)
    if is_locked:
        rem_min = max(1, (rem_seconds + 59) // 60)
        return jsonify({
            "ok": False,
            "error": f"บัญชีนี้ถูกระงับชั่วคราวเนื่องจากใส่รหัสผ่านผิดหลายครั้ง กรุณาลองใหม่ในอีก {rem_min} นาที"
        }), 429

    # ตรวจสอบ IP จาก SQLite (persist ข้าม restart — ป้องกัน brute-force)
    client_ip = get_client_ip()
    if database.count_failed_attempts(client_ip) >= database._LOGIN_ATTEMPT_LIMIT:
        database.block_ip(client_ip, reason="Exceeded failed login attempts (Brute-Force Protection)", duration_minutes=60)
        return jsonify({"ok": False, "error": "IP นี้ถูกล็อคชั่วคราวเนื่องจากพยายามเข้าสู่ระบบผิดพลาดหลายครั้ง กรุณาลองใหม่ใน 1 ชั่วโมง"}), 429
    
    # 1. Check Database first (Dynamic Users) — supports bcrypt hashed passwords
    settings = database.get_user_setting(resolved_username)

    def _check_whitelist(uname):
        """Return error string if whitelist blocks this user, else None."""
        user_orgs = database.get_user_orgs(uname)
        if not user_orgs:
            return None  # ยังไม่ได้อยู่ org ไหน → ไม่มี whitelist ที่ต้องตรวจ
        org_id = user_orgs[0]["id"]
        if not database.is_whitelist_enabled(org_id):
            return None
        # สมาชิกที่มีอยู่แล้วในองค์กรผ่านได้เสมอ — whitelist กันแค่คนใหม่
        if database.is_org_member(org_id, uname):
            return None
        email = settings.get("email", "")
        if not email or not database.is_email_allowed(org_id, email):
            return "อีเมลนี้ไม่อยู่ในรายชื่อที่ได้รับอนุญาต (Whitelist)"
        return None

    if settings.get("custom_password") and database.check_password(password, settings["custom_password"]):
        if not settings.get("is_active", 1):
            return jsonify({"ok": False, "error": "บัญชีนี้ถูกระงับโดยผู้ดูแลระบบ"}), 403
        wl_err = _check_whitelist(resolved_username)
        if wl_err:
            return jsonify({"ok": False, "error": wl_err}), 403
        _m_ok, _m_err = org_security.login_method_allowed(resolved_username, "password")
        if not _m_ok:
            return jsonify({"ok": False, "error": _m_err}), 403
            
        # 🛡️ 2FA Intercept Check
        if settings.get("totp_enabled"):
            return jsonify(_issue_2fa_challenge(settings, resolved_username))

        database.reset_failed_login(resolved_username)
        if resolved_username != username_raw:
            database.reset_failed_login(username_raw)
        session.clear()  # ป้องกัน session fixation
        session.permanent = True
        session["user"] = settings.get("username_original", resolved_username)
        session["role"] = settings.get("role", "user")
        session["session_version"] = database.get_user_session_version(session["user"])
        _stamp_session_ua()

        # Auto-join ALL whitelisted orgs for this email (multi-org safe)
        _uname = session["user"]
        _uemail = (settings.get("email") or "").strip().lower()
        if _uemail:
            _auto_join_whitelisted_orgs(_uname, _uemail)

        _is_known_ip = database.is_known_user_ip(resolved_username, client_ip)
        _org_ctx = _finalize_login_orgs(session["user"])
        database.record_login_attempt(client_ip, resolved_username, success=True)
        database.log_audit_event(session["user"], "USER_LOGIN", f"Login successful (New IP: {not _is_known_ip})", client_ip, session.get("org_id") or 1)
        
        # --- 🚨 Security Alert: Send LINE Push Notification on login (High priority if new IP) ---
        try:
            from routes.chat import send_line_push_notification
            ua_short = request.user_agent.string[:60] if request.user_agent else "Web Browser"
            alert_title = "🚨 แจ้งเตือนความปลอดภัย: เข้าสู่ระบบจาก IP ใหม่!" if not _is_known_ip else "🔐 แจ้งเตือน: มีการเข้าสู่ระบบ"
            alert_desc = f"บัญชี {session['user']} เข้าสู่ระบบจาก IP ที่ไม่คุ้นเคย ({client_ip})" if not _is_known_ip else f"บัญชี {session['user']} ได้เข้าสู่ระบบสำเร็จ"
            
            sec_fields = {
                "ผู้ใช้งาน": session["user"],
                "IP Address": client_ip,
                "สถานะ": "⚠️ IP ใหม่ที่ไม่คุ้นเคย" if not _is_known_ip else "✅ IP ปกติ",
                "อุปกรณ์": ua_short,
                "เวลา": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            
            # Send to user
            threading.Thread(target=send_line_push_notification, args=(
                session["user"],
                alert_title,
                alert_desc,
            ), kwargs={"fields": sec_fields}).start()

            # If New IP, notify Org Admin as well
            if not _is_known_ip:
                user_orgs = _org_ctx["orgs"]
                org_id = user_orgs[0]["id"] if user_orgs else 1
                org_members = database.get_org_members(org_id)
                for m in org_members:
                    if m.get("role") == "admin" and m.get("username") != session["user"]:
                        threading.Thread(target=send_line_push_notification, args=(
                            m["username"],
                            f"🚨 แจ้งเตือนแอดมิน: สมาชิกเข้าใช้งานจาก IP ใหม่ ({session['user']})",
                            f"ตรวจพบผู้ใช้ {session['user']} เข้าสู่ระบบจาก IP ใหม่ {client_ip}",
                        ), kwargs={"fields": sec_fields, "org_id": org_id}).start()
        except Exception as _se:
            logger.warning(f"[Security LINE Alert] Failed: {_se}")

        return jsonify({
            "ok": True,
            "user": session["user"],
            "role": session["role"],
            "email": _uemail,
            **_org_ctx,
        })

    # 2. Fallback to Hardcoded (plain text)
    username_lower = (resolved_username or username_raw).lower()
    if username_lower in USERS and hmac.compare_digest(USERS[username_lower], password):
        user_to_session = username_raw.capitalize()
        if not settings.get("is_active", 1):
             return jsonify({"ok": False, "error": "บัญชีนี้ถูกระงับโดยผู้ดูแลระบบ"}), 403
        database.reset_failed_login(username_raw)
        session.clear()  # ป้องกัน session fixation
        session.permanent = True
        session["user"] = user_to_session
        session["role"] = settings.get("role", "user")
        session["session_version"] = database.get_user_session_version(user_to_session)
        _stamp_session_ua()
        _set_session_org(user_to_session)
        database.record_login_attempt(client_ip, username_raw, success=True)
        database.log_audit_event(user_to_session, "USER_LOGIN", "Login successful", client_ip, session.get("org_id", 1))
        return jsonify({"ok": True, "user": user_to_session, "role": session["role"], "org_role": session.get("org_role"), "has_org": session.get("org_id") is not None})

    database.record_login_attempt(client_ip, resolved_username, success=False)
    lock_info = database.record_failed_login(resolved_username)
    if resolved_username != username_raw:
        database.record_failed_login(username_raw)
    if lock_info.get("locked"):
        try:
            from routes.chat import send_line_push_notification
            sec_fields = {
                "ผู้ใช้งาน": resolved_username,
                "ระยะเวลาล็อค": f"{lock_info.get('lock_minutes', 15)} นาที",
                "สาเหตุ": "พยายามใส่รหัสผ่านผิดเกิน 5 ครั้ง",
                "IP Address": client_ip,
                "เวลา": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            # Push to affected user
            threading.Thread(target=send_line_push_notification, args=(
                resolved_username,
                "🚨 แจ้งเตือนความปลอดภัย: บัญชีถูกระงับชั่วคราว",
                f"บัญชีของคุณ {username_raw} ถูกระงับชั่วคราว 15 นาที เนื่องจากพยายามใส่รหัสผ่านผิดเกินกำหนด",
            ), kwargs={"fields": sec_fields}).start()

            # Push to org admins
            user_orgs = database.get_user_orgs(username_raw)
            org_id = user_orgs[0]["id"] if user_orgs else 1
            org_members = database.get_org_members(org_id)
            for m in org_members:
                if m.get("role") == "admin":
                    threading.Thread(target=send_line_push_notification, args=(
                        m["username"],
                        "🚨 แจ้งเตือนแอดมิน: บัญชีผู้ใช้ถูกระงับชั่วคราว",
                        f"บัญชี {username_raw} ในองค์กรถูกระงับชั่วคราว 15 นาที (พยายามผิดเกิน 5 ครั้ง)",
                    ), kwargs={"fields": sec_fields}).start()
        except Exception as _le:
            logger.warning(f"[Security Lockout LINE Alert] Failed: {_le}")

        return jsonify({
            "ok": False,
            "error": f"ใส่รหัสผ่านผิดเกินกำหนด บัญชีถูกล็อคชั่วคราวเป็นเวลา {lock_info.get('lock_minutes', 15)} นาทีเพื่อความปลอดภัย"
        }), 429

    return jsonify({"ok": False, "error": "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"}), 401


# ─── 🛡️ Two-Factor Authentication (2FA / TOTP / Email OTP) Endpoints ───

_2FA_EMAIL_OTP_CACHE = {}  # { username: {"otp": str, "expires": float} }

def send_email(to_email: str, subject: str, **content) -> tuple[bool, str]:
    """ส่งอีเมลด้วยหน้าตาจาก templates/email.html · content: title, intro, note และ code+minutes หรือ link+link_text"""
    import smtplib
    from email.mime.text import MIMEText

    cfg = {k: os.environ.get(f"SMTP_{k}", "").strip() for k in ("SERVER", "PORT", "USER", "PASSWORD", "SENDER")}
    if not (cfg["SERVER"] and cfg["USER"] and cfg["PASSWORD"]):
        logger.warning("SMTP credentials are not configured in environment. Skipping email dispatch.")
        return False, "smtp_not_configured"
    try:
        port = int(cfg["PORT"] or 587)
        sender = cfg["SENDER"] or cfg["USER"]
        msg = MIMEText(render_template("email.html", **content), "html", "utf-8")
        msg["Subject"] = " ".join(subject.split())
        msg["From"] = f"OrgChat <{sender}>"
        msg["To"] = to_email
        with (smtplib.SMTP_SSL if port == 465 else smtplib.SMTP)(cfg["SERVER"], port, timeout=10) as server:
            if port != 465:
                server.starttls()
            server.login(cfg["USER"], cfg["PASSWORD"])
            server.sendmail(sender, [to_email], msg.as_string())
        return True, ""
    except Exception as e:
        logger.error(f"Failed to send email to {to_email}: {e}")
        return False, str(e)


def send_2fa_email_otp(to_email: str, otp_code: str) -> tuple[bool, str]:
    ok, err = send_email(to_email, f"รหัสเข้าสู่ระบบ OrgChat: {otp_code}", title="รหัสเข้าสู่ระบบ", code=otp_code, minutes=5,
                         intro="ใส่รหัสนี้เพื่อเข้าสู่ระบบต่อ", note="ถ้าคุณไม่ได้กำลังเข้าสู่ระบบ ให้เปลี่ยนรหัสผ่านและแจ้งผู้ดูแลองค์กร")
    return ok, "ระบบยังไม่ได้ตั้งค่าอีเมล" if err == "smtp_not_configured" else err


@auth_bp.route("/api/2fa/status", methods=["GET"])
@login_required
def get_2fa_status():
    username = session.get("user")
    settings = database.get_user_setting(username)
    user_email = settings.get("email", "")
    return jsonify({
        "ok": True,
        "enabled": bool(settings.get("totp_enabled")),
        "type": settings.get("totp_type", "authenticator"), # 'authenticator' or 'email'
        "email": user_email
    })

@auth_bp.route("/api/2fa/setup", methods=["POST"])
@login_required
def setup_2fa():
    import pyotp
    import qrcode
    username = session.get("user")
    
    secret = pyotp.random_base32()
    _2fa_setup_secret_set(username, secret, expires_in=600)
    
    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(name=username, issuer_name="OrgChat AI")
    
    # Generate QR Code image as Base64 Data URL
    qr = qrcode.QRCode(version=1, box_size=6, border=2)
    qr.add_data(provisioning_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr_base64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("utf-8")
    
    settings = database.get_user_setting(username)
    return jsonify({
        "ok": True,
        "secret": secret,
        "qr_code": qr_base64,
        "email": settings.get("email", "")
    })

@auth_bp.route("/api/2fa/send-email-otp", methods=["POST"])
@_limiter.limit("5 per minute; 15 per hour")
def send_2fa_email_otp_api():
    """Send OTP for Email 2FA setup or login verification challenge."""
    data = request.json or {}
    pre_auth_token = data.get("pre_auth_token")
    
    username = None
    if pre_auth_token:
        cached = _2fa_pre_auth_get(pre_auth_token)
        if not cached:
            return jsonify({"ok": False, "error": "เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่อีกครั้ง"}), 400
        username = cached["user"]
    else:
        username = session.get("user")
        
    if not username:
        return jsonify({"ok": False, "error": "Unauthorized"}), 401
        
    settings = database.get_user_setting(username)
    email = settings.get("email", "").strip()
    if not email:
        return jsonify({"ok": False, "error": "บัญชีของคุณยังไม่ได้ระบุอีเมล ไม่สามารถส่ง OTP ทาง Gmail ได้"}), 400
        
    import secrets
    otp_code = f"{secrets.randbelow(900000) + 100000}"
    _2fa_email_otp_set(username, otp_code, expires_in=300)
    
    ok, msg = send_2fa_email_otp(email, otp_code)
    if not ok:
        err_msg = f"ส่งอีเมลไม่สำเร็จ ({msg})" if msg else "ส่งอีเมลไม่สำเร็จ กรุณาลองใหม่อีกครั้ง หรือกรอกรหัสจากแอป Authenticator / Backup Code แทน"
        return jsonify({"ok": False, "error": err_msg}), 400
        
    masked_email = email[:2] + "***@" + email.split("@")[-1] if "@" in email else email
    return jsonify({"ok": True, "message": f"ส่งรหัส OTP ไปที่ {masked_email} เรียบร้อยแล้ว"})

@auth_bp.route("/api/2fa/enable", methods=["POST"])
@login_required
def enable_2fa():
    import pyotp
    username = session.get("user")
    data = request.json or {}
    code = str(data.get("code", "")).strip().replace(" ", "")
    fa_type = data.get("type", "authenticator")  # 'authenticator' or 'email'
    
    if fa_type == "email":
        cached_otp = _2fa_email_otp_get(username)
        if not cached_otp:
            return jsonify({"ok": False, "error": "รหัส OTP หมดอายุแล้ว กรุณากดขอ OTP ใหม่"}), 400
        if not hmac.compare_digest(cached_otp["otp"], code):
            return jsonify({"ok": False, "error": "รหัส OTP ไม่ถูกต้อง"}), 400
        secret = "EMAIL_OTP"
        _2fa_email_otp_pop(username)
    else:
        secret = _2fa_setup_secret_get(username)
        if not secret:
            return jsonify({"ok": False, "error": "กรุณากดตั้งค่า 2FA ใหม่"}), 400
            
        totp = pyotp.TOTP(secret)
        if not totp.verify(code, valid_window=1):
            return jsonify({"ok": False, "error": "รหัส 2FA ไม่ถูกต้อง กรุณาลองใหม่อีกครั้ง"}), 400
        
    # Generate 8 random backup codes (8 hex chars each)
    backup_codes = [_sec.token_hex(6).upper() for _ in range(8)]  # 12 ตัวอักษร (48 บิต) ยากต่อการเดามากกว่าเดิม 8 ตัว
    backup_codes_hashed = [hashlib.sha256(c.encode()).hexdigest() for c in backup_codes]
    
    # Save 2FA to DB
    conn = database._get_conn()
    conn.execute("""
        UPDATE user_settings SET totp_secret = ?, totp_backup_codes = ?, totp_enabled = 1, totp_type = ? WHERE username = ?
    """, (secret_vault.encrypt(secret), json.dumps(backup_codes_hashed), fa_type, username))
    conn.commit()
    conn.close()
    
    _2fa_setup_secret_pop(username)
    session.pop('_2fa_need', None)
    _log_auth_audit(username, "2FA_ENABLED", f"type={fa_type}")
    
    return jsonify({
        "ok": True,
        "message": f"เปิดใช้งาน 2FA ({'ส่ง OTP ทาง Gmail' if fa_type == 'email' else 'Authenticator App'}) สำเร็จ",
        "backup_codes": backup_codes
    })

@auth_bp.route("/api/2fa/disable", methods=["POST"])
@login_required
def disable_2fa():
    username = session.get("user")
    data = request.json or {}
    password = data.get("password", "")
    code = str(data.get("code", "")).strip().replace(" ", "").upper()
    
    settings = database.get_user_setting(username)
    if settings.get("custom_password"):
        if not database.check_password(password, settings["custom_password"]):
            return jsonify({"ok": False, "error": "รหัสผ่านไม่ถูกต้อง"}), 400
    else:
        # For OAuth / passwordless accounts or default accounts without custom_password
        secret = secret_vault.decrypt(settings.get("totp_secret", ""))
        valid = False
        if secret and code:
            try:
                import pyotp
                totp = pyotp.TOTP(secret)
                if totp.verify(code, valid_window=1):
                    valid = True
            except Exception:
                pass
            if not valid:
                try:
                    import base64, time, hmac, hashlib, struct
                    key = base64.b32decode(secret.upper() + '=' * ((8 - len(secret) % 8) % 8))
                    current_step = int(time.time() // 30)
                    for step in (current_step - 1, current_step, current_step + 1):
                        msg = struct.pack(">Q", step)
                        h = hmac.new(key, msg, hashlib.sha1).digest()
                        o = h[19] & 15
                        val = (struct.unpack(">I", h[o:o+4])[0] & 0x7fffffff) % 1000000
                        if f"{val:06d}" == str(code).zfill(6):
                            valid = True
                            break
                except Exception:
                    pass
        if not valid and code:
            # Check backup codes (hashes or plaintext)
            raw_codes = settings.get("totp_backup_codes", "") or ""
            try:
                stored_hashes = json.loads(raw_codes) if raw_codes.startswith("[") else []
                code_hash = hashlib.sha256(code.encode()).hexdigest()
                if code_hash in stored_hashes or code in stored_hashes:
                    valid = True
            except Exception:
                backup_list = [c.strip().upper() for c in raw_codes.split(",") if c.strip()]
                if code in backup_list:
                    valid = True
        if not valid and not (password and USERS.get(username.lower()) and database.check_password(password, USERS.get(username.lower(), ""))):
            return jsonify({"ok": False, "error": "กรุณาระบุรหัสผ่าน หรือรหัส 2FA เพื่อยืนยันการปิดใช้งาน"}), 400
            
    conn = database._get_conn()
    conn.execute("UPDATE user_settings SET totp_enabled = 0, totp_secret = NULL, totp_backup_codes = NULL, totp_type = NULL WHERE username = ?", (username,))
    conn.commit()
    conn.close()
    _log_auth_audit(username, "2FA_DISABLED", "Disabled 2FA")
    
    return jsonify({"ok": True, "message": "ปิดใช้งาน 2FA เรียบร้อยแล้ว"})

@auth_bp.route("/api/2fa/verify", methods=["POST"])
@_limiter.limit("10 per minute")
def verify_2fa():
    import pyotp
    data = request.json or {}
    pre_auth_token = data.get("pre_auth_token", "")
    code = str(data.get("code", "")).strip().replace(" ", "").upper()
    
    cached = _2fa_pre_auth_get(pre_auth_token)
    if not cached:
        _2fa_pre_auth_pop(pre_auth_token)
        return jsonify({"ok": False, "error": "เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่อีกครั้ง"}), 400
        
    # จำกัดการเดารหัส: ผิดเกิน 5 ครั้งต่อ pre-auth token -> ยกเลิก token ต้องล็อกอินด้วยรหัสผ่านใหม่
    _att_key = f"2fa_attempts:{pre_auth_token}"
    _att = int(RedisManager.get_json(_att_key) or 0)
    if _att >= 5:
        _2fa_pre_auth_pop(pre_auth_token)
        RedisManager.delete(_att_key)
        return jsonify({"ok": False, "error": "กรอกรหัสผิดเกินกำหนด กรุณาเข้าสู่ระบบใหม่อีกครั้ง"}), 429

    username = cached["user"]
    settings = database.get_user_setting(username)
    _stored_secret = settings.get("totp_secret", "")
    secret = secret_vault.decrypt(_stored_secret)
    fa_type = settings.get("totp_type", "authenticator")
    
    valid = False
    # วิธีที่ 1: รหัส OTP ที่ส่งทางอีเมล (ใช้ได้กับทุกบัญชีที่เปิด 2FA และมีอีเมล)
    cached_otp = _2fa_email_otp_get(username)
    if cached_otp and hmac.compare_digest(str(cached_otp["otp"]), code):
        valid = True
        _2fa_email_otp_pop(username)
    # วิธีที่ 2: รหัส 6 หลักจากแอป Authenticator (เฉพาะบัญชีที่ผูกแอปไว้)
    if not valid and secret and secret != "EMAIL_OTP" and fa_type != "email":
        try:
            if pyotp.TOTP(secret).verify(code, valid_window=1):
                # กันใช้รหัสเดิมซ้ำ (replay) ภายในช่วงเวลาที่รหัสยังใช้ได้
                _used_key = f"2fa_used:{username}:{code}"
                if RedisManager.get_json(_used_key):
                    valid = False
                else:
                    RedisManager.set_json(_used_key, 1, expire=120)
                    valid = True
                    # บัญชีเก่าที่ยังเก็บรหัสลับเป็นข้อความธรรมดา: เข้ารหัสให้ทันทีหลังยืนยันสำเร็จ
                    if _stored_secret and not secret_vault.is_encrypted(_stored_secret) and secret_vault.can_encrypt():
                        try:
                            _c = database._get_conn()
                            _c.execute("UPDATE user_settings SET totp_secret = ? WHERE username = ? COLLATE NOCASE", (secret_vault.encrypt(_stored_secret), username))
                            _c.commit(); _c.close()
                        except Exception as _ue:
                            logger.warning(f"[2FA] could not upgrade secret encryption: {_ue}")
        except Exception:
            pass
            
    # If standard 2FA failed, check Backup Codes
    if not valid and settings.get("totp_backup_codes"):
        try:
            stored_hashes = json.loads(settings["totp_backup_codes"])
            code_hash = hashlib.sha256(code.encode()).hexdigest()
            if code_hash in stored_hashes:
                valid = True
                # Consume backup code
                stored_hashes.remove(code_hash)
                conn = database._get_conn()
                conn.execute("UPDATE user_settings SET totp_backup_codes = ? WHERE username = ?", (json.dumps(stored_hashes), username))
                conn.commit()
                conn.close()
        except Exception as _be:
            logger.warning(f"[2FA Backup Code] error: {_be}")
            
    if not valid:
        RedisManager.set_json(_att_key, _att + 1, expire=300)
        database.record_login_attempt(get_client_ip(), username, success=False)
        return jsonify({"ok": False, "error": "รหัส 2FA หรือ Backup Code ไม่ถูกต้อง"}), 400

    # Clear pre-auth token
    _2fa_pre_auth_pop(pre_auth_token)
    RedisManager.delete(_att_key)
    
    # Issue actual login session
    client_ip = get_client_ip()
    database.reset_failed_login(username)
    session.clear()
    session.permanent = True
    session["user"] = settings.get("username_original", username)
    session["role"] = settings.get("role", "user")
    session["session_version"] = database.get_user_session_version(session["user"])
    _stamp_session_ua()
    _org_ctx = _finalize_login_orgs(session["user"])
    database.record_login_attempt(client_ip, username, success=True)
    database.log_audit_event(session["user"], "USER_LOGIN_2FA", "2FA Login successful", client_ip, session.get("org_id") or 1)
    
    return jsonify({
        "ok": True,
        "user": session["user"],
        "role": session["role"],
        "email": (settings.get("email") or "").strip().lower(),
        **_org_ctx,
    })


@auth_bp.route("/api/qr/generate", methods=["POST"])
@_limiter.limit("60 per minute; 300 per hour")
def qr_generate():
    """Generate a unique QR login token stored in DB (safe for multi-worker)."""
    try:
        token = str(uuid.uuid4())
        database.qr_create_token(token)
        return jsonify({"ok": True, "token": token})
    except Exception as e:
        logger.error(f"[QR] Generate error: {e}")
        return jsonify({"ok": False, "error": str(e)}), 500


@auth_bp.route("/api/qr/poll/<token>")
@_limiter.limit("60 per minute")
def qr_poll(token):
    """Desktop polls this to check if QR was scanned and approved."""
    entry = database.qr_get_token(token)
    if not entry:
        return jsonify({"ok": False, "error": "Token expired or invalid"}), 404

    if time.time() > entry["expires_at"]:
        return jsonify({"ok": False, "error": "Token expired"}), 410

    if entry["status"] == "approved":
        user = database.qr_consume_token(token)
        if not user:
            return jsonify({"ok": False, "error": "Token expired or already used"}), 410
        _m_ok, _m_err = org_security.login_method_allowed(user, "qr")
        if not _m_ok:
            return jsonify({"ok": False, "error": _m_err}), 403
        _u_settings = database.get_user_setting(user) or {}
        if not _u_settings.get("is_active", 1):
            return jsonify({"ok": False, "error": "บัญชีผู้ใช้ของคุณถูกระงับการใช้งานชั่วคราวค่ะ"}), 403
        session.clear()  # ป้องกัน session fixation
        session.permanent = True
        session["user"] = user
        session["role"] = _u_settings.get("role", "user")
        session["session_version"] = database.get_user_session_version(user)
        _stamp_session_ua()
        _set_session_org(user)
        _log_auth_audit(user, "USER_LOGIN_QR", "QR Code Login", org_id=get_current_org_id())
        return jsonify({"ok": True, "status": "approved", "user": user, "role": session["role"], "org_role": session.get("org_role")})

    return jsonify({"ok": True, "status": "pending"})


@auth_bp.route("/api/qr/approve/<token>", methods=["POST"])
@login_required
def qr_approve(token):
    """Mobile user (already logged in) approves a QR login token."""
    user = session.get("user")
    ok = database.qr_approve_token(token, user)
    if not ok:
        entry = database.qr_get_token(token)
        if not entry:
            return jsonify({"ok": False, "error": "Token ไม่ถูกต้องหรือหมดอายุ"}), 404
        return jsonify({"ok": False, "error": "Token หมดอายุแล้ว"}), 410
    return jsonify({"ok": True, "message": f"อนุมัติเข้าสู่ระบบสำหรับ {user} เรียบร้อย"})


@auth_bp.route("/qr-login/<token>")
def qr_login_page(token):
    """Page that mobile opens after scanning QR code."""
    entry = database.qr_get_token(token)
    if not entry or time.time() > entry["expires_at"]:
        return render_template("message.html", mood="lost", title="QR นี้หมดอายุแล้ว", text="สร้าง QR ใหม่บนคอมพิวเตอร์ แล้วสแกนอีกครั้ง", links=[])
    user = session.get("user")
    if not user:
        return render_template("message.html", mood="no", title="เข้าสู่ระบบบนมือถือก่อน", text="แล้วสแกน QR อีกครั้ง", links=[("เข้าสู่ระบบ", "/login")])
    return render_template("qr_approve.html", token=token, user=user)


@auth_bp.route("/api/login/google", methods=["POST"])
@_limiter.limit("10 per minute; 30 per hour")
def api_login_google():
    data = request.json
    token = data.get("credential")
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
    
    if not token or not client_id:
        return jsonify({"ok": False, "error": "ไม่สามารถตรวจสอบสิทธิ์ด้วย Google ได้ (ไม่มี Token หรือ Client ID)"}), 400

    if not GOOGLE_AUTH_AVAILABLE:
        return jsonify({"ok": False, "error": "Google Auth library not installed on server"}), 500

    try:
        # Verify the token with clock skew tolerance to handle system clock desyncs
        idinfo = id_token.verify_oauth2_token(
            token, 
            google_requests.Request(), 
            client_id, 
            clock_skew_in_seconds=60
        )

        # Token is valid, get the user's email
        email = idinfo.get("email")
        if not email:
            return jsonify({"ok": False, "error": "ไม่พบอีเมลจาก Google Account"}), 400

        # ── 1. Resolve bound account or safely allocate a brand-new username (never hijack unlinked accounts) ──
        username, _is_bound = _allocate_google_username(email)
        if _is_bound:
            logger.info(f"[GoogleLogin] Found existing bound user '{username}' for email '{email}'")

        # --- Whitelist Check & Auto-Binding (Multi-Org: joins ALL whitelisted orgs for this email) ---
        try:
            conn = database._get_conn()
            cur = conn.cursor()
            cur.execute("INSERT OR IGNORE INTO user_settings (username, role, is_active, email) VALUES (?, 'user', 1, ?)", (username, email))
            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Error seeding user_settings for Gmail login: {e}")

        _joined_cnt, _wl_quota_err = _auto_join_whitelisted_orgs(username, email)
        if _wl_quota_err:
            return jsonify({"ok": False, "error": _wl_quota_err}), 403

        user_orgs = database.get_user_orgs(username)
        target_org_id = user_orgs[0]["id"] if user_orgs else None

        if target_org_id and database.is_whitelist_enabled(target_org_id):
            # สมาชิกที่มีอยู่แล้วผ่านได้เสมอ
            if not database.is_org_member(target_org_id, username) and not database.is_email_allowed(target_org_id, email):
                return jsonify({"ok": False, "error": "อีเมลนี้ไม่อยู่ในรายชื่อที่ได้รับอนุญาตให้เข้าสู่ระบบ (Whitelist)"}), 403

        # Check if user exists or is active
        settings = database.get_user_setting(username)
        if settings and not settings.get("is_active", 1):
             return jsonify({"ok": False, "error": "บัญชีนี้ถูกระงับโดยผู้ดูแลระบบ"}), 403

        # Update user profile with Google info
        # get_user_profile คืน {"display_name": username.capitalize(), ...} เสมอ (ไม่คืน None)
        # ต้องเช็คว่าเป็น default auto-generated หรือเปล่า ถ้าใช่ให้ใช้ชื่อจาก Google แทน
        profile = database.get_user_profile(username)
        existing_display = (profile.get("display_name") or "").strip()
        default_display = username.capitalize()
        if existing_display and existing_display != default_display:
            display_name = existing_display          # ชื่อที่ user ตั้งเองไว้แล้ว — ไม่แตะ
        else:
            display_name = idinfo.get("name") or default_display  # ใช้ชื่อจริงจาก Google
        avatar_url = profile.get("avatar_url") if profile.get("avatar_url") else idinfo.get("picture")
        database.update_user_profile(username, display_name=display_name, avatar_url=avatar_url)

        # ── Ensure user_settings row exists for first-time Google login ──
        # (whitelisted-org users are seeded in the auto-join branch above,
        #  but non-whitelisted new users would skip that branch entirely)
        try:
            conn = database._get_conn()
            cur = conn.cursor()
            cur.execute(
                "INSERT OR IGNORE INTO user_settings (username, role, is_active, email) VALUES (?, 'user', 1, ?)",
                (username, email)
            )
            cur.execute(
                "INSERT OR IGNORE INTO user_profiles (username, display_name, department) VALUES (?, ?, 'General')",
                (username, display_name)
            )
            conn.commit()
            conn.close()
        except Exception as _seed_err:
            logger.warning(f"[GoogleLogin] seed user data failed for '{username}': {_seed_err}")

        # Re-fetch settings after potential INSERT above
        _m_ok, _m_err = org_security.login_method_allowed(username, "google")
        if not _m_ok:
            return jsonify({"ok": False, "error": _m_err}), 403
        settings = database.get_user_setting(username) or {}
        if not settings.get("is_active", 1):
            return jsonify({"ok": False, "error": "บัญชีผู้ใช้ของคุณถูกระงับการใช้งานชั่วคราวค่ะ"}), 403
        if settings.get("totp_enabled"):
            session.clear()
            _ch = _issue_2fa_challenge(settings, username)
            session["pending_2fa_challenge"] = {**_ch, "expires_at": time.time() + 300}
            return jsonify(_ch)

        session.clear()
        session.permanent = True
        session["user"] = username
        session["role"] = settings.get("role", "user") if settings else "user"
        session["session_version"] = database.get_user_session_version(username)
        _stamp_session_ua()
        _org_ctx = _finalize_login_orgs(username)
        _log_auth_audit(username, "USER_LOGIN_GOOGLE", f"Google Sign-In ({email})", org_id=_org_ctx.get("org_id"))
        return jsonify({
            "ok": True,
            "user": username,
            "role": session["role"],
            "email": email,
            **_org_ctx,
        })

    except Exception as e:
        logger.error(f"Google Login Error: {e}")
        return jsonify({"ok": False, "error": "เข้าสู่ระบบด้วย Google ไม่สำเร็จ กรุณาลองใหม่"}), 500


@auth_bp.route("/api/logout", methods=["POST"])
def api_logout():
    _u = session.get("user")
    _oid = session.get("org_id")
    if _u:
        _log_auth_audit(_u, "USER_LOGOUT", "User logged out", org_id=_oid)
    session.clear()  # Clear entire session securely on logout
    return jsonify({"ok": True})


@auth_bp.route("/api/me")
def api_me():
    user = session.get("user")
    if user:
        # Determine current active organization and plan
        org_id = get_current_org_id()
        user_orgs = database.get_user_orgs(user) or []
        profile = database.get_user_profile(user, org_id=org_id)
        user_settings = database.get_user_setting(user, org_id=org_id)

        active_plan = billing.get_effective_plan(org_id)
        plan_config = billing.get_plan_config(active_plan)
        plan_name = plan_config.get("name_th", plan_config.get("name", "Free"))
        
        org_name = "Default Organization"
        matched_org = next((o for o in user_orgs if o["id"] == org_id), None)
        if matched_org:
            org_name = matched_org["name"]
        else:
            try:
                _o = database.get_org(org_id)
                if _o and _o.get("name"):
                    org_name = _o["name"]
            except Exception:
                pass

        org_role = matched_org["role"] if matched_org else session.get("org_role")
        if org_role:
            session["org_role"] = org_role
        from routes.shared import is_superadmin_user
        is_sa = bool(is_superadmin_user(user) or (user_settings and user_settings.get("role") == "superadmin"))
        ui_prefs = database.get_user_ui_prefs(user)
        pending_org_select = bool(session.get("pending_org_select")) and len(user_orgs) >= 2
        return jsonify({
            "ok": True,
            "user": user,
            "email": user_settings.get("email") or "",
            "has_org": org_id is not None,
            "org_id": org_id,
            "org_name": org_name,
            "org_role": org_role,
            "orgs": user_orgs,
            "pending_org_select": pending_org_select,
            "is_superadmin": is_sa,
            "ui_prefs": ui_prefs,
            "profile": {
                **profile,
                "role": user_settings.get("role"),
                "org_role": org_role,
                "is_superadmin": is_sa,
                "can_view_kb": user_settings.get("can_view_kb", False),
                "can_edit_kb": user_settings.get("can_edit_kb", False),
                "can_delete_kb": user_settings.get("can_delete_kb", False),
                "can_view_financial": user_settings.get("can_view_financial", False),
                "can_manage_leave": user_settings.get("can_manage_leave", False),
                "is_active": user_settings.get("is_active", 1),
                "active_plan": active_plan,
                "plan_name": plan_name,
                "org_name": org_name,
                "ui_prefs": ui_prefs
            }
        })
    return jsonify({"ok": False, "error": "Unauthorized"}), 401




@auth_bp.route("/forgot-password")
def forgot_password_page():
    return render_template("forgot_password.html")


@auth_bp.route("/reset-password/<token>")
def reset_password_page(token):
    username = database.validate_reset_token(token)
    return render_template("reset_password.html", valid=bool(username), username=username or "", token=token)


def send_reset_password_email(to_email: str, otp_code: str, reset_url: str = "") -> tuple[bool, str]:
    """Send password reset email with 6-digit OTP code to user."""
    return send_email(to_email, f"รหัสตั้งรหัสผ่านใหม่: {otp_code}", title="ตั้งรหัสผ่านใหม่", code=otp_code, minutes=10,
                      intro=f"ใส่รหัสนี้ในหน้าลืมรหัสผ่านของบัญชี {to_email}", link=reset_url, link_text="หรือตั้งรหัสผ่านผ่านลิงก์นี้",
                      note="ถ้าคุณไม่ได้ขอตั้งรหัสผ่านใหม่ ลบอีเมลนี้ได้เลย รหัสผ่านเดิมยังใช้ได้ตามปกติ")


@auth_bp.route("/api/auth/forgot-password", methods=["POST"])
@_limiter.limit("5 per minute; 20 per hour")
def api_forgot_password():
    data = request.get_json(force=True)
    raw_input = (data.get("username") or data.get("email") or data.get("input") or "").strip()
    if not raw_input:
        return jsonify({"ok": False, "error": "กรุณากรอก Username หรือ Email"})

    is_email = "@" in raw_input
    username = None
    target_email = None

    if is_email:
        target_email = raw_input.lower()
        user_info = database.get_user_by_email(target_email)
        if not user_info:
            return jsonify({
                "ok": True,
                "step": "otp_sent",
                "email": target_email,
                "message": f"หากมีบัญชีที่ใช้อีเมล {target_email} ในระบบ ระบบได้ส่งรหัส OTP เรียบร้อยแล้วค่ะ"
            })
        username = user_info.get("username")
    else:
        username = raw_input.lower()
        user_info = database.get_user_setting(username)
        if user_info and user_info.get("email"):
            target_email = user_info.get("email")

    if not username or not user_info:
        return jsonify({
            "ok": True,
            "step": "otp_sent",
            "email": raw_input,
            "message": "หากมีบัญชีนี้ในระบบ ระบบได้ส่งคำแนะนำการรีเซ็ตเรียบร้อยแล้วค่ะ"
        })

    token = database.create_reset_token(username)
    base = os.environ.get("BASE_URL", "https://openchat.sbs")
    reset_url = f"{base}/reset-password/{token}" if token else ""

    # Generate 6-digit OTP
    otp_code = database.create_reset_otp(target_email or f"{username}@orgchat.ai", username)

    # ส่ง "OTP ตัวเดียวกัน" ไปทุกช่องทางที่ใช้ได้ (อีเมล และ LINE ที่ผูกไว้) — เดิมส่งแยกกันและบางทางสร้างรหัสคนละตัว
    # ผู้ใช้เลยสับสนว่าต้องใช้รหัสไหน ตอนนี้ทุกช่องทางได้รหัสเดียวกัน และรหัสเก่าของบัญชีเดียวกันถูกยกเลิกเสมอ
    sent_channels = []

    if target_email:
        email_sent, email_err = send_reset_password_email(target_email, otp_code, reset_url)
        if email_sent:
            sent_channels.append(f"อีเมล {target_email}")
        else:
            logger.warning(f"[ForgotPassword] Email send failed: {email_err}")

    line_user_id = database.get_line_user_id_for_username(username)
    if line_user_id:
        try:
            _tok = billing._get_line_token()
            msg = (
                f"สวัสดีค่ะ คุณได้ขอรีเซ็ตรหัสผ่านสำหรับบัญชี OrgChat AI\n\n"
                f"🔑 รหัส OTP 6 หลักของคุณคือ: {otp_code}\n(หมดอายุใน 10 นาที)\n\n"
                f"หรือคลิกลิงก์นี้เพื่อตั้งรหัสผ่านใหม่:\n{reset_url}"
            )
            import requests as _req
            resp = _req.post(
                "https://api.line.me/v2/bot/message/push",
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {_tok}"},
                json={"to": line_user_id, "messages": [{"type": "text", "text": msg}]},
                timeout=10,
            )
            if resp.status_code == 200:
                sent_channels.append("LINE ส่วนตัว")
            else:
                logger.error(f"[ForgotPassword] LINE push returned {resp.status_code}: {resp.text}")
        except Exception as _e:
            logger.warning(f"[ForgotPassword] LINE push failed: {_e}")

    if sent_channels:
        return jsonify({
            "ok": True,
            "step": "otp_sent",
            "email": target_email or username,
            "channels": sent_channels,
            "message": "ระบบส่งรหัส OTP 6 หลักไปทาง " + " และ ".join(sent_channels)
                       + (" (ทุกช่องทางเป็นรหัสเดียวกัน ใช้อันไหนก็ได้)" if len(sent_channels) > 1 else "") + " เรียบร้อยแล้วค่ะ"
        })

    # Dev fallback ONLY when explicitly opted in via server env var (never trust spoofable Host header)
    is_dev_otp_allowed = (
        os.environ.get("ORGCHAT_ALLOW_DEV_OTP") == "1"
        and os.environ.get("FLASK_ENV") != "production"
    )
    if is_dev_otp_allowed:
        return jsonify({
            "ok": True,
            "step": "otp_sent",
            "email": target_email or username,
            "message": f"โหมดทดสอบระบบ (Local Dev): รหัส OTP คือ {otp_code} (หมดอายุใน 10 นาที)",
            "dev_otp": otp_code
        })

    # Secure fallback: Never disclose OTP in response JSON
    return jsonify({
        "ok": False,
        "error": "cannot_dispatch_otp",
        "message": "ระบบไม่สามารถส่งรหัส OTP ทางอีเมลได้ (ยังไม่ได้ตั้งค่า SMTP) และบัญชีนี้ยังไม่ได้ผูกกับ LINE กรุณาติดต่อผู้ดูแลระบบเพื่อรีเซ็ตรหัสผ่านค่ะ"
    }), 400


@auth_bp.route("/api/auth/verify-reset-otp", methods=["POST"])
@_limiter.limit("10 per minute; 30 per hour")
def api_verify_reset_otp():
    data = request.get_json(force=True)
    target = (data.get("email") or data.get("username") or data.get("target") or "").strip()
    otp_code = (data.get("otp") or data.get("otp_code") or "").strip()
    new_password = data.get("password") or ""

    if not target or not otp_code or not new_password:
        return jsonify({"ok": False, "error": "กรุณากรอกรหัส OTP และรหัสผ่านใหม่ให้ครบถ้วน"})

    val_ok, val_err = validate_password_strength(new_password)
    if not val_ok:
        return jsonify({"ok": False, "error": val_err}), 400

    ok, msg = database.verify_and_consume_reset_otp(target, otp_code, new_password)
    if not ok:
        return jsonify({"ok": False, "error": msg})

    return jsonify({"ok": True, "message": msg})


@auth_bp.route("/api/auth/reset-password", methods=["POST"])
@_limiter.limit("5 per minute")
def api_reset_password():
    data = request.get_json(force=True)
    token    = (data.get("token") or "").strip()
    password = data.get("password") or ""
    if not token or not password:
        return jsonify({"ok": False, "error": "ข้อมูลไม่ครบถ้วน"})
    val_ok, val_err = validate_password_strength(password)
    if not val_ok:
        return jsonify({"ok": False, "error": val_err}), 400

    ok = database.consume_reset_token(token, password)
    if not ok:
        return jsonify({"ok": False, "error": "ลิ้งค์ไม่ถูกต้องหรือหมดอายุแล้วค่ะ"})
    _log_auth_audit(session.get("user") or "User", "PASSWORD_RESET", "Reset password via token")
    return jsonify({"ok": True})


@auth_bp.route("/signup")
def signup_page():
    from routes.shared import get_or_create_csrf_token
    return render_template("signup.html", csrf_token=get_or_create_csrf_token())


@auth_bp.route("/onboarding")
def onboarding_page():
    from datetime import datetime, timedelta, timezone as _tz

    payment_status  = request.args.get("payment")
    plan            = request.args.get("plan")
    sid             = request.args.get("sid", "").strip()
    payment_method  = request.args.get("method", "")   # "promptpay" or ""
    prompt_login    = False   # บอก template ให้แสดง "กรุณา login ใหม่"
    stripe_cs       = None    # เก็บ checkout.Session object ไว้ใช้ซ้ำ

    if payment_status == "success" and plan:
        # ── ตรวจก่อนว่า plan ถูก set แล้วหรือยัง (ลด Stripe API call ซ้ำ) ──────
        _quick_org = session.get("org_id") or _resolve_org_from_url()
        if _quick_org and billing.get_effective_plan(_quick_org) != "free":
            # Webhook set plan แล้ว → ไม่ต้องเรียก Stripe API ซ้ำ
            logger.info(f"[Onboarding] org {_quick_org} plan already active — skipping Stripe verify")
        elif sid and payment.is_configured():
            # ──────────────────────────────────────────────────────────
            # Security: verify กับ Stripe ป้องกัน URL exploit
            # ──────────────────────────────────────────────────────────
            try:
                import stripe as _stripe
                stripe_cs = _stripe.checkout.Session.retrieve(
                    sid, api_key=os.environ.get("STRIPE_SECRET_KEY", "")
                )
                cs_status  = stripe_cs.status
                cs_payment = stripe_cs.payment_status

                if cs_status == "expired":
                    # QR/session หมดอายุ — redirect ไปหน้า billing พร้อม reason
                    return redirect("/billing?reason=session_expired")

                stripe_verified = (cs_payment == "paid" and cs_status == "complete")

                if stripe_verified:
                    # ── หา org_id: session → URL param → Stripe metadata (fallback session หาย) ──
                    org_id = _resolve_org_from_session_or_stripe(stripe_cs)

                    if org_id:
                        # ── ใช้ plan จาก Stripe metadata เท่านั้น — ห้ามเชื่อ URL param ──
                        meta = stripe_cs.to_dict().get("metadata", {})
                        target_plan = meta.get("plan", "")
                        if target_plan not in ("pro", "business"):
                            target_plan = None
                        if target_plan:
                            # subscription → ดึง period_end จริงจาก Stripe, PromptPay → 30 วัน
                            subscription_id = getattr(stripe_cs, "subscription", None)
                            expires_at = None
                            if subscription_id:
                                expires_at = payment.get_subscription_period_end(subscription_id)
                            if not expires_at:
                                expires_at = (datetime.now(_tz.utc) + timedelta(days=30)).isoformat()
                            billing.set_org_plan(org_id, target_plan, expires_at)
                            logger.info(f"[Local Sync] Org {org_id} → {target_plan} expires={expires_at} (Stripe-verified redirect fallback)")
                            # restore session org ถ้าหาย
                            if not session.get("org_id"):
                                session["org_id"] = org_id
                                prompt_login = True   # แจ้งให้ login ใหม่เพื่อ refresh context
                    else:
                        logger.warning(f"[Onboarding] Stripe verified but could not resolve org_id (session may have expired)")
                        prompt_login = True
                else:
                    logger.info(f"[Stripe verify] {sid} status={cs_status} payment_status={cs_payment} — webhook will handle")
            except Exception as _se:
                logger.warning(f"[Stripe verify] could not verify session {sid}: {_se}")

    org_id     = get_current_org_id()
    has_org    = org_id is not None
    active_plan = billing.get_effective_plan(org_id)
    plan_config = billing.get_plan_config(active_plan)
    plan_name   = plan_config.get("name", "Free")
    line_bot_id = os.environ.get("LINE_BOT_BASIC_ID", "").strip()
    is_promptpay = (payment_method == "promptpay")

    # ถ้าผู้ใช้อยู่ในองค์กรเรียบร้อยแล้ว และไม่ได้อยู่ในขั้นตอนชำระเงิน → redirect ไปหน้าหลัก (/) ทันที
    if has_org and not payment_status and not sid and not prompt_login:
        return redirect("/")
    has_line_group = False
    if org_id:
        try:
            has_line_group = len(database.get_line_groups_for_org(org_id)) > 0
        except Exception:
            has_line_group = False
    return render_template(
        "onboarding.html",
        active_plan=active_plan, plan_name=plan_name,
        has_org=has_org, line_bot_id=line_bot_id,
        is_promptpay=is_promptpay,
        prompt_login=prompt_login,
        has_line_group=has_line_group,
    )


@auth_bp.route("/welcome/photo")
def profile_photo_page():
    """ขั้นใส่รูปโปรไฟล์ต่อจากหน้าสมัคร ข้ามได้ · next = หน้าที่จะไปต่อ รับเฉพาะหน้าในเว็บนี้"""
    username = session.get("user")
    if not username:
        return redirect("/")
    nxt = request.args.get("next", "/")
    if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        nxt = "/"
    profile = database.get_user_profile(username) or {}
    name = profile.get("display_name") or username
    # ตัวอักษรแรกที่เป็นพยัญชนะ ข้ามสระหน้าของไทย (เ แ โ ใ ไ)
    initial = next((c for c in name if not c.isspace() and c not in "เแโใไ"), "?").upper()
    return render_template(
        "profile_photo.html",
        next_url=nxt, initial=initial,
        avatar_url=profile.get("avatar_url") or "",
    )


def _resolve_org_from_url():
    """ดึง org_id จาก URL param org_id ถ้ายืนยันได้จาก session user"""
    org_id_param = request.args.get("org_id", "")
    username = session.get("user")
    if not org_id_param or not username:
        return None
    try:
        candidate = int(org_id_param)
        if any(o["id"] == candidate for o in (database.get_user_orgs(username) or [])):
            return candidate
    except Exception:
        pass
    return None


def _resolve_org_from_session_or_stripe(stripe_cs):
    """หา org_id จาก session ก่อน ถ้าไม่มี (session หาย) → fallback Stripe metadata"""
    # 1. session → URL param (มี session)
    username = session.get("user")
    org_id_param = request.args.get("org_id", "")
    if username and org_id_param:
        try:
            candidate = int(org_id_param)
            if any(o["id"] == candidate for o in (database.get_user_orgs(username) or [])):
                return candidate
        except Exception:
            pass

    if session.get("org_id"):
        return session.get("org_id")

    if username:
        orgs = database.get_user_orgs(username)
        if orgs:
            return orgs[0]["id"]

    # 2. Stripe metadata fallback (session หาย — ไม่มี username ใน session)
    try:
        meta_org_id = int(stripe_cs.to_dict().get("metadata", {}).get("org_id", 0))
        if meta_org_id and database.get_org_by_id(meta_org_id):
            return meta_org_id
    except Exception:
        pass

    return None


@auth_bp.route("/api/org/public-info")
@_limiter.limit("30 per minute")
def org_public_info():
    """Return minimal org info (name only) for the invite signup page — no auth required."""
    try:
        org_id = int(request.args.get("org_id", 0))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "invalid org_id"}), 400
    if not org_id:
        return jsonify({"ok": False, "error": "missing org_id"}), 400
    try:
        conn = database._get_conn()
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM organizations WHERE id = ?", (org_id,))
        row = cursor.fetchone()
        conn.close()
        if row:
            return jsonify({"ok": True, "name": row[0]})
        return jsonify({"ok": False, "error": "org not found"}), 404
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@auth_bp.route("/api/current_user", methods=["GET"])
def get_current_user_api():
    """Compatibility endpoint for current user and organization status."""
    username = session.get("user")
    if not username:
        return jsonify({"ok": False, "user": None, "has_org": False}), 200
    org_id = get_current_org_id()
    return jsonify({
        "ok": True,
        "has_org": org_id is not None,
        "user": {
            "username": username,
            "has_org": org_id is not None,
            "org_id": org_id,
            "role": session.get("role", "user"),
            "org_role": session.get("org_role")
        }
    })



@auth_bp.route("/api/org/create-for-user", methods=["POST"])
@login_required
@_limiter.limit("5 per minute; 15 per hour")
def create_org_for_user():
    """สร้างองค์กรใหม่ด้วยอีเมล/บัญชีเดิม (เปิดให้ทั้ง User ธรรมดา, Admin และ Owner สร้างองค์กรของตัวเองเพิ่มได้)"""
    username = session.get("user")
    data = request.get_json(force=True) or {}
    org_name = (data.get("org_name") or "").strip()
    if not org_name:
        return jsonify({"ok": False, "error": "กรุณากรอกชื่อองค์กร"}), 400
    if len(org_name) > 80:
        return jsonify({"ok": False, "error": "ชื่อองค์กรยาวเกินไป (สูงสุด 80 ตัวอักษร)"}), 400

    # Anti-spam cap: max 10 owned organizations per regular account (unlimited for superadmin)
    from routes.shared import is_superadmin_user
    if not is_superadmin_user(username):
        owned_count = database.count_orgs_owned_by(username)
        if owned_count >= 10:
            return jsonify({"ok": False, "error": "บัญชีนี้สร้างองค์กรครบจำนวนสูงสุด (10 องค์กร) แล้วค่ะ"}), 403

    try:
        org_id, _ = database.create_organization(org_name, username)
    except Exception as e:
        if "UNIQUE" in str(e) or "exists" in str(e).lower():
            return jsonify({"ok": False, "error": "ชื่อองค์กรนี้มีอยู่แล้ว กรุณาเปลี่ยนชื่อ"}), 409
        return jsonify({"ok": False, "error": f"ไม่สามารถสร้างองค์กรได้: {e}"}), 500

    session["org_id"] = org_id
    session["org_role"] = "admin"
    session.pop("pending_org_select", None)
    logger.info(f"[OrgCreate] user={username} created org={org_id} name={org_name!r}")
    return jsonify({
        "ok": True,
        "org_id": org_id,
        "org_name": org_name,
        "org_role": "admin",
        "orgs": database.get_user_orgs(username),
    })


@auth_bp.route("/api/org/signup", methods=["POST"])
@_limiter.limit("5 per minute; 20 per hour")
def org_signup():
    data = request.get_json(silent=True) or {}
    org_name = (data.get("org_name") or "").strip()
    display_name = (data.get("display_name") or "").strip()
    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""
    confirm_password = data.get("confirm_password") or ""

    # Reserved usernames — ห้ามใช้เพื่อป้องกันความสับสนกับ system accounts
    _RESERVED = frozenset({
        "admin", "root", "system", "support", "api", "null", "undefined",
        "test", "guest", "owner", "superadmin", "staff", "bot", "service",
        "help", "info", "mail", "billing", "account", "security",
    })

    if not org_name or not username or not password:
        return jsonify({"ok": False, "error": "กรุณากรอกข้อมูลให้ครบถ้วน"}), 400
    if not re.match(r'^[a-z0-9_]{3,30}$', username):
        return jsonify({"ok": False, "error": "username ใช้ได้เฉพาะ a-z, 0-9, _ และต้องมี 3-30 ตัวอักษร"}), 400
    if username in _RESERVED:
        return jsonify({"ok": False, "error": f"ชื่อผู้ใช้ '{username}' ไม่สามารถใช้งานได้ กรุณาเลือกชื่ออื่น"}), 400
    if password != confirm_password:
        return jsonify({"ok": False, "error": "รหัสผ่านไม่ตรงกัน"}), 400
    if len(password) < 8:
        return jsonify({"ok": False, "error": "รหัสผ่านต้องมีอย่างน้อย 8 ตัวอักษร"}), 400

    # สร้าง user + org ใน single transaction — ป้องกัน orphan user กรณี DB error
    try:
        org_id, _ = database.signup_create_user_and_org(
            username=username,
            password=password,
            display_name=display_name or username.capitalize(),
            org_name=org_name,
        )
    except ValueError as e:
        if "username_exists" in str(e):
            return jsonify({"ok": False, "error": "ชื่อผู้ใช้นี้มีอยู่ในระบบแล้ว"}), 400
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        if "organizations.name" in str(e):
            return jsonify({"ok": False, "error": "มีองค์กรชื่อนี้แล้ว ใช้ชื่ออื่น หรือขอลิงก์เชิญจากผู้ดูแลองค์กรนั้น"}), 400
        logger.error(f"[Signup] atomic create failed for '{username}': {e}")
        return jsonify({"ok": False, "error": "ไม่สามารถสร้างบัญชีได้ กรุณาลองใหม่อีกครั้ง"}), 500

    # Auto-login (session.clear ก่อนเสมอ — ป้องกัน session fixation)
    session.clear()
    session.permanent = True
    session["user"] = username
    session["role"] = "user"
    session["org_id"] = org_id
    session["org_role"] = "admin"

    # Automatically link LINE account if line_token is provided from LINE Magic Link
    line_token = data.get("line_token")
    if line_token:
        link_data = database.line_link_get(line_token)
        if link_data and time.time() <= link_data.get("expires_at", 0):
            line_user_id = link_data["line_user_id"]
            database.link_line_user(username, line_user_id)
            database.line_link_delete(line_token)
            logger.info(f"[Signup] Automatically linked LINE user {line_user_id} to new account {username}")
            try:
                _tok = billing._get_line_token()
                welcome_msg = (
                    f"🎉 ยินดีต้อนรับค่ะคุณ {display_name or username}!\n\n"
                    f"เชื่อมต่อบัญชี OrgChat AI เข้ากับ LINE สำเร็จแล้วค่ะ ✨\n"
                    f"คุณสามารถส่งรูปบิล, สลิป หรือส่งพิกัดเพื่อลงเวลาเข้างานได้ทันทีเลยค่ะ"
                )
                import requests as _req
                _req.post(
                    "https://api.line.me/v2/bot/message/push",
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {_tok}"},
                    json={"to": line_user_id, "messages": [{"type": "text", "text": welcome_msg}]},
                    timeout=5,
                )
            except Exception as _pe:
                logger.warning(f"[Signup] Welcome push failed: {_pe}")

    return jsonify({"ok": True, "user": username, "role": "user", "org_id": org_id})


@auth_bp.route("/api/org/me")
@login_required
def get_current_org():
    user = session.get("user")
    org_id = get_current_org_id()
    org = database.get_org(org_id)
    members = database.get_org_members(org_id)
    return jsonify({
        "ok": True,
        "org": org,
        "members": members,
        "org_role": session.get("org_role", "member")
    })


@auth_bp.route("/api/org/switch/<int:target_org_id>", methods=["POST"])
@login_required
def switch_org(target_org_id):
    user = session.get("user")
    orgs = database.get_user_orgs(user)
    match = next((o for o in orgs if o["id"] == target_org_id), None)
    if not match:
        return jsonify({"ok": False, "error": "คุณไม่ได้เป็นสมาชิกขององค์กรนี้"}), 403
    session["org_id"] = target_org_id
    session["org_role"] = match["role"]
    session.pop("pending_org_select", None)
    _stamp_session_ua()
    _log_auth_audit(user, "ORG_SWITCH", f"Switched to {match['name']} (org_id={target_org_id})", org_id=target_org_id)
    return jsonify({
        "ok": True,
        "org_id": target_org_id,
        "org_name": match["name"],
        "org_role": match["role"],
        "orgs": orgs,
    })


@auth_bp.route("/api/org/members/<username>/role", methods=["POST"])
@login_required
def update_org_member_role(username):
    """Org admin changes another member's role (admin ↔ member). Only Owner / Super Admin can promote/demote admins."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่เปลี่ยนตำแหน่งได้"}), 403

    # 🛡️ Owner Check: Only Org Owner / Platform Super Admin can grant or revoke Admin roles
    is_owner = database.is_org_owner(org_id, me) or is_platform_superadmin(me)
    if not is_owner:
        return jsonify({"ok": False, "error": "เฉพาะ Admin ใหญ่ (ผู้ก่อตั้ง/Owner) เท่านั้นที่มีสิทธิ์แต่งตั้งหรือปลดตำแหน่ง Admin ค่ะ"}), 403

    # Prevent demoting the Owner
    if database.is_org_owner(org_id, username) and username.lower() != me.lower():
        return jsonify({"ok": False, "error": "ไม่สามารถเปลี่ยนตำแหน่งของ Admin ใหญ่ (Owner) ขององค์กรได้ค่ะ"}), 403

    data = request.get_json(force=True)
    new_role = data.get("role", "").strip()
    if new_role not in ("admin", "member"):
        return jsonify({"ok": False, "error": "ตำแหน่งต้องเป็น admin หรือ member เท่านั้น"}), 400
    if username == me and new_role == "member":
        if database.count_org_admins(org_id) <= 1:
            return jsonify({"ok": False, "error": "ไม่สามารถลดตำแหน่งตัวเองได้ เนื่องจากคุณเป็น Admin คนเดียวในองค์กร"}), 400
    if not database.update_org_member_role(org_id, username, new_role):
        return jsonify({"ok": False, "error": "ไม่พบสมาชิกคนนี้ในองค์กร"}), 404
    if username == me:
        session["org_role"] = new_role

    from routes.shared import notify_user_permissions_updated, send_push_notification
    notify_user_permissions_updated(username, org_id, reason="role_updated")
    if username.lower() != (me or "").lower():
        try:
            import notification_db
            from routes.line_webhook import send_line_push_notification
            actor_prof = database.get_user_profile(me, org_id=org_id) or {}
            actor_name = actor_prof.get("display_name") or me
            role_th = "ผู้ดูแลองค์กร (Admin)" if new_role == "admin" else "สมาชิกทั่วไป (Member)"
            n_title = "มีการเปลี่ยนแปลงสิทธิ์ในองค์กร"
            n_body = f"{actor_name} เปลี่ยนตำแหน่งของคุณเป็น {role_th}"
            notification_db.add_notification(username, "role", n_title, n_body, link="#org", org_id=org_id)
            send_push_notification(username, n_title, n_body, url="/#org")
            threading.Thread(
                target=send_line_push_notification,
                args=(username, "🛡️ อัปเดตสิทธิ์การใช้งาน", n_body),
                kwargs={"org_id": org_id},
                daemon=True,
            ).start()
        except Exception as _rne:
            logger.debug(f"update_org_member_role notify skipped: {_rne}")
    database.log_event(f"Role updated for {username} -> {new_role} by {me}", user=me, org_id=org_id)
    return jsonify({"ok": True, "username": username, "role": new_role})



@auth_bp.route("/api/org/members/<username>/manager", methods=["POST"])
@login_required
def update_org_member_manager_route(username):
    """Org admin sets or changes another member's manager."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่ปรับเปลี่ยนโครงสร้างองค์กรได้"}), 403
        
    data = request.get_json(force=True)
    manager_username = data.get("manager_username", "").strip()
    
    # Verify that the target member belongs to the admin's organization
    if not database.is_org_member(org_id, username):
        return jsonify({"ok": False, "error": "ไม่พบสมาชิกคนนี้ในองค์กรของคุณ"}), 404
        
    # Verify that the manager belongs to the admin's organization
    if manager_username and not database.is_org_member(org_id, manager_username):
        return jsonify({"ok": False, "error": "ไม่พบหัวหน้างานคนนี้ในองค์กรของคุณ"}), 404

    # Validation: prevent self-management
    if username.lower() == manager_username.lower():
        return jsonify({"ok": False, "error": "ไม่สามารถเลือกตัวเองเป็นหัวหน้าได้"}), 400
        
    # Prevent cyclic hierarchy (A reports to B, B reports to A)
    if manager_username:
        # Get all members to build a quick validation map
        members = {m["username"].lower(): m.get("manager_username", "").lower() for m in database.get_org_members(org_id)}
        curr = manager_username.lower()
        visited = {username.lower()}
        while curr:
            if curr in visited:
                return jsonify({"ok": False, "error": "ตรวจพบลูปโครงสร้างรายงานแบบวงกลม (Cyclic Hierarchy) ไม่สามารถมอบหมายได้"}), 400
            visited.add(curr)
            curr = members.get(curr, "")
            
    # Capture previous manager so both old and new managers refresh is_team_lead immediately
    prev_manager = ""
    try:
        for _m in database.get_org_members(org_id):
            if (_m.get("username") or "").lower() == username.lower():
                prev_manager = (_m.get("manager_username") or "").strip()
                break
    except Exception:
        prev_manager = ""

    if database.update_org_member_manager(org_id, username, manager_username if manager_username else None):
        from routes.shared import notify_user_permissions_updated
        notify_user_permissions_updated([prev_manager, manager_username, username], org_id, reason="manager_updated")
        return jsonify({"ok": True, "username": username, "manager_username": manager_username})
    else:
        return jsonify({"ok": False, "error": "ไม่สามารถอัปเดตข้อมูลหัวหน้างานได้"}), 500


@auth_bp.route("/api/org/invite", methods=["POST"])
@login_required
def invite_org_member():
    """Org admin invites an existing user into the organization."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่เชิญสมาชิกได้"}), 403
    data = request.get_json(silent=True) or {}
    invite_username = (data.get("username") or "").strip().lower()
    if not invite_username:
        return jsonify({"ok": False, "error": "กรุณาระบุชื่อผู้ใช้ที่ต้องการเชิญ"}), 400
    from routes.shared import validate_invite_role_and_perms
    role, clean_perms, perm_err = validate_invite_role_and_perms(org_id, me, data.get("role") or "member", data.get("permissions"))
    if perm_err:
        return jsonify({"ok": False, "error": perm_err}), 403
    # Check max_users limit for current plan
    active_plan = billing.get_effective_plan(org_id)
    plan_config = billing.get_plan_config(active_plan)
    max_users = plan_config.get("limits", {}).get("max_users", 1)
    current_count = database.get_org_member_count(org_id)
    if max_users != -1 and current_count >= max_users:
        return jsonify({
            "ok": False,
            "error": f"แผน {active_plan.capitalize()} รองรับสูงสุด {max_users} คน กรุณาอัปเกรดแผนเพื่อเพิ่มสมาชิก"
        }), 403
    # Verify target user exists
    if "@" in invite_username:
        user_by_email = database.get_user_by_email(invite_username)
        if user_by_email and user_by_email.get("username"):
            invite_username = user_by_email["username"]

    target_settings = database.get_user_setting(invite_username)
    if not target_settings:
        return jsonify({"ok": False, "error": f"ไม่พบผู้ใช้ '{invite_username}' ในระบบ"}), 404
        
    # Verify target user is not already in another organization
    user_orgs = database.get_user_orgs(invite_username)
    if user_orgs:
        if any(o["id"] == org_id for o in user_orgs):
            return jsonify({"ok": False, "error": f"ผู้ใช้ '{invite_username}' เป็นสมาชิกขององค์กรนี้อยู่แล้ว"}), 400
        return jsonify({"ok": False, "error": f"ไม่สามารถเชิญได้ เนื่องจากผู้ใช้ '{invite_username}' สังกัดองค์กรอื่นอยู่แล้วในระบบ"}), 400
        
    database.add_org_member(org_id, invite_username, role=role, invited_by=me)
    if clean_perms is not None:
        database.apply_org_member_permissions_preset(org_id, invite_username, clean_perms)
    return jsonify({"ok": True, "username": invite_username, "role": role})


def _get_invite_secret() -> str:
    from routes.shared import is_production
    sec = (os.environ.get("FLASK_SECRET_KEY") or os.environ.get("SECRET_KEY", "")).strip()
    if not sec or sec == "orgchat-default-secret-change-me":
        if is_production():
            raise RuntimeError("CRITICAL: FLASK_SECRET_KEY must be set in production to sign invite tokens")
        try:
            from flask import current_app
            if current_app and current_app.secret_key:
                return str(current_app.secret_key)
        except Exception:
            pass
        return "dev-invite-secret-ephemeral"
    return sec

def _make_invite_token(email: str, org_id: int, timestamp: int = None) -> str:
    """Generate a timed HMAC invite token for email+org pair (valid for 7 days)."""
    import time
    if timestamp is None:
        timestamp = int(time.time())
    secret = _get_invite_secret()
    msg = f"invite:{email.lower()}:{org_id}:{timestamp}"
    sig = hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{timestamp}.{sig}"

def _verify_invite_token(token: str, email: str, org_id: int, max_age_days: int = 7) -> bool:
    import time
    try:
        # P0-2: Disallow untimed legacy token fallback without timestamp
        if not token or "." not in token:
            logger.warning(f"[InviteToken] Token missing timestamp format: {token}")
            return False
        ts_str, sig = token.split(".", 1)
        ts = int(ts_str)
        now = int(time.time())
        if now - ts > max_age_days * 86400 or ts > now + 300:
            logger.warning(f"[InviteToken] Token expired: ts={ts}, now={now}")
            return False
        expected = _make_invite_token(email, org_id, timestamp=ts)
        return hmac.compare_digest(token, expected)
    except Exception as e:
        logger.error(f"[InviteToken] verify error: {e}")
        return False


def send_invitation_email(to_email: str, org_name: str, invited_by: str, org_id: int = None) -> tuple[bool, str]:
    url = os.environ.get("BASE_URL", "https://openchat.sbs").strip()
    if org_id:   # ลิงก์ที่ลงลายเซ็นไว้ พาไปหน้าเข้าร่วมองค์กรได้ทันที
        url += f"/signup?invite={_make_invite_token(to_email, org_id)}&email={urllib.parse.quote(to_email, safe='')}&org_id={org_id}"
    return send_email(to_email, f"{invited_by} เชิญคุณเข้าร่วม {org_name} บน OrgChat", title=f"มาทำงานด้วยกันที่ {org_name}",
                      intro=f"{invited_by} เชิญคุณเข้าร่วมองค์กรบน OrgChat", link=url, link_text="เข้าร่วมองค์กร",
                      note=f"ลิงก์นี้ใช้ได้กับอีเมล {to_email} เท่านั้น")


@auth_bp.route("/api/org/invite-email", methods=["POST"])
@login_required
def invite_email_org_member():
    """Org admin whitelists a Gmail address and marks it as invited."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่เชิญสมาชิกได้"}), 403
        
    data = request.get_json(force=True)
    email = data.get("email", "").strip().lower()
    from routes.shared import validate_invite_role_and_perms
    role, clean_perms, perm_err = validate_invite_role_and_perms(org_id, me, data.get("role", "member"), data.get("permissions"))
    if perm_err:
        return jsonify({"ok": False, "error": perm_err}), 403
        
    import re as _re
    if not email or not _re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        return jsonify({"ok": False, "error": "รูปแบบอีเมลไม่ถูกต้อง (ต้องมีรูปแบบ user@domain.tld)"}), 400
        
    # Check max_users limit for current plan
    active_plan = billing.get_effective_plan(org_id)
    plan_config = billing.get_plan_config(active_plan)
    max_users = plan_config.get("limits", {}).get("max_users", 1)
    current_count = database.get_org_member_count(org_id)
    if max_users != -1 and current_count >= max_users:
        return jsonify({
            "ok": False,
            "error": f"แผน {active_plan.capitalize()} รองรับสูงสุด {max_users} คน กรุณาอัปเกรดแผนเพื่อเพิ่มสมาชิก"
        }), 403
        
    # Add to allowed emails (whitelist) with role & optional pre-configured permissions
    success = database.add_whitelist_email(org_id, email, me, role=role, permissions=clean_perms)
    already_exists = False
    if not success:
        # Check if already whitelisted in this organization
        if database.is_email_allowed(org_id, email):
            already_exists = True
            # Gracefully update the role & permissions to the newly requested values
            try:
                import sqlite3
                perms_json = json.dumps(clean_perms, ensure_ascii=False) if clean_perms is not None else None
                conn = database._get_conn()
                cursor = conn.cursor()
                try:
                    cursor.execute(
                        "UPDATE organization_allowed_emails SET role = ?, permissions_json = ?, added_by = ?, created_at = CURRENT_TIMESTAMP WHERE organization_id = ? AND email = ?",
                        (role, perms_json, me, org_id, email)
                    )
                except sqlite3.OperationalError:
                    cursor.execute(
                        "UPDATE organization_allowed_emails SET role = ?, added_by = ?, created_at = CURRENT_TIMESTAMP WHERE organization_id = ? AND email = ?",
                        (role, me, org_id, email)
                    )
                conn.commit()
                conn.close()
            except Exception as e:
                logger.error(f"Failed to update existing whitelist role: {e}")
        else:
            return jsonify({"ok": False, "error": "เกิดข้อผิดพลาดในการตรวจสอบสถานะ Whitelist ของอีเมลนี้"}), 400
        
    # Automatically ensure whitelist is enabled for this organization
    database.set_whitelist_status(org_id, True)

    # Multi-org convenience: if an account with this email already exists in the system,
    # add them to this organization immediately so it appears right away in their Workspace Switcher!
    try:
        existing_acc = database.get_user_by_email(email)
        if existing_acc and existing_acc.get("username") and database.user_exists(existing_acc["username"]):
            ex_uname = existing_acc["username"]
            if not database.is_org_member(org_id, ex_uname):
                ok_add, _ = database.add_org_member_with_quota(
                    org_id, ex_uname, role=role, invited_by=me, max_users=max_users
                )
                if ok_add:
                    if clean_perms is not None:
                        database.apply_org_member_permissions_preset(org_id, ex_uname, clean_perms)
                    logger.info(f"[InviteEmail] Immediately added existing account '{ex_uname}' ({email}) to org={org_id} as {role}")
    except Exception as _ex_add_err:
        logger.warning(f"[InviteEmail] Immediate multi-org bind skipped for {email}: {_ex_add_err}")
    
    # Get organization name
    org_name = "Default Organization"
    try:
        import sqlite3
        conn = database._get_conn()
        conn.row_factory = sqlite3.Row
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM organizations WHERE id = ?", (org_id,))
            org_row = cursor.fetchone()
            if org_row:
                org_name = org_row["name"]
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"Failed to resolve org name for org_id={org_id}: {e}")
        
    # Send actual email (include org_id so invite link is signed and goes to join page)
    email_sent, email_err = send_invitation_email(email, org_name, me, org_id=org_id)
    
    if email_sent:
        if already_exists:
            message = f"อีเมล {email} ได้รับอนุมัติสิทธิ์อยู่แล้ว! ระบบทำการอัปเดตบทบาทสิทธิ์เป็น {role} และต่ออายุคำเชิญ 7 วัน พร้อมส่งอีเมลเชิญซ้ำให้เรียบร้อยแล้วครับ! 📧✨"
        else:
            message = f"เพิ่ม {email} เข้า Whitelist และส่งอีเมลเชิญไปยัง Gmail ของเขาเรียบร้อยแล้ว! (คำเชิญมีอายุ 7 วัน) 📧✨"
    else:
        if email_err == "smtp_not_configured":
            message = f"เพิ่ม {email} เข้า Whitelist สำเร็จ! 🟢 (คำเชิญมีอายุ 7 วัน หมายเหตุ: ระบบไม่ได้ส่งอีเมลจริงเนื่องจากยังไม่ได้ตั้งค่า SMTP ในไฟล์ .env ของเซิร์ฟเวอร์)"
        else:
            message = f"เพิ่ม {email} เข้า Whitelist สำเร็จ! 🟢 (แต่การส่งอีเมลล้มเหลวเนื่องจาก: {email_err})"
            
    return jsonify({
        "ok": True,
        "email": email,
        "role": role,
        "message": message
    })


@auth_bp.route("/api/org/join-via-invite", methods=["POST"])
@_limiter.limit("10 per minute; 30 per hour")
def join_via_invite():
    """New user creates account and joins an org via a signed invite link."""
    data = request.get_json(force=True)
    invite_token = data.get("token", "").strip()
    invited_email = data.get("email", "").strip().lower()
    try:
        org_id = int(data.get("org_id", 0))
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "ลิงก์เชิญไม่ถูกต้อง"}), 400

    # Validate signed token (max 7 days)
    if not invite_token or not invited_email or not org_id:
        return jsonify({"ok": False, "error": "ลิงก์เชิญไม่ครบถ้วน"}), 400
    if not _verify_invite_token(invite_token, invited_email, org_id, max_age_days=7):
        return jsonify({"ok": False, "error": "ลิงก์คำเชิญไม่ถูกต้องหรือหมดอายุแล้ว (คำเชิญมีอายุ 7 วัน) กรุณาขอคำเชิญใหม่จากผู้ดูแล"}), 400

    # Email must still be whitelisted and not expired (> 7 days)
    if not database.is_email_allowed(org_id, invited_email, max_age_days=7):
        return jsonify({"ok": False, "error": "คำเชิญสำหรับอีเมลนี้หมดอายุแล้ว (เกิน 7 วัน) หรือถูกยกเลิก กรุณาขอคำเชิญใหม่จากผู้ดูแล"}), 403

    # Get role & pre-configured permissions from whitelist record
    whitelist = database.get_whitelist_emails(org_id)
    role = "member"
    invited_by = "system"
    invited_perms = None
    for w in whitelist:
        if w.get("email", "").lower() == invited_email:
            role = w.get("role", "member")
            invited_by = w.get("added_by", "system")
            invited_perms = w.get("permissions")
            break

    # Validate new account fields
    username = data.get("username", "").strip().lower()
    password = data.get("password", "")
    confirm_password = data.get("confirm_password", "")
    display_name = data.get("display_name", "").strip()
    _RESERVED = frozenset({"admin","root","system","support","api","null","undefined","test","guest","owner","superadmin","staff","bot","service","help","info","mail","billing","account","security"})

    if not username or not password:
        return jsonify({"ok": False, "error": "กรุณากรอก username และรหัสผ่าน"}), 400
    if not re.match(r'^[a-z0-9_]{3,30}$', username):
        return jsonify({"ok": False, "error": "username ใช้ได้เฉพาะ a-z, 0-9, _ และต้องมี 3-30 ตัวอักษร"}), 400
    if username in _RESERVED:
        return jsonify({"ok": False, "error": f"ชื่อผู้ใช้ '{username}' ไม่สามารถใช้งานได้"}), 400
    if len(password) < 8:
        return jsonify({"ok": False, "error": "รหัสผ่านต้องมีอย่างน้อย 8 ตัวอักษร"}), 400
    if password != confirm_password:
        return jsonify({"ok": False, "error": "รหัสผ่านไม่ตรงกัน"}), 400

    # Check plan quota
    active_plan = billing.get_effective_plan(org_id)
    plan_config = billing.get_plan_config(active_plan)
    max_users = plan_config.get("limits", {}).get("max_users", 1)
    current_count = database.get_org_member_count(org_id)
    if max_users != -1 and current_count >= max_users:
        return jsonify({"ok": False, "error": f"องค์กรนี้มีสมาชิกเต็มโควต้า ({max_users} คน) แล้ว กรุณาติดต่อผู้ดูแลองค์กร"}), 403

    # Create user + join org (no new org created)
    try:
        database.signup_create_user_and_join_org(
            username=username,
            password=password,
            display_name=display_name or username.capitalize(),
            org_id=org_id,
            role=role,
            email=invited_email,
            invited_by=invited_by,
        )
    except ValueError as e:
        if "username_exists" in str(e):
            return jsonify({"ok": False, "error": "ชื่อผู้ใช้นี้มีอยู่ในระบบแล้ว"}), 400
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        logger.error(f"[JoinInvite] create user failed for '{username}' org={org_id}: {e}")
        return jsonify({"ok": False, "error": "ไม่สามารถสร้างบัญชีได้ กรุณาลองใหม่"}), 500

    # Apply pre-configured invite permissions (if any) from organization_allowed_emails
    if invited_perms:
        try:
            database.apply_org_member_permissions_preset(org_id, username, invited_perms)
        except Exception as _pe_inv:
            logger.warning(f"[JoinInvite] apply_org_member_permissions_preset failed for '{username}': {_pe_inv}")

    # Auto-login
    session.clear()
    session.permanent = True
    session["user"] = username
    session["role"] = "user"
    session["org_id"] = org_id
    session["org_role"] = role
    session["session_version"] = database.get_user_session_version(username)
    _stamp_session_ua()
    _log_auth_audit(username, "USER_JOIN_EMAIL_INVITE", f"Joined org {org_id} via email invite ({invited_email}, role={role})", org_id=org_id)
    # Automatically link LINE account if line_token is provided from LINE Magic Link
    line_token = data.get("line_token")
    if line_token:
        link_data = database.line_link_get(line_token)
        if link_data and time.time() <= link_data.get("expires_at", 0):
            line_user_id = link_data["line_user_id"]
            database.link_line_user(username, line_user_id)
            database.line_link_delete(line_token)
            logger.info(f"[JoinInvite] Automatically linked LINE user {line_user_id} to member {username}")
            try:
                _tok = billing._get_line_token()
                welcome_msg = (
                    f"🎉 ยินดีต้อนรับค่ะคุณ {display_name or username}!\n\n"
                    f"เชื่อมต่อบัญชี OrgChat AI และเข้าร่วมองค์กรสำเร็จแล้วค่ะ ✨"
                )
                import requests as _req
                _req.post(
                    "https://api.line.me/v2/bot/message/push",
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {_tok}"},
                    json={"to": line_user_id, "messages": [{"type": "text", "text": welcome_msg}]},
                    timeout=5,
                )
            except Exception as _pe:
                logger.warning(f"[JoinInvite] Welcome push failed: {_pe}")

    logger.info(f"[JoinInvite] '{username}' joined org={org_id} as {role} via email invite")
    return jsonify({"ok": True, "user": username, "org_id": org_id})


@auth_bp.route("/api/org/members/<username>/permissions", methods=["PUT"])
@login_required
def update_org_member_permissions(username):
    """Org admin updates feature permissions and profile settings for a member."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่แก้ไขสิทธิ์ได้"}), 403
    if not database.is_org_member(org_id, username):
        return jsonify({"ok": False, "error": "ไม่พบสมาชิกคนนี้ในองค์กร"}), 404

    is_owner = database.is_org_owner(org_id, me) or is_platform_superadmin(me)
    is_target_admin = database.is_org_admin(org_id, username)

    # 🛡️ Safety Rule 1: Admin cannot edit their own permissions/privileges (prevents self-promotion)
    if username.lower() == me.lower() and not is_owner:
        return jsonify({"ok": False, "error": "ไม่สามารถปรับเปลี่ยนหรือเปิดสิทธิ์ฟังก์ชันให้กับตนเองได้ค่ะ ต้องให้ Admin ท่านอื่นหรือ Admin ใหญ่เป็นผู้กำหนด"}), 403

    # 🛡️ Safety Rule 2: Only Owner can modify permissions of other Admins
    if is_target_admin and username.lower() != me.lower() and not is_owner:
        return jsonify({"ok": False, "error": "เฉพาะ Admin ใหญ่ (Owner) เท่านั้นที่มีสิทธิ์แก้ไขการตั้งค่าของ Admin ท่านอื่นค่ะ"}), 403

    data = request.get_json(force=True)
    
    update_kwargs = {}
    from db.sanitize import clean_label
    if "display_name" in data:
        update_kwargs["display_name"] = clean_label(data["display_name"], 60)
    if "department" in data:
        update_kwargs["department"] = clean_label(data["department"], 60)
    if "position" in data:
        update_kwargs["position"] = clean_label(data["position"], 60)
    # is_active in org_member_settings disables user ONLY inside THIS org (never disables other orgs)
    if "is_active" in data:
        update_kwargs["is_active"] = bool(data["is_active"])
    if "can_view_kb" in data:
        update_kwargs["can_view_kb"] = bool(data["can_view_kb"])
    if "can_edit_kb" in data:
        update_kwargs["can_edit_kb"] = bool(data["can_edit_kb"])
    if "can_delete_kb" in data:
        update_kwargs["can_delete_kb"] = bool(data["can_delete_kb"])
    if "can_view_financial" in data:
        update_kwargs["can_view_financial"] = bool(data["can_view_financial"])
    if "can_manage_leave" in data:
        update_kwargs["can_manage_leave"] = bool(data["can_manage_leave"])
    if "can_view_leave_calendar" in data:
        update_kwargs["can_view_leave_calendar"] = bool(data["can_view_leave_calendar"])
    if "can_manage_attendance" in data:
        update_kwargs["can_manage_attendance"] = bool(data["can_manage_attendance"])
    if "can_use_ai" in data:
        update_kwargs["can_use_ai"] = bool(data["can_use_ai"])
    if "can_claim_expense" in data:
        update_kwargs["can_claim_expense"] = bool(data["can_claim_expense"])
    if "can_broadcast_line" in data:
        update_kwargs["can_broadcast_line"] = bool(data["can_broadcast_line"])
    if "can_manage_peak" in data:
        update_kwargs["can_manage_peak"] = bool(data["can_manage_peak"])
    if "can_issue_salary_cert" in data:
        update_kwargs["can_issue_salary_cert"] = bool(data["can_issue_salary_cert"])
    if "can_manage_sales" in data:
        update_kwargs["can_manage_sales"] = bool(data["can_manage_sales"])
    if "notes" in data:
        update_kwargs["notes"] = data["notes"]

    # 🛡️ Safety Rule 3: Non-owner Admin cannot grant permissions they do not hold themselves
    if not is_owner:
        from routes.shared import has_org_permission
        for _pk in database.ORG_FEATURE_PERMISSIONS:
            if update_kwargs.get(_pk) and not has_org_permission(org_id, me, _pk):
                return jsonify({"ok": False, "error": f"คุณไม่มีสิทธิ์ '{_pk}' จึงไม่สามารถมอบสิทธิ์นี้ให้ผู้อื่นได้"}), 403

    # 🛡️ Enforce KB permission hierarchy (view >= edit >= delete)
    update_kwargs = database.normalize_kb_permissions(update_kwargs)

    # 🛡️ Owner always keeps all 9 feature permissions enabled
    if database.is_org_owner(org_id, username):
        for _pk in database.ORG_FEATURE_PERMISSIONS:
            if _pk in update_kwargs:
                update_kwargs[_pk] = True

    database.admin_update_user(username, org_id=org_id, **update_kwargs)
    from routes.shared import notify_user_permissions_updated
    notify_user_permissions_updated(username, org_id, reason="permissions_updated")
    database.log_event(f"Permissions updated for {username} by {me}", user=me, org_id=org_id)
    return jsonify({"ok": True})


@auth_bp.route("/api/org/quota", methods=["GET"])
@login_required
def get_org_quota_route():
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    quota = database.get_org_quota_info(org_id)
    return jsonify(quota)


@auth_bp.route("/api/org/members/export-csv", methods=["GET"])
@login_required
def export_org_members_csv():
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่ส่งออกรายชื่อได้"}), 403
    
    import io, csv
    members = database.get_org_members(org_id)
    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow([
        "ชื่อผู้ใช้ (Username)",
        "ชื่อที่แสดง (Display Name)",
        "อีเมล (Email)",
        "บทบาท (Role)",
        "สถานะเจ้าของ (Is Owner)",
        "แผนก (Department)",
        "ตำแหน่ง (Position)",
        "หัวหน้างานตรง (Direct Manager)",
        "วันที่เข้าร่วม (Joined At)",
        "สิทธิ์ดูการเงิน",
        "สิทธิ์อนุมัติใบลา",
        "สิทธิ์ดูคลังความรู้",
        "สิทธิ์แก้ไขคลังความรู้",
        "สิทธิ์บรอดแคสต์ LINE",
        "สิทธิ์จัดการ PEAK",
        "สถานะบัญชี"
    ])
    for m in members:
        role_th = "Admin" if m.get("role") == "admin" else "Member"
        if m.get("is_owner"):
            role_th = "Owner (Admin ใหญ่)"
        writer.writerow([
            m.get("username", ""),
            m.get("display_name", ""),
            m.get("email", ""),
            role_th,
            "ใช่" if m.get("is_owner") else "ไม่ใช่",
            m.get("department", ""),
            m.get("position", ""),
            m.get("manager_username", ""),
            m.get("joined_at", ""),
            "มีสิทธิ์" if m.get("can_view_financial") else "ไม่มี",
            "มีสิทธิ์" if m.get("can_manage_leave") else "ไม่มี",
            "มีสิทธิ์" if m.get("can_view_kb") else "ไม่มี",
            "มีสิทธิ์" if m.get("can_edit_kb") else "ไม่มี",
            "มีสิทธิ์" if m.get("can_broadcast_line") else "ไม่มี",
            "มีสิทธิ์" if m.get("can_manage_peak") else "ไม่มี",
            "เปิดใช้งาน" if m.get("is_active") else "ปิดใช้งาน"
        ])
    
    csv_bytes = output.getvalue().encode('utf-8-sig')
    return Response(
        csv_bytes,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=org_{org_id}_members.csv"}
    )


@auth_bp.route("/api/org/transfer-ownership", methods=["POST"])
@login_required
def transfer_org_ownership_route():
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_owner(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Owner ปัจจุบันเท่านั้นที่สามารถโอนสิทธิ์ความเป็นเจ้าของได้"}), 403
    
    data = request.get_json(force=True)
    new_owner = (data.get("new_owner") or "").strip()
    if not new_owner:
        return jsonify({"ok": False, "error": "กรุณาระบุชื่อผู้ใช้ที่จะรับโอนความเป็นเจ้าของ"}), 400
    
    success, msg = database.transfer_org_ownership(org_id, me, new_owner)
    if success:
        database.log_audit_event(
            org_id=org_id,
            username=me,
            action="ORG_OWNERSHIP_TRANSFERRED",
            details=f"Owner role transferred from {me} to {new_owner}",
            ip_address=get_client_ip()
        )
        from routes.shared import notify_user_permissions_updated
        notify_user_permissions_updated([me, new_owner], org_id, reason="ownership_transferred")
        return jsonify({"ok": True, "message": msg, "new_owner": new_owner})
    return jsonify({"ok": False, "error": msg}), 400


@auth_bp.route("/api/org/invite-token", methods=["POST"])
@login_required
def create_org_invite_token_route():
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่สร้างลิงก์เชิญได้"}), 403
    
    data = request.get_json(force=True) or {}
    from routes.shared import validate_invite_role_and_perms
    role, clean_perms, perm_err = validate_invite_role_and_perms(org_id, me, data.get("role", "member"), data.get("permissions"))
    if perm_err:
        return jsonify({"ok": False, "error": perm_err}), 403
    department = (data.get("department") or "").strip()
    try:
        expires_days = max(1, min(365, int(data.get("expires_days", 7))))
    except (TypeError, ValueError):
        expires_days = 7
    try:
        max_uses = max(0, min(500, int(data.get("max_uses", 0) or 0)))
    except (TypeError, ValueError):
        max_uses = 0

    token = database.create_org_invite_token(
        org_id, me, role=role, department=department,
        expires_days=expires_days, max_uses=max_uses, permissions=clean_perms,
    )
    base_url = request.host_url.rstrip('/')
    invite_url = f"{base_url}/join-org?code={token}"
    return jsonify({
        "ok": True,
        "token": token,
        "invite_url": invite_url,
        "expires_days": expires_days,
        "max_uses": max_uses,
        "permissions": clean_perms,
    })


@auth_bp.route("/join-org", methods=["GET"])
def join_org_page():
    code = request.args.get("code", "").strip()
    me = session.get("user")
    google_client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
    
    if not code:
        return render_template(
            "join_org.html",
            valid=False,
            error="ไม่พบรหัสเชิญในลิงก์ที่ระบุ กรุณาตรวจสอบลิงก์อีกครั้งค่ะ",
            error_message="ไม่พบรหัสเชิญในลิงก์ที่ระบุ กรุณาตรวจสอบลิงก์อีกครั้งค่ะ",
            google_client_id=google_client_id
        )
        
    info = database.get_org_invite_token_info(code, include_exhausted=True)
    if not info or info.get("is_expired") or info.get("is_used_up"):
        err_msg = (
            "ลิงก์เชิญนี้ถูกใช้งานครบตามจำนวนที่กำหนดแล้ว กรุณาขอลิงก์ใหม่จากผู้ดูแลองค์กร"
            if (info and info.get("is_used_up"))
            else "ลิงก์เชิญหรือ QR Code นี้ไม่ถูกต้อง หรือหมดอายุการใช้งานแล้ว"
        )
        return render_template(
            "join_org.html",
            valid=False,
            error=err_msg,
            error_message=err_msg,
            google_client_id=google_client_id
        )
        
    session["pending_invite_code"] = code
    org_id = info["org_id"]
    is_member = False
    if me:
        is_member = database.is_org_member(org_id, me)
        
    inviter_user = info.get("created_by", "")
    inviter_profile = database.get_user_profile(inviter_user) if inviter_user else {}
    inviter_display = inviter_profile.get("display_name") or inviter_user
    
    from routes.shared import get_or_create_csrf_token
    csrf_token = get_or_create_csrf_token()

    return render_template(
        "join_org.html",
        valid=True,
        invite=info,
        current_user=me,
        is_member=is_member,
        inviter_display=inviter_display,
        google_client_id=google_client_id,
        csrf_token=csrf_token
    )


@auth_bp.route("/api/org/invite-token/info", methods=["GET"])
def get_invite_token_info_route():
    code = request.args.get("code", "").strip()
    if not code:
        return jsonify({"ok": False, "error": "กรุณาระบุรหัสเชิญ"}), 400
    info = database.get_org_invite_token_info(code)
    if not info:
        return jsonify({"ok": False, "error": "ลิงก์เชิญนี้ไม่ถูกต้องหรือหมดอายุแล้ว"}), 404
    return jsonify({"ok": True, "invite": info})


@auth_bp.route("/api/org/join-by-token", methods=["POST"])
@login_required
def join_org_by_token_route():
    me = session.get("user")
    data = request.get_json(force=True) or {}
    code = data.get("code", "").strip()
    if not code:
        return jsonify({"ok": False, "error": "กรุณาระบุรหัสเชิญ"}), 400
    info = database.get_org_invite_token_info(code, include_exhausted=True)
    if not info:
        return jsonify({"ok": False, "error": "ลิงก์เชิญนี้ไม่ถูกต้องหรือหมดอายุแล้ว"}), 404
    
    org_id = info["org_id"]
    if database.is_org_member(org_id, me):
        session["org_id"] = org_id
        session["org_role"] = "admin" if database.is_org_admin(org_id, me) else "member"
        session.pop("pending_invite_code", None)
        return jsonify({"ok": True, "message": "คุณเป็นสมาชิกขององค์กรนี้อยู่แล้ว", "org_id": org_id})

    if info.get("is_expired"):
        return jsonify({"ok": False, "error": "ลิงก์เชิญนี้หมดอายุแล้ว"}), 410
    if info.get("is_used_up"):
        return jsonify({"ok": False, "error": "ลิงก์เชิญนี้ถูกใช้งานครบตามจำนวนที่กำหนดแล้ว"}), 410
    
    active_plan = billing.get_effective_plan(org_id)
    plan_config = billing.get_plan_config(active_plan)
    max_users = plan_config.get("limits", {}).get("max_users", 1)
    current_count = database.get_org_member_count(org_id)
    if max_users != -1 and current_count >= max_users:
        return jsonify({
            "ok": False,
            "error": f"องค์กรนี้มีสมาชิกครบตามโควต้า ({max_users} คน) แล้ว"
        }), 403

    # Atomic consumption of invite link slot (prevents race condition when max_uses > 0)
    if not database.consume_org_invite_token(code):
        return jsonify({"ok": False, "error": "ลิงก์เชิญนี้ถูกใช้งานครบตามจำนวนที่กำหนดแล้วหรือหมดอายุ"}), 410
        
    role = "admin" if info.get("role") == "admin" else "member"
    dept = info.get("department", "")
    database.add_org_member(org_id, me, role=role, invited_by=info.get("created_by", "link"), department=dept or None)
    if info.get("permissions"):
        database.apply_org_member_permissions_preset(org_id, me, info["permissions"])
    if dept:
        database.admin_update_user(me, department=dept, org_id=org_id)
    
    database.log_audit_event(
        me,
        "ORG_MEMBER_JOINED_VIA_TOKEN",
        f"Joined org {org_id} ({info.get('org_name', '')}) via token {code} (Role: {role}, Dept: {dept})",
        get_client_ip(),
        org_id,
    )
    _notify_org_admins_member_joined(org_id, me, role=role, dept=dept, via_label="ลิงก์เชิญ / QR")
    
    # role ในคำเชิญคือสิทธิ์ในองค์กร ห้ามใส่ session["role"] เพราะนั่นคือสิทธิ์ผู้ดูแลทั้งระบบ
    session["org_id"] = org_id
    session["org_role"] = role
    session.pop("pending_invite_code", None)
    return jsonify({"ok": True, "message": f"เข้าร่วมองค์กร {info['org_name']} สำเร็จแล้ว", "org_id": org_id})



@auth_bp.route("/api/org/members/<username>/reset-password", methods=["POST"])
@login_required
def org_member_reset_password(username):
    """Org admin resets a member's password."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่รีเซ็ตรหัสผ่านได้"}), 403
    if not database.is_org_member(org_id, username):
        return jsonify({"ok": False, "error": "ไม่พบสมาชิกคนนี้ในองค์กร"}), 404

    # 🛡️ Safety Rule: Non-owner Admin cannot reset Owner's or another Admin's password
    from routes.shared import is_superadmin_user
    if not (database.is_org_owner(org_id, me) or is_superadmin_user(me)):
        if database.is_org_owner(org_id, username) or database.is_org_admin(org_id, username):
            return jsonify({"ok": False, "error": "เฉพาะเจ้าขององค์กร (Owner) เท่านั้นที่รีเซ็ตรหัสผ่านของเจ้าของหรือผู้ดูแลท่านอื่นได้"}), 403

    # 🛡️ Multi-org safety: do not let one org admin overwrite shared password of a user who belongs to other orgs
    target_orgs = database.get_user_orgs(username) or []
    if len(target_orgs) > 1 and not is_superadmin_user(me):
        return jsonify({
            "ok": False,
            "error": "สมาชิกคนนี้สังกัดหลายองค์กร เพื่อความปลอดภัยไม่สามารถรีเซ็ตรหัสผ่านกลางจากองค์กรเดียวได้ กรุณาให้ผู้ใช้กด 'ลืมรหัสผ่าน' ทางอีเมลแทนค่ะ"
        }), 403
    
    data = request.get_json(force=True)
    password = data.get("password")
    if not password:
        return jsonify({"ok": False, "error": "กรุณากรอกรหัสผ่านใหม่"}), 400
    pol_ok, pol_err = org_security.check_password_policy(username, password)
    if not pol_ok:
        return jsonify({"ok": False, "error": pol_err}), 400
        
    database.admin_reset_user_password(username, password)
    database.log_event(f"Org admin reset password for member: {username}", user=me, org_id=org_id)
    return jsonify({"ok": True})


@auth_bp.route("/api/org/members/<username>", methods=["DELETE"])
@login_required
def remove_org_member(username):
    """Org admin removes a member from the organization and completely purges their account."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่ลบสมาชิกได้"}), 403
    if username.lower() == me.lower():
        return jsonify({"ok": False, "error": "ไม่สามารถลบตัวเองออกจากองค์กรได้"}), 400
    
    # Security check: Ensure user is a member of the admin's organization
    if not database.is_org_member(org_id, username):
        return jsonify({"ok": False, "error": "ไม่พบสมาชิกคนนี้ในองค์กร"}), 404

    is_owner = database.is_org_owner(org_id, me) or is_platform_superadmin(me)
    is_target_admin = database.is_org_admin(org_id, username)
    is_target_owner = database.is_org_owner(org_id, username)

    # 🛡️ Safety Rule: Nobody can delete the Owner
    if is_target_owner:
        return jsonify({"ok": False, "error": "ไม่สามารถลบ Admin ใหญ่ (Owner) ออกจากองค์กรได้ค่ะ"}), 403

    # 🛡️ Safety Rule: Only Owner can delete another Admin
    if is_target_admin and not is_owner:
        return jsonify({"ok": False, "error": "เฉพาะ Admin ใหญ่ (Owner) เท่านั้นที่มีสิทธิ์ลบผู้ดูแลระบบ (Admin) ออกจากองค์กรค่ะ"}), 403

    from routes.shared import is_superadmin_user
    remaining_other_orgs = [o for o in (database.get_user_orgs(username) or []) if o["id"] != org_id]
    can_global_purge = is_superadmin_user(me) and len(remaining_other_orgs) == 0

    if can_global_purge:
        # Superadmin removing a user who belongs ONLY to this org: purge completely
        if not database.admin_delete_user_complete(username):
            return jsonify({"ok": False, "error": "ไม่สามารถลบสมาชิกคนนี้ได้"}), 500
        database.log_event(f"Superadmin purged single-org account: {username}", user=me, org_id=org_id)
    else:
        # Multi-org safe: remove ONLY from this org (preserves account & data in other orgs!)
        database.remove_org_member(org_id, username)
        database.log_event(f"Removed {username} from org {org_id} (account preserved)", user=me, org_id=org_id)

    return jsonify({"ok": True, "username": username, "purged": can_global_purge})


@auth_bp.route("/api/org/profile", methods=["GET"])
@login_required
def get_org_profile_api():
    """Retrieve the business profile details for the current organization."""
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
        
    profile = database.get_org_profile(org_id)
    if not profile:
        profile = {}
    return jsonify({"ok": True, "profile": profile})


@auth_bp.route("/api/org/profile", methods=["POST"])
@login_required
def update_org_profile_api():
    """Update the business profile details for the current organization."""
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not database.is_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่สามารถแก้ไขข้อมูลธุรกิจได้"}), 403
        
    data = request.get_json() or {}
    # Validation: some fields are required according to screenshots: ประเภทธุรกิจ, สถานะการจด VAT, ประเภทสาขา, ชื่อธุรกิจภาษาไทย, เบอร์โทรติดต่อ
    required_fields = ["business_type", "vat_status", "branch_type", "business_name_th", "phone"]
    for f in required_fields:
        if not data.get(f):
            return jsonify({"ok": False, "error": "กรุณากรอกข้อมูลในช่องที่จำเป็น (*) ให้ครบถ้วน"}), 400
            
    # Sanitize logo_url and signature_url to prevent stored DOM XSS
    def _clean_img_url(u):
        s = str(u or "").strip()
        if not s:
            return ""
        low = s.lower()
        if low.startswith("//") or low.startswith("javascript:") or low.startswith("data:image/svg"):
            return ""
        if any(ch in s for ch in ('"', "'", "<", ">")):
            return ""
        if (s.startswith("/") and not s.startswith("//")) or low.startswith(("https://", "http://", "data:image/png;", "data:image/jpeg;", "data:image/webp;")):
            return s
        return ""
    for _img_k in ("logo_url", "signature_url"):
        if _img_k in data:
            data[_img_k] = _clean_img_url(data.get(_img_k))

    if database.update_org_profile(org_id, data):
        database.log_event(f"Updated business profile for org_id: {org_id}", user=me, org_id=org_id)
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "ไม่สามารถบันทึกข้อมูลธุรกิจได้ กรุณาลองใหม่"}), 500


@auth_bp.route("/api/org/logs", methods=["GET"])
@login_required
def get_org_logs_api():
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not is_effective_org_admin(org_id, session.get("user")):
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรเท่านั้นที่ดูกิจกรรมองค์กรได้"}), 403
    logs = database.get_events(limit=100, org_id=org_id)
    return jsonify({"ok": True, "logs": logs})


@auth_bp.route("/api/org/announcements", methods=["GET", "POST"])
@login_required
def org_announcements_api():
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    
    if request.method == "POST":
        me = session.get("user")
        if not is_effective_org_admin(org_id, me):
            return jsonify({"ok": False, "error": "เฉพาะ Admin เท่านั้นที่สามารถสร้างประกาศได้"}), 403
        data = request.get_json() or {}
        title = data.get("title", "").strip()
        content = data.get("content", "").strip()
        priority = data.get("priority", "normal")
        if not title or not content:
            return jsonify({"ok": False, "error": "กรุณาระบุหัวข้อและเนื้อหาประกาศ"}), 400
        if data.get("send_line"):
            from routes.shared import has_org_permission
            if not has_org_permission(org_id, me, "can_broadcast_line"):
                return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ส่งประกาศเข้ากลุ่ม LINE"}), 403
        ann_id = database.create_org_announcement(org_id, title, content, priority, me)
        database.log_event(f"Created org announcement: {title}", user=me, org_id=org_id)
        try:
            import notification_db
            notification_db.notify_org_members_except(org_id, me, 'broadcast', f"📢 ประกาศองค์กร: {title}", content, '#home')
        except Exception as e:
            logger.error(f"⚠️ Failed to send in-app announcement notification: {e}")

        line_sent = False
        if data.get("send_line"):
            try:
                from routes.chat import push_to_org_line_groups
                push_to_org_line_groups(org_id, f"📢 ประกาศองค์กร: {title}\n\n{content}")
                line_sent = True
            except Exception as e:
                logger.warning(f"⚠️ Failed to push org announcement to LINE groups (org={org_id}): {e}")

        return jsonify({"ok": True, "id": ann_id, "line_sent": line_sent})
    else:
        announcements = database.get_org_announcements(org_id)
        return jsonify({"ok": True, "announcements": announcements})


@auth_bp.route("/api/org/announcements/<int:aid>", methods=["DELETE"])
@login_required
def delete_org_announcement_api(aid):
    org_id = get_current_org_id()
    me = session.get("user")
    if not is_effective_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin เท่านั้นที่สามารถลบประกาศได้"}), 403
    database.delete_org_announcement(aid, org_id)
    database.log_event(f"Deleted org announcement ID: {aid}", user=me, org_id=org_id)
    return jsonify({"ok": True})



@auth_bp.route("/api/profile", methods=["GET"])
@login_required
def get_my_profile():
    username = session.get("user")
    profile = database.get_user_profile(username)
    if profile:
        org_id = get_current_org_id()
        active_plan = billing.get_effective_plan(org_id)
        plan_config = billing.get_plan_config(active_plan)
        plan_name = plan_config.get("name_th", plan_config.get("name", "Free"))
        
        org_name = "Default Organization"
        try:
            conn = database._get_conn()
            conn.row_factory = sqlite3.Row
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT name FROM organizations WHERE id = ?", (org_id,))
                org_row = cursor.fetchone()
                if org_row:
                    org_name = org_row["name"]
            finally:
                conn.close()
        except Exception:
            pass
            
        profile["active_plan"] = active_plan
        profile["plan_name"] = plan_name
        profile["org_name"] = org_name
        profile["org_role"] = session.get("org_role", "member")
        
        # Dynamic database verification to guarantee correct role
        if org_id:
            is_admin_check = database.is_org_admin(org_id, username)
            profile["org_role"] = "admin" if is_admin_check else "member"
            
        settings = database.get_user_setting(username)
        profile["role"] = settings.get("role", "user")
        from routes.shared import is_superadmin_user
        profile["is_superadmin"] = bool(is_superadmin_user(username))
        
    return jsonify({"ok": True, "profile": profile})


@auth_bp.route("/api/profile/update", methods=["POST"])
@login_required
def update_my_profile():
    username = session.get("user")
    
    # Handle multipart form (avatar file upload) or JSON
    display_name = None
    avatar_url = None
    background_url = None
    department = None

    if request.content_type and 'multipart/form-data' in request.content_type:
        display_name = request.form.get("display_name")
        background_url = request.form.get("background_url")
        department = request.form.get("department")

        # Handle avatar file upload
        avatar_file = request.files.get("avatar")
        if avatar_file and avatar_file.filename:
            ext = Path(avatar_file.filename).suffix.lower()
            if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                return jsonify({"ok": False, "error": "รองรับเฉพาะไฟล์รูป (.jpg, .png, .webp, .gif)"}), 400
            from routes.shared import validate_uploaded_file
            is_valid, err_msg = validate_uploaded_file(avatar_file, avatar_file.filename)
            if not is_valid:
                return jsonify({"ok": False, "error": f"ไฟล์รูปประจำตัวไม่ปลอดภัย: {err_msg}"}), 400
            avatar_filename = f"avatar_{username}_{int(time.time())}{ext}"
            upload_dir = Path("uploads") / "profiles"
            upload_dir.mkdir(parents=True, exist_ok=True)
            avatar_file.save(str(upload_dir / avatar_filename))
            avatar_url = f"/uploads/profiles/{avatar_filename}"
    else:
        data = request.get_json(force=True)
        display_name = data.get("display_name")
        avatar_url = data.get("avatar_url")
        background_url = data.get("background_url")
        department = data.get("department")

    database.update_user_profile(username, display_name=display_name, avatar_url=avatar_url, background_url=background_url, department=department)
    profile = database.get_user_profile(username)
    from routes.shared import is_superadmin_user
    user_settings = database.get_user_setting(username) or {}
    is_sa = bool(is_superadmin_user(username) or user_settings.get("role") == "superadmin")
    org_id = get_current_org_id()
    active_plan = billing.get_effective_plan(org_id)
    plan_config = billing.get_plan_config(active_plan)
    plan_name = plan_config.get("name_th", plan_config.get("name", "Free"))
    profile["role"] = user_settings.get("role")
    profile["is_superadmin"] = is_sa
    profile["active_plan"] = active_plan
    profile["plan_name"] = plan_name
    database.log_event(f"Profile updated by {username}", user=username, org_id=get_current_org_id())
    return jsonify({"ok": True, "profile": profile})


@auth_bp.route("/api/profile/ui-prefs", methods=["GET", "POST"])
@login_required
def profile_ui_prefs():
    """Retrieve or update user-specific UI preferences (font, font size, accent color)."""
    username = session.get("user")
    if request.method == "GET":
        prefs = database.get_user_ui_prefs(username)
        return jsonify({"ok": True, "ui_prefs": prefs})

    data = request.get_json(silent=True) or {}
    font = data.get("font")
    size = data.get("size")
    accent = data.get("accent")

    ok, err = database.set_user_ui_prefs(username, font=font, size=size, accent=accent)
    if not ok:
        return jsonify({"ok": False, "error": err}), 400

    prefs = database.get_user_ui_prefs(username)
    return jsonify({"ok": True, "ui_prefs": prefs})



@auth_bp.route("/api/user/my-settings", methods=["GET"])
@login_required
def get_my_settings():
    """Return current user's settings (role, permissions, notes) — read for self."""
    username = session.get("user")
    settings = database.get_user_setting(username) or {}
    profile = database.get_user_profile(username) or {}
    
    google_email = ""
    try:
        gt = database.get_google_token(username)
        if gt and gt.get("google_email"):
            google_email = gt["google_email"]
        elif settings.get("email"):
            google_email = settings["email"]
    except Exception:
        google_email = settings.get("email") or ""

    return jsonify({
        "ok": True,
        "username": username,
        "display_name": profile.get("display_name") or username,
        "avatar_url": profile.get("avatar_url") or "",
        "department": profile.get("department") or "",
        "position": profile.get("position") or "",
        "role": settings.get("role", "user"),
        "is_active": bool(settings.get("is_active", 1)),
        "notes": settings.get("notes") or "",
        "can_view_kb": bool(settings.get("can_view_kb")),
        "can_edit_kb": bool(settings.get("can_edit_kb")),
        "can_delete_kb": bool(settings.get("can_delete_kb")),
        "can_view_financial": bool(settings.get("can_view_financial")),
        "can_manage_leave": bool(settings.get("can_manage_leave")),
        "can_view_leave_calendar": bool(settings.get("can_view_leave_calendar")),
        "can_manage_attendance": bool(settings.get("can_manage_attendance")),
        "can_broadcast_line": bool(settings.get("can_broadcast_line")),
        "can_manage_peak": bool(settings.get("can_manage_peak")),
        "can_issue_salary_cert": bool(settings.get("can_issue_salary_cert")),
        "can_manage_sales": bool(settings.get("can_manage_sales")),
        "can_use_ai": bool(settings.get("can_use_ai", True)),
        "can_claim_expense": bool(settings.get("can_claim_expense", True)),
        "line_user_id": profile.get("line_user_id") or "",
        "line_login_id": profile.get("line_login_id") or "",
        "google_email": google_email,
    })


@auth_bp.route("/api/user/bind-google", methods=["POST"])
@login_required
def user_bind_google_route():
    """Bind Google account to currently logged in user using ID Token."""
    username = session.get("user")
    data = request.get_json(force=True) or {}
    token = (data.get("credential") or "").strip()
    
    if not token:
        return jsonify({"ok": False, "error": "ไม่พบข้อมูลยืนยันตัวตนจาก Google ค่ะ"}), 400
        
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
    if not client_id or not GOOGLE_AUTH_AVAILABLE:
        return jsonify({"ok": False, "error": "Google Auth ยังไม่ได้เปิดใช้งาน กรุณาติดต่อผู้ดูแลระบบ"}), 503
        
    try:
        idinfo = id_token.verify_oauth2_token(
            token, 
            google_requests.Request(), 
            client_id, 
            clock_skew_in_seconds=60
        )
        email = idinfo.get("email")
        if not email:
            return jsonify({"ok": False, "error": "ไม่พบอีเมลในโปรไฟล์ Google ค่ะ"}), 400
            
        # ตรวจสอบว่ามีผู้ใช้อื่นผูกอีเมลนี้ไปแล้วหรือไม่
        existing = database.get_user_by_email(email)
        if existing and existing.get("username") and existing["username"].lower() != username.lower():
            return jsonify({"ok": False, "error": f"อีเมล {email} ถูกผูกไว้กับบัญชี '{existing['username']}' แล้วค่ะ กรุณาใช้บัญชี Google อื่น"}), 400
            
        # บันทึก email ลง user_settings
        conn = database._get_conn()
        cur = conn.cursor()
        cur.execute("UPDATE user_settings SET email=? WHERE username=?", (email, username))
        
        # บันทึกหรืออัปเดตลง user_google_tokens
        cur.execute("""
            INSERT INTO user_google_tokens (username, google_email, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(username) DO UPDATE SET
                google_email = excluded.google_email,
                updated_at = CURRENT_TIMESTAMP
        """, (username, email))
        conn.commit()
        conn.close()
        
        # อัปเดต avatar หากยังไม่มี
        google_pic = idinfo.get("picture")
        if google_pic:
            prof = database.get_user_profile(username)
            if not prof.get("avatar_url"):
                database.update_user_profile(username, avatar_url=google_pic)
                
        database.log_event(f"Bound Google account {email} for self", user=username, org_id=get_current_org_id())
        return jsonify({
            "ok": True,
            "google_email": email,
            "message": f"ผูกบัญชี Google ({email}) เรียบร้อยแล้วค่ะ! คุณสามารถใช้ปุ่ม 'ลงชื่อเข้าใช้ด้วย Google' ในการเข้าสู่ระบบครั้งถัดไปได้ทันที"
        })
    except Exception as e:
        logger.error(f"Error binding Google account for {username}: {e}")
        return jsonify({"ok": False, "error": f"การผูกบัญชี Google ล้มเหลว: {str(e)}"}), 400


@auth_bp.route("/api/user/unbind-google", methods=["POST"])
@login_required
def user_unbind_google_route():
    """Unbind (disconnect) Google account for currently logged in user."""
    username = session.get("user")
    try:
        if OAUTH2_AVAILABLE:
            try:
                oauth2_service.disconnect_user(username)
            except Exception as _disc_e:
                logger.warning(f"oauth2_service.disconnect_user warning: {_disc_e}")
                
        conn = database._get_conn()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_google_tokens WHERE username=?", (username,))
        cur.execute("UPDATE user_settings SET email='' WHERE username=?", (username,))
        conn.commit()
        conn.close()
            
        database.log_event("Unbound Google account for self", user=username, org_id=get_current_org_id())
        return jsonify({"ok": True, "message": "ยกเลิกการผูกบัญชี Google เรียบร้อยแล้วค่ะ"})
    except Exception as e:
        logger.error(f"Error unbinding Google account for {username}: {e}")
        return jsonify({"ok": False, "error": f"เกิดข้อผิดพลาดในการยกเลิก: {str(e)}"}), 500


@auth_bp.route("/api/user/unbind-line", methods=["POST"])
@login_required
def user_unbind_line_route():
    """Unbind (disconnect) LINE account for the logged in user."""
    username = session.get("user")
    if database.unlink_line_user(username):
        database.log_event("Unbound LINE account for self", user=username, org_id=get_current_org_id())
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "ไม่สามารถยกเลิกการผูกบัญชี LINE ได้ หรือคุณยังไม่ได้ผูกบัญชี LINE"}), 400


@auth_bp.route("/api/user/bind-line-direct", methods=["POST"])
@login_required
@_limiter.limit("10 per minute; 60 per hour")
def user_bind_line_direct():
    """ผูก LINE บอทกับบัญชีที่ล็อกอินอยู่ ด้วยรหัสสั้น/โทเค็นที่บอทออกให้เท่านั้น
    (เดิมรับ "LINE User ID" ตรงๆ ด้วย → ใครก็ผูกไอดี LINE ของคนอื่นเข้าบัญชีตัวเองได้โดยไม่ต้องพิสูจน์ว่าเป็นเจ้าของ จึงเอาออก)"""
    username = session.get("user")
    data = request.get_json(force=True) or {}
    raw = (data.get("token") or data.get("code") or "").strip()
    confirm_move = bool(data.get("confirm_move"))

    if data.get("line_user_id") and not raw:
        return jsonify({"ok": False, "error": "ไม่รองรับการกรอก LINE User ID โดยตรง กรุณาส่งคำว่า /link ให้บอท แล้วนำรหัสที่ได้มากรอกค่ะ"}), 400
    if not raw:
        return jsonify({"ok": False, "error": "กรุณากรอกรหัสเชื่อมต่อที่บอทส่งให้ (พิมพ์ /link ใน LINE)"}), 400

    def _lookup(key):
        d = database.line_link_get(key)
        if d and time.time() > d.get("expires_at", 0):
            database.line_link_delete(key)          # หมดอายุแล้ว
            return None
        if not d:
            _mem = PENDING_LINE_LINKS.get(key)
            if _mem and time.time() - _mem.get("timestamp", 0) <= 600:
                d = {"line_user_id": _mem["line_user_id"]}
        return d

    token = raw
    link_data = _lookup(token)
    if not link_data and len(raw) <= 24:
        code = database.normalize_link_code(raw)          # รหัสสั้น: ไม่สนตัวพิมพ์เล็ก/ใหญ่ และขีด/ช่องว่าง
        if code:
            token = code
            link_data = _lookup(code)
    if not link_data:
        return jsonify({"ok": False, "error": "รหัสเชื่อมต่อไม่ถูกต้องหรือหมดอายุแล้ว (ใช้ได้ 10 นาที) กรุณาส่ง /link ให้บอทใหม่ค่ะ"}), 400
    line_user_id = link_data["line_user_id"]

    # LINE นี้ผูกกับบัญชีอื่นอยู่ → ต้องให้ผู้ใช้ยืนยันก่อนย้าย (ยังไม่ใช้รหัสทิ้ง เพื่อให้ยืนยันแล้วส่งซ้ำได้)
    _other = _line_owner_conflict(username, line_user_id)
    if _other and not confirm_move:
        return jsonify({"ok": False, "needs_confirm": True, "owner": _other,
                        "error": f"LINE นี้ผูกกับบัญชี {_other} อยู่แล้ว ต้องการย้ายมาบัญชีนี้หรือไม่?"}), 409
    if _other:
        database.log_event(f"Moved LINE account from '{_other}' to '{username}' (confirmed)", user=username, org_id=get_current_org_id())

    if database.link_line_user(username, line_user_id):
        database.line_link_delete_for_line_user(line_user_id)       # ล้างโทเค็น/รหัสทั้งหมดของ LINE นี้
        PENDING_LINE_LINKS.pop(token, None)
        database.log_event(f"Bound LINE bot ID {line_user_id}", user=username, org_id=get_current_org_id())
        return jsonify({"ok": True, "message": "เชื่อมต่อบัญชี LINE สำเร็จเรียบร้อยแล้วค่ะ", "line_user_id": line_user_id})
    return jsonify({"ok": False, "error": "ไม่สามารถบันทึกข้อมูลเชื่อมต่อ LINE ได้"}), 500


@auth_bp.route("/api/user/update-notes", methods=["POST"])
@login_required
def update_my_notes():
    """User updates their own notes field."""
    username = session.get("user")
    data = request.get_json(force=True)
    notes = data.get("notes", "")
    database.admin_update_user(username, notes=notes)
    return jsonify({"ok": True})


def validate_password_strength(password: str) -> tuple[bool, str]:
    """Validates strong password policy (min 8 chars, 1 uppercase, 1 lowercase, 1 digit, 1 special char)."""
    if not password or len(password) < 8:
        return False, "รหัสผ่านต้องมีความยาวอย่างน้อย 8 ตัวอักษร"
    if not re.search(r'[A-Z]', password):
        return False, "รหัสผ่านต้องมีตัวอักษรพิมพ์ใหญ่ (A-Z) อย่างน้อย 1 ตัว"
    if not re.search(r'[a-z]', password):
        return False, "รหัสผ่านต้องมีตัวอักษรพิมพ์เล็ก (a-z) อย่างน้อย 1 ตัว"
    if not re.search(r'[0-9]', password):
        return False, "รหัสผ่านต้องมีตัวเลข (0-9) อย่างน้อย 1 ตัว"
    if not re.search(r'[!@#$%^&*()_+\-=\[\]{};:\'",.<>/?\\|]', password):
        return False, "รหัสผ่านต้องมีสัญลักษณ์พิเศษ (!@#$%^&*) อย่างน้อย 1 ตัว"
    return True, ""


@auth_bp.route("/api/user/change-password", methods=["POST"])
@login_required
@_limiter.limit("5 per minute")
def change_my_password():
    """User changes their own password. Requires current password to verify."""
    username = session.get("user")
    data = request.get_json(force=True)
    current_pw = (data.get("current_password") or "").strip()
    new_pw = (data.get("new_password") or "").strip()
    
    val_ok, val_err = validate_password_strength(new_pw)
    if not val_ok:
        return jsonify({"ok": False, "error": val_err}), 400
    pol_ok, pol_err = org_security.check_password_policy(username, new_pw)
    if not pol_ok:
        return jsonify({"ok": False, "error": pol_err}), 400

    # Verify current password
    settings = database.get_user_setting(username)
    stored_hash = settings.get("custom_password") or ""
    import bcrypt
    if stored_hash:
        try:
            ok = bcrypt.checkpw(current_pw.encode(), stored_hash.encode() if isinstance(stored_hash, str) else stored_hash)
        except Exception:
            ok = False
        if not ok:
            return jsonify({"ok": False, "error": "รหัสผ่านปัจจุบันไม่ถูกต้อง"}), 400
    else:
        # No custom password set yet — allow if user provides their Google/default login (skip verify)
        pass
    database.admin_reset_user_password(username, new_pw)
    session['session_version'] = database.get_user_session_version(username)
    database.log_event(f"Password changed by user {username}", user=username, org_id=get_current_org_id())
    return jsonify({"ok": True, "message": "เปลี่ยนรหัสผ่านเรียบร้อยแล้วและตัดการเชื่อมต่อจากอุปกรณ์อื่นทั้งหมด"})


def _get_line_login_config():
    """Helper to resolve LINE Login configurations from multiple sources."""
    login_id = database.get_app_setting("LINE_LOGIN_CHANNEL_ID")
    login_secret = database.get_app_setting("LINE_LOGIN_CHANNEL_SECRET")
    
    if not login_id:
        login_id = os.environ.get("LINE_LOGIN_CHANNEL_ID")
    if not login_secret:
        login_secret = os.environ.get("LINE_LOGIN_CHANNEL_SECRET")
        
    if not login_secret:
        try:
            from routes.chat import get_line_config
            cfg = get_line_config()
            login_secret = cfg.get("channel_secret")
        except Exception:
            pass
            
    if not login_secret:
        login_secret = os.environ.get("LINE_CHANNEL_SECRET")
        
    if not login_id:
        login_id = database.get_app_setting("LINE_CHANNEL_ID")
    if not login_id:
        login_id = os.environ.get("LINE_CHANNEL_ID")
        
    return {
        "channel_id": (login_id or "").strip(),
        "channel_secret": (login_secret or "").strip()
    }


@auth_bp.route("/api/line/login-init", methods=["GET"])
def line_login_init():
    """Initiates LINE Login OAuth flow to link LINE user ID or log in directly."""
    username = session.get("user")
    cfg = _get_line_login_config()
    channel_id = cfg["channel_id"]
    
    if not channel_id or channel_id == "2000000000":
        return render_link_error("ยังไม่ได้ตั้งค่า LINE Login Channel ID จาก LINE Developers Console ค่ะ (ปัจจุบันใน .env เป็นค่าเริ่มต้น 2000000000)<br><br>👉 <b>วิธีที่ง่ายและแนะนำที่สุด:</b> กรุณาเปิด LINE ทักหาบอท <b>@905gsngi</b> แล้วพิมพ์ <code>/link</code> หรือ <code>ผูกบัญชี</code> จากนั้นแตะปุ่มในแชทเพื่อผูกบัญชีได้ทันทีค่ะ"), 400

        
    import secrets
    state = secrets.token_hex(16)
    link_token = (request.args.get("link_token") or "").strip()
    
    # Store state in shared DB (not just session cookie) to prevent Cloudflare Tunnel & cross-domain cookie loss
    state_payload = {
        "username": username,
        "mode": "link" if username else "login",
        "origin_host": request.host_url.rstrip('/'),
        "created_at": time.time(),
        "link_token": link_token
    }
    _store_oauth_state(f"line_{state}", state_payload)
    
    session["line_login_state"] = state
    session["line_login_username"] = username
    session["line_login_mode"] = "link" if username else "login"
    if link_token:
        session["pending_magic_token"] = link_token
    
    webhook_url = os.environ.get("ACTIVE_PUBLIC_URL")
    base_url = ""
    if webhook_url:
        if "/api/line/webhook" in webhook_url:
            base_url = webhook_url.split("/api/line/webhook")[0]
        else:
            base_url = webhook_url.rstrip('/')
    else:
        env_url = os.environ.get("BASE_URL") or os.environ.get("PUBLIC_URL")
        if env_url:
            base_url = env_url.rstrip('/')
            
    if not base_url:
        base_url = request.host_url.rstrip('/')
        
    redirect_uri = f"{base_url}/api/line/login-callback"
    
    import urllib.parse
    params = {
        "response_type": "code",
        "client_id": channel_id,
        "redirect_uri": redirect_uri,
        "state": state,
        # ขอ email ได้ก็ต่อเมื่อ LINE อนุมัติสิทธิ์ "Email address permission" ให้ channel แล้วเท่านั้น
        # ถ้าขอทั้งที่ยังไม่ได้รับอนุมัติ หน้า LINE จะตอบ "400 Bad Request" → ค่าเริ่มต้นไม่ขอ เปิดด้วย LINE_LOGIN_REQUEST_EMAIL=1
        "scope": "profile openid email" if str(database.get_app_setting("LINE_LOGIN_REQUEST_EMAIL") or os.environ.get("LINE_LOGIN_REQUEST_EMAIL", "")).strip().lower() in ("1", "true", "yes", "on") else "profile openid"
    }
    auth_url = f"https://access.line.me/oauth2/v2.1/authorize?{urllib.parse.urlencode(params)}"
    return redirect(auth_url)


_RECENT_LINE_CALLBACK_CACHE: dict = {}  # cache_key -> (response, timestamp)


def _username_taken(username: str) -> bool:
    """True เมื่อมีแถวใน user_settings จริง (ไม่ใช่ค่าเริ่มต้นที่ get_user_setting สร้างให้)"""
    conn = database._get_conn()
    try:
        row = conn.execute(
            "SELECT 1 FROM user_settings WHERE username = ? COLLATE NOCASE LIMIT 1", (username,)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _get_line_http_session():
    """Create a high-speed IPv4-forced HTTP session to prevent Windows IPv6 DNS/TCP blackhole timeouts."""
    import socket
    import requests
    import urllib3.util.connection as urllib3_cn
    urllib3_cn.allowed_gai_family = lambda: socket.AF_INET
    s = requests.Session()
    s.trust_env = False  # Ignore system proxies that could stall
    return s


def _decode_jwt_payload_unverified(token: str) -> dict:
    """Safely decode JWT payload without external library (PyJWT not required)."""
    if not token or not isinstance(token, str):
        return {}
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    try:
        import base64
        import json
        payload_b64 = parts[1]
        rem = len(payload_b64) % 4
        if rem > 0:
            payload_b64 += "=" * (4 - rem)
        decoded = base64.urlsafe_b64decode(payload_b64.encode("utf-8")).decode("utf-8", errors="replace")
        return json.loads(decoded)
    except Exception as e:
        logger.warning(f"Failed to decode JWT payload: {e}")
        return {}


def _line_owner_conflict(username, line_user_id):
    """คืนชื่อบัญชีอื่นที่ผูก LINE ID นี้อยู่แล้ว (ถ้าไม่มี/เป็นบัญชีเดียวกัน คืน None)."""
    try:
        owner = database.get_username_by_line_id(line_user_id)
    except Exception:
        owner = None
    if owner and str(owner).lower() != str(username or "").lower():
        return owner
    return None


def render_line_move_confirm(token, from_user, to_user):
    """หน้ายืนยันก่อนย้าย LINE จากบัญชีเดิมมาบัญชีนี้ (ไม่ย้ายจนกว่าจะกดยืนยัน)."""
    return render_template("line_move.html", token=token, from_user=from_user, to_user=to_user)


@auth_bp.route("/api/line/confirm-move", methods=["POST"])
def line_confirm_move():
    """ยืนยันการย้าย LINE ID จากบัญชีเดิมมาบัญชีที่กำลังผูก — โทเค็นใช้ได้ครั้งเดียว อายุ 5 นาที."""
    data = request.get_json(silent=True) or {}
    token = str(data.get("token") or "").strip()
    if not token:
        return jsonify({"ok": False, "error": "ไม่พบรหัสยืนยัน"}), 400
    try:
        payload = database.oauth_state_pop(f"linemove_{token}")
    except Exception:
        payload = None
    try:
        database.oauth_state_delete(f"linemove_{token}")      # ใช้ได้ครั้งเดียว (oauth_state_pop ไม่ลบเอง)
    except Exception as _lme:
        logger.warning(f"[linemove] Failed to delete single-use linemove token: {_lme}")
        return jsonify({"ok": False, "error": "ระบบยืนยันตัวตนขัดข้องชั่วคราว กรุณาลองใหม่อีกครั้ง"}), 503
    if not payload or time.time() > float(payload.get("expires_at", 0)):
        return jsonify({"ok": False, "error": "รหัสยืนยันหมดอายุหรือถูกใช้ไปแล้ว กรุณาเริ่มเชื่อม LINE ใหม่"}), 400
    to_user = payload.get("username")
    line_id = payload.get("line_user_id")
    if not to_user or not line_id:
        return jsonify({"ok": False, "error": "ข้อมูลไม่ครบ"}), 400
    sess_user = session.get("user")
    if sess_user and str(sess_user).lower() != str(to_user).lower():
        return jsonify({"ok": False, "error": "รหัสนี้ไม่ใช่ของบัญชีที่ล็อกอินอยู่"}), 403
    old_owner = database.get_username_by_line_id(line_id)
    if not database.link_line_user(to_user, line_id, is_login=True):
        return jsonify({"ok": False, "error": "บันทึกไม่สำเร็จ"}), 500
    try:
        database.log_event(f"Moved LINE account from '{old_owner}' to '{to_user}' (confirmed)", user=to_user, org_id=get_current_org_id())
    except Exception:
        pass
    return jsonify({"ok": True})


@auth_bp.route("/api/line/login-callback", methods=["GET"])
def line_login_callback():
    start_time = time.time()
    try:
        """Callback for LINE Login OAuth flow to finalize profile link or guest login."""
        # If session is already logged in, seamlessly redirect to home
        # ยกเว้นกรณี "เชื่อมต่อ LINE Login" จากหน้าตั้งค่า (state โหมด link) — ต้องไปทำการผูกจริง ห้าม redirect ข้าม
        # (เดิม redirect ทันทีทุกกรณี ทำให้กดเชื่อมแล้วไม่ถูกบันทึก line_login_id เลย)
        _peek = database.oauth_state_pop(f"line_{request.args.get('state')}") if request.args.get("state") else None
        _is_link_flow = bool(_peek and _peek.get("mode") == "link" and _peek.get("username"))
        if session.get("user") and not _is_link_flow:
            logger.info(f"ℹ️ [LINE_LOGIN_CALLBACK] Session already logged in as '{session.get('user')}', redirecting.")
            return redirect("/?login_success=line")
            
        code = request.args.get("code")
        state = request.args.get("state")
        error = request.args.get("error")
        error_description = request.args.get("error_description")
        
        now = time.time()
        cache_key = f"{code}:{state}"
        if code and state and cache_key in _RECENT_LINE_CALLBACK_CACHE:
            cached_resp, cached_time = _RECENT_LINE_CALLBACK_CACHE[cache_key]
            if now - cached_time < 180:
                logger.info(f"⚡ [LINE_LOGIN_CALLBACK] Returning duplicate request cached redirect for {cache_key}")
                return cached_resp
    
        logger.info(f"👉 [LINE_LOGIN_CALLBACK] Incoming request: code={code[:8] if code else None}... state={state}")
        
        if error:
            logger.warning(f"❌ [LINE_LOGIN_CALLBACK] Error from LINE: {error} - {error_description}")
            return render_link_error(f"LINE Error: {error_description or error}", is_login=True), 400
            
        if not code or not state:
            return render_link_error("ข้อมูลการตอบกลับจาก LINE ไม่ครบถ้วน (Missing code/state)", is_login=True), 400
            
        # Check DB state first (fixes cross-domain localhost <-> openchat.sbs & Cloudflare Tunnel cookie loss)
        db_state = _pop_oauth_state(f"line_{state}") if state else None
        
        stored_state = session.get("line_login_state")
        username = session.get("line_login_username")
        login_mode = session.get("line_login_mode", "link" if username else "login")
        
        origin_host = None
        if db_state:
            username = db_state.get("username") or username
            login_mode = db_state.get("mode") or login_mode or ("link" if username else "login")
            origin_host = db_state.get("origin_host")
        elif not stored_state or state != stored_state:
            logger.warning(f"🚨 [LINE_LOGIN_CALLBACK] Invalid/expired OAuth state '{state[:16]}' — rejecting request")
            return render_link_error("เซสชันการเข้าสู่ระบบ LINE หมดอายุหรือไม่ถูกต้อง กรุณาลองใหม่อีกครั้งค่ะ", is_login=True), 400
            
        cfg = _get_line_login_config()
        channel_id = cfg["channel_id"]
        channel_secret = cfg["channel_secret"]
        
        if not channel_id or not channel_secret:
            return render_link_error("ไม่ได้ตั้งค่าข้อมูลเชื่อมต่อ LINE Login ในระบบค่ะ", is_login=(login_mode == "login")), 400
            
        webhook_url = os.environ.get("ACTIVE_PUBLIC_URL")
        base_url = ""
        if webhook_url:
            if "/api/line/webhook" in webhook_url:
                base_url = webhook_url.split("/api/line/webhook")[0]
            else:
                base_url = webhook_url.rstrip('/')
        else:
            env_url = os.environ.get("BASE_URL") or os.environ.get("PUBLIC_URL")
            if env_url:
                base_url = env_url.rstrip('/')
                
        if not base_url:
            base_url = request.host_url.rstrip('/')
            
        redirect_uri = f"{base_url}/api/line/login-callback"
        
        http_s = _get_line_http_session()
        token_url = "https://api.line.me/oauth2/v2.1/token"
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": channel_id,
            "client_secret": channel_secret
        }
        
        t_token0 = time.time()
        logger.info(f"📡 [LINE_LOGIN_CALLBACK] Step 1: POST {token_url} (redirect_uri={redirect_uri})...")
        try:
            res = http_s.post(token_url, headers=headers, data=data, timeout=(3.0, 5.0))
            elapsed_token = round(time.time() - t_token0, 3)
            logger.info(f"✅ [LINE_LOGIN_CALLBACK] Step 1: Token response received in {elapsed_token}s (Status: {res.status_code})")
            res_data = res.json()
        except Exception as e:
            elapsed_token = round(time.time() - t_token0, 3)
            logger.error(f"❌ [LINE_LOGIN_CALLBACK] Step 1: Token request failed after {elapsed_token}s: {e}")
            return render_link_error(f"ไม่สามารถเชื่อมต่อไปยัง LINE API ได้ ({e})", is_login=(login_mode == "login")), 502
            
        if res.status_code != 200:
            err_desc = res_data.get('error_description') or res_data.get('error') or 'Unknown Error'
            logger.warning(f"❌ [LINE_LOGIN_CALLBACK] Step 1: Token rejected ({res.status_code}): {err_desc}")
            return render_link_error(f"การแลกเปลี่ยนสิทธิ์กับ LINE ล้มเหลว: {err_desc}", is_login=(login_mode == "login")), 400
            
        access_token = res_data.get("access_token")
        if not access_token:
            return render_link_error("ไม่ได้รับ Access Token จาก LINE API ค่ะ", is_login=(login_mode == "login")), 400
            
        id_token = res_data.get("id_token")
        line_email = None
        if id_token:
            id_payload = _decode_jwt_payload_unverified(id_token)
            line_email = id_payload.get("email")
            if not line_email:
                try:
                    v_res = http_s.post(
                        "https://api.line.me/oauth2/v2.1/verify",
                        data={"id_token": id_token, "client_id": channel_id},
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                        timeout=(3.0, 5.0)
                    )
                    if v_res.status_code == 200:
                        v_data = v_res.json()
                        line_email = v_data.get("email")
                except Exception as _ve:
                    logger.debug(f"LINE token verify error: {_ve}")
        if line_email:
            logger.info(f"📧 [LINE_LOGIN_CALLBACK] Retrieved verified email from LINE: {line_email}")
            
        profile_url = "https://api.line.me/v2/profile"
        profile_headers = {"Authorization": f"Bearer {access_token}"}
        t_prof0 = time.time()
        logger.info(f"📡 [LINE_LOGIN_CALLBACK] Step 2: GET {profile_url}...")
        try:
            prof_res = http_s.get(profile_url, headers=profile_headers, timeout=(3.0, 5.0))
            elapsed_prof = round(time.time() - t_prof0, 3)
            logger.info(f"✅ [LINE_LOGIN_CALLBACK] Step 2: Profile response received in {elapsed_prof}s (Status: {prof_res.status_code})")
            prof_data = prof_res.json()
        except Exception as e:
            elapsed_prof = round(time.time() - t_prof0, 3)
            logger.error(f"❌ [LINE_LOGIN_CALLBACK] Step 2: Profile request failed after {elapsed_prof}s: {e}")
            return render_link_error(f"ไม่สามารถขอข้อมูลโปรไฟล์จาก LINE ได้ ({e})", is_login=(login_mode == "login")), 502
            
        if prof_res.status_code != 200:
            return render_link_error(f"การดึงข้อมูลโปรไฟล์ LINE ล้มเหลว: {prof_data.get('message', 'Unknown Error')}", is_login=(login_mode == "login")), 400
            
        line_user_id = prof_data.get("userId")
        if not line_user_id:
            return render_link_error("ไม่พบ LINE User ID ในโปรไฟล์ที่ส่งมาค่ะ", is_login=(login_mode == "login")), 400
            
        logger.info(f"👤 [LINE_LOGIN_CALLBACK] Step 3: Verified LINE user '{prof_data.get('displayName')}' (ID: {line_user_id})")
        
        if login_mode == "login" or not username:
            # ── Guest Login via LINE SSO ──
            # 1. Match by LINE User ID directly
            matched_user = database.get_username_by_line_id(line_user_id)
            
            # 2. Match by verified LINE Email if existing account exists
            if not matched_user and line_email:
                existing_acc = database.get_user_by_email(line_email)
                if existing_acc and existing_acc.get("username"):
                    # ห้ามผูก LINE เข้ากับบัญชีเดิมอัตโนมัติด้วยอีเมล (เสี่ยงถูกสวมสิทธิ์ถ้าตั้งอีเมลใน LINE ให้ตรงกับคนอื่น)
                    # และห้ามสร้างบัญชีซ้ำอีเมลเดิม → ให้เจ้าของล็อกอินด้วยวิธีเดิมก่อน แล้วกดเชื่อม LINE เอง
                    logger.warning(f"🚫 [LINE_LOGIN_CALLBACK] LINE email matches existing account '{existing_acc['username']}' but LINE is not linked — auto-link refused")
                    return render_link_error("ยังไม่พบบัญชีที่เชื่อม LINE นี้ค่ะ กรุณาล็อกอินด้วยวิธีเดิม (เช่น Google หรือรหัสผ่าน) ก่อน แล้วกดเชื่อม LINE ในหน้าตั้งค่าบัญชี", is_login=True), 403

            if not matched_user:
                # ไม่อนุญาตให้สร้างบัญชีเปล่าอัตโนมัติ (จะกลายเป็นผู้ใช้ไร้องค์กร)
                # ผู้ใช้ต้องเข้าสู่ระบบด้วยวิธีเดิม (Google / รหัสผ่าน) แล้วกดเชื่อมต่อ LINE ในหน้าตั้งค่าบัญชี
                logger.info(f"ℹ️ [LINE_LOGIN_CALLBACK] LINE user '{line_user_id}' not linked to any existing account — refusing auto-provisioning of empty accounts")
                return render_link_error(
                    "ยังไม่พบบัญชีที่เชื่อมต่อกับ LINE นี้ในระบบค่ะ กรุณาเข้าสู่ระบบด้วยวิธีเดิม (เช่น Google หรือรหัสผ่าน) ก่อน แล้วกดเชื่อมต่อ LINE ในหน้า 'ตั้งค่าบัญชี'",
                    is_login=True
                ), 403
    
            _m_ok, _m_err = org_security.login_method_allowed(matched_user, "line")
            if not _m_ok:
                return redirect("/?login_blocked=" + urllib.parse.quote(_m_err))
            settings = database.get_user_setting(matched_user) or {}
            if not settings.get("is_active", 1):
                return render_link_error("บัญชีผู้ใช้ของคุณถูกระงับการใช้งานชั่วคราวค่ะ", is_login=True), 403
            if settings.get("totp_enabled"):
                session.clear()
                _ch = _issue_2fa_challenge(settings, matched_user)
                session["pending_2fa_challenge"] = {**_ch, "expires_at": time.time() + 300}
                return redirect("/login?require_2fa=1")
            session.clear()
            session.permanent = True
            session["user"] = matched_user
            session["role"] = settings.get("role", "user") if settings else "user"
            session["session_version"] = database.get_user_session_version(matched_user)
            _stamp_session_ua()
            _set_session_org(matched_user)
            _log_auth_audit(matched_user, "USER_LOGIN_LINE", "LINE Login SSO", org_id=get_current_org_id())
            
            # Cross-domain return: strictly verify hostname is exact localhost/127.0.0.1 (prevents localhost.attacker.tld)
            _parsed_origin = urllib.parse.urlparse(origin_host) if origin_host else None
            _origin_is_local = bool(
                _parsed_origin
                and _parsed_origin.scheme in ("http", "https")
                and (_parsed_origin.hostname or "").lower() in ("localhost", "127.0.0.1")
            )
            if _origin_is_local and not request.host.startswith("localhost") and not request.host.startswith("127.0.0.1"):
                import secrets
                sso_tok = secrets.token_hex(24)
                _store_oauth_state(f"sso_{sso_tok}", {"username": matched_user, "expires_at": time.time() + 180})
                _safe_origin = f"{_parsed_origin.scheme}://{_parsed_origin.netloc}"
                resp = redirect(f"{_safe_origin}/api/line/exchange-token?token={sso_tok}")
                if code and state:
                    _RECENT_LINE_CALLBACK_CACHE[cache_key] = (resp, time.time())
                total_elapsed = round(time.time() - start_time, 3)
                logger.info(f"🚀 [LINE_LOGIN_CALLBACK] Step 4: Login complete in {total_elapsed}s! Redirecting to localhost exchange.")
                return resp
                
            magic_tok = (db_state or {}).get("link_token") or session.pop("pending_magic_token", None)
            if magic_tok:
                resp = redirect(f"/line/link_magic?token={magic_tok}")
            else:
                resp = redirect("/?login_success=line")
            if code and state:
                _RECENT_LINE_CALLBACK_CACHE[cache_key] = (resp, time.time())
            total_elapsed = round(time.time() - start_time, 3)
            logger.info(f"🚀 [LINE_LOGIN_CALLBACK] Step 4: Login complete in {total_elapsed}s for user '{matched_user}'! Redirecting to /.")
            return resp
        else:
            # ── Link existing authenticated user with LINE ID ──
            _other = _line_owner_conflict(username, line_user_id)
            if _other:
                # LINE นี้ผูกกับบัญชีอื่นอยู่ → ถามก่อนย้าย ไม่ย้ายเงียบๆ
                _tok = _sec.token_urlsafe(24)
                database.oauth_state_store(f"linemove_{_tok}", {"username": username, "line_user_id": line_user_id,
                                                               "from": _other, "expires_at": time.time() + 300})
                return render_line_move_confirm(_tok, _other, username)
            if database.link_line_user(username, line_user_id, is_login=True):
                database.log_event("Linked LINE account via LINE Login web flow", user=username, org_id=get_current_org_id())
                return render_success_page(username)
            else:
                return render_link_error("เกิดข้อผิดพลาดในการบันทึกข้อมูลการเชื่อมต่อลงฐานข้อมูลค่ะ", is_login=False), 500
    
    except Exception as _fatal_e:
        logger.exception(f"💥 [LINE_LOGIN_CALLBACK] Fatal error: {_fatal_e}")
        return render_link_error(f"เกิดข้อผิดพลาดในการเข้าสู่ระบบ LINE: {_fatal_e}", is_login=True), 500

@auth_bp.route("/api/line/exchange-token", methods=["GET"])
def line_exchange_token():
    """One-time token exchange for seamless localhost <-> public domain SSO redirect."""
    token = request.args.get("token")
    data = _pop_oauth_state(f"sso_{token}") if token else None
    if token:
        try:
            from routes.shared import _RECENT_POPPED_STATES
            _RECENT_POPPED_STATES.pop(f"sso_{token}", None)
        except Exception:
            pass
    if not data or not data.get("username") or time.time() > float(data.get("expires_at") or 0):
        return redirect("/login?error=sso_token_expired")
    username = data["username"]
    settings = database.get_user_setting(username) or {}
    if not settings.get("is_active", 1):
        return redirect("/login?error=account_suspended")
    if settings.get("totp_enabled"):
        session.clear()
        _ch = _issue_2fa_challenge(settings, username)
        session["pending_2fa_challenge"] = {**_ch, "expires_at": time.time() + 300}
        return redirect("/login?require_2fa=1")
    session.clear()
    session.permanent = True
    session["user"] = username
    session["role"] = settings.get("role", "user") if settings else "user"
    session["session_version"] = database.get_user_session_version(username)
    _stamp_session_ua()
    _set_session_org(username)
    _log_auth_audit(username, "USER_LOGIN_LINE", "LINE SSO Token Exchange", org_id=get_current_org_id())
    return redirect("/?login_success=line")


# P0-1: /api/line/test-login backdoor REMOVED for security


@auth_bp.route("/api/org/upload-logo", methods=["POST"])
@login_required
def upload_org_logo():
    org_id = get_current_org_id()
    if not org_id or not is_effective_org_admin(org_id, session.get("user")):
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรเท่านั้นที่อัปโหลดโลโก้องค์กรได้"}), 403
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "ไม่พบไฟล์อัปโหลด"}), 400
    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify({"ok": False, "error": "ชื่อไฟล์ไม่ถูกต้อง"}), 400
        
    allowed_extensions = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    file_ext = os.path.splitext(file.filename.lower())[1]
    if file_ext not in allowed_extensions:
        return jsonify({"ok": False, "error": "ประเภทไฟล์ไม่ถูกต้อง อนุญาตเฉพาะไฟล์รูปภาพเท่านั้น"}), 400

    from routes.shared import validate_uploaded_file
    is_valid, err_msg = validate_uploaded_file(file, file.filename)
    if not is_valid:
        return jsonify({"ok": False, "error": f"ไฟล์โลโก้ไม่ปลอดภัย: {err_msg}"}), 400

    upload_dir = os.path.join("static", "uploads", "logos")
    os.makedirs(upload_dir, exist_ok=True)
    
    unique_name = f"{uuid.uuid4().hex}_{int(time.time())}{file_ext}"
    dest_path = os.path.join(upload_dir, unique_name)
    file.save(dest_path)
    
    url = f"/static/uploads/logos/{unique_name}"
    return jsonify({"ok": True, "url": url})


@auth_bp.route("/api/signature/process-background", methods=["POST"])
@login_required
def process_signature_background():
    _sig_org_id = get_current_org_id()
    if not _sig_org_id or not is_effective_org_admin(_sig_org_id, session.get("user")):
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรเท่านั้นที่อัปโหลดลายเซ็นองค์กรได้"}), 403
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "ไม่พบไฟล์อัปโหลด"}), 400
    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify({"ok": False, "error": "ชื่อไฟล์ไม่ถูกต้อง"}), 400
        
    allowed_extensions = {".png", ".jpg", ".jpeg", ".webp"}
    file_ext = os.path.splitext(file.filename.lower())[1]
    if file_ext not in allowed_extensions:
        return jsonify({"ok": False, "error": "ประเภทไฟล์ไม่ถูกต้อง อนุญาตเฉพาะไฟล์รูปภาพเท่านั้น"}), 400

    from routes.shared import validate_uploaded_file
    is_valid, err_msg = validate_uploaded_file(file, file.filename)
    if not is_valid:
        return jsonify({"ok": False, "error": f"ไฟล์ลายเซ็นต์ไม่ปลอดภัย: {err_msg}"}), 400

    remove_bg = request.form.get("remove_bg", "true").lower() != "false"

    static_root = current_app.static_folder or os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
    upload_dir = os.path.join(static_root, "uploads", "signatures")
    os.makedirs(upload_dir, exist_ok=True)

    unique_name = f"org{_sig_org_id}_{uuid.uuid4().hex}_{int(time.time())}.png"
    dest_path = os.path.join(upload_dir, unique_name)

    try:
        from PIL import Image
        try:
            file.stream.seek(0)
        except Exception:
            pass
        with Image.open(file.stream) as src_img:
            if remove_bg:
                from services.signature_service import remove_signature_background
                cleaned = remove_signature_background(src_img)
                cleaned.save(dest_path, "PNG", optimize=True)
            else:
                from PIL import ImageOps
                ImageOps.exif_transpose(src_img).convert("RGBA").save(dest_path, "PNG", optimize=True)
    except Exception as e:
        logger.error(f"Error processing signature background: {e}")
        return jsonify({"ok": False, "error": f"เกิดข้อผิดพลาดในการประมวลผลลายเซ็น: {str(e)}"}), 500

    url = f"/static/uploads/signatures/{unique_name}"
    return jsonify({"ok": True, "url": url})


@auth_bp.route("/api/signature/reclean", methods=["POST"])
@login_required
def reclean_existing_signature():
    """Re-run adaptive background removal & auto-crop on an existing org signature image."""
    _sig_org_id = get_current_org_id()
    if not _sig_org_id or not is_effective_org_admin(_sig_org_id, session.get("user")):
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรเท่านั้นที่แก้ไขลายเซ็นองค์กรได้"}), 403

    data = request.get_json(silent=True) or {}
    source_url = (data.get("url") or "").strip()
    if not source_url:
        profile = database.get_org_profile(_sig_org_id) or {}
        source_url = (profile.get("signature_url") or "").strip()

    prefix = "/static/uploads/signatures/"
    if not source_url.startswith(prefix):
        return jsonify({"ok": False, "error": "ไม่พบไฟล์ลายเซ็นเดิมในระบบ"}), 400

    filename = os.path.basename(source_url[len(prefix):].split("?", 1)[0])
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return jsonify({"ok": False, "error": "ชื่อไฟล์ลายเซ็นไม่ถูกต้อง"}), 400

    # Strict multi-tenant ownership verification: must belong to this org's prefix or saved profile
    profile = database.get_org_profile(_sig_org_id) or {}
    saved_url = (profile.get("signature_url") or "").strip().split("?", 1)[0]
    owns_file = filename.startswith(f"org{_sig_org_id}_") or (saved_url == f"{prefix}{filename}")
    if not owns_file:
        return jsonify({"ok": False, "error": "ไม่มีสิทธิ์เข้าถึงไฟล์ลายเซ็นนี้"}), 403

    static_root = current_app.static_folder or os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
    upload_dir = os.path.realpath(os.path.join(static_root, "uploads", "signatures"))
    src_path = os.path.realpath(os.path.join(upload_dir, filename))
    if not src_path.startswith(upload_dir + os.sep) or not os.path.isfile(src_path):
        return jsonify({"ok": False, "error": "ไม่พบไฟล์ลายเซ็นต้นฉบับ"}), 404

    unique_name = f"org{_sig_org_id}_{uuid.uuid4().hex}_{int(time.time())}.png"
    dest_path = os.path.join(upload_dir, unique_name)

    try:
        from PIL import Image
        from services.signature_service import remove_signature_background
        with Image.open(src_path) as src_img:
            cleaned = remove_signature_background(src_img)
            cleaned.save(dest_path, "PNG", optimize=True)
    except Exception as e:
        logger.error(f"Error re-cleaning signature background: {e}")
        return jsonify({"ok": False, "error": f"ไม่สามารถตัดพื้นหลังลายเซ็นได้: {str(e)}"}), 500

    new_url = f"/static/uploads/signatures/{unique_name}"
    return jsonify({"ok": True, "url": new_url})


# ==============================================================================
# Organization Departments API Endpoints
# ==============================================================================

@auth_bp.route("/api/org/departments", methods=["GET"])
@login_required
def get_org_departments_route():
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    departments = database.get_org_departments(org_id)
    return jsonify({"ok": True, "departments": departments})


@auth_bp.route("/api/org/departments", methods=["POST"])
@login_required
def create_org_department_route():
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not is_effective_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่สามารถสร้างแผนกได้"}), 403

    data = request.get_json(force=True) or {}
    name = (data.get("department_name") or data.get("name") or "").strip()
    description = (data.get("description") or "").strip()
    color = (data.get("color") or "#3b82f6").strip()
    icon = (data.get("icon") or "building").strip()
    head_username = (data.get("head_username") or "").strip()

    dept_id, err = database.create_org_department(org_id, name, description, color, icon, head_username)
    if err:
        return jsonify({"ok": False, "error": err}), 400

    if head_username:
        from routes.shared import notify_user_permissions_updated
        notify_user_permissions_updated(head_username, org_id, reason="department_head_updated")
    database.log_event(f"Created department '{name}' by {me}", user=me, org_id=org_id)
    return jsonify({"ok": True, "id": dept_id, "name": name, "department_name": name, "color": color})


@auth_bp.route("/api/org/departments/<int:dept_id>", methods=["PUT"])
@login_required
def update_org_department_route(dept_id):
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not is_effective_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่สามารถแก้ไขแผนกได้"}), 403

    data = request.get_json(force=True) or {}
    name = (data.get("department_name") or data.get("name") or "").strip()
    description = data.get("description")
    color = data.get("color")
    icon = data.get("icon")
    head_username = data.get("head_username")

    prev_head = ""
    try:
        for _d in database.get_org_departments(org_id) or []:
            if int(_d.get("id") or 0) == int(dept_id):
                prev_head = (_d.get("head_username") or "").strip()
                break
    except Exception:
        prev_head = ""

    ok, err = database.update_org_department(dept_id, org_id, name, description, color, icon, head_username)
    if not ok:
        return jsonify({"ok": False, "error": err or "แก้ไขแผนกไม่สำเร็จ"}), 400

    from routes.shared import notify_user_permissions_updated
    notify_user_permissions_updated([prev_head, head_username or ""], org_id, reason="department_head_updated")
    database.log_event(f"Updated department id={dept_id} ('{name}') by {me}", user=me, org_id=org_id)
    return jsonify({"ok": True})


@auth_bp.route("/api/org/departments/<int:dept_id>", methods=["DELETE"])
@login_required
def delete_org_department_route(dept_id):
    me = session.get("user")
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not is_effective_org_admin(org_id, me):
        return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่สามารถลบแผนกได้"}), 403

    data = request.get_json(silent=True) or {}
    fallback_dept = (data.get("fallback_dept") or "").strip()

    ok, err = database.delete_org_department(dept_id, org_id, fallback_dept)
    if not ok:
        return jsonify({"ok": False, "error": err or "ลบแผนกไม่สำเร็จ"}), 400

    database.log_event(f"Deleted department id={dept_id} by {me}", user=me, org_id=org_id)
    return jsonify({"ok": True})




