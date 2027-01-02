# -*- coding: utf-8 -*-
"""
Shared utilities, instances, and decorators for OrgChat-AI Blueprints.
Avoids circular imports by keeping Flask factory components separate.
"""
import os
import sys
import io
import time
import json
import logging
import ipaddress
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse
from flask import request, jsonify, session
from flask_socketio import SocketIO, emit, join_room, leave_room
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from pywebpush import webpush, WebPushException
from concurrent.futures import ThreadPoolExecutor

import database

logger = logging.getLogger("OrgChatAI")

# ─── Version ─────────────────────────────────────────────────
VERSION = "1.10.0-STABLE"

# ─── App Start Time ──────────────────────────────────────────
_APP_START_TIME = time.time()

# ─── Allowed File Extensions ─────────────────────────────────
ALLOWED_EXTENSIONS = {
    # Documents
    ".pdf", ".csv", ".txt", ".md", ".doc", ".docx", ".xls", ".xlsx", ".pptx", ".ppt",
    # Images (including phone camera / bank slip formats)
    ".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".tiff", ".webp", ".gif", ".heic", ".heif",
    # Audio (Voice Messages)
    ".webm", ".mp3", ".ogg", ".wav", ".m4a", ".aac",
    # Video
    ".mp4", ".mov",
}

# ─── Thread Pools for Push Notifications ─────────────────────
_executor = ThreadPoolExecutor(max_workers=10)

# ─── SocketIO & Limiter instances (initialized via init_app in factory) ──
# CORS origins: ใช้ BASE_URL จาก env ถ้ามี, ไม่อย่างนั้น fallback wildcard (dev only)
def is_production() -> bool:
    """True เมื่อรันบน production (APP_ENV/FLASK_ENV=production หรือมี Railway env)"""
    env = (os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "").strip().lower()
    if env in ("production", "prod"):
        return True
    if env in ("development", "dev", "testing", "test"):
        return False
    return bool(os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("RAILWAY_ENVIRONMENT_NAME"))


def get_ua_fingerprint(req) -> str:
    """Stable User-Agent family & OS fingerprint.
    Resistant to browser version updates or navigation/fetch variance,
    while detecting cross-device/browser session hijacking.
    Returns empty string if User-Agent header is missing/blank.
    """
    ua = req.user_agent
    platform = (ua.platform or "").lower()
    browser = (ua.browser or "").lower()
    if platform or browser:
        return f"{platform}:{browser}"
    raw = (req.headers.get("User-Agent") or "").lower()
    if not raw.strip():
        return ""
    p = (
        "win" if "windows" in raw
        else "mac" if ("macintosh" in raw or "mac os" in raw)
        else "android" if "android" in raw
        else "ios" if ("iphone" in raw or "ipad" in raw)
        else "other"
    )
    b = (
        "chrome" if ("chrome" in raw or "crios" in raw)
        else "firefox" if "firefox" in raw
        else "safari" if "safari" in raw
        else "edge" if "edg" in raw
        else "other"
    )
    return f"{p}:{b}"


def _build_cors_origins() -> list | str:
    raw = os.environ.get("CORS_ALLOWED_ORIGINS", "").strip()
    if raw:
        if raw == "*":
            if is_production():
                raise RuntimeError(
                    "CORS_ALLOWED_ORIGINS='*' ไม่อนุญาตใน production — "
                    "ระบุ origin จริง เช่น https://yourdomain.com"
                )
            return "*"
        return [o.strip() for o in raw.split(",") if o.strip()]
    base = os.environ.get("BASE_URL", "").rstrip("/")
    if base:
        origins = [base]
        # รองรับ Railway dev URL ด้วย (up.railway.app) ถ้า BASE_URL เป็น custom domain
        railway = os.environ.get("RAILWAY_STATIC_URL", "").rstrip("/")
        if railway and railway != base:
            origins.append(railway)
        return origins
    if is_production():
        raise RuntimeError(
            "BASE_URL (หรือ CORS_ALLOWED_ORIGINS) ไม่ได้ตั้งค่าใน production — "
            "ปฏิเสธการสตาร์ทแทนการใช้ wildcard CORS ร่วมกับ credentials"
        )
    return "*"  # dev fallback เท่านั้น

_cors_origins = _build_cors_origins()
socketio = SocketIO(cors_allowed_origins=_cors_origins, async_mode='threading', max_http_payload_size=2*1024*1024)
def get_client_ip() -> str:
    """Extracts client IP address safely.
    If the immediate connection (remote_addr) is from a trusted proxy / loopback
    (e.g. 127.0.0.1, ::1, or private IPv4/IPv6 networks like Cloudflare Tunnel / Docker),
    we inspect the 'CF-Connecting-IP' header or the first address in 'X-Forwarded-For'.
    Otherwise, if the connection comes directly from an untrusted / public IP,
    we return remote_addr to prevent header spoofing.
    """
    try:
        remote_addr = (request.remote_addr or "").strip()
    except Exception:
        remote_addr = ""
    if not remote_addr:
        return "127.0.0.1"

    try:
        remote_ip = ipaddress.ip_address(remote_addr)
        is_trusted_proxy = remote_ip.is_loopback or remote_ip.is_private
    except ValueError:
        return remote_addr

    if is_trusted_proxy:
        try:
            cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
            if cf_ip:
                ipaddress.ip_address(cf_ip)
                return cf_ip
        except Exception:
            pass

        try:
            xff = request.headers.get("X-Forwarded-For", "").strip()
            if xff:
                first_ip = xff.split(",")[0].strip()
                ipaddress.ip_address(first_ip)
                return first_ip
        except Exception:
            pass

    return remote_addr


_limiter_storage = os.environ.get("REDIS_URL", "memory://")
_limiter = Limiter(key_func=get_client_ip, storage_uri=_limiter_storage)

