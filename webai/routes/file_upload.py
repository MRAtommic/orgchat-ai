# -*- coding: utf-8 -*-
"""
routes/file_upload.py — File Upload, Knowledge Files & Google Drive Blueprint
"""
from flask import Blueprint, request, jsonify, render_template, render_template_string, send_from_directory, send_file, abort, redirect, session, current_app, Response
from flask_socketio import emit, join_room, leave_room
from werkzeug.utils import secure_filename
from functools import wraps
from pathlib import Path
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
from bs4 import BeautifulSoup
import requests
http_requests = requests
import logging

from google import genai
from fpdf import FPDF

import database
import rag_engine
import export_service
import ai_providers
from db.sanitize import clean_label
import notification_db
import billing
import payment
from google_drive_service import google_manager, GoogleWorkspaceManager, get_bangkok_now
import google_drive_service
from task_tracker import db_task_tracker
from reconciliation_service import ReconciliationService
import settings_manager
from redis_manager import RedisManager
import web_crawler
import tts_engine

from routes.shared import (
    VERSION, socketio, _limiter, login_required, admin_required, org_admin_required,
    can_access_financial,
    PENDING_LINE_LINKS, _OAUTH_STATES, _store_oauth_state, _pop_oauth_state,
    send_push_notification, batch_send_push_notification,
    get_weather_context, THAI_HOLIDAYS_2026, get_current_time,
    VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_CLAIMS,
    OAUTH2_AVAILABLE, oauth2_service,
    _set_session_org, get_current_org_id,
    _get_gemini_api_key, _configure_gemini,
    can_edit_knowledge_base, can_view_knowledge_base, can_delete_knowledge_base, user_can_access_kb_file,
    is_admin, get_rag_filter,
    safe_thread_target, validate_uploaded_file,
    ALLOWED_EXTENSIONS, _is_safe_url,
    online_users_registry,
    USERS, superadmin_required,
    verify_file_token,
)

logger = logging.getLogger("OrgChatAI.File_upload")
_INGEST_SEM = threading.BoundedSemaphore(2)  # ประมวลผลไฟล์เข้าคลังพร้อมกันได้สูงสุด 2 ไฟล์

def strip_think_tags(text: str) -> str:
    """Removes reasoning <think>...</think> tags and unclosed thinking blocks from AI responses."""
    if not text:
        return ""
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', text, flags=re.DOTALL)
    cleaned = re.sub(r'<think>[\s\S]*', '', cleaned, flags=re.DOTALL)
    cleaned = re.sub(r'</think>', '', cleaned)
    return cleaned.strip()

def _err500(e: Exception, context: str = "") -> tuple:
    """log full exception แต่ส่ง generic message ให้ user เท่านั้น"""
    logger.error(f"[{context or 'File_upload'}] {type(e).__name__}: {e}", exc_info=True)
    return jsonify({"ok": False, "error": "เกิดข้อผิดพลาดภายในระบบ กรุณาลองใหม่อีกครั้ง"}), 500

file_bp = Blueprint('file_upload', __name__)

from routes.line_webhook import get_channel_access_token

