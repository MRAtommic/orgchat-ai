# -*- coding: utf-8 -*-
"""
Misc Blueprint — Health Check, Version, Manifest, Service Worker, Uploads,
Pages (index, dashboard, pricing, privacy, terms), Notifications, Debug Routes
"""
from flask import Blueprint, request, jsonify, render_template, render_template_string, send_from_directory, send_file, abort, redirect, session, current_app
import os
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
from datetime import datetime, timedelta
from functools import wraps
import logging

import database
import rag_engine
import notification_db
import billing

from routes.shared import (
    platform_admin_required,
    is_platform_superadmin, is_effective_org_admin,
    VERSION, socketio, _limiter, login_required, admin_required, superadmin_required,
    send_push_notification, batch_send_push_notification,
    get_weather_context, THAI_HOLIDAYS_2026, get_current_time,
    VAPID_PUBLIC_KEY,
    get_current_org_id, _get_gemini_api_key, is_superadmin_user,
    get_or_create_csrf_token,
    generate_file_token, verify_file_token,
    get_client_ip,
)

logger = logging.getLogger("OrgChatAI.Misc")

misc_bp = Blueprint('misc', __name__)

@misc_bp.route("/api/debug/routes")
@login_required
@platform_admin_required
def list_routes():
    import urllib.parse
    output = []
    for rule in current_app.url_map.iter_rules():
        methods = ','.join(rule.methods)
        line = urllib.parse.unquote(f"{rule.endpoint:25} {methods:20} {rule}")
        output.append(line)
    return "<pre>" + "\n".join(sorted(output)) + "</pre>"


@misc_bp.route("/api/version")
def get_version():
    return jsonify({"version": VERSION, "status": "online"})


def _safe_filename(filename: str) -> bool:
    """Block path traversal: reject filenames containing '..' or absolute path components."""
    if not filename:
        return False
    # Normalize path separators and check for traversal
    normalized = filename.replace('\\', '/')
    if '..' in normalized or normalized.startswith('/') or ':' in normalized:
        return False
    return True


def get_social_file_org_id(filename: str):
    """Find the organization_id associated with a social feed upload from the database."""
    clean = filename.split('/')[-1]
    try:
        conn = database._get_conn()
        try:
            row = conn.execute(
                'SELECT organization_id FROM posts WHERE attachments LIKE ? LIMIT 1',
                (f'%{clean}%',)
            ).fetchone()
            return row[0] if row else None
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"Error querying post org for {clean}: {e}")
        return None


@misc_bp.route('/uploads/social_feed/<path:filename>')
def serve_social_uploads(filename):
    if not _safe_filename(filename):
        abort(403)
    as_att = request.args.get('download') == '1'
    clean_name = filename
    if '_' in filename:
        parts = filename.split('_', 1)
        if parts[0].isdigit():
            clean_name = parts[1]

    # 1. Check if this is an authorized LINE preview fetch (for rendering card thumbnail inside LINE)
    preview_tok = request.args.get('preview_token')
    if preview_tok and verify_file_token(filename, "preview", preview_tok):
        res = send_from_directory('uploads/social_feed', filename, as_attachment=as_att, download_name=clean_name)
        res.headers['Cache-Control'] = 'public, max-age=86400'
        return res

    # 2. Require authentication and organization access check (P1-1: No User-Agent bypass)
    user = session.get("user")
    if not user:
        if request.is_json or request.headers.get('Accept') == 'application/json':
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนดูไฟล์ขององค์กร"}), 401
        target_path = request.full_path if request.query_string else request.path
        return redirect(f"/login?next={urllib.parse.quote(target_path)}")

    # 4. User is logged in: Verify organization membership (fail-closed if unmapped)
    post_org_id = get_social_file_org_id(filename)
    user_is_sa = is_superadmin_user(user)
    if post_org_id is None:
        if not user_is_sa:
            abort(403)
    elif not user_is_sa and not database.is_org_member(post_org_id, user):
        abort(403)

    # 5. Access authorized: Serve the file securely
    return send_from_directory('uploads/social_feed', filename, as_attachment=as_att, download_name=clean_name)


@misc_bp.route('/uploads/receipts_backup/<path:filename>')
@login_required
def serve_receipts_backup(filename):
    if not _safe_filename(filename):
        abort(403)
    user = session.get("user")
    if is_platform_superadmin(user):
        return send_from_directory('uploads/receipts_backup', filename)

    # 1. Signed token issued by org-scoped expense API
    tok = request.args.get("token")
    if tok and verify_file_token(filename, "receipt", tok):
        return send_from_directory('uploads/receipts_backup', filename)

    # 2. Org-prefixed path: org_<id>/YYYY/MM/<file>
    norm = filename.replace("\\", "/").lstrip("/")
    m_org = re.match(r"^org_(\d+)/", norm)
    if m_org:
        file_org_id = int(m_org.group(1))
        if database.is_org_member(file_org_id, user):
            from routes.shared import can_access_financial
            if can_access_financial(file_org_id, user):
                return send_from_directory('uploads/receipts_backup', filename)
        abort(403)

    # 3. Legacy unprefixed receipt path: check offline_upload_queue / drive_logs ownership
    base = os.path.basename(norm)
    conn = database._get_conn()
    try:
        row = conn.execute(
            "SELECT org_id, username FROM offline_upload_queue WHERE local_filepath LIKE ? OR original_filename = ? LIMIT 1",
            (f"%{base}", base),
        ).fetchone()
        if row and row[0] is not None:
            file_org_id = int(row[0])
            from routes.shared import can_access_financial
            if (row[1] and row[1].lower() == user.lower()) or (
                database.is_org_member(file_org_id, user)
                and can_access_financial(file_org_id, user)
            ):
                return send_from_directory('uploads/receipts_backup', filename)
    except Exception as e:
        logger.warning(f"serve_receipts_backup legacy lookup failed for {base}: {e}")
    finally:
        conn.close()

    abort(403)