# ─── Online Users Registry ───────────────────────────────────
online_users_registry = {}  # sid -> username

# ─── OAuth2 States & LINE Linking Tokens (DB-backed — multi-worker safe) ────
# PENDING_LINE_LINKS และ _OAUTH_STATES เคยเป็น in-memory dict
# ตอนนี้ทุก read/write ผ่าน database เพื่อรองรับ multi-worker และ restart

# ยังคง export ชื่อเดิมเป็น compatibility shim (บาง route import โดยตรง)
PENDING_LINE_LINKS: dict = {}   # ไม่ใช้แล้ว — เก็บไว้แค่ไม่ให้ import error
_OAUTH_STATES: dict = {}        # ไม่ใช้แล้ว — เก็บไว้แค่ไม่ให้ import error


def _store_oauth_state(state: str, data: dict):
    """บันทึก OAuth state ลง DB."""
    try:
        database.oauth_state_store(state, data)
    except Exception as _e:
        logger.warning(f"[oauth_state] DB store failed, falling back to memory: {_e}")
        data["expires"] = time.time() + 600
        _OAUTH_STATES[state] = data


_RECENT_POPPED_STATES: dict = {}  # state -> (data, timestamp) for duplicate request resilience


def _pop_oauth_state(state: str) -> dict | None:
    """ดึง OAuth state จาก DB/Memory (ทนต่อการส่งคำขอซ้ำ/prefetch ภายใน 300 วินาที)."""
    now = time.time()
    if state in _RECENT_POPPED_STATES:
        cached_data, cached_ts = _RECENT_POPPED_STATES[state]
        if now - cached_ts < 300:
            return cached_data

    try:
        result = database.oauth_state_pop(state)
        if result is not None:
            _RECENT_POPPED_STATES[state] = (result, now)
            for k in list(_RECENT_POPPED_STATES.keys()):
                if now - _RECENT_POPPED_STATES[k][1] > 600:
                    _RECENT_POPPED_STATES.pop(k, None)
            return result
    except Exception as _e:
        logger.warning(f"[oauth_state] DB pop failed, falling back to memory: {_e}")
    entry = _OAUTH_STATES.get(state)
    if entry and entry.get("expires", 0) > time.time():
        _RECENT_POPPED_STATES[state] = (entry, now)
        return entry
    return None


def _delete_oauth_state(state: str):
    """ลบ OAuth state หลังจากใช้งานเสร็จสิ้นแล้ว."""
    try:
        database.oauth_state_delete(state)
    except Exception as _ose:
        logger.warning(f"[_delete_oauth_state] Failed to delete oauth state from DB: {_ose}")
    _OAUTH_STATES.pop(state, None)
    _RECENT_POPPED_STATES.pop(state, None)

# ─── OAuth2 Availability ─────────────────────────────────────
try:
    from oauth2_service import oauth2_service
    OAUTH2_AVAILABLE = True
except ImportError:
    OAUTH2_AVAILABLE = False
    oauth2_service = None
    logger.warning("⚠️ oauth2_service not available — per-user Google login disabled")

try:
    from google.oauth2 import id_token
    from google.auth.transport import requests as google_requests
    GOOGLE_AUTH_AVAILABLE = True
except ImportError:
    GOOGLE_AUTH_AVAILABLE = False
    id_token = None
    google_requests = None

# ─── VAPID Keys for Push Notifications ───────────────────────
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY")
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY")
# VAPID_CONTACT_EMAIL ใช้ email จริงจาก env หรือ derive จาก BASE_URL
def _vapid_contact_email() -> str:
    explicit = os.environ.get("VAPID_CONTACT_EMAIL", "").strip()
    if explicit and "@" in explicit:
        return explicit
    base = os.environ.get("BASE_URL", "").rstrip("/")
    if base:
        from urllib.parse import urlparse as _up
        host = _up(base).hostname or ""
        if host:
            return f"admin@{host}"
    return "admin@localhost"  # dev fallback เท่านั้น

VAPID_CLAIMS = {"sub": "mailto:" + _vapid_contact_email()}

if not VAPID_PUBLIC_KEY or not VAPID_PRIVATE_KEY:
    logger.warning("⚠️ VAPID_PUBLIC_KEY or VAPID_PRIVATE_KEY not set. Web Push Notifications are DISABLED.")


# ═══════════════════════════════════════════════════════════════
# Push Notifications
# ═══════════════════════════════════════════════════════════════

def send_push_notification(username, title, message, url='/', tag=None, extra=None):
    """Send a real-time push notification to a user's device via VAPID.
    คืนจำนวนอุปกรณ์ที่รับแจ้งเตือนสำเร็จ (0 = ผู้ใช้ไม่ได้เปิดรับแจ้งเตือน/ส่งไม่ได้) — extra = ฟิลด์เพิ่มใน payload เช่น {"call": True}"""
    subscriptions = database.get_push_subscriptions(username)
    if not subscriptions:
        return 0

    payload_data = {
        "title": title,
        "body": message,
        "url": url
    }
    if tag:
        payload_data["tag"] = tag
    if extra:
        payload_data.update(extra)
        
    payload = json.dumps(payload_data)

    delivered = 0
    for sub_json in subscriptions:
        try:
            subscription_info = json.loads(sub_json)
            webpush(
                subscription_info=subscription_info,
                data=payload,
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims=VAPID_CLAIMS.copy()
            )
            delivered += 1
        except WebPushException as ex:
            logger.error(f"WebPush error for {username}: {ex}")
            if ex.response is not None and ex.response.status_code in [404, 410]:
                database.remove_push_subscription(username, sub_json)
        except Exception as e:
            logger.error(f"General Push error for {username}: {e}")
    return delivered

def batch_send_push_notification(usernames, title, message, url='/'):
    """Send push notifications to multiple users in parallel."""
    if not usernames:
        return
    for uname in usernames:
        _executor.submit(send_push_notification, uname, title, message, url)