@file_bp.route("/api/upload", methods=["POST"])
@login_required
@_limiter.limit("60 per minute; 300 per hour")
def upload():
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ในการอัปโหลดไฟล์ (ปิดการใช้งานโดยผู้ดูแลระบบ)"}), 403
    user = session.get("user", "Admin")
    import uuid
    files = request.files.getlist("files")
    dept = request.form.get("department", "General")
    category_id = request.form.get("category_id")
    
    org_id = get_current_org_id()
    # Convert category_id to int if present
    if category_id and category_id.isdigit():
        category_id = int(category_id)
        # Verify category belongs to this organization
        visible_categories = database.get_categories(user, org_id=org_id)
        if not any(c["id"] == category_id for c in visible_categories):
            return jsonify({"ok": False, "error": "ไม่พบคู่มือ/หมวดหมู่นี้ในองค์กรของคุณ"}), 403
    else:
        category_id = None

    if not files:
        return jsonify({"ok": False, "error": "ไม่พบไฟล์"}), 400
    _kb_plan = billing.get_effective_plan(org_id)
    _kb_limit = billing.get_plan_config(_kb_plan)["limits"]["kb_files"]
    if _kb_limit != -1:
        _current_kb = len([f for f in rag_engine.list_files() if f.get("organization_id", 1) == org_id])
        if _current_kb + len(files) > _kb_limit:
            _cfg = billing.get_plan_config(_kb_plan)
            return jsonify({
                "ok": False,
                "error": "kb_limit_reached",
                "message": f"Plan {_cfg['name']} อนุญาต KB ได้สูงสุด {_kb_limit} ไฟล์ (ปัจจุบัน {_current_kb} ไฟล์) กรุณาอัปเกรด Plan",
                "current_plan": _kb_plan,
            }), 403

    results = []
    for f in files:
        orig_name = clean_label(f.filename or "file", maxlen=120) or "file"
        # Strict security validation
        is_valid, err_msg = validate_uploaded_file(f, orig_name)
        if not is_valid:
            return jsonify({"ok": False, "error": f"ไฟล์ {orig_name} ไม่ปลอดภัย: {err_msg}"}), 400
        uid = str(uuid.uuid4())[:8]
        orig_suffix = Path(orig_name).suffix.lower()
        orig_stem = Path(orig_name).stem
        safe_stem = secure_filename(orig_stem)
        if not safe_stem:
            safe_stem = f"upload_{uid}"
        safe_name = f"{safe_stem}{orig_suffix}"
        
        save_path = rag_engine.UPLOAD_DIR / f"{uid}_{safe_name}"
        f.save(str(save_path))

        # ── ตรวจ duplicate ก่อน spawn thread (synchronous, fast) ──
        try:
            _meta = rag_engine._load_meta()
            # ซ้ำเฉพาะ "ในองค์กรเดียวกัน" — ไฟล์เนื้อหาเดียวกันขององค์กรอื่นไม่นับ
            if rag_engine._find_org_duplicate(_meta, save_path, get_current_org_id()):
                save_path.unlink(missing_ok=True)
                results.append({"file": orig_name, "status": "duplicate",
                                 "message": "ไฟล์นี้มีในระบบอยู่แล้ว"})
                continue
        except Exception as _dup_err:
            logger.error(f"[Upload] duplicate check error: {_dup_err}")

        # Use a thread for ingestion to keep the app responsive
        _ingest_org_id = get_current_org_id()
        @safe_thread_target
        @db_task_tracker("run_ingest")
        def run_ingest(path, name, d, cat, _oid=_ingest_org_id):
            try:
                result = rag_engine.ingest_file(path, original_name=name, department=d, category_id=cat, org_id=_oid)
                if result and result.get("status") == "ok":
                    _backup_to_drive(result.get("file_id"), path, name, cat, _oid, user)
                if result and result.get("status") not in ("duplicate", "error", "empty"):
                    # Send LINE push notification only to the mapped LINE groups of the organization
                    _tok = get_channel_access_token()
                    if _tok:
                        try:
                            import requests as _req
                            _groups = database.get_line_groups_for_org(_oid) or []
                            for _g in _groups:
                                _gid = _g.get("group_id")
                                if _gid:
                                    try:
                                        _req.post(
                                            "https://api.line.me/v2/bot/message/push",
                                            headers={"Content-Type": "application/json", "Authorization": f"Bearer {_tok}"},
                                            json={"to": _gid, "messages": [{"type": "text", "text": f"📢 เพิ่มไฟล์ใหม่เข้าคลังความรู้องค์กรแล้วค่ะ!\nไฟล์: {name}\nโดย: {user or 'Admin'}"}]},
                                            timeout=5
                                        )
                                    except Exception:
                                        pass
                        except Exception as _notify_err:
                            logger.error(f"Failed to send org upload notifications: {_notify_err}")
            except Exception as e:
                logger.error(f"❌ Background Ingest Error: {e}")

        def _bounded_ingest(*a, _fn=run_ingest):
            with _INGEST_SEM:   # อัปโหลดหลายไฟล์พร้อมกันจะเข้าคิว ไม่ฝังโมเดลพร้อมกันจน RAM หมด
                _fn(*a)
        thread = threading.Thread(target=_bounded_ingest, args=(save_path, orig_name, dept, category_id), daemon=True)
        thread.start()

        results.append({"file": orig_name, "status": "processing"})
        database.log_event(f"Started uploading file: {orig_name}", user=user, org_id=org_id)

    return jsonify({"ok": True, "results": results, "msg": "ไฟล์กำลังถูกประมวลผลในพื้นหลัง"})