@misc_bp.route('/uploads/profiles/<path:filename>')
@login_required
def serve_profile_uploads(filename):
    if not _safe_filename(filename):
        abort(403)
    user = session.get("user")
    if is_platform_superadmin(user):
        return send_from_directory('uploads/profiles', filename)

    base = os.path.basename(filename.replace("\\", "/"))
    if base.lower().startswith(f"{user.lower()}_"):
        return send_from_directory('uploads/profiles', filename)

    # Allow viewing profile photos of colleagues who share at least one organization
    conn = database._get_conn()
    try:
        owner_row = conn.execute(
            "SELECT username FROM user_profiles WHERE avatar_url LIKE ? OR background_url LIKE ? LIMIT 1",
            (f"%{base}", f"%{base}"),
        ).fetchone()
        if owner_row:
            owner = owner_row[0]
            if owner.lower() == user.lower():
                return send_from_directory('uploads/profiles', filename)
            shared_org = conn.execute(
                """
                SELECT 1 FROM organization_members m1
                JOIN organization_members m2 ON m1.organization_id = m2.organization_id
                WHERE lower(m1.username) = lower(?) AND lower(m2.username) = lower(?)
                LIMIT 1
                """,
                (user, owner),
            ).fetchone()
            if shared_org:
                return send_from_directory('uploads/profiles', filename)
    except Exception as e:
        logger.warning(f"serve_profile_uploads org lookup failed for {base}: {e}")
    finally:
        conn.close()

    abort(403)


@misc_bp.route('/uploads/group_chat/<path:filename>')
@login_required
def serve_group_chat_uploads(filename):
    if not _safe_filename(filename):
        abort(403)
    user = session.get("user")
    if is_platform_superadmin(user):
        return send_from_directory('uploads/group_chat', filename)

    base = os.path.basename(filename.replace("\\", "/"))
    if base.lower().startswith(f"{user.lower()}_"):
        return send_from_directory('uploads/group_chat', filename)

    conn = database._get_conn()
    try:
        rows = conn.execute(
            "SELECT room_id FROM room_messages WHERE attachments LIKE ? LIMIT 10",
            (f"%{base}%",),
        ).fetchall()
    finally:
        conn.close()

    for (room_id,) in rows:
        if room_id is not None and database.is_room_member(int(room_id), user):
            return send_from_directory('uploads/group_chat', filename)

    abort(403)


@misc_bp.route('/uploads/dm_chat/<path:filename>')
@login_required
def serve_dm_chat_uploads(filename):
    if not _safe_filename(filename):
        abort(403)
    user = session.get("user")
    if is_platform_superadmin(user):
        return send_from_directory('uploads/dm_chat', filename)

    base = os.path.basename(filename.replace("\\", "/"))
    if base.lower().startswith(f"{user.lower()}_"):
        return send_from_directory('uploads/dm_chat', filename)

    conn = database._get_conn()
    try:
        row = conn.execute(
            """
            SELECT 1 FROM private_messages
            WHERE attachments LIKE ?
              AND (lower(sender) = lower(?) OR lower(recipient) = lower(?))
            LIMIT 1
            """,
            (f"%{base}%", user, user),
        ).fetchone()
    finally:
        conn.close()

    if row:
        return send_from_directory('uploads/dm_chat', filename)

    abort(403)


@misc_bp.route('/uploads/group_profiles/<path:filename>')
@login_required
def serve_group_profile_uploads(filename):
    if not _safe_filename(filename):
        abort(403)
    user = session.get("user")
    if is_platform_superadmin(user):
        return send_from_directory('uploads/group_profiles', filename)

    base = os.path.basename(filename.replace("\\", "/"))
    conn = database._get_conn()
    try:
        rows = conn.execute(
            "SELECT id, organization_id FROM chat_rooms WHERE avatar_url LIKE ? LIMIT 10",
            (f"%{base}%",),
        ).fetchall()
    finally:
        conn.close()

    for room_id, room_org_id in rows:
        if (room_org_id and database.is_org_member(int(room_org_id), user)) or (
            room_id and database.is_room_member(int(room_id), user)
        ):
            return send_from_directory('uploads/group_profiles', filename)

    abort(403)


@misc_bp.route("/")
@misc_bp.route("/login")
def index():
    if request.path == "/login" and session.get("user"):
        return redirect("/")
    from flask import make_response
    google_client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
    user = session.get("user")
    is_admin = False
    is_superadmin = False
    is_org_admin = False
    if user:
        settings = database.get_user_setting(user)
        is_superadmin = bool(is_superadmin_user(user) or (settings and settings.get("role") == "superadmin"))
        is_admin = bool((settings and settings.get("role") in ("admin", "superadmin")) or is_superadmin)
        # Check org_role from session first, fallback to DB check
        is_org_admin = session.get("org_role") == "admin"
        if not is_org_admin:
            org_id_check = session.get("org_id") or get_current_org_id()
            if org_id_check:
                try:
                    is_org_admin = database.is_org_admin(org_id_check, user)
                    # Sync session if DB says admin but session didn't know
                    if is_org_admin and session.get("org_role") != "admin":
                        session["org_role"] = "admin"
                except Exception:
                    pass
    line_bot_id = os.environ.get("LINE_BOT_BASIC_ID", "").strip()
    
    org_id = get_current_org_id()
    biz_profile = database.get_org_profile(org_id) if org_id else None
    org_info = database.get_org(org_id) if org_id else None

    pending_2fa_challenge = None
    if not user and request.path == "/login" and request.args.get("require_2fa") == "1":
        import time as _t
        _ch = session.pop("pending_2fa_challenge", None)
        if isinstance(_ch, dict) and _ch.get("pre_auth_token") and float(_ch.get("expires_at") or 0) > _t.time():
            pending_2fa_challenge = {
                "pre_auth_token": _ch["pre_auth_token"],
                "totp_type": _ch.get("totp_type") or "authenticator",
                "has_email": bool(_ch.get("has_email")),
                "email_masked": _ch.get("email_masked") or "",
            }

    org_plan = billing.get_effective_plan(org_id) if org_id else "free"
    csrf_token = get_or_create_csrf_token()
    resp = make_response(render_template("index.html", google_client_id=google_client_id,
                           vapid_public_key=VAPID_PUBLIC_KEY, is_admin=is_admin, is_superadmin=is_superadmin,
                           is_org_admin=is_org_admin, line_bot_id=line_bot_id, biz_profile=biz_profile,
                           org_info=org_info, org_plan=org_plan, csrf_token=csrf_token,
                           holidays=THAI_HOLIDAYS_2026, pending_2fa_challenge=pending_2fa_challenge))
    # Prevent browser caching so sidebar renders correctly after login
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@misc_bp.route("/dashboard")
def expenses_link():
    """ลิงก์จากเมนู LINE: หน้ารายจ่ายอยู่ในแอปแล้ว ถ้ายังไม่เข้าสู่ระบบ แอปจะถามเอง"""
    return redirect("/#dashboard")