# ═══════════════════════════════════════════════════════════════
# Decorators
# ═══════════════════════════════════════════════════════════════

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนใช้งาน"}), 401
        return f(*args, **kwargs)
    return decorated_function

def is_platform_superadmin(username=None) -> bool:
    """True เฉพาะผู้ดูแลแพลตฟอร์มจริง (SUPERADMIN_USERS / email เจ้าของระบบ / role=='superadmin') เท่านั้น"""
    u = username if username is not None else session.get("user")
    if not u:
        return False
    return bool(is_superadmin_user(u))


def is_effective_org_admin(org_id, username=None) -> bool:
    """True ถ้าเป็น Platform Super Admin หรือเป็น Admin ขององค์กร org_id นี้จริง"""
    u = username if username is not None else session.get("user")
    if not u:
        return False
    if is_platform_superadmin(u):
        return True
    return bool(org_id and database.is_org_admin(org_id, u))


def has_org_permission(org_id, username, perm_key: str) -> bool:
    """Single Source of Truth สำหรับสิทธิ์ฟังก์ชันรายองค์กร:
    - Platform Super Admin หรือ เจ้าขององค์กร (Owner) → True เสมอ
    - ผู้ดูแลองค์กรทั่วไป (role == 'admin') และสมาชิกทั่วไป → อ่านค่าติ๊กจริงจาก org_member_settings เท่านั้น
      (เพื่อให้เจ้าขององค์กรสามารถถอดสิทธิ์บางอย่างออกจาก Admin ได้จริง)
    """
    u = username if username is not None else session.get("user")
    if not u:
        return False
    if is_platform_superadmin(u):
        return True
    if not org_id:
        return False
    if database.is_org_owner(org_id, u):
        return True
    st = database.get_user_setting(u, org_id=org_id) or {}
    return bool(st.get(perm_key))


def validate_invite_role_and_perms(org_id: int, inviter: str, role: str, raw_perms):
    """Validate invite role & pre-configured permissions against inviter's own authority.
    Returns (clean_role, clean_perms_or_none, error_message_or_none).
    - Only Owner / Platform Super Admin can invite as role='admin'.
    - Non-owner Admin cannot pre-grant any permission they do not hold themselves.
    - Always enforces KB permission hierarchy (view >= edit >= delete).
    """
    clean_role = "admin" if str(role or "").strip().lower() == "admin" else "member"
    is_owner = is_platform_superadmin(inviter) or bool(org_id and database.is_org_owner(org_id, inviter))
    if clean_role == "admin" and not is_owner:
        return None, None, "เฉพาะเจ้าขององค์กร (Owner) เท่านั้นที่เชิญในบทบาทผู้ดูแลองค์กรได้"

    clean_perms = database.sanitize_invite_permissions(raw_perms)
    if clean_perms is not None and not is_owner:
        for k, v in clean_perms.items():
            if v and not has_org_permission(org_id, inviter, k):
                return None, None, f"ไม่สามารถกำหนดสิทธิ์ '{k}' ที่คุณเองไม่มีในองค์กรนี้ได้"
    return clean_role, clean_perms, None


def can_access_financial(org_id, username=None) -> bool:
    """True สำหรับ Platform Super Admin, Org Owner, หรือสมาชิก/Admin ที่มีสิทธิ์ can_view_financial จริงในองค์กรนี้"""
    return has_org_permission(org_id, username, "can_view_financial")


def can_access_sales(org_id, username=None) -> bool:
    """True สำหรับ Platform Super Admin, Org Owner, หรือสมาชิก/Admin ที่มีสิทธิ์ can_manage_sales จริงในองค์กรนี้"""
    return has_org_permission(org_id, username, "can_manage_sales")


def notify_user_permissions_updated(username, org_id, reason: str = "permissions_updated") -> None:
    """Emit a real-time Socket.IO event to the affected user's personal room so their browser
    refreshes menus, tabs, and permissions immediately without requiring a manual page reload."""
    if not username:
        return
    try:
        targets = [username] if isinstance(username, str) else list(username)
        seen = set()
        for u in targets:
            u_clean = str(u or "").strip().lower()
            if not u_clean or u_clean in seen:
                continue
            seen.add(u_clean)
            socketio.emit(
                "permissions_updated",
                {"org_id": org_id, "reason": reason},
                room=f"user_{u_clean}",
            )
    except Exception as _emit_err:
        logger.debug(f"permissions_updated emit skipped: {_emit_err}")


def can_access_receipt_replacement(org_id, username=None) -> bool:
    """True สำหรับฝ่ายการเงิน/Admin หรือสมาชิกที่เปิดสิทธิ์ can_claim_expense ในองค์กรนี้"""
    u = username if username is not None else session.get("user")
    if not u or not org_id:
        return False
    if can_access_financial(org_id, u):
        return True
    st = database.get_user_setting(u, org_id=org_id) or {}
    return bool(st.get("can_claim_expense", True))


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนใช้งาน"}), 401
        me = session.get("user")
        # เฉพาะ Platform Super Admin เท่านั้น (ป้องกันบัญชี role='admin' ธรรมดาเข้าถึงเครื่องมือทั้งแพลตฟอร์ม)
        if not is_platform_superadmin(me):
            return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลระบบเท่านั้นที่มีสิทธิ์เข้าถึงส่วนนี้"}), 403
        return f(*args, **kwargs)
    return decorated_function

def org_admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนใช้งาน"}), 401
        me = session.get("user")
        org_id = get_current_org_id()
        if not org_id:
            return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
        if not is_effective_org_admin(org_id, me):
            return jsonify({"ok": False, "error": "เฉพาะ Admin องค์กรเท่านั้นที่มีสิทธิ์เข้าถึงส่วนนี้"}), 403
        return f(*args, **kwargs)
    return decorated_function