def _backup_to_drive(file_id, path, name, category_id, org_id, username):
    """อัปโหลดสำเนาต้นฉบับขึ้น Google Drive ขององค์กร แล้วเก็บลิงก์ไว้ให้แหล่งอ้างอิงกดเปิดได้
    ล้มเหลวได้เงียบๆ (ไม่กระทบการนำเข้า) — ถ้าไม่ได้เชื่อม Drive จะใช้ตัวดูในระบบแทน
    หมวดที่จำกัดสิทธิ์/แผนก จะไม่เปิดลิงก์สาธารณะ"""
    try:
        from db import org_features
        from google_drive_service import google_manager
        import mimetypes
        if not file_id:
            return
        google_manager.set_context(username=username, org_id=org_id)
        try:
            if not google_manager.drive_service:
                return
            open_cat = org_features.category_is_open(category_id)
            with open(path, "rb") as fh:
                content = fh.read()
            mt = mimetypes.guess_type(name)[0] or "application/octet-stream"
            link, err = google_manager.upload_file(content, name, mt, org_id=org_id, username=username, make_public=open_cat)
            if link:
                rag_engine.set_file_drive_link(file_id, link)
                logger.info(f"[Upload] KB file '{name}' backed up to Drive (public={open_cat})")
            else:
                logger.info(f"[Upload] Drive backup skipped for '{name}': {err}")
        finally:
            google_manager.clear_context()
    except Exception as e:
        logger.info(f"[Upload] Drive backup skipped for '{name}': {e}")


@file_bp.route("/api/files")
@login_required
def list_files():
    if not can_view_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ในการเข้าถึงคลังข้อมูล"}), 403
    
    user = session.get("user", "Admin")
    org_id = get_current_org_id()
    all_files = rag_engine.list_files(org_id=org_id)
    
    # Get categories visible to this user
    visible_categories = database.get_categories(user, org_id=get_current_org_id())
    visible_cat_ids = {str(c["id"]) for c in visible_categories}
    
    # Filter files: visible if category is visible OR if file has no category
    filtered_files = []
    for f in all_files:
        cat_id = str(f.get("category_id") or "")
        if not cat_id or cat_id in visible_cat_ids:
            filtered_files.append(f)
            
    return jsonify({"files": filtered_files})


@file_bp.route("/api/files/<file_id>", methods=["DELETE"])
@login_required
def delete_file_route(file_id):
    if not can_delete_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ในการลบไฟล์ (ติดต่อผู้ดูแลระบบเพื่อขอสิทธิ์)"}), 403
    logger.info(f"🗑️ Deletion request for file_id: {file_id}")
    org_id = get_current_org_id()
    ok = rag_engine.delete_file(file_id, org_id=org_id)
    if ok:
        user = session.get("user", "Admin")
        database.log_event(f"Deleted file ID: {file_id}", user=user, org_id=org_id)
        return jsonify({"ok": True})
    logger.error(f"❌ Deletion failed for file_id: {file_id}")
    return jsonify({"ok": False, "error": "File not found or could not be deleted"}), 404