@misc_bp.route("/pricing")
def pricing_page():
    if session.get("user"):
        return redirect("/?view=plan")
    stripe_key = os.environ.get("STRIPE_SECRET_KEY", "")
    is_test_mode = stripe_key.startswith("sk_test_")
    return render_template("pricing.html", plans=billing.PLANS, plan_hierarchy=billing.PLAN_HIERARCHY, is_test_mode=is_test_mode)


@misc_bp.route("/privacy")
def privacy_page():
    return render_template("privacy.html")


@misc_bp.route("/terms")
def terms_page():
    return render_template("terms.html")


def _get_disabled_modules_safe(org_id):
    if not org_id:
        return []
    try:
        from db import org_security
        return org_security.get_disabled_modules(org_id)
    except Exception:
        return []


@misc_bp.route("/api/status")
@login_required
def status():
    provider = os.environ.get("AI_PROVIDER", "groq").lower()
    has_key = False
    if provider == "gemini":
        from routes.shared import _get_gemini_api_key
        has_key = bool(_get_gemini_api_key())
    elif provider == "groq":
        has_key = bool(os.environ.get("GROQ_API_KEY"))
    elif provider == "ollama":
        has_key = True # Local
        
    stats = rag_engine.kb_stats()
    quota_info = rag_engine.get_quota_status()
    
    user = session.get("user")
    is_superadmin = is_superadmin_user(user) if user else False
    
    org_id = get_current_org_id()
    user_settings = database.get_user_setting(user, org_id=org_id) or {}
    org_role = session.get("org_role")
    if user and org_id:
        try:
            if database.is_org_admin(org_id, user):
                org_role = "admin"
                session["org_role"] = "admin"
            elif database.is_org_member(org_id, user):
                org_role = "member"
                session["org_role"] = "member"
            else:
                org_role = None
                session["org_role"] = None
        except Exception:
            pass

    is_org_owner = bool(org_id and user and database.is_org_owner(org_id, user))
    _full_perm = bool(is_superadmin or is_org_owner)
    _tl_scope = database.get_team_lead_scope(org_id, user) if (org_id and user) else {"is_team_lead": False}
    _is_team_lead = bool(_tl_scope.get("is_team_lead"))
    response = jsonify({
        "api_key_set": has_key,
        "quota_info": quota_info,
        "provider": provider,
        "is_admin": user_settings.get("role") == "admin",
        "is_superadmin": is_superadmin,
        "is_org_owner": is_org_owner,
        "is_team_lead": _is_team_lead,
        "can_view_kb": _full_perm or bool(user_settings.get("can_view_kb")),
        "can_edit_kb": _full_perm or bool(user_settings.get("can_edit_kb")),
        "can_delete_kb": _full_perm or bool(user_settings.get("can_delete_kb")),
        "can_view_financial": _full_perm or bool(user_settings.get("can_view_financial")),
        "can_manage_leave": _full_perm or bool(user_settings.get("can_manage_leave")),
        "can_view_leave_calendar": _full_perm or bool(user_settings.get("can_view_leave_calendar")),
        "can_manage_attendance": _full_perm or bool(user_settings.get("can_manage_attendance")),
        "can_broadcast_line": _full_perm or bool(user_settings.get("can_broadcast_line")),
        "can_manage_peak": _full_perm or bool(user_settings.get("can_manage_peak")),
        "can_issue_salary_cert": _full_perm or bool(user_settings.get("can_issue_salary_cert")),
        "can_manage_sales": _full_perm or bool(user_settings.get("can_manage_sales")),
        "can_use_ai": bool(user_settings.get("can_use_ai", True)),
        "can_claim_expense": bool(user_settings.get("can_claim_expense", True)),
        "user": session.get("user"),
        "app_settings": database.get_all_app_settings(),
        "server_time": get_current_time(),
        "org_id": org_id,
        "org_role": org_role,
        "has_org": org_id is not None,
        "org_plan": billing.get_effective_plan(org_id) if org_id else None,
        "org_features": billing.get_plan_config(billing.get_effective_plan(org_id)).get("features", {}) if org_id else {},
        "disabled_modules": _get_disabled_modules_safe(org_id),
        **stats
    })

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@misc_bp.route("/api/ping")
def ping():
    return jsonify({"ok": True, "version": VERSION})