def can_manage_attendance(org_id, username=None) -> bool:
    """True สำหรับ Platform Super Admin, Org Owner, หรือสมาชิก/Admin ที่มีสิทธิ์ can_manage_attendance จริงในองค์กรนี้"""
    return has_org_permission(org_id, username, "can_manage_attendance")


def attendance_manager_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนใช้งาน"}), 401
        me = session.get("user")
        org_id = get_current_org_id()
        if not org_id:
            return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
        if can_manage_attendance(org_id, me):
            return f(*args, **kwargs)
        return jsonify({"ok": False, "error": "เฉพาะผู้ที่มีสิทธิ์จัดการเวลาเข้างานหรือเจ้าขององค์กรเท่านั้น"}), 403
    return decorated_function


def leave_manager_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนใช้งาน"}), 401
        me = session.get("user")
        org_id = get_current_org_id()
        if not org_id:
            return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
        if has_org_permission(org_id, me, "can_manage_leave"):
            return f(*args, **kwargs)
        return jsonify({"ok": False, "error": "เฉพาะผู้ที่มีสิทธิ์จัดการวันลาหรือเจ้าขององค์กรเท่านั้นที่มีสิทธิ์เข้าถึงส่วนนี้"}), 403
    return decorated_function


def is_superadmin_user(username):
    """Check if a username is in the SUPERADMIN_USERS list or is the authorized superadmin email."""
    if not username:
        return False
    
    # Authorized Super Admin email
    AUTHORIZED_SUPERADMIN = "mxmm2547@gmail.com"
    
    # Check if the user's email matches (need to retrieve user email)
    # Or if their username is in the hardcoded list from environment
    sa_users_str = os.environ.get("SUPERADMIN_USERS", "Admin")
    sa_users = [u.strip().lower() for u in sa_users_str.split(",") if u.strip()]
    
    # Check by username first
    if str(username).strip().lower() in sa_users:
        return True
        
    # Check by email or DB role
    settings = database.get_user_setting(username)
    if settings:
        if settings.get("email") == AUTHORIZED_SUPERADMIN:
            return True
        if settings.get("role") == "superadmin":
            return True
        
    return False

def qint(name, default, lo=1, hi=500):
    """อ่านเลขจาก query string แบบปลอดภัย: ไม่ใช่ตัวเลข → ค่าเริ่มต้น, เกินช่วง → ตัดเข้าช่วง (กัน limit=999999999 และ 500 จาก int('abc'))"""
    try:
        v = int(request.args.get(name, default))
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v))