@file_bp.route("/api/files/<file_id>/category", methods=["PUT"])
@login_required
def update_file_category_route(file_id):
    """Updates category for a specific file in Knowledge Base."""
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์แก้ไขคลังความรู้"}), 403
    org_id = get_current_org_id()
    user = session.get("user", "Admin")
    # ต้องเป็นไฟล์ขององค์กรตัวเองและเข้าถึงได้ (กันย้ายไฟล์ข้ามองค์กร / ย้ายไฟล์ลับไปหมวดสาธารณะ)
    mine = next((f for f in rag_engine.list_files(org_id=org_id) if f.get("file_id") == file_id), None)
    if not mine or not user_can_access_kb_file(user, org_id, mine):
        return jsonify({"ok": False, "error": "ไม่พบไฟล์ที่ระบุ"}), 404
    data = request.json or {}
    category_id = data.get("category_id")
    if category_id is not None and str(category_id).isdigit():
        category_id = int(category_id)
    elif category_id == "unassigned" or not category_id:
        category_id = None
    if category_id is not None:
        if not any(int(c["id"]) == category_id for c in database.get_categories(user, org_id=org_id)):
            return jsonify({"ok": False, "error": "ไม่พบหมวดหมู่นี้ในองค์กรของคุณ"}), 403

    ok = rag_engine.update_file_category(file_id, category_id)
    if ok:
        database.update_file_category(file_id, category_id)
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "ไม่พบไฟล์ที่ระบุ"}), 404


@file_bp.route("/api/files/<file_id>/rename", methods=["PUT", "POST"])
@login_required
def rename_file_route(file_id):
    """Renames a file in Knowledge Base."""
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ในการแก้ไขไฟล์ในคลังข้อมูล (ติดต่อผู้ดูแลระบบเพื่อขอสิทธิ์)"}), 403

    data = request.json or {}
    new_name = clean_label((data.get("name") or data.get("new_name") or "").strip(), maxlen=120)
    if not new_name:
        return jsonify({"ok": False, "error": "กรุณาระบุชื่อไฟล์ใหม่"}), 400

    org_id = get_current_org_id()
    res = rag_engine.rename_file(file_id, new_name, org_id=org_id)
    if res.get("ok"):
        user = session.get("user", "Admin")
        database.log_event(f"Renamed file ID {file_id} to '{res.get('name')}'", user=user, org_id=org_id)
        return jsonify(res)
    return jsonify(res), 400


@file_bp.route("/api/files/<file_id>/reprocess", methods=["POST"])
@login_required
def reprocess_file_route(file_id):
    """Re-chunks and re-embeds a specific file in the Knowledge Base."""
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ในการจัดการไฟล์ในคลังข้อมูล"}), 403

    org_id = get_current_org_id()
    res = rag_engine.reprocess_file(file_id, org_id=org_id)
    if res.get("ok"):
        user = session.get("user", "Admin")
        database.log_event(f"Reprocessed file ID {file_id}", user=user, org_id=org_id)
        return jsonify(res)
    return jsonify(res), 400


@file_bp.route("/api/files/download/<filename>")
def download_file(filename):
    # Path traversal guard
    if not filename or '..' in filename or '/' in filename or '\\' in filename or ':' in filename:
        abort(403)

    from pathlib import Path as _Path
    token = request.args.get("token")

    # 1. Check if accessed via valid signed token (e.g. from LINE search result link)
    if token and verify_file_token(filename, "kb_download", token):
        all_files = rag_engine.list_files()
        file_entry = next(
            (f for f in all_files if _Path(f.get("path", "")).name == filename),
            None,
        )
        if not file_entry:
            abort(404)
        clean_name = file_entry.get("name") or filename
        return send_from_directory(rag_engine.UPLOAD_DIR, filename, as_attachment=True, download_name=clean_name)

    # 2. Otherwise require active user login & org context
    user = session.get("user")
    if not user:
        if request.is_json or request.headers.get("Accept") == "application/json":
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนดาวน์โหลดไฟล์"}), 401
        target_path = request.full_path if request.query_string else request.path
        return redirect(f"/login?next={urllib.parse.quote(target_path)}")

    user_org = get_current_org_id()
    if not user_org:
        abort(403)  # No org context → deny access entirely

    # Only search within the user's own org files
    org_files = rag_engine.list_files(org_id=user_org)
    file_entry = next(
        (f for f in org_files if _Path(f.get("path", "")).name == filename),
        None,
    )
    if file_entry is None or not user_can_access_kb_file(user, user_org, file_entry):
        abort(404)  # ไม่พบในองค์กร หรือไม่มีสิทธิ์ในหมวด/แผนกของไฟล์ → 404 (ไม่บอกว่ามีอยู่)

    clean_name = file_entry.get("name") or filename
    return send_from_directory(rag_engine.UPLOAD_DIR, filename, as_attachment=True, download_name=clean_name)