@misc_bp.route("/api/home/pending-approvals", methods=["GET"])
@login_required
def home_pending_approvals():
    """Return unified pending approvals (Leave + Expense) for the Home widget,
    strictly scoped to current org, user permissions, and enabled org modules."""
    from routes.shared import has_org_permission, can_access_financial, can_manage_attendance
    from db import org_security, org_features, attendance_settings

    username = session.get("user")
    org_id = get_current_org_id()
    if not username or not org_id:
        return jsonify({
            "ok": True, "show": False, "can_leave": False, "can_expense": False, "can_correction": False,
            "leave_count": 0, "expense_count": 0, "correction_count": 0, "total_count": 0,
            "leaves": [], "expenses": [], "corrections": [],
        })

    disabled = set(org_security.get_disabled_modules(org_id))
    can_leave = bool(has_org_permission(org_id, username, "can_manage_leave"))
    can_expense = bool(can_access_financial(org_id, username)) and ("dashboard" not in disabled)
    can_correction = bool(can_manage_attendance(org_id, username))

    if not can_leave and not can_expense and not can_correction:
        return jsonify({
            "ok": True, "show": False, "can_leave": False, "can_expense": False, "can_correction": False,
            "leave_count": 0, "expense_count": 0, "correction_count": 0, "total_count": 0,
            "leaves": [], "expenses": [], "corrections": [],
        })

    leaves = []
    leave_count = 0
    if can_leave:
        conn = database._get_conn()
        try:
            leave_count = int(conn.execute(
                "SELECT COUNT(*) FROM leave_requests WHERE org_id = ? AND status = 'pending' AND LOWER(COALESCE(username, '')) != LOWER(?)",
                (org_id, username),
            ).fetchone()[0] or 0)
            rows = conn.execute(
                """
                SELECT lr.id, lr.username, COALESCE(up.display_name, lr.username) AS display_name,
                       COALESCE(lr.leave_type, lr.type, 'ลา') AS leave_type,
                       lr.start_date, lr.end_date, lr.reason
                FROM leave_requests lr
                LEFT JOIN user_profiles up
                  ON LOWER(up.username) = LOWER(lr.username)
                WHERE lr.org_id = ? AND lr.status = 'pending' AND LOWER(COALESCE(lr.username, '')) != LOWER(?)
                ORDER BY lr.id DESC LIMIT 6
                """,
                (org_id, username),
            ).fetchall()
            seen_ids = set()
            for r in rows:
                if r[0] in seen_ids:
                    continue
                seen_ids.add(r[0])
                leaves.append({
                    "id": r[0],
                    "username": r[1],
                    "display_name": r[2] or r[1],
                    "leave_type": r[3] or "ลา",
                    "start_date": r[4] or "",
                    "end_date": r[5] or "",
                    "reason": (r[6] or "")[:80],
                })
        except Exception as e:
            logger.debug(f"home_pending_approvals leaves skipped: {e}")
        finally:
            conn.close()

    expenses = []
    expense_count = 0
    if can_expense:
        try:
            all_pending = [
                req for req in (org_features.list_requests(org_id, status="pending", limit=50) or [])
                if (req.get("requester") or "").strip().lower() != username.strip().lower()
            ]
            expense_count = len(all_pending)
            req_names = {}
            if all_pending:
                conn_e = database._get_conn()
                try:
                    for rq_u in {r.get("requester") for r in all_pending[:6] if r.get("requester")}:
                        row_u = conn_e.execute(
                            "SELECT display_name FROM user_profiles WHERE LOWER(username) = LOWER(?) LIMIT 1",
                            (rq_u,),
                        ).fetchone()
                        if row_u and row_u[0]:
                            req_names[rq_u.lower()] = row_u[0]
                except Exception:
                    pass
                finally:
                    conn_e.close()
            for req in all_pending[:6]:
                rq = req.get("requester") or ""
                expenses.append({
                    "id": req.get("id"),
                    "requester": rq,
                    "requester_name": req_names.get(rq.lower(), rq) if rq else "",
                    "title": (req.get("title") or "คำขอเบิกเงิน")[:80],
                    "amount": float(req.get("amount") or 0),
                    "attachment_count": len(req.get("attachments") or []),
                    "created_at": req.get("created_at") or "",
                })
        except Exception as e:
            logger.debug(f"home_pending_approvals expenses skipped: {e}")

    corrections = []
    correction_count = 0
    if can_correction:
        try:
            all_corr = [
                c for c in (attendance_settings.list_correction_requests(org_id, status="pending", limit=50) or [])
                if (c.get("username") or "").strip().lower() != username.strip().lower()
            ]
            correction_count = len(all_corr)
            corr_names = {}
            if all_corr:
                conn_c = database._get_conn()
                try:
                    for cu in {c.get("username") for c in all_corr[:6] if c.get("username")}:
                        ru = conn_c.execute(
                            "SELECT display_name FROM user_profiles WHERE LOWER(username) = LOWER(?) LIMIT 1",
                            (cu,),
                        ).fetchone()
                        if ru and ru[0]:
                            corr_names[cu.lower()] = ru[0]
                finally:
                    conn_c.close()
            for c in all_corr[:6]:
                cu = c.get("username") or ""
                corrections.append({
                    "id": c.get("id"),
                    "username": cu,
                    "display_name": corr_names.get(cu.lower(), cu),
                    "target_date": c.get("target_date") or "",
                    "requested_check_in": c.get("requested_check_in") or "",
                    "requested_check_out": c.get("requested_check_out") or "",
                    "reason": (c.get("reason") or "")[:80],
                })
        except Exception as e:
            logger.debug(f"home_pending_approvals corrections skipped: {e}")

    return jsonify({
        "ok": True,
        "show": True,
        "can_leave": can_leave,
        "can_expense": can_expense,
        "can_correction": can_correction,
        "leave_count": leave_count,
        "expense_count": expense_count,
        "correction_count": correction_count,
        "total_count": leave_count + expense_count + correction_count,
        "leaves": leaves,
        "expenses": expenses,
        "corrections": corrections,
    })