def platform_admin_required(f):
    """เฉพาะผู้ดูแล 'แพลตฟอร์ม' (SUPERADMIN_USERS หรือ role=superadmin) เท่านั้น
    ใช้กับเส้นทางที่กระทบทุกองค์กร (ล้าง/ซิงก์คลังความรู้ทั้งระบบ, อ่าน/ลบแชตทุกองค์กร, ปิดบัญชีผู้ใช้ใดก็ได้,
    ตั้งคีย์ AI กลาง, สำรอง/ปรับแต่งฐานข้อมูล, อ่านล็อกเซิร์ฟเวอร์)
    เหตุผล: ผู้สร้างองค์กรทุกคน (สมัครได้สาธารณะ) ถูกตั้ง role=admin ใน user_settings จึงผ่าน admin_required
    ซึ่งหมายถึง 'แอดมินขององค์กรตัวเอง' ไม่ใช่ 'แอดมินของทั้งแพลตฟอร์ม'"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = session.get("user")
        if not user:
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนใช้งาน"}), 401
        st = database.get_user_setting(user) or {}
        if not (is_superadmin_user(user) or st.get("role") == "superadmin"):
            return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลแพลตฟอร์มเท่านั้น"}), 403
        return f(*args, **kwargs)
    decorated_function._platform_admin = True
    return decorated_function


def superadmin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = session.get("user")
        if not user:
            return jsonify({"ok": False, "error": "Unauthorized"}), 401
        # เฉพาะ Platform Super Admin เท่านั้น (ไม่รวม role='admin' ธรรมดา)
        if not is_platform_superadmin(user):
            return jsonify({"ok": False, "error": "Super admin only"}), 403
        return f(*args, **kwargs)
    return decorated_function

def safe_thread_target(target_fn):
    """Decorator to ensure thread-local Google context is cleared at the end of a background thread execution."""
    @wraps(target_fn)
    def wrapper(*args, **kwargs):
        try:
            return target_fn(*args, **kwargs)
        finally:
            try:
                from google_drive_service import google_manager
                google_manager.clear_context()
            except Exception:
                pass
    return wrapper


# ═══════════════════════════════════════════════════════════════
# Session / Org Helpers
# ═══════════════════════════════════════════════════════════════

def _set_session_org(username: str):
    """Resolve and store the correct org for a user after login."""
    orgs = database.get_user_orgs(username)
    if orgs:
        # Prioritize org where user is admin
        admin_orgs = [o for o in orgs if o.get("role") == "admin"]
        if admin_orgs:
            session["org_id"] = admin_orgs[0]["id"]
            session["org_role"] = admin_orgs[0]["role"]
        else:
            session["org_id"] = orgs[0]["id"]
            session["org_role"] = orgs[0]["role"]
    else:
        # User ไม่มี org — ไม่ auto-join ที่ไหน (ต้องรอถูกเชิญหรือสร้าง org ใหม่)
        # เดิม fallback เข้า org_id=1 อัตโนมัติ ซึ่งข้ามตรวจ quota/whitelist (security issue)
        session["org_id"] = None
        session["org_role"] = None

def get_current_org_id():
    """Return the org_id for the current request session, with optimized membership checking."""
    username = session.get("user")
    if not username:
        return None

    org_id = session.get("org_id")
    # Optimize: If we have an org_id in session and it's already verified in this request context, skip DB
    if org_id:
        # Simple cache in request context to prevent multiple DB hits in same request
        if getattr(request, f"_org_verified_{org_id}", False):
            return org_id
            
        try:
            conn = database._get_conn()
            try:
                exists = conn.execute(
                    "SELECT 1 FROM organization_members WHERE username=? COLLATE NOCASE AND organization_id=?",
                    (username, org_id)
                ).fetchone()
            finally:
                conn.close()
            
            if exists:
                setattr(request, f"_org_verified_{org_id}", True)
                return org_id
            else:
                _set_session_org(username)
        except Exception as _ove:
            logger.error(f"[get_current_org_id] Membership verification failed for user={username} org={org_id}: {_ove}")
            return None
    elif "org_id" not in session:
        _set_session_org(username)
        
    return session.get("org_id")


# ═══════════════════════════════════════════════════════════════
# Knowledge Base Authorization Helpers
# ═══════════════════════════════════════════════════════════════

def can_edit_knowledge_base():
    user = session.get("user")
    if not user:
        return False
    org_id = get_current_org_id()
    return has_org_permission(org_id, user, "can_edit_kb")

def can_view_knowledge_base():
    user = session.get("user")
    if not user:
        return False
    org_id = get_current_org_id()
    return has_org_permission(org_id, user, "can_view_kb")

def user_can_access_kb_file(user, org_id, file_info) -> bool:
    """สิทธิ์เข้าถึงไฟล์ในคลังความรู้ = มีสิทธิ์ can_view_kb และเห็นหมวดของไฟล์นั้น (รวมสิทธิ์ตามแผนก)"""
    if not user or not file_info:
        return False
    try:
        if is_platform_superadmin(user) or (org_id and database.is_org_owner(org_id, user)):
            return True
        if not has_org_permission(org_id, user, "can_view_kb"):
            return False
        cat = str(file_info.get("category_id") or "").strip()
        if not cat:
            return True
        if is_effective_org_admin(org_id, user):
            return True
        visible = {str(c["id"]) for c in database.get_categories(user, org_id=org_id)}
        return cat in visible
    except Exception:
        return False  # ตรวจไม่ได้ → ปฏิเสธไว้ก่อน


def can_delete_knowledge_base():
    user = session.get("user")
    if not user:
        return False
    org_id = get_current_org_id()
    return has_org_permission(org_id, user, "can_delete_kb")

def is_admin():
    return "user" in session and session.get("role") in ("admin", "superadmin")

def get_rag_filter(username, org_id=None):
    """Constructs a ChromaDB filter to restrict AI search based on category permissions and org.
    
    IMPORTANT: org_id should always be passed explicitly from the calling context (get_current_org_id()).
    Fallback to None means no org filter applied (superadmin scenario only).
    """
    if not username:
        return None

    if is_platform_superadmin(username) or (org_id is not None and database.is_org_owner(org_id, username)):
        if org_id is not None:
            return {"organization_id": org_id}
        return {"organization_id": -1}  # Impossible org_id → returns no results

    if org_id is not None and is_effective_org_admin(org_id, username) and has_org_permission(org_id, username, "can_view_kb"):
        return {"organization_id": org_id}

    cats = database.get_categories(username, org_id=org_id)
    allowed_ids = []
    for c in cats:
        if c.get('id') is not None:
            # ChromaDB $in requires all values to be the same type.
            # Metadata stores category_id as strings, so use str only.
            allowed_ids.append(str(c['id']))

    org_clause = {"organization_id": org_id} if org_id is not None else None
    unassigned_filters = [{"category_id": ""}]

    if not org_clause:
        if not allowed_ids:
            return {"$or": unassigned_filters}
        return {"$or": [{"category_id": {"$in": allowed_ids}}, *unassigned_filters]}

    if not allowed_ids:
        return {"$and": [org_clause, {"$or": unassigned_filters}]}

    res = {
        "$and": [
            org_clause,
            {"$or": [{"category_id": {"$in": allowed_ids}}, *unassigned_filters]}
        ]
    }
    logger.debug(f"[RAG filter] user={username} org={org_id} allowed_categories={len(allowed_ids)//2}")
    return res


# ═══════════════════════════════════════════════════════════════
# Gemini API Key Helpers
# ═══════════════════════════════════════════════════════════════

def _get_gemini_api_key() -> str | None:
    return os.environ.get("GEMINI_API_KEY", "").strip() or None

def _configure_gemini(api_key: str):
    pass  # google-genai ใหม่สร้าง client ต่อ session — ไม่มี configure() แบบ global


# ═══════════════════════════════════════════════════════════════
# File Validation
# ═══════════════════════════════════════════════════════════════

def detect_safe_image_format(header: bytes) -> tuple[str, str] | None:
    """Detect real raster image format from magic bytes (handles phone/bank apps that save PNG/WebP/HEIC as .jpg)."""
    if not header:
        return None
    if header.startswith(b'\xff\xd8\xff') or b'\xff\xd8\xff' in header[:16]:
        return ".jpg", "image/jpeg"
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        return ".png", "image/png"
    if header.startswith(b'RIFF') and len(header) >= 12 and header[8:12] == b'WEBP':
        return ".webp", "image/webp"
    if header.startswith(b'GIF87a') or header.startswith(b'GIF89a'):
        return ".gif", "image/gif"
    if header.startswith(b'BM'):
        return ".bmp", "image/bmp"
    if header.startswith(b'II*\x00') or header.startswith(b'MM\x00*'):
        return ".tiff", "image/tiff"
    if len(header) >= 12 and header[4:8] == b'ftyp':
        brand = header[8:12].lower()
        if brand in (b'heic', b'heix', b'hevc', b'hevx', b'mif1', b'msf1', b'avif', b'avis'):
            return ".heic", "image/heic"
    return None


def validate_uploaded_file(file_stream, filename) -> tuple[bool, str]:
    """
    Validates an uploaded file strictly based on:
    1. Extension check against ALLOWED_EXTENSIONS
    2. Deep Magic Bytes / File Signature verification
    3. Null-byte & Windows PE / ELF / Mach-O executable payload prevention
    """
    if not filename:
        return False, "ไม่พบชื่อไฟล์"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"ไม่รองรับนามสกุลไฟล์ {ext}"
    try:
        header = file_stream.read(2048)
        file_stream.seek(0)
    except Exception as e:
        return False, f"ไม่สามารถอ่านข้อมูลโครงสร้างไฟล์ได้: {e}"

    if not header:
        return False, "ไฟล์ว่างเปล่า (0 Bytes)"

    # 🛡️ Global Executable & Script Signature Blocker (even if renamed to allowed extension)
    if header.startswith(b'MZ') or header.startswith(b'\x7fELF') or header.startswith(b'\xca\xfe\xba\xbe'):
        return False, "ตรวจพบลายเซ็นต์ไฟล์โปรแกรม Executable / Binary ที่เป็นอันตราย"
    hdr_low = header[:512].lstrip().lower()
    if (
        hdr_low.startswith(b'<?php')
        or hdr_low.startswith(b'#!')
        or hdr_low.startswith(b'<svg')
        or hdr_low.startswith(b'<!doctype html')
        or hdr_low.startswith(b'<html')
        or b'<script' in header.lower()
    ):
        return False, "ตรวจพบโค้ดสคริปต์แฝงในไฟล์อัปโหลด"

    # Plain text / CSV / Markdown
    if ext in ['.txt', '.csv', '.md']:
        if b'\x00' in header:
            return False, "โครงสร้างไฟล์ขัดแย้งกับข้อความธรรมดา (พบโค้ดไบนารีแฝงในไฟล์)"

    # PDF
    elif ext == '.pdf':
        if not header.lstrip().startswith(b'%PDF'):
            return False, "โครงสร้างไฟล์ PDF ไม่ถูกต้อง (ลายเซ็นต์ไฟล์ไม่ตรงกับมาตรฐาน %PDF)"

    # Images: accept any safe raster image signature (many phone/bank apps export PNG/WebP/HEIC under .jpg/.jpeg)
    elif ext in ['.png', '.jpg', '.jpeg', '.jfif', '.webp', '.gif', '.bmp', '.tiff', '.heic', '.heif']:
        if not detect_safe_image_format(header):
            return False, "ไฟล์รูปภาพเสียหายหรือไม่ใช่ไฟล์รูปภาพที่รองรับ"

    # Office Documents (ZIP container PK\x03\x04 or legacy OLE b'\xd0\xcf\x11\xe0')
    elif ext in ['.doc', '.docx', '.xls', '.xlsx']:
        if not (header.startswith(b'PK\x03\x04') or header.startswith(b'\xd0\xcf\x11\xe0')):
            return False, "โครงสร้างไฟล์เอกสาร Office ไม่ถูกต้อง"

    # Audio & Video
    elif ext in ['.wav', '.avi']:
        if not (header.startswith(b'RIFF') and len(header) >= 12 and (header[8:12] == b'WAVE' or header[8:12] == b'AVI ')):
            return False, "โครงสร้างไฟล์ Audio/Video RIFF ไม่ถูกต้อง"
    elif ext == '.mp3':
        # ID3 tag or MPEG sync word (0xFFE or 0xFFF)
        has_id3 = header.startswith(b'ID3')
        has_sync = len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0
        if not (has_id3 or has_sync):
            return False, "โครงสร้างไฟล์ MP3 ไม่ถูกต้อง"
    elif ext in ['.mp4', '.m4a', '.mov']:
        # ISO Base Media File Format (ftyp box within first 32 bytes)
        if b'ftyp' not in header[:32]:
            return False, "โครงสร้างไฟล์ Media (MP4/M4A/MOV) ไม่ถูกต้อง"
    elif ext in ['.webm', '.mkv']:
        # Matroska / WebM EBML header (0x1A 0x45 0xDF 0xA3)
        if not header.startswith(b'\x1a\x45\xdf\xa3'):
            return False, "โครงสร้างไฟล์ WebM ไม่ถูกต้อง"
    elif ext == '.ogg':
        if not header.startswith(b'OggS'):
            return False, "โครงสร้างไฟล์ OGG ไม่ถูกต้อง"

    return True, ""


# ═══════════════════════════════════════════════════════════════
# URL Safety (SSRF Prevention)
# ═══════════════════════════════════════════════════════════════

def _is_safe_url(url: str, allowed_ports: tuple = (80, 443)) -> bool:
    """Block SSRF: resolve DNS and ensure all resolved IP addresses are public (P1-2)."""
    import socket
    import ipaddress
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False

        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port not in allowed_ports:
            return False

        host = parsed.hostname or ""
        if not host:
            return False

        blocked_hostnames = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
        if host.lower() in blocked_hostnames:
            return False

        # Resolve host to IP addresses (IPv4 & IPv6)
        try:
            addr_infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        except (socket.gaierror, socket.herror, OSError):
            return False

        if not addr_infos:
            return False

        for addr in addr_infos:
            ip_str = addr[4][0]
            ip = ipaddress.ip_address(ip_str)
            if (
                ip.is_private or
                ip.is_loopback or
                ip.is_link_local or
                ip.is_reserved or
                ip.is_multicast or
                ip.is_unspecified
            ):
                return False

        return True
    except Exception:
        return False


# ═══════════════════════════════════════════════════════════════
# Weather Cache & Context
# ═══════════════════════════════════════════════════════════════

_weather_cache = {"data": "กำลังเตรียมข้อมูลสภาพอากาศ...", "timestamp": 0}

def update_weather_background():
    """Fetch Bangkok weather in background to prevent blocking chat."""
    global _weather_cache
    import requests
    
    WMO_CODES = {
        0: "ท้องฟ้าแจ่มใส", 1: "ท้องฟ้าโปร่ง", 2: "มีเมฆบางส่วน", 3: "เมฆมาก",
        45: "หมอกลง", 48: "หมอกน้ำค้างแข็ง",
        51: "ฝนปรอยๆ", 53: "ฝนปรอยๆ", 55: "ฝนปรอยๆ หนาแน่น",
        61: "ฝนตกเล็กน้อย", 63: "ฝนตกปานกลาง", 65: "ฝนตกหนัก",
        80: "ฝนซู่เล็กน้อย", 81: "ฝนซู่ปานกลาง", 82: "ฝนซู่รุนแรง",
        95: "พายุฝนฟ้าคะนอง",
    }
    
    try:
        w_url = "https://api.open-meteo.com/v1/forecast?latitude=13.75&longitude=100.51&current=temperature_2m,weather_code&timezone=Asia%2FBangkok"
        aq_url = "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=13.75&longitude=100.51&current=pm2_5&timezone=Asia%2FBangkok"
        
        temp = 32
        cond = "แจ่มใส"
        pm25 = 15
        
        try:
            w_res = requests.get(w_url, timeout=5).json()
            cur = w_res.get("current", {})
            temp = round(cur.get("temperature_2m", 32))
            cond = WMO_CODES.get(cur.get("weather_code", 0), "แจ่มใส")
        except Exception:
            pass
            
        try:
            aq_res = requests.get(aq_url, timeout=5).json()
            pm25 = aq_res.get("current", {}).get("pm2_5", 15)
        except Exception:
            pass
        
        _weather_cache["data"] = f"ขณะนี้ในกรุงเทพฯ: {cond}, อุณหภูมิ {temp}°C, PM2.5: {pm25} µg/m³"
        _weather_cache["timestamp"] = time.time()
        print("🌤️ Background Weather Synced", flush=True)
    except Exception as e:
        print(f"⚠️ Background Weather Notice: {e}", flush=True)

def get_weather_context():
    return _weather_cache["data"]


# ═══════════════════════════════════════════════════════════════
# Thai Holidays 2026-2027
# ═══════════════════════════════════════════════════════════════

THAI_HOLIDAYS_2026 = {
    # วันหยุดที่ตรงกับเสาร์อาทิตย์ ชดเชยวันทำงานถัดไป
    "2026-01-01": "วันขึ้นปีใหม่",
    "2026-03-03": "วันมาฆบูชา",
    "2026-04-06": "วันจักรี",
    "2026-04-13": "วันสงกรานต์",
    "2026-04-14": "วันสงกรานต์",
    "2026-04-15": "วันสงกรานต์",
    "2026-05-01": "วันแรงงานแห่งชาติ",
    "2026-05-04": "วันฉัตรมงคล",
    "2026-05-31": "วันวิสาขบูชา",
    "2026-06-01": "ชดเชยวันวิสาขบูชา",
    "2026-06-03": "วันเฉลิมพระชนมพรรษาพระราชินี",
    "2026-07-28": "วันเฉลิมพระชนมพรรษา ร.10",
    "2026-07-29": "วันอาสาฬหบูชา",
    "2026-07-30": "วันเข้าพรรษา",
    "2026-08-12": "วันแม่แห่งชาติ",
    "2026-10-13": "วันนวมินทรมหาราช",
    "2026-10-23": "วันปิยมหาราช",
    "2026-12-05": "วันพ่อแห่งชาติ",
    "2026-12-07": "ชดเชยวันพ่อแห่งชาติ",
    "2026-12-10": "วันรัฐธรรมนูญ",
    "2026-12-31": "วันสิ้นปี",
    # 2027
    "2027-01-01": "วันขึ้นปีใหม่",
    "2027-02-21": "วันมาฆบูชา",
    "2027-02-22": "ชดเชยวันมาฆบูชา",
    "2027-04-06": "วันจักรี",
    "2027-04-13": "วันสงกรานต์",
    "2027-04-14": "วันสงกรานต์",
    "2027-04-15": "วันสงกรานต์",
    "2027-05-01": "วันแรงงานแห่งชาติ",
    "2027-05-03": "ชดเชยวันแรงงานแห่งชาติ",
    "2027-05-04": "วันฉัตรมงคล",
    "2027-05-20": "วันวิสาขบูชา",
    "2027-06-03": "วันเฉลิมพระชนมพรรษาพระราชินี",
    "2027-07-18": "วันอาสาฬหบูชา",
    "2027-07-19": "วันเข้าพรรษา และชดเชยวันอาสาฬหบูชา",
    "2027-07-28": "วันเฉลิมพระชนมพรรษา ร.10",
    "2027-08-12": "วันแม่แห่งชาติ",
    "2027-10-13": "วันนวมินทรมหาราช",
    "2027-10-23": "วันปิยมหาราช",
    "2027-10-25": "ชดเชยวันปิยมหาราช",
    "2027-12-05": "วันพ่อแห่งชาติ",
    "2027-12-06": "ชดเชยวันพ่อแห่งชาติ",
    "2027-12-10": "วันรัฐธรรมนูญ",
    "2027-12-31": "วันสิ้นปี",
}

def thai_day(iso):
    """2026-12-14 -> 14 ธ.ค."""
    try:
        _, m, d = str(iso)[:10].split("-")
        return f"{int(d)} " + "ม.ค. ก.พ. มี.ค. เม.ย. พ.ค. มิ.ย. ก.ค. ส.ค. ก.ย. ต.ค. พ.ย. ธ.ค.".split()[int(m) - 1]
    except (ValueError, IndexError):
        return str(iso)

def get_current_time():
    """Returns current time in Thailand (UTC+7)."""
    tz_thai = timezone(timedelta(hours=7))
    return datetime.now(tz_thai).strftime("%Y-%m-%d %H:%M:%S+07:00")


# ═══════════════════════════════════════════════════════════════
# Legacy Users (loaded from env)
# ═══════════════════════════════════════════════════════════════

def _load_legacy_users() -> dict:
    result = {}
    for key, val in os.environ.items():
        if key.startswith("LEGACY_USER_") and val:
            result[key[len("LEGACY_USER_"):].lower()] = val
    return result

USERS = _load_legacy_users()
if USERS:
    logger.warning(
        f"⚠️ LEGACY_USER_* env vars detected ({list(USERS.keys())}) — "
        "these use plain-text password comparison. Migrate users to DB accounts and remove these env vars."
    )


# ═══════════════════════════════════════════════════════════════
# Anti-CSRF Token Helper System
# ═══════════════════════════════════════════════════════════════

import secrets
import hmac

def get_or_create_csrf_token() -> str:
    """Retrieves or generates a secure cryptographically random CSRF token for current session."""
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_hex(32)
        session['_csrf_token'] = token
    return token

def validate_csrf_token(token_to_check: str) -> bool:
    """Validates CSRF token using constant-time comparison against current session token."""
    expected_token = session.get('_csrf_token')
    if not expected_token or not token_to_check:
        return False
    return hmac.compare_digest(expected_token, str(token_to_check))



# ===============================================================
# Signed File Access Tokens (LINE crawler previews & external sharing)
# ===============================================================

def generate_file_token(filename: str, purpose: str = "preview", expires_in: int = 86400 * 30) -> str:
    """Generate a tamper-proof HMAC token for file access (e.g. LINE crawler thumbnail preview)."""
    import hashlib
    secret = (os.environ.get("FLASK_SECRET_KEY") or os.environ.get("SECRET_KEY") or "orgchat-file-secret-key-file").encode()
    clean_fn = filename.replace("\\", "/").split("/")[-1]
    exp = int(time.time()) + expires_in
    data = f"{clean_fn}:{purpose}:{exp}".encode()
    sig = hmac.new(secret, data, hashlib.sha256).hexdigest()[:32]
    return f"{exp}_{sig}"


def verify_file_token(filename: str, purpose: str, token: str) -> bool:
    """Verify HMAC token and expiration."""
    if not token or "_" not in token:
        return False
    try:
        import hashlib
        clean_fn = filename.replace("\\", "/").split("/")[-1]
        secret = (os.environ.get("FLASK_SECRET_KEY") or os.environ.get("SECRET_KEY") or "orgchat-file-secret-key-file").encode()
        exp_str, sig = token.split("_", 1)
        exp = int(exp_str)
        if time.time() > exp:
            return False
        expected_data = f"{clean_fn}:{purpose}:{exp}".encode()
        expected_sig = hmac.new(secret, expected_data, hashlib.sha256).hexdigest()[:32]
        return hmac.compare_digest(sig, expected_sig)
    except Exception:
        return False


def sanitize_ai_output(text: str) -> str:
    """Sanitizes AI response to prevent accidental leakage of sensitive keys or tokens."""
    if not text or not isinstance(text, str):
        return text
    import re
    # Mask API Keys (OpenAI sk-..., Gemini AIzaSy..., Stripe sk_live_...)
    text = re.sub(r'sk-[a-zA-Z0-9]{20,}', '[REDACTED_API_KEY]', text)
    text = re.sub(r'AIzaSy[a-zA-Z0-9_\-]+', '[REDACTED_GEMINI_KEY]', text)
    text = re.sub(r'sk_live_[a-zA-Z0-9]{24,}', '[REDACTED_STRIPE_KEY]', text)
    text = re.sub(r'sk_test_[a-zA-Z0-9]{24,}', '[REDACTED_STRIPE_KEY]', text)
    return text


def convert_markdown_tables_to_text(text: str) -> str:
    """Converts raw Markdown tables (| ... |) into clean readable bullet lists for LINE / mobile."""
    if not text or not isinstance(text, str) or "|" not in text:
        return text
    import re
    table_pattern = re.compile(
        r'((?:^[ \t]*\|.+?\|[ \t]*(?:\r?\n|$))+)',
        re.MULTILINE
    )

    def format_table(match):
        table_text = match.group(0).strip()
        lines = [line.strip() for line in table_text.splitlines() if line.strip()]
        if len(lines) < 2:
            return table_text

        def parse_row(row_str):
            raw = row_str.strip()
            if raw.startswith('|'):
                raw = raw[1:]
            if raw.endswith('|'):
                raw = raw[:-1]
            return [c.strip() for c in raw.split('|')]

        header = parse_row(lines[0])
        start_idx = 1
        if len(lines) > 1 and re.match(r'^[ \t]*\|?[ \t]*(?::?-+:?[ \t]*\|?)+[ \t]*$', lines[1]):
            start_idx = 2

        data_rows = [parse_row(l) for l in lines[start_idx:]]
        if not data_rows:
            return table_text

        result_lines = []
        for row in data_rows:
            if not any(row):
                continue
            title = row[0] if len(row) > 0 and row[0] else '-'
            details = []
            for h_idx in range(1, max(len(header), len(row))):
                h_name = header[h_idx] if h_idx < len(header) else f"ข้อมูล {h_idx+1}"
                val = row[h_idx] if h_idx < len(row) else '-'
                if val and val != '-' and val != '–':
                    details.append(f"{h_name}: {val}")

            if details:
                result_lines.append(f"• 👤 {title}\n  " + "\n  ".join(details))
            else:
                result_lines.append(f"• 👤 {title}")

        return '\n'.join(result_lines)

    return table_pattern.sub(format_table, text)