@file_bp.route('/api/drive/storage-quota', methods=['GET'])
@login_required
def get_drive_storage_quota():
    """Return Google Drive storage quota & remaining space so users get warned before storage fills up."""
    username = session.get("user")
    org_id = get_current_org_id()
    if not (can_access_financial(org_id, username) or can_edit_knowledge_base()):
        return jsonify({"ok": False, "error": "เฉพาะผู้มีสิทธิ์การเงิน คลังความรู้ หรือผู้ดูแลองค์กรเท่านั้น"}), 403
    force_refresh = request.args.get("refresh") in ("1", "true", "yes")
    quota = google_drive_service.get_storage_quota(
        org_id=org_id, username=username, force_refresh=force_refresh
    )
    return jsonify({"ok": True, **quota})


@file_bp.route('/api/drive/contents', methods=['GET'])
@login_required
def get_drive_contents():
    folder_id = request.args.get('folder_id') or 'root'
    try:
        username = session.get("user")
        org_id = get_current_org_id()
        if not can_access_financial(org_id, username):
            return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรหรือผู้มีสิทธิ์การเงินเท่านั้นที่เข้าถึง Google Drive บริษัทได้"}), 403
        google_manager.set_context(username, org_id)

        # Fail fast if there is an active auth/credential error
        google_err = google_manager.get_auth_error(org_id)
        if google_err:
            return jsonify({
                "ok": False,
                "error": f"การเชื่อมต่อ Google Workspace ขัดข้อง: {google_err.get('message', 'Authentication error')}"
            }), 400
        
        if not google_manager.drive_service:
            return jsonify({
                "ok": False,
                "error": "องค์กรยังไม่ได้เชื่อมต่อ Google Drive"
            }), 400
            
        contents = google_drive_service.list_folder_contents(folder_id)
        
        folder_name = "My Drive"
        if folder_id and folder_id != "root":
            try:
                folder_meta = google_manager.drive_service.files().get(
                    fileId=folder_id, fields="name", supportsAllDrives=True
                ).execute()
                folder_name = folder_meta.get("name", "Unknown Folder")
            except Exception:
                folder_name = "Folder"
                
        return jsonify({
            "ok": True,
            "items": contents,
            "folder_name": folder_name
        })
    except Exception as e:
        err_text = str(e)
        logger.error(f"Error fetching Google Drive contents: {e}")
        if "invalid_grant" in err_text.lower() or "expired" in err_text.lower() or "revoked" in err_text.lower() or "refresherror" in err_text.lower():
            return jsonify({
                "ok": False,
                "error": "การเชื่อมต่อ Google Drive หมดอายุหรือถูกเพิกถอน กรุณาเชื่อมต่อใหม่อีกครั้งในการตั้งค่าค่ะ"
            }), 401
        return jsonify({"ok": False, "error": f"เกิดข้อผิดพลาดในการเข้าถึง Google Drive: {err_text}"}), 400


@file_bp.route('/api/drive/rename', methods=['POST'])
@org_admin_required
def rename_drive_file():
    data = request.json or {}
    file_id = data.get('file_id')
    new_name = data.get('new_name')
    if not file_id or not new_name:
        return jsonify({"ok": False, "error": "Missing parameters"}), 400
    
    username = session.get("user")
    org_id = session.get("org_id")
    google_manager.set_context(username, org_id)
    if google_drive_service.rename_file(file_id, new_name):
        database.log_event(f"Renamed Drive file {file_id} to {new_name}", user=session.get("user"), org_id=get_current_org_id())
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "Failed to rename"}), 500