@misc_bp.route("/api/home/my-requests", methods=["GET"])
@login_required
def home_my_requests():
    """Return the current user's active/latest Leave & Expense requests for the Home tracker widget:
    - Pending requests: always shown
    - Decided leave requests: shown only while the leave date has not passed yet (end_date >= today)
    - Decided expense requests: shown only for 3 days after decision
    Strictly isolated to (current org, current user)."""
    from datetime import timedelta as _td
    from db import org_security, org_features

    username = session.get("user")
    org_id = get_current_org_id()
    if not username or not org_id:
        return jsonify({
            "ok": True, "show": False, "pending_count": 0, "total_count": 0,
            "leaves": [], "expenses": [], "items": [],
        })

    today_str = datetime.now().strftime("%Y-%m-%d")
    expense_recent_cutoff = (datetime.now() - _td(days=3)).strftime("%Y-%m-%d")

    disabled = set(org_security.get_disabled_modules(org_id))
    leaves = []
    expenses = []
    conn = database._get_conn()
    try:
        # 1. User's own active/upcoming leave requests in current org (exclude past decided leaves)
        rows = conn.execute(
            """
            SELECT lr.id,
                   COALESCE(lr.leave_type, lr.type, 'ลา') AS leave_type,
                   lr.start_date, lr.end_date, lr.reason,
                   COALESCE(lr.status, 'pending') AS status,
                   lr.approved_by,
                   COALESCE(up.display_name, lr.approved_by, '') AS approver_name,
                   COALESCE(lr.approver_note, '') AS approver_note,
                   COALESCE(lr.timestamp, '') AS ts
            FROM leave_requests lr
            LEFT JOIN user_profiles up
              ON lr.approved_by IS NOT NULL AND lr.approved_by != '' AND LOWER(up.username) = LOWER(lr.approved_by)
            WHERE lr.org_id = ?
              AND LOWER(lr.username) = LOWER(?)
              AND (
                LOWER(COALESCE(lr.status, 'pending')) = 'pending'
                OR COALESCE(NULLIF(lr.end_date, ''), lr.start_date, '') >= ?
              )
            ORDER BY CASE WHEN LOWER(COALESCE(lr.status, 'pending')) = 'pending' THEN 0 ELSE 1 END,
                     lr.id DESC
            LIMIT 8
            """,
            (org_id, username, today_str),
        ).fetchall()
        seen_ids = set()
        for r in rows:
            if r[0] in seen_ids:
                continue
            seen_ids.add(r[0])
            leaves.append({
                "kind": "leave",
                "id": r[0],
                "leave_type": r[1] or "ลา",
                "start_date": r[2] or "",
                "end_date": r[3] or "",
                "reason": (r[4] or "")[:80],
                "status": (r[5] or "pending").lower(),
                "approver": r[6] or "",
                "approver_name": r[7] or r[6] or "",
                "note": (r[8] or "")[:100],
                "timestamp": str(r[9] or ""),
            })

        # 2. User's own pending or recently decided (<= 3 days) expense requests in current org
        if "dashboard" not in disabled:
            try:
                my_reqs = org_features.list_requests(org_id, requester=username, limit=12) or []
                active_reqs = []
                for req in my_reqs:
                    st = (req.get("status") or "pending").lower()
                    if st == "pending":
                        active_reqs.append(req)
                    else:
                        ts_day = str(req.get("decided_at") or req.get("created_at") or "")[:10]
                        if ts_day and ts_day >= expense_recent_cutoff:
                            active_reqs.append(req)
                approver_usernames = {req.get("approver") for req in active_reqs if req.get("approver")}
                approver_names = {}
                for au in approver_usernames:
                    try:
                        row_u = conn.execute(
                            "SELECT display_name FROM user_profiles WHERE LOWER(username) = LOWER(?) LIMIT 1",
                            (au,),
                        ).fetchone()
                        if row_u and row_u[0]:
                            approver_names[au.lower()] = row_u[0]
                    except Exception:
                        pass
                # Sort pending first, then newest id
                active_reqs.sort(key=lambda x: (0 if (x.get("status") or "pending").lower() == "pending" else 1, -(x.get("id") or 0)))
                for req in active_reqs[:8]:
                    app_u = req.get("approver") or ""
                    expenses.append({
                        "kind": "expense",
                        "id": req.get("id"),
                        "title": (req.get("title") or "คำขอเบิกเงิน")[:80],
                        "detail": (req.get("detail") or "")[:120],
                        "amount": float(req.get("amount") or 0),
                        "status": (req.get("status") or "pending").lower(),
                        "approver": app_u,
                        "approver_name": approver_names.get(app_u.lower(), app_u) if app_u else "",
                        "note": (req.get("note") or "")[:100],
                        "attachment_count": len(req.get("attachments") or []),
                        "timestamp": str(req.get("decided_at") or req.get("created_at") or ""),
                    })
            except Exception as e:
                logger.debug(f"home_my_requests expenses skipped: {e}")
    except Exception as e:
        logger.debug(f"home_my_requests error: {e}")
    finally:
        conn.close()

    # 3. User's own pending or recently decided (<= 3 days) attendance time-correction requests
    corrections = []
    try:
        from db import attendance_settings as _att_s
        my_corrs = _att_s.list_correction_requests(org_id, username=username, limit=10) or []
        for c in my_corrs:
            st = (c.get("status") or "pending").lower()
            if st != "pending":
                ts_day = str(c.get("decided_at") or c.get("created_at") or "")[:10]
                if not ts_day or ts_day < expense_recent_cutoff:
                    continue
            tm_parts = [p for p in [c.get("requested_check_in") and f"เข้า {c['requested_check_in']}", c.get("requested_check_out") and f"ออก {c['requested_check_out']}"] if p]
            corrections.append({
                "kind": "time_correction",
                "id": c.get("id"),
                "target_date": c.get("target_date") or "",
                "title": f"แก้เวลา {c.get('target_date') or ''}" + (f" ({' · '.join(tm_parts)})" if tm_parts else ""),
                "reason": (c.get("reason") or "")[:80],
                "status": st,
                "approver": c.get("approver") or "",
                "approver_name": c.get("approver") or "",
                "note": (c.get("approver_note") or "")[:100],
                "timestamp": str(c.get("decided_at") or c.get("created_at") or ""),
            })
    except Exception as _ce:
        logger.debug(f"home_my_requests corrections skipped: {_ce}")

    # Merge & sort: pending first, then newest decided (keep Home compact: max 5 items)
    merged = leaves + expenses + corrections
    pending_items = sorted([x for x in merged if x.get("status") == "pending"], key=lambda x: (x.get("timestamp") or "", x.get("id") or 0), reverse=True)
    decided_items = sorted([x for x in merged if x.get("status") != "pending"], key=lambda x: (x.get("timestamp") or "", x.get("id") or 0), reverse=True)
    items = (pending_items + decided_items)[:5]

    return jsonify({
        "ok": True,
        "show": len(items) > 0,
        "pending_count": len(pending_items),
        "total_count": len(merged),
        "leaves": leaves,
        "expenses": expenses,
        "corrections": corrections,
        "items": items,
    })


@misc_bp.route("/api/home/my-tasks", methods=["GET"])
@login_required
def home_my_tasks():
    """Return open Kanban cards assigned to the current user in the current org
    so the Home 'งานที่ยังไม่เสร็จ' card unifies Calendar Tasks + Kanban Cards."""
    from db import org_security

    username = (session.get("user") or "").strip()
    org_id = get_current_org_id()
    if not username or not org_id:
        return jsonify({"ok": True, "kanban_cards": []})

    disabled = set(org_security.get_disabled_modules(org_id))
    if "kanban" in disabled:
        return jsonify({"ok": True, "kanban_cards": []})

    cards_out = []
    is_board_adm = bool(is_platform_superadmin(username) or database.is_org_admin(org_id, username))
    visible_boards = database.kanban_list_boards(org_id, username=username, is_admin_override=is_board_adm)
    visible_board_ids = {int(b["id"]) for b in visible_boards}
    board_title_map = {int(b["id"]): (b.get("title") or "") for b in visible_boards}

    conn = database._get_conn()
    try:
        cols = conn.execute(
            "SELECT id, title, position, board_id FROM kanban_columns WHERE org_id = ? ORDER BY position ASC, id ASC",
            (org_id,),
        ).fetchall()
        col_map = {r[0]: (r[1] or "") for r in cols}
        col_board_map = {r[0]: r[3] for r in cols}
        done_keywords = ("เสร็จ", "done", "complete", "closed", "finished")
        done_col_ids = {
            r[0] for r in cols
            if any(k in (r[1] or "").lower() for k in done_keywords)
        }
        rows = conn.execute(
            """
            SELECT c.id, c.column_id, c.title, c.due_date, c.priority, c.assignee, col.title AS col_title
            FROM kanban_cards c
            JOIN kanban_columns col ON col.id = c.column_id
            WHERE col.org_id = ?
              AND COALESCE(c.is_done, 0) = 0
              AND c.assignee IS NOT NULL AND TRIM(c.assignee) != ''
            ORDER BY CASE WHEN c.due_date IS NULL OR c.due_date = '' THEN 1 ELSE 0 END,
                     c.due_date ASC, c.id DESC
            LIMIT 100
            """,
            (org_id,),
        ).fetchall()
        me_lower = username.lower()
        for r in rows:
            cid, col_id, title, due_date, priority, raw_assignees, col_title = r
            if col_id in done_col_ids:
                continue
            bid = col_board_map.get(col_id)
            if bid is not None and int(bid) not in visible_board_ids:
                continue
            assigned_list = [a.strip().lower() for a in str(raw_assignees or "").split(",") if a.strip()]
            if me_lower not in assigned_list:
                continue
            cards_out.append({
                "id": cid,
                "column_id": col_id,
                "board_id": bid,
                "board_title": board_title_map.get(int(bid), "") if bid is not None else "",
                "column_name": col_title or col_map.get(col_id, "Kanban"),
                "title": (title or "")[:120],
                "due_date": due_date or "",
                "priority": priority or "normal",
            })
            if len(cards_out) >= 8:
                break
    except Exception as e:
        logger.debug(f"home_my_tasks skipped: {e}")
    finally:
        conn.close()

    return jsonify({"ok": True, "kanban_cards": cards_out})