@file_bp.route('/api/drive/delete', methods=['DELETE', 'POST'])
@org_admin_required
def delete_drive_file():
    data = request.json or {}
    file_id = data.get('file_id')
    if not file_id:
        return jsonify({"ok": False, "error": "Missing file_id"}), 400
    
    username = session.get("user")
    org_id = session.get("org_id")
    google_manager.set_context(username, org_id)
    if google_drive_service.delete_file(file_id):
        google_drive_service.invalidate_storage_quota_cache(get_current_org_id())
        database.log_event(f"Deleted Drive file {file_id}", user=session.get("user"), org_id=get_current_org_id())
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "Failed to delete"}), 500


@file_bp.route('/api/google/folders', methods=['GET'])
@login_required
def get_google_folders():
    try:
        username = session.get("user")
        org_id = get_current_org_id()
        if not can_access_financial(org_id, username):
            return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรหรือผู้มีสิทธิ์การเงินเท่านั้นที่เข้าถึง Google Drive บริษัทได้"}), 403
        if not oauth2_service.is_org_connected(org_id):
            return jsonify({"ok": False, "error": "google_drive_not_connected", "folders": []}), 200
            
        mgr = google_manager
        mgr.set_context(username, org_id)
        folders = mgr.list_subfolders() or []
        return jsonify({"ok": True, "folders": folders})
    except Exception as e:
        logger.warning(f"Failed to fetch Google Drive folders: {e}")
        return jsonify({"ok": False, "error": str(e), "folders": []}), 200