@misc_bp.route("/api/command-search", methods=["GET"])
@login_required
def global_command_search():
    """Global Ctrl+K Command Palette search across KB files, Wiki, Kanban, CRM, and Org Members.
    Strictly enforces org isolation, per-module RBAC, and org disabled_modules."""
    from routes.shared import has_org_permission, can_view_knowledge_base
    from db import org_security

    username = session.get("user")
    org_id = get_current_org_id()
    q = (request.args.get("q") or "").strip()[:80]
    empty = {"ok": True, "q": q, "files": [], "wiki": [], "kanban": [], "crm": [], "members": []}
    if not q or not org_id or not username:
        return jsonify(empty)

    q_lower = q.lower()
    like = f"%{q}%"
    disabled = set(org_security.get_disabled_modules(org_id))

    files_out = []
    wiki_out = []
    kanban_out = []
    crm_out = []
    members_out = []

    can_kb = bool(can_view_knowledge_base())
    can_sales = bool(has_org_permission(org_id, username, "can_manage_sales"))

    # 1. KB Files (strictly filtered by visible categories for this user in this org)
    if can_kb:
        try:
            vis_cats = database.get_categories(username, org_id=org_id) or []
            vis_ids = {str(c["id"]) for c in vis_cats}
            for f in (rag_engine.list_files(org_id=org_id) or []):
                cat_id = str(f.get("category_id") or "")
                if cat_id and cat_id not in vis_ids:
                    continue
                fname = f.get("name") or ""
                if q_lower in fname.lower():
                    files_out.append({
                        "file_id": f.get("file_id") or f.get("id") or "",
                        "name": fname,
                        "category": f.get("category_name") or "",
                    })
                    if len(files_out) >= 6:
                        break
        except Exception as e:
            logger.debug(f"global_search files error: {e}")

    conn = database._get_conn()
    try:
        # 2. Wiki pages
        if can_kb:
            try:
                rows = conn.execute(
                    """
                    SELECT id, title, author, updated_at
                    FROM wiki_pages
                    WHERE org_id = ? AND (title LIKE ? COLLATE NOCASE OR content LIKE ? COLLATE NOCASE)
                    ORDER BY updated_at DESC LIMIT 6
                    """,
                    (org_id, like, like),
                ).fetchall()
                wiki_out = [{"id": r[0], "title": r[1], "author": r[2] or ""} for r in rows]
            except Exception as e:
                logger.debug(f"global_search wiki error: {e}")

        # 3. Kanban cards
        if "kanban" not in disabled:
            try:
                is_kb_adm = bool(is_platform_superadmin(username) or database.is_org_admin(org_id, username))
                vis_boards = database.kanban_list_boards(org_id, username=username, is_admin_override=is_kb_adm)
                vis_bids = {int(b["id"]) for b in vis_boards}
                rows = conn.execute(
                    """
                    SELECT c.id, c.title, c.assignee, c.priority, c.is_done, col.board_id
                    FROM kanban_cards c
                    JOIN kanban_columns col ON col.id = c.column_id
                    WHERE col.org_id = ?
                      AND (c.title LIKE ? COLLATE NOCASE OR c.description LIKE ? COLLATE NOCASE OR c.assignee LIKE ? COLLATE NOCASE)
                    ORDER BY c.is_done ASC, c.id DESC LIMIT 20
                    """,
                    (org_id, like, like, like),
                ).fetchall()
                kanban_out = [
                    {"id": r[0], "title": r[1], "assignee": r[2] or "", "priority": r[3] or "normal", "is_done": bool(r[4])}
                    for r in rows
                    if r[5] is None or int(r[5]) in vis_bids
                ][:6]
            except Exception as e:
                logger.debug(f"global_search kanban error: {e}")

        # 4. CRM customers
        if can_sales and "crm" not in disabled:
            try:
                rows = conn.execute(
                    """
                    SELECT id, name, company, phone, email
                    FROM crm_customers
                    WHERE org_id = ? AND (
                        name LIKE ? COLLATE NOCASE OR company LIKE ? COLLATE NOCASE
                        OR phone LIKE ? COLLATE NOCASE OR email LIKE ? COLLATE NOCASE
                    )
                    ORDER BY id DESC LIMIT 6
                    """,
                    (org_id, like, like, like, like),
                ).fetchall()
                crm_out = [
                    {"id": r[0], "name": r[1], "company": r[2] or "", "phone": r[3] or "", "email": r[4] or ""}
                    for r in rows
                ]
            except Exception as e:
                logger.debug(f"global_search crm error: {e}")

        # 5. Organization members (within current org only)
        try:
            rows = conn.execute(
                """
                SELECT om.username, COALESCE(up.display_name, om.username) AS display_name,
                       COALESCE(up.department, '') AS department, COALESCE(up.position, '') AS position,
                       om.role
                FROM organization_members om
                LEFT JOIN user_profiles up
                  ON LOWER(up.username) = LOWER(om.username)
                WHERE om.organization_id = ? AND (
                    om.username LIKE ? COLLATE NOCASE
                    OR up.display_name LIKE ? COLLATE NOCASE
                    OR up.department LIKE ? COLLATE NOCASE
                    OR up.position LIKE ? COLLATE NOCASE
                )
                LIMIT 10
                """,
                (org_id, like, like, like, like),
            ).fetchall()
            seen_u = set()
            for r in rows:
                ukey = (r[0] or "").lower()
                if ukey in seen_u:
                    continue
                seen_u.add(ukey)
                members_out.append({
                    "username": r[0],
                    "display_name": r[1] or r[0],
                    "department": r[2] or "",
                    "position": r[3] or "",
                    "role": r[4] or "member",
                })
                if len(members_out) >= 6:
                    break
        except Exception as e:
            logger.debug(f"global_search members error: {e}")
    finally:
        conn.close()

    return jsonify({
        "ok": True,
        "q": q,
        "files": files_out,
        "wiki": wiki_out,
        "kanban": kanban_out,
        "crm": crm_out,
        "members": members_out,
    })


@misc_bp.route("/api/feedback", methods=["POST"])
@login_required
@_limiter.limit("10 per minute; 30 per hour")
def feedback():
    user = session.get("user")
    data = request.get_json(force=True)
    val = data.get("value", 0)
    database.save_feedback(user, val)
    return jsonify({"ok": True})


@misc_bp.route("/api/notifications", methods=["GET"])
@login_required
def get_notifications_route():
    user = session.get("user")
    org_id = get_current_org_id()
    notifs = notification_db.get_notifications(user, org_id=org_id)
    unread_count = sum(1 for n in notifs if not n.get('is_read'))
    return jsonify({"notifications": notifs, "unread_count": unread_count})


@misc_bp.route("/api/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_notif_read_route(notif_id):
    user = session.get("user")
    notification_db.mark_notification_read(notif_id, user, org_id=get_current_org_id())
    return jsonify({"ok": True})


@misc_bp.route("/api/notifications/read_all", methods=["POST"])
@login_required
def mark_all_read_route():
    user = session.get("user")
    notification_db.mark_all_notifications_read(user, org_id=get_current_org_id())
    return jsonify({"ok": True})


@misc_bp.route("/api/notifications/<int:notif_id>", methods=["DELETE"])
@login_required
def delete_notif_route(notif_id):
    user = session.get("user")
    notification_db.delete_notification(notif_id, user, org_id=get_current_org_id())
    return jsonify({"ok": True})


@misc_bp.route("/api/notifications/delete_all", methods=["DELETE"])
@login_required
def delete_all_notifs_route():
    user = session.get("user")
    notification_db.delete_all_notifications(user, org_id=get_current_org_id())
    return jsonify({"ok": True})


@misc_bp.route("/manifest.json")
def serve_manifest():
    return send_from_directory("static", "manifest.json")


@misc_bp.route('/sw.js')
def serve_sw():
    return send_from_directory('static', 'sw.js', mimetype='application/javascript')


@misc_bp.route('/favicon.ico')
def serve_favicon():
    """Serve favicon.ico to prevent 404 console errors."""
    static_dir = os.path.join(current_app.root_path, 'static')
    if os.path.exists(os.path.join(static_dir, 'favicon.ico')):
        return send_from_directory('static', 'favicon.ico')
    # Fallback to app icon if exists
    for icon_name in ['icon-192.png', 'icon.png', 'logo.png']:
        if os.path.exists(os.path.join(static_dir, icon_name)):
            return send_from_directory('static', icon_name, mimetype='image/png')
    return ('', 204)


# ═══════════════════════════════════════════════════════════════
# 🛡️ Security, Audit & FIM Routes (Chapter 1, 3, 4)
# ═══════════════════════════════════════════════════════════════

@misc_bp.route("/api/security/audit-logs")
@superadmin_required
def get_security_audit_logs():
    org_id = get_current_org_id() or 1
    logs = database.get_audit_logs(org_id=org_id, limit=60)
    return jsonify({"ok": True, "logs": logs})


@misc_bp.route("/api/security/health-status")
@superadmin_required
def get_security_health():
    """Retrieve system security health score and defensive telemetry."""
    org_id = get_current_org_id() or 1
    health_data = database.get_security_health_status(org_id=org_id)
    return jsonify({"ok": True, "health": health_data})


@misc_bp.route("/api/security/export-report")
@superadmin_required
def export_security_report():
    """Generate and send downloadable Security Audit & Compliance PDF Report."""
    from flask import send_file
    from pathlib import Path
    import export_service

    org_id = get_current_org_id() or 1
    user_orgs = database.get_user_orgs(session.get("user", "Admin"))
    org_name = user_orgs[0]["name"] if user_orgs else "Enterprise Workspace"

    health_data = database.get_security_health_status(org_id=org_id)
    audit_logs = database.get_audit_logs(org_id=org_id, limit=50)

    export_folder = Path("exports").resolve()
    pdf_path = export_service.export_security_audit_report_pdf(
        health_data=health_data,
        audit_logs=audit_logs,
        folder=export_folder,
        org_name=org_name
    )

    return send_file(
        str(pdf_path.resolve()),
        as_attachment=True,
        download_name=f"Security_Audit_Report_{datetime.now().strftime('%Y%m%d')}.pdf",
        mimetype="application/pdf"
    )


@misc_bp.route("/api/security/verify-integrity", methods=["POST"])
@superadmin_required
def verify_system_file_integrity():
    """Verify integrity of uploaded files and KB documents."""
    from pathlib import Path
    uploads_dir = Path("uploads")
    results = []
    if uploads_dir.exists():
        for f in uploads_dir.rglob("*"):
            if f.is_file():
                valid, msg = database.verify_file_integrity(str(f))
                results.append({
                    "file": f.name,
                    "valid": valid,
                    "status": msg
                })
    return jsonify({"ok": True, "files": results, "total_scanned": len(results)})


@misc_bp.route("/api/kb/anomalies")
@superadmin_required
def get_kb_anomalies():
    """Scan and detect duplicate documents, hash collisions, and file anomalies in knowledge base."""
    import rag_engine
    org_id = get_current_org_id() or 1
    scan_report = rag_engine.detect_kb_duplicates_and_anomalies(org_id=org_id)
    return jsonify(scan_report)


@misc_bp.route("/api/security/blacklist")
@superadmin_required
def get_security_blacklist():
    """Retrieve list of blacklisted IP addresses and reasons."""
    blacklisted = database.get_blacklisted_ips()
    return jsonify({"ok": True, "blacklist": blacklisted})


@misc_bp.route("/api/security/unblock-ip", methods=["POST"])
@superadmin_required
def unblock_security_ip():
    """Admin endpoint to unban an IP address."""
    user = session.get("user", "Admin")
    data = request.json or {}
    ip_to_unblock = data.get("ip_address", "").strip()
    if not ip_to_unblock:
        return jsonify({"ok": False, "error": "missing_ip"}), 400

    success = database.unblock_ip(ip_to_unblock)
    if success:
        database.log_audit_event(user, "SECURITY_IP_UNBLOCKED", f"Unblocked IP: {ip_to_unblock}", get_client_ip(), get_current_org_id() or 1)
        return jsonify({"ok": True, "message": f"ปลดบล็อค IP {ip_to_unblock} เรียบร้อยแล้ว"})
    return jsonify({"ok": False, "error": "not_found", "message": "ไม่พบ IP นี้ในรายการที่ถูกบล็อค"}), 404


@misc_bp.route("/api/security/mask-pii", methods=["POST"])
@superadmin_required
def test_mask_pii():
    """Test and preview PII data masking & anonymization on arbitrary text."""
    data = request.json or {}
    raw_text = data.get("text", "")
    masked_text, detected_items = database.mask_pii_data(raw_text)
    return jsonify({
        "ok": True,
        "original_text": raw_text,
        "masked_text": masked_text,
        "detected_items": detected_items,
        "count": len(detected_items)
    })


@misc_bp.route("/api/security/threat-intel")
@superadmin_required
def get_security_threat_intel():
    """Retrieve SOC threat intelligence and live incident aggregation."""
    org_id = get_current_org_id() or 1
    intel = database.get_security_threat_intel(org_id=org_id)
    return jsonify(intel)


@misc_bp.route("/api/security/analyze-behavior", methods=["POST"])
@superadmin_required
def analyze_user_behavior_endpoint():
    """Analyze behavioral risk score for a specific user and IP."""
    data = request.json or {}
    target_user = data.get("username", session.get("user", "Anonymous"))
    target_ip = data.get("ip_address", get_client_ip())
    analysis = database.analyze_user_threat_behavior(
        username=target_user,
        client_ip=target_ip,
        action="UEBA_AUDIT_QUERY",
        org_id=get_current_org_id() or 1
    )
    return jsonify({"ok": True, "analysis": analysis})


@misc_bp.route("/health")
def health_check():
    """Used by uptime monitors (UptimeRobot, etc.) — returns 200 if server is alive."""
    db_ok = False
    try:
        conn = database._get_conn(timeout=3)
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.close()
        conn.close()
        db_ok = True
    except Exception as e:
        logger.error(f"[HealthCheck] DB check failed ({database.DB_TYPE}): {e}")

    disk_free_mb = None
    disk_low = False
    try:
        import shutil as _shutil
        _data_path = os.environ.get("DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
        _usage = _shutil.disk_usage(_data_path)
        disk_free_mb = round(_usage.free / (1024 * 1024), 1)
        disk_low = disk_free_mb < 200.0
    except Exception:
        pass

    status = "ok" if db_ok else "degraded"
    return jsonify({
        "status": status,
        "db": db_ok,
        "db_type": database.DB_TYPE,
        "disk_free_mb": disk_free_mb,
        "disk_low": disk_low,
        "version": VERSION,
        "timestamp": datetime.now().isoformat(),
    }), 200 if db_ok else 503