@file_bp.route('/api/drive/upload', methods=['POST'])
@login_required
def web_drive_upload():
    """Allows web users to upload billing/expense documents directly to Google Drive.
    It runs the same AI parsing, EMVCo QR code scanning, and Google Sheets logging as the LINE webhook.
    """
    username = session.get("user")
    org_id = get_current_org_id()
    if not can_access_financial(org_id, username):
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรหรือผู้มีสิทธิ์การเงินเท่านั้นที่อัปโหลดเข้า Google Drive บริษัทได้"}), 403
    files = request.files.getlist("files")
    folder_id = request.form.get("folder_id")
    folder_name = request.form.get("folder_name", "ทั่วไป")
    
    if not files or not files[0].filename:
        return jsonify({"ok": False, "error": "ไม่พบไฟล์ที่ต้องการอัปโหลดค่ะ"}), 400

    # Pre-upload Google Drive storage quota check — warn/block before failing mid-upload
    drive_quota_warning = None
    try:
        quota = google_drive_service.get_storage_quota(org_id=org_id, username=username)
        if quota.get("connected") and quota.get("limit_bytes") is not None:
            total_bytes = 0
            for _f in files:
                try:
                    _f.seek(0, os.SEEK_END)
                    total_bytes += _f.tell()
                    _f.seek(0)
                except Exception:
                    pass
            rem = quota.get("remaining_bytes")
            if quota.get("status") == "full" or (rem is not None and total_bytes > 0 and total_bytes > rem):
                return jsonify({
                    "ok": False,
                    "error": "drive_storage_full",
                    "message": (
                        f"พื้นที่ Google Drive ไม่พอสำหรับอัปโหลดไฟล์นี้ "
                        f"(เหลือ {quota.get('remaining_human', '0 B')} แต่ไฟล์มีขนาด "
                        f"{google_drive_service._fmt_bytes_th(total_bytes)}) "
                        f"กรุณาลบไฟล์ที่ไม่ใช้หรือล้างถังขยะใน Google Drive ก่อนค่ะ"
                    ),
                    "storage_quota": quota,
                }), 507
            if quota.get("status") in ("warning", "critical"):
                drive_quota_warning = quota.get("warning_message")
    except Exception as _q_err:
        logger.debug(f"Drive quota pre-check skipped: {_q_err}")

    google_manager.set_context(username=username, org_id=org_id)
    
    results = []
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    # Check billing limits before proceeding
    _ok, _used, _limit = billing.check_usage_allowed(org_id, "expense_count")
    if not _ok:
        return jsonify({"ok": False, "error": "limit_reached", "message": f"ใช้โควต้าบันทึกบิลครบ {_limit} รายการในเดือนนี้แล้วค่ะ"}), 403
        
    def process_file_item(f):
        original_name = clean_label(f.filename or "web_upload", maxlen=120) or "web_upload"
        mimetype = f.mimetype or "application/octet-stream"
        
        # Verify file safety before processing
        is_safe, safety_err = validate_uploaded_file(f, original_name)
        if not is_safe:
            return {"status": "unsafe_file", "name": original_name, "error": safety_err}
            
        f.seek(0)
        content = f.read()
        if not content:
            return {"status": "empty_file", "name": original_name}
            
        # Check and increment billing limit
        _e_ok, _e_used, _e_limit = billing.check_and_increment(org_id, "expense_count")
        if not _e_ok:
            return {"status": "limit_reached", "name": original_name}
            
        # Run AI Smart Scan
        analysis = None
        f_type = "file"
        if mimetype.startswith("image/"): f_type = "image"
        elif mimetype.startswith("audio/"): f_type = "audio"
        
        if (f_type in ["image", "file"] and mimetype in ["image/jpeg", "image/png", "application/pdf"]) or f_type == "audio":
            try:
                analysis = ai_providers.analyze_media_contents(content, mimetype)
                if analysis and analysis.get("smart_name"):
                    ext = os.path.splitext(original_name)[1]
                    original_name = analysis["smart_name"]
                    if not original_name.endswith(ext): original_name += ext
            except Exception as e:
                logger.error(f"AI analysis failed in web upload: {e}")
                
        # --- Offline-First: Always save local backup first to prevent any data loss ---
        from tools.offline_storage import save_local_receipt_backup
        rel_backup_path, abs_backup_path, local_backup_url = save_local_receipt_backup(content, original_name)

        # Upload file to Drive (with graceful offline fallback)
        link, upload_err = google_manager.upload_file(content, original_name, mimetype, folder_id=folder_id, org_id=org_id, username=username)
        is_offline_backup = False
        if not link:
            logger.warning(f"⚠️ Drive upload unavailable in web upload for '{original_name}': {upload_err}. Using resilient local backup.")
            link = local_backup_url
            is_offline_backup = True
            
        # Sanitize data for Google Sheets
        raw_ext = analysis.get("extracted_data", {}) if analysis else {}
        sanitized_ext = raw_ext.copy()
        if "date" not in sanitized_ext or not sanitized_ext["date"]:
            sanitized_ext["date"] = datetime.now().strftime("%d/%m/%Y")
        sanitized_ext["category"] = folder_name
        for field in ["time", "sender", "receiver", "memo", "ref_number"]:
            if field not in sanitized_ext: sanitized_ext[field] = "-"
            
        # Scan QR Code
        verification_status = "-"
        if folder_name == "สลิปโอนเงิน" and content:
            try:
                import cv2
                import numpy as np
                nparr = np.frombuffer(content, np.uint8)
                img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                if img is not None:
                    detector = cv2.QRCodeDetector()
                    val_qr, pts, qr_code = detector.detectAndDecode(img)
                    if val_qr:
                        val_qr = val_qr.strip()
                        from tools.emvco_parser import EMVCoParser
                        parser = EMVCoParser()
                        decoded = parser.decode_slip_qr(val_qr)
                        is_valid_slip = False
                        if val_qr.startswith("000201") and ("A000000677" in val_qr):
                            is_valid_slip = True
                        elif decoded.get("is_valid_emvco"):
                            raw_tags = decoded.get("raw_tags", {})
                            if "00" in raw_tags:
                                inner = parser.parse_sub_tlv(raw_tags["00"])
                                if inner.get("00") == "000001":
                                    is_valid_slip = True
                        if is_valid_slip:
                            verification_status = "ผ่าน (คิวอาร์จริง)"
                        elif val_qr.startswith("https://") or "qr" in val_qr.lower():
                            verification_status = "ผ่าน (ลิงก์คิวอาร์)"
                        else:
                            verification_status = "ไม่ผ่าน (คิวอาร์ไม่ใช่สลิป)"
                    else:
                        verification_status = "ไม่ผ่าน (ไม่มี QR Code)"
            except Exception as qr_err:
                logger.error(f"Error scanning QR Code in web upload: {qr_err}")
                
        log_data = {
            "file_link": link,
            "summary": analysis.get("summary", f"Web upload: {original_name}") if analysis else f"Web upload: {original_name}",
            "original_filename": f.filename or "web_upload",
            "extracted_data": sanitized_ext,
            "line_sender_name": f"Web (พี่ {username})",
            "verification_status": verification_status
        }
        
        if is_offline_backup:
            database.add_offline_upload(
                org_id=org_id,
                username=username,
                user_id=f"web_{username}",
                original_filename=f.filename or "web_upload",
                local_filepath=abs_backup_path,
                mimetype=mimetype,
                folder_id=folder_id,
                folder_name=folder_name,
                analysis=analysis,
                extracted_data=sanitized_ext,
                verification_status=verification_status,
                line_sender_name=f"Web (พี่ {username})"
            )
            log_res = {"ok": True, "sheet": folder_name, "row": 0}
        else:
            # Log to Sheets
            log_res = google_manager.log_expense(log_data, org_id=org_id, username=username)
        
        # Log to local DB
        amt = 0.0
        try:
            amt_raw = sanitized_ext.get("net_amount", 0)
            if not amt_raw or amt_raw == "-": amt_raw = 0
            if isinstance(amt_raw, str):
                amt = float(amt_raw.replace(',', '').replace('฿', '').strip())
            else:
                amt = float(amt_raw)
        except Exception:
            amt = 0.0
            
        try:
            database.add_drive_log(
                filename=f.filename or "web_upload",
                category=sanitized_ext.get("category", "General"),
                amount=amt,
                doc_date=sanitized_ext.get("date"),
                summary=analysis.get("summary") if analysis else f"Web upload: {f.filename}",
                file_link=link,
                user_id=f"web_{username}",
                org_id=org_id,
                sync_status="pending_cloud_sync" if is_offline_backup else "synced",
                local_filepath=abs_backup_path
            )
        except Exception as dbe:
            logger.error(f"Database Log Error in web upload: {dbe}")
            
        status = "success"
        if log_res and log_res.get("error") == "duplicate":
            status = "duplicate"
            
        return {
            "status": status,
            "name": original_name,
            "link": link,
            "sheet": log_res.get("sheet") if log_res else (folder_name or "ทั่วไป"),
            "row": log_res.get("row") if log_res else 0,
            "amount": amt,
            "date": sanitized_ext.get("date"),
            "category": folder_name,
            "is_offline_backup": is_offline_backup,
            "message": "บันทึกในเครื่องเรียบร้อยแล้ว (สำรองข้อมูลปลอดภัย รอซิงค์ Cloud)" if is_offline_backup else "บันทึกสำเร็จ"
        }

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(process_file_item, file_obj) for file_obj in files]
        for future in as_completed(futures):
            res = future.result()
            if res:
                results.append(res)
                
    # Run async reconciliation in background
    _has_success = any(r and r.get("status") in ("success", "duplicate") for r in results)
    if _has_success:
        google_drive_service.invalidate_storage_quota_cache(org_id)
        def run_reconciliation_async(user, oid):
            try:
                google_manager.set_context(username=user, org_id=oid)
                google_manager.auto_reconcile_internal()
            except Exception as _rec_err:
                logger.warning(f"⚠️ Web upload reconciliation failed: {_rec_err}")
            finally:
                google_manager.clear_context()
        
        import threading
        threading.Thread(target=run_reconciliation_async, args=(username, org_id), daemon=True).start()
        
    google_manager.clear_context()
    payload = {"ok": True, "results": results}
    if drive_quota_warning:
        payload["drive_quota_warning"] = drive_quota_warning
    return jsonify(payload)


