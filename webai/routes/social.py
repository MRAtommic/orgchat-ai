# -*- coding: utf-8 -*-
"""
Social Blueprint — Feed Posts, Comments, Likes, Reactions, Polls,
Wiki Pages, Kanban Board, Link Preview
"""
from flask import Blueprint, request, jsonify, render_template, render_template_string, send_from_directory, send_file, abort, redirect, session
from werkzeug.utils import secure_filename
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
from bs4 import BeautifulSoup
import requests as http_requests
import logging

from fpdf import FPDF

import database
import rag_engine
import export_service
import ai_providers
import notification_db
import billing
import payment
from google_drive_service import google_manager, GoogleWorkspaceManager
from task_tracker import db_task_tracker

from routes.shared import (
    VERSION, socketio, _limiter, login_required, admin_required, org_admin_required,
    PENDING_LINE_LINKS, _OAUTH_STATES, _store_oauth_state, _pop_oauth_state,
    send_push_notification, batch_send_push_notification,
    get_weather_context, THAI_HOLIDAYS_2026, get_current_time,
    VAPID_PUBLIC_KEY,
    get_current_org_id, is_admin, is_superadmin_user, get_client_ip,
    can_view_knowledge_base, can_edit_knowledge_base, can_delete_knowledge_base,
    _is_safe_url, _get_gemini_api_key,
    validate_uploaded_file,
    generate_file_token,
)
from routes.chat import send_line_push_notification

logger = logging.getLogger("OrgChatAI.Social")

social_bp = Blueprint('social', __name__)
def check_post_access(pid, org_id):
    """Verify if a post belongs to the current user's organization with fast indexed lookup."""
    return database.check_post_access(pid, org_id=org_id)

def _check_column_board_access(col, org_id, user=None, is_admin_override=None):
    """Verify column belongs to org_id and its board is visible to user."""
    if not col or int(col.get("org_id") or 0) != int(org_id or 0):
        return False
    bid = col.get("board_id")
    if not bid:
        return True
    board = database.kanban_get_board_meta(bid, org_id=org_id)
    if not board:
        return False
    u = user if user is not None else session.get("user")
    adm = _is_kanban_board_admin(org_id, u) if is_admin_override is None else bool(is_admin_override)
    return database.kanban_can_view_board(board, u, is_admin_override=adm)


def check_card_access(card_id, org_id, user=None, is_admin_override=None):
    """Verify if a Kanban card belongs to the current organization AND its board is visible to the user."""
    card = database.kanban_get_card(card_id)
    if not card:
        return False
    column_id = card.get("column_id")
    if not column_id:
        return False
    col = database.kanban_get_column(column_id, org_id=org_id)
    return _check_column_board_access(col, org_id, user=user, is_admin_override=is_admin_override)

# ─── Google Maps Geocoding & Search Proxies ────────────────
_MAPS_SEARCH_CACHE = {}
_MAPS_REVERSE_CACHE = {}

@social_bp.route("/api/maps/search", methods=["GET"])
@login_required
def maps_search_places():
    query = (request.args.get("q") or "").strip()
    if not query:
        return jsonify({"ok": True, "results": []})
    
    cache_key = query.lower()
    if cache_key in _MAPS_SEARCH_CACHE:
        ts, data = _MAPS_SEARCH_CACHE[cache_key]
        if time.time() - ts < 3600:
            return jsonify({"ok": True, "results": data})
            
    results = []
    gkey = os.environ.get("GOOGLE_MAPS_API_KEY")
    if gkey:
        try:
            g_url = f"https://maps.googleapis.com/maps/api/geocode/json?address={urllib.parse.quote(query)}&key={gkey}&language=th"
            r = http_requests.get(g_url, timeout=5)
            if r.status_code == 200:
                gdata = r.json()
                for item in gdata.get("results", [])[:6]:
                    loc = item.get("geometry", {}).get("location", {})
                    results.append({
                        "name": item.get("formatted_address", query),
                        "display_name": item.get("formatted_address", query),
                        "lat": loc.get("lat"),
                        "lng": loc.get("lng")
                    })
        except Exception as e:
            logger.error(f"[google-maps-search] {e}")

    if not results:
        try:
            nom_url = f"https://nominatim.openstreetmap.org/search?format=json&q={urllib.parse.quote(query)}&countrycodes=th&limit=6&accept-language=th"
            headers = {"User-Agent": "OrgChatAI/2.0 (contact@openchat.sbs)"}
            r = http_requests.get(nom_url, headers=headers, timeout=5)
            if r.status_code == 200:
                for item in r.json():
                    name = item.get("name") or item.get("display_name", "").split(",")[0]
                    results.append({
                        "name": name,
                        "display_name": item.get("display_name", ""),
                        "lat": float(item.get("lat")),
                        "lng": float(item.get("lon"))
                    })
        except Exception as e:
            logger.error(f"[nominatim-search] {e}")

    _MAPS_SEARCH_CACHE[cache_key] = (time.time(), results)
    return jsonify({"ok": True, "results": results})


@social_bp.route("/api/maps/reverse", methods=["GET"])
@login_required
def maps_reverse_geocode():
    lat = request.args.get("lat")
    lng = request.args.get("lng")
    if not lat or not lng:
        return jsonify({"ok": False, "error": "Missing coordinates"}), 400
    try:
        flat = round(float(lat), 5)
        flng = round(float(lng), 5)
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": "Invalid coordinates"}), 400

    cache_key = f"{flat},{flng}"
    if cache_key in _MAPS_REVERSE_CACHE:
        ts, data = _MAPS_REVERSE_CACHE[cache_key]
        if time.time() - ts < 86400:
            return jsonify({"ok": True, **data})

    res_data = {"name": f"พิกัด ({flat}, {flng})", "display_name": f"{flat}, {flng}", "lat": flat, "lng": flng}
    gkey = os.environ.get("GOOGLE_MAPS_API_KEY")
    if gkey:
        try:
            g_url = f"https://maps.googleapis.com/maps/api/geocode/json?latlng={flat},{flng}&key={gkey}&language=th"
            r = http_requests.get(g_url, timeout=5)
            if r.status_code == 200:
                gdata = r.json()
                if gdata.get("results"):
                    first = gdata["results"][0]
                    res_data["name"] = first.get("formatted_address", res_data["name"])
                    res_data["display_name"] = first.get("formatted_address", res_data["display_name"])
        except Exception as e:
            logger.error(f"[google-maps-reverse] {e}")

    if res_data["display_name"] == f"{flat}, {flng}":
        try:
            nom_url = f"https://nominatim.openstreetmap.org/reverse?format=json&lat={flat}&lon={flng}&accept-language=th"
            headers = {"User-Agent": "OrgChatAI/2.0 (contact@openchat.sbs)"}
            r = http_requests.get(nom_url, headers=headers, timeout=5)
            if r.status_code == 200:
                ndata = r.json()
                addr = ndata.get("address", {})
                primary_name = ndata.get("name") or addr.get("building") or addr.get("amenity") or addr.get("shop") or addr.get("road") or addr.get("suburb") or addr.get("city")
                if primary_name:
                    res_data["name"] = primary_name
                res_data["display_name"] = ndata.get("display_name", res_data["display_name"])
        except Exception as e:
            logger.error(f"[nominatim-reverse] {e}")

    _MAPS_REVERSE_CACHE[cache_key] = (time.time(), res_data)
    return jsonify({"ok": True, **res_data})


@social_bp.route("/api/link-preview")
@login_required
def get_link_preview():
    url = request.args.get("url")
    if not url:
        return jsonify({"ok": False}), 400
    if not url.startswith("http"):
        url = "http://" + url
    if not _is_safe_url(url):
        return jsonify({"ok": False, "error": "URL ไม่อนุญาต"}), 400

    # YouTube oEmbed fallback
    if "youtube.com" in url or "youtu.be" in url:
        try:
            oembed_url = f"https://www.youtube.com/oembed?url={url}&format=json"
            response = http_requests.get(oembed_url, timeout=5)
            if response.status_code == 200:
                data = response.json()
                return jsonify({
                    "ok": True,
                    "title": data.get("title", "")[:100],
                    "description": f"วิดีโอ YouTube โดย {data.get('author_name', '')}"[:200],
                    "image": data.get("thumbnail_url", ""),
                    "url": url
                })
        except Exception as yt_err:
            logger.error(f"[youtube-oembed] {yt_err}")

    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        curr_url = url
        response = None
        for _ in range(5):
            if not _is_safe_url(curr_url):
                return jsonify({"ok": False, "error": "URL ไม่อนุญาต"}), 400
            response = http_requests.get(curr_url, timeout=5, headers=headers, allow_redirects=False, stream=True)
            if response.is_redirect or response.status_code in (301, 302, 303, 307, 308):
                loc = response.headers.get("Location")
                response.close()
                if not loc:
                    break
                curr_url = urllib.parse.urljoin(curr_url, loc)
                continue
            break
        if response is None:
            return jsonify({"ok": False}), 400
        raw = b""
        for chunk in response.iter_content(chunk_size=8192):
            raw += chunk
            if len(raw) > 512 * 1024:  # หยุดที่ 512 KB
                break
        response.close()
        soup = BeautifulSoup(raw.decode("utf-8", errors="replace"), 'html.parser')
        
        title = soup.find("title").text if soup.find("title") else url
        description = ""
        og_desc = soup.find("meta", property="og:description")
        if og_desc:
            description = og_desc["content"]
        else:
            meta_desc = soup.find("meta", attrs={"name": "description"})
            if meta_desc:
                description = meta_desc["content"]
                
        image = ""
        og_image = soup.find("meta", property="og:image")
        if og_image:
            image = og_image["content"]
            
        return jsonify({
            "ok": True,
            "title": title[:100],
            "description": description[:200],
            "image": image,
            "url": url
        })
    except Exception as e:
        logger.error(f"[link-preview] {e}")
        return jsonify({"ok": False, "error": "ไม่สามารถดึงข้อมูล URL ได้"}), 500


@social_bp.route("/api/kanban/auto-generate", methods=["POST"])
@login_required
@_limiter.limit("10 per minute; 30 per hour")
def auto_generate_kanban():
    user = session.get("user", "Admin")
    data = request.get_json(force=True)
    goal = data.get("goal")
    if not goal:
        return jsonify({"ok": False, "error": "กรุณากรอกเป้าหมาย"}), 400

    prompt = (
        f"จากเป้าหมายดังนี้: '{goal}' "
        "ช่วยแตกเป็นรายการงานย่อยๆ (Tasks) สำหรับระบบ Kanban "
        "ตอบในรูปแบบ JSON เป็นรายการดั้งนี้ "
        '{"tasks": [{"title": "ชื่อสั้นๆ", "desc": "รายละเอียดงาน", "category": "General|Task|Meeting", "date": "YYYY-MM-DD", "time": "HH:MM"}]} '
        f"กำหนดวันที่เริ่มจากวันนี้ ({get_current_time().split(' ')[0]}) เป็นต้นไป "
        "ข้อสำคัญ: ตอบเฉพาะ JSON เท่านั้น ห้ามมีข้อความอื่นเด็ดขาด"
    )

    try:
        provider = ai_providers.get_provider()
        response_text = provider.chat(prompt, [], "")
        
        # Clean potential markdown backticks
        clean_json = response_text.replace("```json", "").replace("```", "").strip()
        result = json.loads(clean_json)
        
        org_id = get_current_org_id()
        tasks_added = 0
        for t in result.get("tasks", []):
            database.add_schedule(
                user,
                t.get("title"),
                t.get("date"),
                description=t.get("desc", ""),
                category=t.get("category", "Task"),
                start_time=t.get("time", "09:00"),
                status="todo",
                org_id=org_id
            )
            tasks_added += 1
            
        database.log_event(f"AI Auto-generated {tasks_added} tasks for goal: {goal[:50]}", user=user, org_id=org_id)
        return jsonify({"ok": True, "count": tasks_added})
    except Exception as e:
        logger.error(f"[AI Kanban] {e}")
        return jsonify({"ok": False, "error": "ไม่สามารถสร้างงานอัตโนมัติได้ กรุณาลองใหม่"}), 500


@social_bp.route("/api/content-categories", methods=["GET"])
@login_required
def api_get_content_categories():
    """List per-org custom categories for feed or calendar."""
    org_id = get_current_org_id()
    if not org_id:
        return jsonify({"ok": False, "error": "ไม่พบข้อมูลองค์กร"}), 403
    scope = (request.args.get("scope") or "feed").strip().lower()
    if scope not in ("feed", "calendar"):
        return jsonify({"ok": False, "error": "scope ต้องเป็น feed หรือ calendar"}), 400
    cats = database.get_org_content_categories(org_id, scope)
    return jsonify({"ok": True, "scope": scope, "categories": cats})


@social_bp.route("/api/content-categories", methods=["POST"])
@login_required
@org_admin_required
def api_create_content_category():
    """Create a custom category strictly for the current org."""
    org_id = get_current_org_id()
    me = session.get("user") or ""
    data = request.get_json(silent=True) or {}
    scope = (data.get("scope") or "").strip().lower()
    label = (data.get("label") or "").strip()
    color = (data.get("color") or "#3b82f6").strip()
    cat, err = database.create_org_content_category(org_id, scope, label, color, created_by=me)
    if err:
        return jsonify({"ok": False, "error": err}), 400
    try:
        database.log_event("CONTENT_CATEGORY_CREATED", user=me, org_id=org_id, details=f"Created {scope} category '{cat['label']}' ({cat['slug']})")
    except Exception:
        pass
    return jsonify({"ok": True, "category": cat})


@social_bp.route("/api/content-categories/<int:cat_id>", methods=["PUT"])
@login_required
@org_admin_required
def api_update_content_category(cat_id):
    """Rename or recolor a category inside the current org."""
    org_id = get_current_org_id()
    me = session.get("user") or ""
    data = request.get_json(silent=True) or {}
    cat, err = database.update_org_content_category(
        org_id,
        cat_id,
        label=data.get("label"),
        color=data.get("color"),
        sort_order=data.get("sort_order"),
    )
    if err:
        status = 404 if "ไม่พบ" in err else 400
        return jsonify({"ok": False, "error": err}), status
    try:
        database.log_event("CONTENT_CATEGORY_UPDATED", user=me, org_id=org_id, details=f"Updated {cat['scope']} category #{cat_id} -> '{cat['label']}'")
    except Exception:
        pass
    return jsonify({"ok": True, "category": cat})


@social_bp.route("/api/content-categories/<int:cat_id>", methods=["DELETE"])
@login_required
@org_admin_required
def api_delete_content_category(cat_id):
    """Safely delete a non-system category inside the current org, reassigning all existing items first."""
    org_id = get_current_org_id()
    me = session.get("user") or ""
    data = request.get_json(silent=True) or {}
    reassign_to = (data.get("reassign_to") or request.args.get("reassign_to") or "").strip() or None
    result, err = database.delete_org_content_category(org_id, cat_id, reassign_to=reassign_to, actor=me)
    if err:
        status = 404 if "ไม่พบ" in err else 400
        return jsonify({"ok": False, "error": err}), status
    return jsonify({"ok": True, **result})


@social_bp.route("/api/posts", methods=["GET", "POST"])
@login_required
@_limiter.limit("20 per minute; 100 per hour", methods=["POST"])
def manage_posts():
    if request.method == "POST":
        # Handle multipart form data for file uploads
        content = request.form.get("content")
        author = session.get("user", request.form.get("author", "Anonymous"))  # Always use session user
        category = request.form.get("category", "General")
        link = (request.form.get("link") or "").strip()
        if not link and content:
            import re
            url_match = re.search(r'https?://[^\s<>"]+', content)
            if url_match:
                link = url_match.group(0)
        
        has_attachments = 'files' in request.files and any(f.filename for f in request.files.getlist('files'))
        poll_question = request.form.get("poll_question")

        location_name = (request.form.get("location_name") or "").strip() or None
        latitude = request.form.get("latitude")
        longitude = request.form.get("longitude")
        try:
            latitude = float(latitude) if latitude is not None and str(latitude).strip() != '' else None
        except (ValueError, TypeError):
            latitude = None
        try:
            longitude = float(longitude) if longitude is not None and str(longitude).strip() != '' else None
        except (ValueError, TypeError):
            longitude = None
        has_location = bool(location_name or (latitude is not None and longitude is not None))

        if not content and not link and not has_attachments and not poll_question and not has_location:
            return jsonify({"ok": False, "error": "กรุณาใส่ข้อความ ลิงก์ โพลล์ แนบไฟล์ หรือแชร์พิกัดอย่างใดอย่างหนึ่งค่ะ"}), 400

        if not content:
            content = ""
            
        attachments = []
        if 'files' in request.files:
            files = request.files.getlist('files')
            for file in files:
                if file.filename:
                    is_valid, err_msg = validate_uploaded_file(file, file.filename)
                    if not is_valid:
                        return jsonify({"ok": False, "error": f"ไฟล์ {file.filename} ไม่ปลอดภัย: {err_msg}"}), 400
                    from pathlib import Path
                    orig_suffix = Path(file.filename).suffix.lower()
                    orig_stem = Path(file.filename).stem
                    safe_stem = secure_filename(orig_stem)
                    if not safe_stem:
                        safe_stem = "file"
                    filename = f"{safe_stem}{orig_suffix}"

                    # Add timestamp to avoid collisions
                    ts = int(time.time())
                    unique_filename = f"{ts}_{filename}"
                    save_path = os.path.join("uploads/social_feed", unique_filename)
                    file.save(save_path)
                    attachments.append({
                        "name": filename,
                        "path": f"/uploads/social_feed/{unique_filename}",
                        "type": file.content_type
                    })
            
        # Handle poll data
        poll_question = request.form.get("poll_question")
        poll_options_raw = request.form.get("poll_options")
        
        # Debounce / Idempotency Guard (4-second duplicate post prevention)
        if content:
            recent_posts = database.get_posts(org_id=get_current_org_id())
            if recent_posts:
                for rp in recent_posts[:3]:
                    if rp.get("author") == author and rp.get("content") == content:
                        try:
                            from datetime import datetime as _dt
                            p_ts = rp.get("timestamp") or ""
                            if p_ts:
                                p_dt = _dt.strptime(str(p_ts)[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
                                if abs((_dt.now() - p_dt).total_seconds()) < 4:
                                    return jsonify({"ok": True, "id": rp.get("id"), "debounced": True, "message": "โพสต์สำเร็จแล้วค่ะ"})
                        except Exception:
                            pass

        pid = database.add_post(
            content, author, category, link, attachments,
            org_id=get_current_org_id(),
            location_name=location_name,
            latitude=latitude,
            longitude=longitude
        )

        if poll_question and poll_options_raw:
            try:
                import json
                poll_options = json.loads(poll_options_raw)
                if isinstance(poll_options, list) and len(poll_options) >= 2:
                    database.add_poll(pid, poll_question, poll_options)
                    database.log_event(f"Poll added to post: ID {pid}", user=author, org_id=get_current_org_id())
            except Exception as e:
                logger.error(f"Error adding poll: {e}")

        database.log_event(f"New post created: ID {pid} by {author}", user=author, org_id=get_current_org_id())
        
        # --- New Post Broadcast ---
        profile = database.get_user_profile(author)
        display_name = profile.get("display_name", author)
        _oid = get_current_org_id()
        
        notification_db.notify_org_members_except(
            _oid,
            author, 
            'post', 
            'โพสต์ใหม่จาก ' + display_name, 
            f'หัวข้อ: {category} - "{content[:30]}..."',
            link='#feed'
        )
        # --- LINE Push for Announcements & Feed Updates to Mapped Groups + Personal LINE ---
        if _oid:
            def run_social_line_push():
                try:
                    from routes.chat import get_channel_access_token
                    _tok = get_channel_access_token()
                    if _tok:
                        import requests as _req
                        _groups = database.get_line_groups_for_org(_oid) or []
                        _base_url = (os.environ.get("BASE_URL") or os.environ.get("PUBLIC_URL") or "https://openchat.sbs").rstrip('/')
                        portal_url = f"{_base_url}/#feed"

                        from routes.line_design_system import (
                            ds_bubble, ds_button, ds_callout, ds_strip_emojis,
                            FILL, LINE, TEXT, MUTED, SUBTLE, ACCENT, LINK,
                        )
                        is_announcement = category and category.lower() in ["announcement", "ประกาศ", "news", "ทั่วไป", "general", "it help"]
                        _flex_cfg = database.get_org_flex_settings(_oid) if hasattr(database, 'get_org_flex_settings') else {}
                        theme_name = "admin" if is_announcement else "know"

                        if is_announcement:
                            primary_color = _flex_cfg.get("primary_color") or ACCENT
                            header_title = ds_strip_emojis(_flex_cfg.get("header_title")) or "ประกาศองค์กร"
                            header_sub = ds_strip_emojis(_flex_cfg.get("header_sub")) or "ประกาศใหม่"
                        else:
                            primary_color = _flex_cfg.get("feed_primary_color") or "#7452D6"
                            header_title = ds_strip_emojis(_flex_cfg.get("feed_header_title")) or "ฟีดทีม"
                            header_sub = ds_strip_emojis(_flex_cfg.get("feed_header_sub")) or "โพสต์ใหม่"

                        _resolved_cat = database.resolve_category_label(_oid, "feed", category) if hasattr(database, "resolve_category_label") else (category or "")
                        cat_label = ds_strip_emojis(_resolved_cat) if _resolved_cat else ("ทั่วไป" if is_announcement else "ฟีดทีม")
                        portal_btn_label = ds_strip_emojis(_flex_cfg.get("portal_button_text")) or "เปิดดูใน OrgChat"
                        alt_prefix = header_title

                        # 1) Parse Attachments (Images and Documents/Files)
                        image_urls = []
                        doc_files = []
                        if attachments:
                            for att in attachments:
                                att_path = att.get("path", "")
                                att_type = (att.get("type") or "").lower()
                                att_name = att.get("name") or ""
                                att_name_lower = att_name.lower()
                                is_img = (
                                    att_type.startswith("image/") or
                                    att_name_lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"))
                                )
                                if att_path:
                                    full_url = att_path if att_path.startswith("http") else f"{_base_url}{att_path}"
                                    if is_img:
                                        image_urls.append(full_url)
                                    else:
                                        ext = att_name_lower.rsplit('.', 1)[-1] if '.' in att_name_lower else ''
                                        if ext == 'pdf':
                                            badge_label, badge_color, badge_bg = "PDF", "#C62828", "#FDECEC"
                                        elif ext in ['doc', 'docx', 'txt', 'rtf', 'odt']:
                                            badge_label, badge_color, badge_bg = (ext.upper() or "DOC"), "#1D5AD8", "#E8EFFD"
                                        elif ext in ['xls', 'xlsx', 'csv']:
                                            badge_label, badge_color, badge_bg = (ext.upper() or "SHEET"), "#047857", "#ECFDF5"
                                        elif ext in ['ppt', 'pptx']:
                                            badge_label, badge_color, badge_bg = (ext.upper() or "SLIDE"), "#B45309", "#FFFBEB"
                                        elif ext in ['zip', 'rar', '7z', 'tar', 'gz']:
                                            badge_label, badge_color, badge_bg = "ZIP", "#4B2AA0", "#E5DCFF"
                                        else:
                                            badge_label, badge_color, badge_bg = (ext.upper() if ext else "FILE")[:5], MUTED, FILL

                                        doc_files.append({
                                            "name": att_name or "ไฟล์แนบ",
                                            "url": full_url,
                                            "badge_label": badge_label,
                                            "badge_color": badge_color,
                                            "badge_bg": badge_bg,
                                            "ext": ext
                                        })

                        # 2) Parse Attached Link & Preview Metadata
                        clean_link = None
                        link_domain = None
                        link_title = None
                        link_image = None
                        if link and link.strip():
                            clean_link = link.strip()
                        elif content:
                            import re as _re
                            _m = _re.search(r'https?://[^\s<>"]+', content)
                            if _m:
                                clean_link = _m.group(0)

                        if clean_link:
                            if not clean_link.startswith(("http://", "https://")):
                                clean_link = "https://" + clean_link
                            try:
                                from urllib.parse import urlparse
                                parsed = urlparse(clean_link)
                                link_domain = (parsed.netloc or "LINK").upper()
                                try:
                                    if "youtube.com" in clean_link or "youtu.be" in clean_link:
                                        yt_res = _req.get(f"https://www.youtube.com/oembed?url={clean_link}&format=json", timeout=2.0)
                                        if yt_res.status_code == 200:
                                            yt_data = yt_res.json()
                                            link_title = yt_data.get("title")
                                            link_image = yt_data.get("thumbnail_url")
                                    if not link_title or not link_image:
                                        h_resp = _req.get(clean_link, timeout=1.5, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'})
                                        if h_resp.status_code == 200:
                                            from bs4 import BeautifulSoup
                                            _soup = BeautifulSoup(h_resp.content[:32768], 'html.parser')
                                            if not link_title:
                                                og_t = _soup.find("meta", property="og:title")
                                                if og_t and og_t.get("content"):
                                                    link_title = og_t["content"].strip()
                                                elif _soup.title and _soup.title.string:
                                                    link_title = _soup.title.string.strip()
                                            if not link_image:
                                                og_img = _soup.find("meta", property="og:image") or _soup.find("meta", attrs={"name": "twitter:image"})
                                                if og_img and og_img.get("content"):
                                                    link_image = og_img["content"].strip()
                                except Exception:
                                    pass
                            except Exception:
                                link_domain = "LINK"
                            if not link_title:
                                link_title = clean_link

                        if not image_urls and link_image:
                            image_urls.append(link_image)

                        # Determine display text (clean Thai, no emoji prefix)
                        raw_content = (content or "").strip()
                        if not raw_content:
                            if doc_files:
                                display_text = f"แนบไฟล์เอกสาร {len(doc_files)} รายการ"
                            elif image_urls:
                                display_text = f"แนบรูปภาพ {len(image_urls)} ภาพ"
                            else:
                                display_text = "-"
                        else:
                            display_text = raw_content[:300]

                        # 3) Build clean-ui Body Blocks
                        body_contents = [
                            {
                                "type": "text",
                                "text": display_text,
                                "wrap": True,
                                "size": "sm",
                                "color": TEXT,
                            }
                        ]

                        if location_name or (latitude and longitude):
                            loc_disp = location_name or f"{latitude}, {longitude}"
                            map_uri = f"https://www.google.com/maps?q={latitude},{longitude}" if (latitude and longitude) else f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(loc_disp)}"
                            loc_box = ds_callout(loc_disp, tone="info", title="ตำแหน่งที่แนบ")
                            loc_box["action"] = {"type": "uri", "label": "ดูแผนที่", "uri": map_uri}
                            body_contents.append(loc_box)

                        if image_urls:
                            primary_img = image_urls[0]
                            img_fn = primary_img.split("/")[-1].split("?")[0]
                            preview_tok = generate_file_token(img_fn, "preview")
                            preview_img_url = f"{primary_img}?preview_token={preview_tok}"
                            img_box_contents = [
                                {
                                    "type": "image",
                                    "url": preview_img_url,
                                    "size": "full",
                                    "aspectRatio": "16:9",
                                    "aspectMode": "cover",
                                    "action": {"type": "uri", "label": "ดูรูปภาพเต็ม", "uri": primary_img},
                                }
                            ]
                            if len(image_urls) > 1:
                                img_box_contents.append({
                                    "type": "text",
                                    "text": f"แนบทั้งหมด {len(image_urls)} รูป (แตะเพื่อเปิดดู)",
                                    "size": "xxs",
                                    "color": MUTED,
                                    "align": "center",
                                    "margin": "xs",
                                })
                            body_contents.append({
                                "type": "box",
                                "layout": "vertical",
                                "contents": img_box_contents,
                                "cornerRadius": "10px",
                            })

                        if doc_files:
                            for df in doc_files[:3]:
                                body_contents.append({
                                    "type": "box",
                                    "layout": "horizontal",
                                    "contents": [
                                        {
                                            "type": "box",
                                            "layout": "vertical",
                                            "contents": [
                                                {"type": "text", "text": df["badge_label"][:5], "size": "xxs", "weight": "bold", "color": df["badge_color"], "align": "center"}
                                            ],
                                            "width": "42px",
                                            "height": "34px",
                                            "backgroundColor": df["badge_bg"],
                                            "cornerRadius": "8px",
                                            "justifyContent": "center",
                                            "alignItems": "center",
                                            "flex": 0,
                                        },
                                        {
                                            "type": "box",
                                            "layout": "vertical",
                                            "contents": [
                                                {"type": "text", "text": df["name"][:55], "size": "xs", "weight": "bold", "color": TEXT, "wrap": True, "maxLines": 2},
                                                {"type": "text", "text": "แตะเพื่อเปิดดูไฟล์", "size": "xxs", "color": LINK, "margin": "xs"},
                                            ],
                                            "paddingStart": "10px",
                                            "flex": 1,
                                            "justifyContent": "center",
                                        },
                                    ],
                                    "backgroundColor": FILL,
                                    "cornerRadius": "8px",
                                    "paddingAll": "10px",
                                    "alignItems": "center",
                                    "action": {"type": "uri", "label": "เปิดดูไฟล์", "uri": df["url"]},
                                })
                            if len(doc_files) > 3:
                                body_contents.append({
                                    "type": "text",
                                    "text": f"และไฟล์แนบอีก {len(doc_files) - 3} รายการในระบบ",
                                    "size": "xxs",
                                    "color": MUTED,
                                    "align": "center",
                                })

                        if clean_link:
                            body_contents.append({
                                "type": "box",
                                "layout": "vertical",
                                "contents": [
                                    {"type": "text", "text": link_domain or "LINK", "size": "xxs", "weight": "bold", "color": LINK},
                                    {"type": "text", "text": (link_title or "เปิดดูลิงก์ที่แนบ")[:80], "size": "xs", "weight": "bold", "color": TEXT, "wrap": True, "maxLines": 2, "margin": "xs"},
                                ],
                                "backgroundColor": FILL,
                                "cornerRadius": "8px",
                                "paddingAll": "10px",
                                "action": {"type": "uri", "label": "เปิดลิงก์", "uri": clean_link},
                            })

                        # Separator & Author row
                        body_contents.append({"type": "separator", "color": LINE})
                        body_contents.append({
                            "type": "box",
                            "layout": "horizontal",
                            "alignItems": "center",
                            "contents": [
                                {
                                    "type": "box",
                                    "layout": "vertical",
                                    "width": "26px",
                                    "height": "26px",
                                    "backgroundColor": primary_color,
                                    "cornerRadius": "99px",
                                    "justifyContent": "center",
                                    "alignItems": "center",
                                    "contents": [
                                        {"type": "text", "text": (display_name or "U")[:1].upper(), "color": "#FFFFFF", "size": "xs", "weight": "bold", "align": "center"}
                                    ],
                                },
                                {
                                    "type": "box",
                                    "layout": "vertical",
                                    "paddingStart": "10px",
                                    "contents": [
                                        {"type": "text", "text": display_name, "size": "xs", "color": TEXT, "weight": "bold"},
                                        {"type": "text", "text": "เมื่อสักครู่", "size": "xxs", "color": SUBTLE},
                                    ],
                                },
                            ],
                        })

                        # 4) Clean Footer Actions (Zero Emojis)
                        footer_actions = []
                        if doc_files:
                            first_doc = doc_files[0]
                            btn_label = f"เปิดไฟล์ ({first_doc['badge_label']})"
                            footer_actions.append(ds_button(btn_label, {"type": "uri", "uri": first_doc["url"]}, variant="primary", color=primary_color))
                            if clean_link:
                                footer_actions.append(ds_button("เปิดลิงก์ที่แนบ", {"type": "uri", "uri": clean_link}, variant="secondary"))
                            else:
                                footer_actions.append(ds_button(portal_btn_label, {"type": "uri", "uri": portal_url}, variant="secondary"))
                        elif clean_link:
                            footer_actions.append(ds_button("เปิดลิงก์ที่แนบ", {"type": "uri", "uri": clean_link}, variant="primary", color=primary_color))
                            footer_actions.append(ds_button(portal_btn_label, {"type": "uri", "uri": portal_url}, variant="secondary"))
                        elif image_urls:
                            footer_actions.append(ds_button("ดูรูปภาพขนาดเต็ม", {"type": "uri", "uri": image_urls[0]}, variant="primary", color=primary_color))
                            footer_actions.append(ds_button(portal_btn_label, {"type": "uri", "uri": portal_url}, variant="secondary"))
                        else:
                            footer_actions.append(ds_button(portal_btn_label, {"type": "uri", "uri": portal_url}, variant="primary", color=primary_color))

                        # 5) Clean Alt Text & Bubble via ds_bubble()
                        extras = []
                        if doc_files:
                            extras.append(f"ไฟล์ {doc_files[0]['name']}")
                        if image_urls:
                            extras.append(f"รูปภาพ {len(image_urls)} รูป")
                        if clean_link:
                            extras.append("ลิงก์")
                        extra_str = f" (แนบ{', '.join(extras)})" if extras else ""
                        alt_text = f"{alt_prefix} · {cat_label} โดย {display_name}{extra_str}"[:400]

                        flex_msg = {
                            "type": "flex",
                            "altText": alt_text,
                            "contents": ds_bubble(
                                theme=theme_name,
                                category_label=f"{header_sub} · {cat_label}",
                                title=header_title,
                                body_blocks=body_contents,
                                footer_actions=footer_actions,
                            ),
                        }
                        
                        # 1) Push to LINE Groups immediately
                        for _g in _groups:
                            _gid = _g.get("group_id")
                            if _gid:
                                try:
                                    _resp = _req.post(
                                        "https://api.line.me/v2/bot/message/push",
                                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {_tok}"},
                                        json={"to": _gid, "messages": [flex_msg]},
                                        timeout=4
                                    )
                                    if _resp.status_code == 200:
                                        logger.info(f"🚀 [LINE Group Push] Sent successfully to group {_gid}")
                                    else:
                                        logger.error(f"❌ [LINE Group Push Error] Target: {_gid} - Status: {_resp.status_code} - Body: {_resp.text}")
                                except Exception as _ge:
                                    logger.error(f"❌ [LINE Group Push Exception] {_ge}")
                        
                        # 2) Push to individual LINE users in this org (personal DM) using Multicast
                        try:
                            org_members = database.get_org_members(_oid) or []
                            _target_lids = []
                            for member in org_members:
                                _uname = member.get("username", "")
                                if _uname.lower() == author.lower():
                                    continue
                                if not member.get("is_active", True):
                                    continue
                                _lid = database.get_line_id_by_username(_uname)
                                if _lid and _lid not in _target_lids:
                                    _target_lids.append(_lid)

                            if _target_lids:
                                _m_resp = _req.post(
                                    "https://api.line.me/v2/bot/message/multicast",
                                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {_tok}"},
                                    json={"to": _target_lids, "messages": [flex_msg]},
                                    timeout=4
                                )
                                if _m_resp.status_code == 200:
                                    logger.info(f"🚀 [LINE Multicast Push] Sent to {len(_target_lids)} users")
                                else:
                                    logger.error(f"❌ [LINE Multicast Error] Status: {_m_resp.status_code} - Body: {_m_resp.text}")
                        except Exception as _member_err:
                            logger.warning(f"Failed to push announcement to individual LINE users: {_member_err}")

                except Exception as _e:
                    logger.error(f"Failed to send social post LINE push: {_e}")
            threading.Thread(target=run_social_line_push, daemon=True).start()
        
        # --- @Mentions in post (strictly scoped to current org members) ---
        import re
        mentions = re.findall(r'@(\w+)', content or '')
        mention_targets = [
            m for m in set(mentions)
            if m.lower() != author.lower() and (_oid and database.is_org_member(_oid, m))
        ]
        if mention_targets:
            notification_db.notify_users(
                mention_targets,
                'mention',
                f'{display_name} แท็กคุณในโพสต์',
                f'"{(content or "")[:60]}..."',
                link='#feed',
                org_id=_oid,
            )
            # Push to LINE for mentions
            for target in mention_targets:
                threading.Thread(target=send_line_push_notification, args=(target, f'{display_name} แท็กคุณในโพสต์', f'"{(content or "")[:60]}..."'), kwargs={"org_id": _oid}).start()
            batch_send_push_notification(mention_targets, f'{display_name} แท็กคุณในโพสต์', f'"{(content or "")[:40]}..."', url='#feed')
        
        return jsonify({"ok": True, "id": pid})
    
    cat = request.args.get("category", "All")
    posts = database.get_posts(cat, org_id=get_current_org_id())
    return jsonify({"posts": posts})


@social_bp.route("/api/posts/<int:pid>", methods=["PUT", "DELETE"])
@login_required
def update_delete_post(pid):
    user = session.get("user")
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404

    if request.method == "DELETE":
        ok = database.delete_post(pid, username=user, is_admin=is_admin())
        if ok:
            database.log_event(f"Post deleted: ID {pid}", user=user, org_id=org_id)
            return jsonify({"ok": True})
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ลบโพสต์นี้"}), 403
    
    data = request.get_json(force=True)
    content = data.get("content")
    category = data.get("category")
    link = data.get("link")
    location_name = (data.get("location_name") or "").strip() or None
    latitude = data.get("latitude")
    longitude = data.get("longitude")
    try:
        latitude = float(latitude) if latitude is not None and str(latitude).strip() != '' else None
    except (ValueError, TypeError):
        latitude = None
    try:
        longitude = float(longitude) if longitude is not None and str(longitude).strip() != '' else None
    except (ValueError, TypeError):
        longitude = None

    # ตรวจ ownership — เฉพาะเจ้าของหรือ admin
    post = database.get_post(pid)
    if not post:
        return jsonify({"ok": False, "error": "ไม่พบโพสต์"}), 404
    if post.get("author") != user and not is_admin():
        return jsonify({"ok": False, "error": "ไม่มีสิทธิ์แก้ไขโพสต์นี้"}), 403

    database.update_post(pid, content, category, link, location_name=location_name, latitude=latitude, longitude=longitude)
    database.log_event(f"Post updated: ID {pid}", user=user, org_id=org_id)

    # 📢 In-app Notification & LINE Flex Card Broadcast for edited post
    try:
        profile = database.get_user_profile(user) if hasattr(database, "get_user_profile") else {}
        display_name = profile.get("display_name") or user
        content_preview = (content or "").strip()[:50]
        notification_db.notify_org_members_except(
            org_id,
            user,
            'social',
            f'📝 แก้ไขประกาศ/โพสต์: {content_preview}...',
            f'แก้ไขโดย {display_name}',
            link='#feed'
        )
    except Exception as ne:
        logger.warning(f"In-app notification error for post edit: {ne}")

    def _broadcast_post_edit_to_line():
        try:
            _oid = org_id
            _tok = billing._get_line_token()
            if not _tok:
                return
            import requests as _req
            _groups = database.get_line_groups_for_org(_oid) or []
            if not _groups:
                return
            _base_url = (os.environ.get("BASE_URL") or os.environ.get("PUBLIC_URL") or "https://openchat.sbs").rstrip('/')
            portal_url = f"{_base_url}/#feed"

            from routes.line_design_system import ds_bubble, ds_button, ds_strip_emojis, TEXT, SUBTLE, LINE, ACCENT
            _flex_cfg = database.get_org_flex_settings(_oid) if hasattr(database, 'get_org_flex_settings') else {}
            primary_color = _flex_cfg.get("primary_color") or ACCENT
            header_title = ds_strip_emojis(_flex_cfg.get("header_title")) or "ประกาศ / โพสต์"
            portal_btn_label = ds_strip_emojis(_flex_cfg.get("portal_button_text")) or "เปิดดูใน OrgChat"

            attachments = post.get("attachments") or []
            image_urls = []
            for att in attachments:
                att_path = att.get("path", "")
                att_type = (att.get("type") or "").lower()
                att_name_lower = (att.get("name") or "").lower()
                if att_type.startswith("image/") or att_name_lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")):
                    if att_path:
                        image_urls.append(att_path if att_path.startswith("http") else f"{_base_url}{att_path}")

            raw_content = (content or "").strip()
            display_text = raw_content[:300] if raw_content else "มีการแก้ไขเนื้อหาโพสต์"

            body_contents = [
                {"type": "text", "text": display_text, "wrap": True, "size": "sm", "color": TEXT},
            ]
            if image_urls:
                primary_img = image_urls[0]
                img_fn = primary_img.split("/")[-1].split("?")[0]
                preview_tok = generate_file_token(img_fn, "preview")
                preview_img_url = f"{primary_img}?preview_token={preview_tok}"
                body_contents.append({
                    "type": "box",
                    "layout": "vertical",
                    "cornerRadius": "10px",
                    "contents": [{
                        "type": "image",
                        "url": preview_img_url,
                        "size": "full",
                        "aspectRatio": "16:9",
                        "aspectMode": "cover",
                        "action": {"type": "uri", "label": "ดูรูปภาพเต็ม", "uri": primary_img},
                    }],
                })

            body_contents.append({"type": "separator", "color": LINE})
            body_contents.append({
                "type": "box",
                "layout": "horizontal",
                "alignItems": "center",
                "contents": [
                    {
                        "type": "box",
                        "layout": "vertical",
                        "width": "24px",
                        "height": "24px",
                        "backgroundColor": primary_color,
                        "cornerRadius": "99px",
                        "justifyContent": "center",
                        "alignItems": "center",
                        "contents": [{"type": "text", "text": (display_name or user or "U")[:1].upper(), "size": "xxs", "color": "#FFFFFF", "weight": "bold", "align": "center"}],
                    },
                    {
                        "type": "box",
                        "layout": "vertical",
                        "paddingStart": "10px",
                        "contents": [
                            {"type": "text", "text": f"แก้ไขโดย {display_name or user}", "size": "xs", "color": TEXT, "weight": "bold"},
                            {"type": "text", "text": "อัปเดตล่าสุดเมื่อสักครู่", "size": "xxs", "color": SUBTLE},
                        ],
                    },
                ],
            })

            bubble = ds_bubble(
                theme="admin",
                category_label=f"{ds_strip_emojis(category) or 'ทั่วไป'}",
                title=f"แก้ไข{header_title}",
                status_pill=("อัปเดตแล้ว", "warn"),
                body_blocks=body_contents,
                footer_actions=[
                    ds_button(portal_btn_label, {"type": "uri", "uri": portal_url}, variant="secondary"),
                ],
            )
            flex_msg = {
                "type": "flex",
                "altText": f"แก้ไข{header_title}: {display_text[:40]}",
                "contents": bubble,
            }
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {_tok}"}
            for g in _groups:
                gid = g.get("group_id") if isinstance(g, dict) else g
                if gid:
                    try:
                        _req.post("https://api.line.me/v2/bot/message/push", headers=headers, json={"to": gid, "messages": [flex_msg]}, timeout=10)
                    except Exception as ge:
                        logger.error(f"❌ [LINE Post Edit Group Push] Exception for {gid}: {ge}")
        except Exception as e:
            logger.error(f"❌ [LINE Post Edit Broadcast] Exception: {e}")

    threading.Thread(target=_broadcast_post_edit_to_line, daemon=True).start()

    return jsonify({"ok": True})


@social_bp.route("/api/posts/<int:pid>/pin", methods=["POST"])
@org_admin_required
def pin_post_route(pid):
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404
    database.toggle_pin(pid)
    return jsonify({"ok": True})


@social_bp.route("/api/posts/<int:pid>/comments", methods=["GET", "POST"])
@login_required
def manage_comments(pid):
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404

    if request.method == "POST":
        if "user" not in session:
            return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนแสดงความคิดเห็น"}), 401
        data = request.get_json(force=True)
        content = data.get("content")
        author = session.get("user")  # Always use session user
        
        if not content:
            return jsonify({"ok": False, "error": "Comment content required"}), 400

        # Debounce / Idempotency Guard (3-second duplicate comment prevention)
        existing_comments = database.get_comments(pid)
        if existing_comments:
            for ec in existing_comments[-3:]:
                if ec.get("author") == author and ec.get("content") == content:
                    try:
                        from datetime import datetime as _dt
                        c_ts = ec.get("timestamp") or ""
                        if c_ts:
                            c_dt = _dt.strptime(str(c_ts)[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
                            if abs((_dt.now() - c_dt).total_seconds()) < 3:
                                return jsonify({"ok": True, "id": ec.get("id"), "debounced": True})
                    except Exception:
                        pass
            
        database.add_comment(pid, content, author)
        
        # --- Comment Notification ---
        profile = database.get_user_profile(author)
        display_name = profile.get("display_name", author)
        post = database.get_post_by_id(pid)
        if post and post.get("author") != author:
            notification_db.add_notification(
                post["author"],
                'comment',
                'มีคนแสดงความคิดเห็น',
                f'{display_name} แสดงความคิดเห็นในโพสต์ของคุณ: "{content[:30]}..."',
                link=f'#post-{pid}',
                org_id=org_id,
            )
            # Push to LINE
            threading.Thread(target=send_line_push_notification, args=(post["author"], 'มีคนแสดงความคิดเห็น', f'{display_name} แสดงความคิดเห็นในโพสต์: "{content[:30]}..."'), kwargs={"org_id": org_id}).start()
            send_push_notification(post["author"], 'มีคนแสดงความคิดเห็น', f'{display_name} แสดงความคิดเห็นในโพสต์ของคุณ', url='#feed')
        
        # --- @Mentions in comment ---
        import re
        mentions = re.findall(r'@(\w+)', content or '')
        mention_targets = [m for m in set(mentions) if m.lower() != author.lower()]
        if mention_targets:
            notification_db.notify_users(
                mention_targets,
                'mention',
                f'{display_name} แท็กคุณในคอมเมนต์',
                f'"{(content or "")[:60]}..."',
                link=f'#post-{pid}',
                org_id=org_id,
            )
            batch_send_push_notification(mention_targets, f'{display_name} แท็กคุณในคอมเมนต์', f'"{(content or "")[:40]}..."', url=f'#feed')
            
            # --- LINE Push for Mentions in Comment ---
            for target in mention_targets:
                threading.Thread(target=send_line_push_notification, args=(target, f'{display_name} แท็กคุณในคอมเมนต์', f'"{(content or "")[:60]}..."'), kwargs={"org_id": org_id}).start()
        
        return jsonify({"ok": True})
    
    return jsonify({"comments": database.get_comments(pid)})


@social_bp.route("/api/posts/<int:pid>/view", methods=["POST"])
@login_required
def record_post_view_route(pid):
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404
    user = session.get("user")
    database.record_post_view(pid, user)
    return jsonify({"ok": True})


@social_bp.route("/api/posts/<int:pid>/views", methods=["GET"])
@login_required
def get_post_views_route(pid):
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404
    views = database.get_post_views(pid)
    return jsonify({"ok": True, "views": views})


@social_bp.route("/api/posts/<int:pid>/comments/<int:cid>", methods=["DELETE"])
@login_required
def delete_comment_route(pid, cid):
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404
    user = session.get("user")
    ok = database.delete_comment(cid, username=user, is_admin=is_admin())
    if ok:
        database.log_event(f"Comment deleted: ID {cid} from post {pid}", user=user, org_id=org_id)
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ลบคอมเม้นนี้"}), 403


@social_bp.route("/api/posts/<int:pid>/like", methods=["POST"])
@login_required
def post_like(pid):
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404
    user = session.get("user", "Current User")
    liked = database.toggle_like(pid, user)
    
    # --- Reaction Notification ---
    if liked:
        post = database.get_post_by_id(pid)
        if post and post.get("author") != user:
            liker_prof = database.get_user_profile(user, org_id=org_id) or {}
            liker_name = liker_prof.get("display_name") or user
            notification_db.add_notification(
                post["author"],
                'like',
                'มีคนถูกใจโพสต์ของคุณ',
                f'{liker_name} ถูกใจโพสต์ของคุณ',
                link=f'#post-{pid}',
                org_id=org_id,
            )
            send_push_notification(post["author"], 'มีคนถูกใจโพสต์ของคุณ', f'{liker_name} ถูกใจโพสต์ของคุณ', url='#feed')
            threading.Thread(target=send_line_push_notification, args=(post["author"], 'มีคนถูกใจโพสต์ของคุณ', f'{liker_name} ถูกใจโพสต์ของคุณ'), kwargs={"org_id": org_id}).start()
    return jsonify({"ok": True, "liked": liked})


@social_bp.route("/api/posts/<int:pid>/react", methods=["POST"])
@login_required
def post_react(pid):
    """Set/toggle an emoji reaction on a post."""
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404
    user = session.get("user", "Anonymous")
    data = request.get_json(force=True)
    reaction = data.get("reaction", "like")
    
    reacted, reaction_type = database.set_reaction(pid, user, reaction)

    if reacted:
        REACTION_LABELS = {
            'like': '👍 ถูกใจ',
            'love': '❤️ รักเลย',
            'celebrate': '👏 ยอดเยี่ยม',
            'haha': '😆 ฮาเลย',
            'wow': '😮 ว้าว',
            'sad': '😢 เศร้า',
            'angry': '😡 โกรธ',
            'support': '🤝 ร่วมมือ',
            'insightful': '💡 ไอเดียดี',
            'target': '🎯 ตรงเป้า',
            'rocket': '🚀 ยอดเยี่ยม',
            'thankyou': '🙏 ขอบคุณ'
        }
        post = database.get_post_by_id(pid)
        if post and post.get("author") != user:
            reactor_prof = database.get_user_profile(user, org_id=org_id) or {}
            reactor_name = reactor_prof.get("display_name") or user
            label = REACTION_LABELS.get(reaction_type, reaction_type)
            notification_db.add_notification(
                post["author"],
                'like',
                'มีการแสดงความรู้สึกต่อโพสต์ของคุณ',
                f'{reactor_name} ได้ {label} ต่อโพสต์ของคุณ',
                link=f'#post-{pid}',
                org_id=org_id,
            )
            threading.Thread(target=send_line_push_notification, args=(post["author"], 'ความเคลื่อนไหวต่อโพสต์', f'{reactor_name} ได้ {label} ต่อโพสต์ของคุณ'), kwargs={"org_id": org_id}).start()

    reactions = database.get_post_reactions(pid)
    counts = {}
    for r in reactions:
        rtype = r['reaction']
        counts[rtype] = counts.get(rtype, 0) + 1
    
    return jsonify({
        "ok": True, "reacted": reacted, "reaction": reaction_type,
        "counts": counts, "total": len(reactions)
    })


@social_bp.route("/api/posts/<int:pid>/reactions", methods=["GET"])
@login_required
def get_reactions(pid):
    """Get all reactions for a post with user info."""
    org_id = get_current_org_id()
    if not check_post_access(pid, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพสต์นี้ในองค์กรของคุณ"}), 404
    user = session.get("user")
    reactions = database.get_post_reactions(pid)
    
    # Find current user's reaction
    my_reaction = None
    for r in reactions:
        if r['user'] == user:
            my_reaction = r['reaction']
            break
    
    # Group by reaction type
    counts = {}
    for r in reactions:
        rtype = r['reaction']
        counts[rtype] = counts.get(rtype, 0) + 1
    
    return jsonify({
        "ok": True, "reactions": reactions, "counts": counts,
        "total": len(reactions), "my_reaction": my_reaction
    })


@social_bp.route("/api/posts/<int:pid>/summarize", methods=["POST"])
@login_required
@_limiter.limit("20 per minute; 60 per hour")
def summarize_post_route(pid):
    post = database.get_post_by_id(pid)
    my_org = get_current_org_id()
    if not post or (post.get("organization_id") is not None and my_org is not None and int(post["organization_id"]) != int(my_org)):
        return jsonify({"ok": False, "error": "Post not found"}), 404

    content = post["content"]
    system_prompt = "ช่วยสรุปเนื้อหาสำคัญของโพสต์นี้ให้เป็นข้อความสั้นๆ ประมาณ 1-2 ประโยค ด้วยภาษาไทยที่กระชับและเข้าใจง่ายที่สุดค่ะ"
    
    try:
        provider = ai_providers.get_provider()
        full_summary = ""
        for chunk in provider.chat_stream(content, [], system_prompt):
            if chunk:
                full_summary += chunk
        
        database.update_post_summary(pid, full_summary)
        return jsonify({"ok": True, "summary": full_summary})
    except Exception as e:
        logger.error(f"[Summarization] {e}")
        return jsonify({"ok": False, "error": "ไม่สามารถสรุปเนื้อหาได้ กรุณาลองใหม่"}), 500


def _poll_in_org(poll_id: int, org_id) -> bool:
    if not org_id:
        return False
    conn = database._get_conn()
    try:
        r = conn.execute(
            "SELECT p.organization_id FROM polls pl JOIN posts p ON pl.post_id = p.id WHERE pl.id = ?",
            (poll_id,),
        ).fetchone()
        return bool(r and r[0] is not None and int(r[0]) == int(org_id))
    finally:
        conn.close()


@social_bp.route("/api/polls/<int:poll_id>/vote", methods=["POST"])
@login_required
def vote_poll_route(poll_id):
    data = request.get_json(force=True)
    option_id = data.get("option_id")
    user = session.get("user")
    org_id = get_current_org_id()
    if not _poll_in_org(poll_id, org_id):
        return jsonify({"ok": False, "error": "ไม่พบโพลนี้ในองค์กรของคุณ"}), 404
    if option_id is None:
        return jsonify({"ok": False, "error": "Missing option_id"}), 400
        
    ok = database.vote_poll(poll_id, option_id, user)
    if ok:
        database.log_event(f"User {user} voted on poll {poll_id}", user=user, org_id=org_id)
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "คุณได้ลงคะแนนโหวตแล้ว หรือมีข้อผิดพลาดเกิดขึ้นค่ะ"}), 500


@social_bp.route("/api/polls/<int:poll_id>/user_vote")
@login_required
def get_user_vote_route(poll_id):
    user = session.get("user")
    org_id = get_current_org_id()
    if not _poll_in_org(poll_id, org_id):
        return jsonify({"option_id": None}), 404
    vote = database.get_user_vote(poll_id, user)
    return jsonify({"option_id": vote})


@social_bp.route("/api/feed/summarize", methods=["POST"])
@login_required
@_limiter.limit("10 per minute; 30 per hour")
def feed_daily_summary():
    user = session.get("user", "Admin")
    data = database.get_daily_activities(org_id=get_current_org_id())
    
    posts = data.get("posts", [])
    schedules = data.get("schedules", [])
    
    if not posts and not schedules:
        return jsonify({"ok": True, "summary": "สวัสดีค่ะพี่ๆ วันนี้ยังไม่มีข่าวสารหรือกิจกรรมใหม่บนฟีดเลยนะคะ น้องพั้นซ์แนะนำให้พี่ๆ ลองอัปโหลดหรือโพสต์แบ่งปันกิจกรรมใหม่ๆ กันได้เลยค่ะ 😊"})
    
    # Prepare prompt
    posts_text = "\n".join([f"- {p['author']} โพสต์ในหมวดหมู่ {p['category']}: {p['content'][:100]}" for p in posts])
    schedules_text = "\n".join([f"- {s['title']} ({s['category']}) วันที่ {s['date']} เวลา {s['time']}" for s in schedules])
    
    prompt = f"""คุณคือผู้ช่วยอัจฉริยะที่คอยสรุป 'Morning Brief' หรือภาพรวมกิจกรรมล่าสุดบน Feed ให้พี่ๆ ในทีมเข้าใจง่ายและเป็นกันเอง
    
    ข้อมูลกิจกรรมในรอบ 24 ชม. ที่ผ่านมา:
    {posts_text}
    
    ตารางงานและกิจกรรมที่กำลังจะเกิดขึ้น:
    {schedules_text}
    
    ช่วยสรุปข้อมูลเหล่านี้ให้น่าอ่านและกระชับในสไตล์น้องพั้นซ์ (ไม่เกิน 4-5 ประโยค) เพื่อให้พี่ๆ ในทีมเตรียมตัวทำงานในวันนี้อย่างมีความสุขและราบรื่นนะคะ
    """
    
    try:
        provider = ai_providers.get_provider()
        full_summary = ""
        system_prompt = "คุณคือ 'น้องพั้นซ์' AI Assistant สาวออฟฟิศผู้น่ารัก สดใส สุภาพ และเป็นกันเอง คอยช่วยเหลือพี่ๆ ในทีมเสมอ ตอบเป็นภาษาไทยค่ะ"
        
        for chunk in provider.chat_stream(prompt, [], system_prompt):
            if chunk:
                full_summary += chunk
        
        return jsonify({"ok": True, "summary": full_summary})
    except Exception as e:
        logger.error(f"[Daily Summary] {e}")
        return jsonify({"ok": False, "error": "ไม่สามารถสรุปข้อมูลวันนี้ได้ กรุณาลองใหม่"}), 500


@social_bp.route("/api/wiki", methods=["GET"])
@login_required
def list_wiki_pages():
    if not can_view_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ดูวิกิองค์กร"}), 403
    org_id = get_current_org_id()
    pages = database.get_wiki_pages(org_id=org_id)
    return jsonify({"pages": pages})


@social_bp.route("/api/wiki", methods=["POST"])
@login_required
def create_wiki_page_route():
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์สร้างหน้าวิกิ"}), 403
    data = request.json or {}
    title = data.get("title", "").strip()
    content = data.get("content", "").strip()
    category_id = data.get("category_id")
    
    if not title or not content:
        return jsonify({"ok": False, "error": "Title and content required"}), 400
        
    user = session.get("user")
    org_id = get_current_org_id()
    page_id, slug = database.create_wiki_page(title, content, user, category_id, org_id=org_id)

    # Ingest into RAG engine
    rag_engine.ingest_text(content, source_name=f"Wiki: {title}", category_id=category_id, org_id=org_id)

    database.log_event(f"Created Wiki page: {title}", user=user, org_id=org_id)
    return jsonify({"ok": True, "slug": slug})


@social_bp.route("/api/wiki/<slug>", methods=["GET"])
@login_required
def get_wiki_page_route(slug):
    if not can_view_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ดูวิกิองค์กร"}), 403
    org_id = get_current_org_id()
    page = database.get_wiki_page(slug, org_id=org_id)
    if not page:
        return jsonify({"ok": False, "error": "Page not found"}), 404
    return jsonify({"ok": True, "page": page})


@social_bp.route("/api/wiki/<slug>", methods=["PUT"])
@login_required
def update_wiki_page_route(slug):
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์แก้ไขหน้าวิกิ"}), 403
    data = request.json or {}
    title = data.get("title", "").strip()
    content = data.get("content", "").strip()
    category_id = data.get("category_id")
    
    if not title or not content:
        return jsonify({"ok": False, "error": "Title and content required"}), 400
        
    org_id = get_current_org_id()
    if database.update_wiki_page(slug, title, content, category_id, org_id=org_id):
        # Update RAG engine
        rag_engine.ingest_text(content, source_name=f"Wiki: {title}", category_id=category_id, org_id=org_id)
        
        database.log_event(f"Updated Wiki page: {title}", user=session.get("user"), org_id=org_id)
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "Update failed"}), 404


@social_bp.route("/api/wiki/<slug>", methods=["DELETE"])
@login_required
def delete_wiki_page_route(slug):
    if not can_delete_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ลบหน้าวิกิ"}), 403
    org_id = get_current_org_id()
    page = database.get_wiki_page(slug, org_id=org_id)
    if not page:
        return jsonify({"ok": False}), 404
        
    if database.delete_wiki_page(slug, org_id=org_id):
        # Remove from RAG scoped to this org
        rag_engine._get_kb().delete_by_source(f"Wiki: {page['title']}", org_id=org_id)
        database.log_event(f"Deleted Wiki page: {slug}", user=session.get("user"), org_id=org_id)
        return jsonify({"ok": True})
    return jsonify({"ok": False}), 500


def _is_kanban_board_admin(org_id, user=None):
    """True when user is an admin/owner of this organization or platform superadmin."""
    u = user if user is not None else session.get("user")
    if not u:
        return False
    if is_superadmin_user(u):
        return True
    return bool(org_id and database.is_org_admin(org_id, u))


def _can_manage_kanban(item, org_id):
    """แก้หรือลบคอลัมน์/การ์ดได้ถ้าเป็นคนสร้างหรือผู้ดูแลองค์กร
    (คอลัมน์เริ่มต้น รอทำ กำลังทำ เสร็จแล้ว ถูกสร้างโดย System ผู้ดูแลองค์กรจึงต้องจัดการได้)"""
    user = session.get("user")
    creator = (item.get("created_by") or "").strip().lower()
    return bool(user and creator == user.strip().lower()) or _is_kanban_board_admin(org_id, user)


@social_bp.route("/api/kanban/permissions", methods=["GET"])
@login_required
def kanban_get_permissions_route():
    org_id = get_current_org_id()
    user = session.get("user")
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    policy = database.kanban_get_permissions(org_id)
    is_board_admin = _is_kanban_board_admin(org_id, user)
    return jsonify({
        "ok": True,
        "permissions": policy,
        "can_manage_permissions": is_board_admin,
        "can_create_card": database.kanban_can_create_card(org_id, user, policy=policy, is_admin_override=is_board_admin),
        "can_manage_columns": database.kanban_can_manage_columns(org_id, user, policy=policy, is_admin_override=is_board_admin),
    })


@social_bp.route("/api/kanban/permissions", methods=["PUT", "POST"])
@login_required
def kanban_set_permissions_route():
    org_id = get_current_org_id()
    user = session.get("user")
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    if not _is_kanban_board_admin(org_id, user):
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลองค์กรเท่านั้นที่ตั้งค่าสิทธิ์กระดานงานได้"}), 403

    data = request.get_json(silent=True) or {}
    edit_mode = str(data.get("edit_mode") or "all").strip().lower()
    if edit_mode not in database.KANBAN_EDIT_MODES:
        return jsonify({"ok": False, "error": "รูปแบบสิทธิ์ไม่ถูกต้อง"}), 400

    raw_users = data.get("allowed_users") or []
    if not isinstance(raw_users, list):
        return jsonify({"ok": False, "error": "รายชื่อผู้ใช้ไม่ถูกต้อง"}), 400

    delete_mode = data.get("delete_mode")
    if delete_mode is not None:
        delete_mode = str(delete_mode or "admin").strip().lower()
        if delete_mode not in database.KANBAN_DELETE_MODES:
            return jsonify({"ok": False, "error": "รูปแบบสิทธิ์ลบงานไม่ถูกต้อง"}), 400

    raw_del_users = data.get("delete_allowed_users")
    if raw_del_users is not None and not isinstance(raw_del_users, list):
        return jsonify({"ok": False, "error": "รายชื่อผู้มีสิทธิ์ลบงานไม่ถูกต้อง"}), 400

    # Restrict allowed_users & delete_allowed_users to valid members of this organization
    org_members = {str(m.get("username", "")).strip().lower(): m.get("username") for m in (database.get_org_members(org_id) or [])}
    valid_users = []
    for u in raw_users:
        key = str(u or "").strip().lower()
        if key in org_members:
            valid_users.append(org_members[key])

    valid_del_users = None
    if raw_del_users is not None:
        valid_del_users = []
        for u in raw_del_users:
            key = str(u or "").strip().lower()
            if key in org_members:
                valid_del_users.append(org_members[key])

    allow_member_create = bool(data.get("allow_member_create", True))
    saved = database.kanban_set_permissions(
        org_id=org_id,
        edit_mode=edit_mode,
        allowed_users=valid_users,
        allow_member_create=allow_member_create,
        updated_by=user,
        delete_mode=delete_mode,
        delete_allowed_users=valid_del_users,
    )
    try:
        database.log_audit_event(
            user,
            "KANBAN_PERMISSIONS_UPDATED",
            f"mode={edit_mode} users={','.join(valid_users)} allow_create={allow_member_create} "
            f"delete_mode={saved.get('delete_mode')} del_users={','.join(saved.get('delete_allowed_users') or [])}",
            get_client_ip(),
            org_id,
        )
    except Exception:
        pass
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": True, "permissions": saved})


def _notify_kanban_board_members(members, org_id, creator, board_title, is_new=True):
    """Notify newly invited members of a Kanban project board via in-app bell + Web Push + LINE."""
    if not members or not org_id:
        return
    org_members = {
        str(m.get("username") or "").strip().lower(): m.get("username")
        for m in (database.get_org_members(org_id) or [])
    }
    creator_low = (creator or "").strip().lower()
    prof = database.get_user_profile(creator, org_id=org_id) or {}
    creator_name = prof.get("display_name") or creator or "ผู้ดูแล"
    n_title = "คุณถูกเพิ่มเข้าโปรเจกต์ใหม่ (Kanban)" if is_new else "คุณถูกเพิ่มเข้าโปรเจกต์ในกระดานงาน"
    n_body = f"โปรเจกต์ '{board_title}' · โดย {creator_name}"
    seen = set()
    for raw_u in members:
        key = str(raw_u or "").strip().lower()
        if not key or key == creator_low or key in seen:
            continue
        target = org_members.get(key)
        if not target:
            continue
        seen.add(key)
        try:
            notification_db.add_notification(target, "kanban", n_title, n_body, link="#kanban", org_id=org_id)
            batch_send_push_notification([target], n_title, n_body, url="/#kanban")
            threading.Thread(
                target=send_line_push_notification,
                args=(target, "📋 เพิ่มคุณเข้าโปรเจกต์ใหม่ (Kanban)", f"{creator_name} เพิ่มคุณเข้าโปรเจกต์ '{board_title}'"),
                kwargs={
                    "fields": {"โปรเจกต์": board_title, "ผู้สร้าง/ผู้เชิญ": creator_name, "เปิดดูได้ที่": "เมนู กระดานงาน (Kanban)"},
                    "org_id": org_id,
                },
                daemon=True,
            ).start()
        except Exception as e:
            logger.debug(f"kanban board member notify skipped for {target}: {e}")


def _can_manage_kanban_board(board, org_id, user, is_admin_override=False):
    if not board or not user:
        return False
    if is_admin_override:
        return True
    return (board.get("created_by") or "").strip().lower() == user.strip().lower()


def _can_delete_kanban_board(board, org_id, user, policy=None, is_admin_override=False):
    if not board or board.get("is_default"):
        return False
    return database.kanban_can_delete_card(
        org_id, user, {"created_by": board.get("created_by") or ""}, policy=policy, is_admin_override=is_admin_override
    )


@social_bp.route("/api/kanban/boards", methods=["GET"])
@login_required
def kanban_list_boards_route():
    org_id = get_current_org_id()
    user = session.get("user")
    if not org_id:
        return jsonify({"ok": False, "error": "คุณยังไม่ได้อยู่ในองค์กร"}), 403
    is_board_admin = _is_kanban_board_admin(org_id, user)
    policy = database.kanban_get_permissions(org_id)
    boards = database.kanban_list_boards(org_id, username=user, is_admin_override=is_board_admin)
    for b in boards:
        b["can_manage"] = _can_manage_kanban_board(b, org_id, user, is_admin_override=is_board_admin)
        b["can_delete"] = _can_delete_kanban_board(b, org_id, user, policy=policy, is_admin_override=is_board_admin)
    return jsonify({
        "ok": True,
        "boards": boards,
        "can_create_board": database.kanban_can_create_card(org_id, user, policy=policy, is_admin_override=is_board_admin),
    })


@social_bp.route("/api/kanban/boards", methods=["POST"])
@login_required
def kanban_create_board_route():
    org_id = get_current_org_id()
    user = session.get("user")
    if not org_id or not user:
        return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อน"}), 401
    is_board_admin = _is_kanban_board_admin(org_id, user)
    policy = database.kanban_get_permissions(org_id)
    if not database.kanban_can_create_card(org_id, user, policy=policy, is_admin_override=is_board_admin):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์สร้างโปรเจกต์ใหม่ในกระดานงาน"}), 403

    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()[:120]
    description = str(data.get("description") or "").strip()[:400]
    visibility = str(data.get("visibility") or "org").strip().lower()
    if not title:
        return jsonify({"ok": False, "error": "กรุณาระบุชื่อโปรเจกต์หรือกระดาน"}), 400
    if visibility not in database.KANBAN_BOARD_VISIBILITIES:
        return jsonify({"ok": False, "error": "รูปแบบการมองเห็นไม่ถูกต้อง"}), 400

    raw_members = data.get("members") or []
    if not isinstance(raw_members, list):
        return jsonify({"ok": False, "error": "รายชื่อสมาชิกไม่ถูกต้อง"}), 400
    org_members = {str(m.get("username") or "").strip().lower(): m.get("username") for m in (database.get_org_members(org_id) or [])}
    valid_members = [org_members[str(u).strip().lower()] for u in raw_members if str(u or "").strip().lower() in org_members]

    board = database.kanban_create_board(
        org_id=org_id,
        title=title,
        description=description,
        visibility=visibility,
        members=valid_members if visibility == "members" else [],
        created_by=user,
    )
    if visibility == "members" and board.get("members"):
        _notify_kanban_board_members(board["members"], org_id, user, title, is_new=True)
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": True, "board": board}), 201


@social_bp.route("/api/kanban/boards/<int:board_id>", methods=["PUT"])
@login_required
def kanban_update_board_route(board_id):
    org_id = get_current_org_id()
    user = session.get("user")
    board = database.kanban_get_board_meta(board_id, org_id=org_id)
    if not board:
        return jsonify({"ok": False, "error": "ไม่พบโปรเจกต์นี้ในองค์กรของคุณ"}), 404
    is_board_admin = _is_kanban_board_admin(org_id, user)
    if not _can_manage_kanban_board(board, org_id, user, is_admin_override=is_board_admin):
        return jsonify({"ok": False, "error": "เฉพาะผู้สร้างโปรเจกต์หรือผู้ดูแลองค์กรเท่านั้นที่แก้ไขได้"}), 403

    data = request.get_json(silent=True) or {}
    visibility = data.get("visibility")
    if visibility is not None and str(visibility).strip().lower() not in database.KANBAN_BOARD_VISIBILITIES:
        return jsonify({"ok": False, "error": "รูปแบบการมองเห็นไม่ถูกต้อง"}), 400

    valid_members = None
    if "members" in data:
        if not isinstance(data.get("members"), list):
            return jsonify({"ok": False, "error": "รายชื่อสมาชิกไม่ถูกต้อง"}), 400
        org_members = {str(m.get("username") or "").strip().lower(): m.get("username") for m in (database.get_org_members(org_id) or [])}
        valid_members = [org_members[str(u).strip().lower()] for u in data["members"] if str(u or "").strip().lower() in org_members]

    old_members_low = {str(m).strip().lower() for m in (board.get("members") or [])}
    updated = database.kanban_update_board(
        board_id,
        org_id,
        title=data.get("title"),
        description=data.get("description"),
        visibility=visibility,
        members=valid_members,
    )
    if updated and updated.get("visibility") == "members":
        newly_added = [m for m in (updated.get("members") or []) if m.lower() not in old_members_low]
        if newly_added:
            _notify_kanban_board_members(newly_added, org_id, user, updated["title"], is_new=False)
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": True, "board": updated})


@social_bp.route("/api/kanban/boards/<int:board_id>", methods=["DELETE"])
@login_required
def kanban_delete_board_route(board_id):
    org_id = get_current_org_id()
    user = session.get("user")
    board = database.kanban_get_board_meta(board_id, org_id=org_id)
    if not board:
        return jsonify({"ok": False, "error": "ไม่พบโปรเจกต์นี้ในองค์กรของคุณ"}), 404
    if board.get("is_default"):
        return jsonify({"ok": False, "error": "ไม่สามารถลบกระดานหลักขององค์กรได้"}), 400
    is_board_admin = _is_kanban_board_admin(org_id, user)
    policy = database.kanban_get_permissions(org_id)
    if not _can_delete_kanban_board(board, org_id, user, policy=policy, is_admin_override=is_board_admin):
        return jsonify({"ok": False, "error": "คุณยังไม่ได้รับสิทธิ์ลบโปรเจกต์นี้ (ต้องได้รับสิทธิ์จากผู้ดูแลองค์กรก่อน)"}), 403
    ok = database.kanban_delete_board(board_id, org_id)
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": ok})


@social_bp.route("/api/kanban/board", methods=["GET"])
@login_required
def kanban_get_board():
    org_id = get_current_org_id()
    user = session.get("user")
    policy = database.kanban_get_permissions(org_id)
    is_board_admin = _is_kanban_board_admin(org_id, user)

    visible_boards = database.kanban_list_boards(org_id, username=user, is_admin_override=is_board_admin)
    for b in visible_boards:
        b["can_manage"] = _can_manage_kanban_board(b, org_id, user, is_admin_override=is_board_admin)
        b["can_delete"] = _can_delete_kanban_board(b, org_id, user, policy=policy, is_admin_override=is_board_admin)

    req_board_id = request.args.get("board_id", type=int)
    active_board = None
    if req_board_id is not None:
        meta = database.kanban_get_board_meta(req_board_id, org_id=org_id)
        if not meta:
            return jsonify({"ok": False, "error": "ไม่พบโปรเจกต์นี้ในองค์กรของคุณ"}), 404
        if not database.kanban_can_view_board(meta, user, is_admin_override=is_board_admin):
            return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์เข้าถึงโปรเจกต์นี้ (จำกัดเฉพาะสมาชิกที่ได้รับเชิญ)"}), 403
        active_board = next((b for b in visible_boards if int(b["id"]) == int(req_board_id)), meta)
    elif visible_boards:
        active_board = visible_boards[0]

    target_bid = active_board["id"] if active_board else None
    columns = database.kanban_get_board(org_id, board_id=target_bid)
    for col in columns:
        col["can_manage"] = _can_manage_kanban(col, org_id)
        for card in col.get("cards") or []:
            card["can_edit"] = database.kanban_can_edit_card(
                org_id, user, card, policy=policy, is_admin_override=is_board_admin
            )
            card["can_delete"] = database.kanban_can_delete_card(
                org_id, user, card, policy=policy, is_admin_override=is_board_admin
            )
    return jsonify({
        "ok": True,
        "board": active_board,
        "boards": visible_boards,
        "columns": columns,
        "permissions": policy,
        "can_manage_permissions": is_board_admin,
        "can_create_card": database.kanban_can_create_card(org_id, user, policy=policy, is_admin_override=is_board_admin),
        "can_manage_columns": database.kanban_can_manage_columns(org_id, user, policy=policy, is_admin_override=is_board_admin),
    })


@social_bp.route("/api/kanban/columns", methods=["POST"])
@login_required
def kanban_add_column():
    org_id = get_current_org_id()
    user = session.get("user")
    is_board_admin = _is_kanban_board_admin(org_id, user)
    if not database.kanban_can_manage_columns(org_id, user, is_admin_override=is_board_admin):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์เพิ่มคอลัมน์ในกระดานนี้"}), 403
    data = request.json or {}
    title = data.get("title", "").strip()
    color = data.get("color", "#6366f1")
    board_id = data.get("board_id")
    if board_id is not None:
        try:
            board_id = int(board_id)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "board_id ไม่ถูกต้อง"}), 400
        meta = database.kanban_get_board_meta(board_id, org_id=org_id)
        if not meta or not database.kanban_can_view_board(meta, user, is_admin_override=is_board_admin):
            return jsonify({"ok": False, "error": "ไม่พบโปรเจกต์หรือไม่มีสิทธิ์"}), 403
    if not title:
        return jsonify({"ok": False, "error": "กรุณาระบุชื่อคอลัมน์"}), 400
    col_id = database.kanban_add_column(title, color, created_by=user or "System", org_id=org_id, board_id=board_id)
    return jsonify({"ok": True, "id": col_id})


@social_bp.route("/api/kanban/columns/<int:col_id>", methods=["PUT"])
@login_required
def kanban_update_column(col_id):
    org_id = get_current_org_id()
    user = session.get("user")
    col = database.kanban_get_column(col_id, org_id=org_id)
    if not col:
        return jsonify({"ok": False, "error": "ไม่พบคอลัมน์นี้"}), 404
    if not _can_manage_kanban(col, org_id):
        return jsonify({"ok": False, "error": "แก้คอลัมน์นี้ได้เฉพาะคนที่สร้างหรือผู้ดูแลองค์กร"}), 403
    data = request.json or {}
    database.kanban_update_column(col_id, title=data.get("title"), color=data.get("color"))
    return jsonify({"ok": True})


@social_bp.route("/api/kanban/columns/<int:col_id>", methods=["DELETE"])
@login_required
def kanban_delete_column(col_id):
    org_id = get_current_org_id()
    user = session.get("user")
    col = database.kanban_get_column(col_id, org_id=org_id)
    if not col:
        return jsonify({"ok": False, "error": "ไม่พบคอลัมน์นี้"}), 404
    if not _can_manage_kanban(col, org_id):
        return jsonify({"ok": False, "error": "ลบคอลัมน์นี้ได้เฉพาะคนที่สร้างหรือผู้ดูแลองค์กร"}), 403
    ok = database.kanban_delete_column(col_id)
    return jsonify({"ok": ok})


@social_bp.route("/api/kanban/columns/reorder", methods=["POST"])
@login_required
def kanban_reorder_columns():
    org_id = get_current_org_id()
    user = session.get("user")
    if not database.kanban_can_manage_columns(org_id, user, is_admin_override=_is_kanban_board_admin(org_id, user)):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์จัดเรียงคอลัมน์ในกระดานนี้"}), 403
    data = request.get_json(silent=True) or {}
    order = data.get("order", [])
    if not isinstance(order, list):
        return jsonify({"ok": False, "error": "รูปแบบรายการคอลัมน์ไม่ถูกต้อง"}), 400
    clean_order = []
    for item in order:
        if not isinstance(item, dict) or "id" not in item or "position" not in item:
            return jsonify({"ok": False, "error": "ข้อมูลลำดับคอลัมน์ไม่ครบถ้วน"}), 400
        try:
            clean_order.append({"id": int(item["id"]), "position": int(item["position"])})
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "รหัสหรือตำแหน่งคอลัมน์ต้องเป็นตัวเลข"}), 400
    database.kanban_reorder_columns(clean_order, org_id=org_id)
    return jsonify({"ok": True})


def _notify_kanban_assignees(
    assignees,
    org_id,
    assigner,
    title,
    column_title="รอทำ",
    due_date="",
    priority="medium",
    is_new=True,
):
    """Send in-app notification + Web Push + LINE Push to org members newly assigned a Kanban task."""
    if not assignees or not org_id:
        return
    org_members = {
        str(m.get("username") or "").strip().lower(): m.get("username")
        for m in (database.get_org_members(org_id) or [])
    }
    assigner_low = (assigner or "").strip().lower()
    assigner_prof = database.get_user_profile(assigner, org_id=org_id) or {}
    assigner_name = assigner_prof.get("display_name") or assigner or "สมาชิกทีม"
    prio_th = {"high": "สำคัญมาก", "medium": "ปกติ", "low": "น้อย"}.get(str(priority or "medium").lower(), "ปกติ")
    due_clean = str(due_date or "").strip()
    col_label = str(column_title or "รอทำ").strip()

    n_title = "คุณได้รับมอบหมายงานใหม่ในกระดานงาน" if is_new else "เพิ่มคุณในงานบนกระดานงาน"
    meta_parts = [f"'{title}'", f"สถานะ: {col_label}"]
    if due_clean:
        meta_parts.append(f"กำหนดส่ง: {due_clean}")
    meta_parts.append(f"โดย {assigner_name}")
    n_body = " · ".join(meta_parts)

    notified = set()
    for raw_a in assignees:
        key = str(raw_a or "").strip().lower()
        if not key or key == assigner_low or key in notified:
            continue
        target = org_members.get(key)
        if not target:
            continue
        notified.add(key)
        try:
            notification_db.add_notification(
                target,
                "kanban",
                n_title,
                n_body,
                link="#kanban",
                org_id=org_id,
            )
            batch_send_push_notification([target], n_title, f"{title} · โดย {assigner_name}", url="/#kanban")
            threading.Thread(
                target=send_line_push_notification,
                args=(
                    target,
                    "📋 งานใหม่ในกระดานงาน (Kanban)" if is_new else "📋 อัปเดตงานในกระดานงาน (Kanban)",
                    f"{assigner_name} มอบหมายงาน '{title}' ให้คุณในกระดานงาน",
                ),
                kwargs={
                    "fields": {
                        "ชื่องาน": title,
                        "สถานะ": col_label,
                        "ความสำคัญ": prio_th,
                        "กำหนดส่ง": due_clean or "-",
                        "ผู้มอบหมาย": assigner_name,
                    },
                    "org_id": org_id,
                },
                daemon=True,
            ).start()
        except Exception as e:
            logger.error(f"Error sending kanban notification to {target}: {e}")


def _is_done_column(col_obj) -> bool:
    if not col_obj:
        return False
    t = str(col_obj.get("title") or "").strip().lower()
    return any(k in t for k in ("เสร็จ", "done", "complete", "completed", "ปิดงาน", "จบงาน"))


def _notify_kanban_card_event(card, org_id, actor, title, detail, send_line=False, extra_assignees=None):
    """Notify card creator & assignees (excluding actor, org-isolated) on card completion or due date change."""
    if not card or not org_id:
        return
    org_members = {
        str(m.get("username") or "").strip().lower(): m.get("username")
        for m in (database.get_org_members(org_id) or [])
    }
    actor_low = (actor or "").strip().lower()
    actor_prof = database.get_user_profile(actor, org_id=org_id) or {}
    actor_name = actor_prof.get("display_name") or actor or "สมาชิกทีม"
    n_body = f"{detail} · โดย {actor_name}"

    raw_targets = []
    for a in (card.get("assignee") or "").split(","):
        if a.strip():
            raw_targets.append(a.strip())
    for a in (extra_assignees or []):
        if str(a or "").strip():
            raw_targets.append(str(a).strip())
    creator = str(card.get("created_by") or "").strip()
    if creator and creator.lower() != "system":
        raw_targets.append(creator)

    notified = set()
    for raw_t in raw_targets:
        key = raw_t.lower()
        if not key or key == actor_low or key in notified:
            continue
        target = org_members.get(key)
        if not target:
            continue
        notified.add(key)
        try:
            notification_db.add_notification(target, "kanban", title, n_body, link="#kanban", org_id=org_id)
            batch_send_push_notification([target], title, n_body, url="/#kanban")
            if send_line:
                threading.Thread(
                    target=send_line_push_notification,
                    args=(target, f"✅ {title}", n_body),
                    kwargs={
                        "fields": {"ชื่องาน": card.get("title") or "-", "อัปเดต": detail, "โดย": actor_name},
                        "org_id": org_id,
                    },
                    daemon=True,
                ).start()
        except Exception as e:
            logger.debug(f"_notify_kanban_card_event skipped for {target}: {e}")


@social_bp.route("/api/kanban/cards", methods=["POST"])
@login_required
@_limiter.limit("30 per minute")
def kanban_add_card():
    org_id = get_current_org_id()
    current_user = session.get("user", "System")
    if not database.kanban_can_create_card(org_id, current_user, is_admin_override=_is_kanban_board_admin(org_id, current_user)):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์เพิ่มการ์ดงานในกระดานนี้"}), 403
    data = request.get_json(silent=True) or {}
    column_id = data.get("column_id")
    title = str(data.get("title") or "").strip()
    if not column_id or not title:
        return jsonify({"ok": False, "error": "Missing column_id or title"}), 400
    try:
        column_id_int = int(column_id)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "column_id ไม่ถูกต้อง"}), 400
    # ตรวจว่า column นั้นเป็นของ org นี้ และผู้ใช้มีสิทธิ์เข้าถึงบอร์ดของคอลัมน์นี้
    col_obj = database.kanban_get_column(column_id_int, org_id=org_id)
    if not _check_column_board_access(col_obj, org_id, user=current_user):
        return jsonify({"ok": False, "error": "ไม่พบ column หรือไม่มีสิทธิ์เข้าถึงโปรเจกต์นี้"}), 403
    assignees_raw = data.get("assignee", "")
    if assignees_raw and isinstance(assignees_raw, str):
        assignee_list = [a.strip() for a in assignees_raw.split(',') if a.strip()]
    else:
        assignee_list = []
        
    card_id = database.kanban_add_card(
        column_id=column_id_int,
        title=title,
        description=data.get("description", ""),
        priority=data.get("priority", "medium"),
        assignee=",".join(assignee_list) if assignee_list else "",
        due_date=data.get("due_date", ""),
        labels=data.get("labels", ""),
        color=data.get("color", ""),
        created_by=current_user,
        is_done=int(data.get("is_done", 0)),
        checklist=data.get("checklist"),
    )
    
    if assignee_list:
        _notify_kanban_assignees(
            assignee_list,
            org_id=org_id,
            assigner=current_user,
            title=title,
            column_title=col_obj.get("title") or "รอทำ",
            due_date=data.get("due_date", ""),
            priority=data.get("priority", "medium"),
            is_new=True,
        )
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": True, "id": card_id})


@social_bp.route("/api/kanban/from-message", methods=["POST"])
@login_required
@_limiter.limit("30 per minute")
def kanban_create_from_chat_message():
    """1-Click Chat-to-Kanban: สร้างการ์ดงานจากข้อความในแชททีม (กลุ่มหรือ DM) พร้อมตรวจสิทธิ์ห้อง/องค์กร 100%"""
    org_id = get_current_org_id()
    current_user = session.get("user", "System")
    is_adm = _is_kanban_board_admin(org_id, current_user)
    if not database.kanban_can_create_card(org_id, current_user, is_admin_override=is_adm):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์เพิ่มการ์ดงานในกระดานนี้"}), 403

    data = request.get_json(silent=True) or {}
    source_type = str(data.get("source_type") or "").strip().lower()
    if source_type not in ("room", "dm", "group"):
        return jsonify({"ok": False, "error": "source_type ต้องเป็น room หรือ dm"}), 400
    try:
        msg_id = int(data.get("message_id"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "message_id ไม่ถูกต้อง"}), 400

    # Verify message belongs to current org AND requester has access to that conversation
    source_text = ""
    source_sender = ""
    source_label = ""
    conn = database._get_conn()
    try:
        if source_type in ("room", "group"):
            row = conn.execute(
                """SELECT m.text, m.username, r.id, r.name, COALESCE(r.organization_id, 1)
                   FROM room_messages m
                   JOIN chat_rooms r ON r.id = m.room_id
                   WHERE m.id = ?""",
                (msg_id,),
            ).fetchone()
            if not row or int(row[4] or 0) != int(org_id):
                return jsonify({"ok": False, "error": "ไม่พบข้อความในองค์กรนี้"}), 404
            mem = conn.execute(
                "SELECT 1 FROM room_members WHERE room_id = ? AND LOWER(username) = LOWER(?)",
                (row[2], current_user),
            ).fetchone()
            if not mem and not is_adm:
                return jsonify({"ok": False, "error": "คุณไม่ได้เป็นสมาชิกห้องแชทนี้"}), 403
            source_text = (row[0] or "").strip()
            source_sender = (row[1] or "").strip()
            source_label = f"ห้อง {row[3] or 'แชททีม'}"
        else:
            row = conn.execute(
                """SELECT text, sender, recipient, COALESCE(organization_id, 1)
                   FROM private_messages WHERE id = ?""",
                (msg_id,),
            ).fetchone()
            if not row or int(row[3] or 0) != int(org_id):
                return jsonify({"ok": False, "error": "ไม่พบข้อความส่วนตัวในองค์กรนี้"}), 404
            me_low = current_user.lower()
            if me_low not in ((row[1] or "").lower(), (row[2] or "").lower()):
                return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์เข้าถึงข้อความส่วนตัวนี้"}), 403
            source_text = (row[0] or "").strip()
            source_sender = (row[1] or "").strip()
            source_label = f"แชทส่วนตัวกับ {row[2] if (row[1] or '').lower() == me_low else row[1]}"
    finally:
        conn.close()

    # Resolve target board & column with access check
    board_id = data.get("board_id")
    col_id = data.get("column_id")
    col_obj = None
    if col_id:
        try:
            col_obj = database.kanban_get_column(int(col_id), org_id=org_id)
        except (TypeError, ValueError):
            col_obj = None
        if not _check_column_board_access(col_obj, org_id, user=current_user):
            return jsonify({"ok": False, "error": "ไม่มีสิทธิ์เข้าถึงคอลัมน์หรือโปรเจกต์ที่เลือก"}), 403
    else:
        try:
            bid_int = int(board_id) if board_id else None
        except (TypeError, ValueError):
            bid_int = None
        if bid_int:
            bmeta = database.kanban_get_board_meta(bid_int, org_id=org_id)
            if not bmeta or not database.kanban_can_view_board(bmeta, current_user, is_admin_override=is_adm):
                return jsonify({"ok": False, "error": "ไม่มีสิทธิ์เข้าถึงโปรเจกต์ที่เลือก"}), 403
        cols = database.kanban_get_board(org_id, board_id=bid_int) or []
        if not cols:
            return jsonify({"ok": False, "error": "ไม่พบคอลัมน์ในกระดานงาน"}), 400
        col_obj = cols[0]

    raw_title = str(data.get("title") or "").strip()
    if not raw_title:
        first_line = source_text.splitlines()[0].strip() if source_text else "งานจากแชททีม"
        raw_title = first_line[:120]
    raw_desc = str(data.get("description") or "").strip()
    trace_note = f"[สร้างจาก{source_label} · ผู้ส่ง: {source_sender}]"
    if source_text and source_text not in raw_desc:
        full_desc = f"{raw_desc}\n\n{trace_note}\n{source_text}".strip() if raw_desc else f"{trace_note}\n{source_text}"
    else:
        full_desc = f"{raw_desc}\n\n{trace_note}".strip() if raw_desc else trace_note

    assignees_raw = data.get("assignee", "")
    assignee_list = [a.strip() for a in str(assignees_raw).split(",") if a.strip()]
    priority = str(data.get("priority") or "medium").strip().lower()
    if priority not in ("low", "medium", "high"):
        priority = "medium"
    due_date = str(data.get("due_date") or "").strip()[:10]

    card_id = database.kanban_add_card(
        column_id=int(col_obj["id"]),
        title=raw_title[:200],
        description=full_desc[:2000],
        priority=priority,
        assignee=",".join(assignee_list),
        due_date=due_date,
        created_by=current_user,
    )
    if assignee_list:
        _notify_kanban_assignees(
            assignee_list,
            org_id=org_id,
            assigner=current_user,
            title=raw_title[:200],
            column_title=col_obj.get("title") or "รอทำ",
            due_date=due_date,
            priority=priority,
            is_new=True,
        )
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": True, "id": card_id, "column_id": int(col_obj["id"]), "title": raw_title[:200]})


@social_bp.route("/api/kanban/cards/<int:card_id>", methods=["PUT"])
@login_required
def kanban_update_card(card_id):
    org_id = get_current_org_id()
    if not check_card_access(card_id, org_id):
        return jsonify({"ok": False, "error": "ไม่พบการ์ดนี้ในองค์กรของคุณ"}), 404
        
    data = request.json or {}
    old_card = database.kanban_get_card(card_id)
    if not old_card:
        return jsonify({"ok": False, "error": "ไม่พบงานนี้"}), 404

    current_user = session.get("user", "System")
    if not database.kanban_can_edit_card(org_id, current_user, old_card, is_admin_override=_is_kanban_board_admin(org_id, current_user)):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์แก้ไขการ์ดงานนี้"}), 403
        
    target_col_obj = None
    if data.get("column_id") is not None:
        try:
            _target_col = int(data["column_id"])
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "column_id ไม่ถูกต้อง"}), 400
        target_col_obj = database.kanban_get_column(_target_col, org_id=org_id)
        if not _check_column_board_access(target_col_obj, org_id, user=current_user):
            return jsonify({"ok": False, "error": "ไม่พบ column ปลายทางในองค์กรของคุณ"}), 403
    else:
        target_col_obj = database.kanban_get_column(old_card.get("column_id"), org_id=org_id)

    database.kanban_update_card(card_id, **data)

    assignees_raw = data.get("assignee", "")
    if isinstance(assignees_raw, str):
        new_assignee_list = [a.strip() for a in assignees_raw.split(',') if a.strip()]
    else:
        new_assignee_list = []
        
    old_assignee_low = {a.strip().lower() for a in (old_card.get("assignee") or "").split(',') if a.strip()}
    # Notify ONLY newly added assignees (case-insensitive)
    added_assignees = [a for a in new_assignee_list if a.lower() not in old_assignee_low and a.lower() != current_user.lower()]
    if added_assignees:
        _notify_kanban_assignees(
            added_assignees,
            org_id=org_id,
            assigner=current_user,
            title=data.get("title") or old_card.get("title") or "งานในกระดาน",
            column_title=(target_col_obj or {}).get("title") or "กระดานงาน",
            due_date=data.get("due_date", old_card.get("due_date", "")),
            priority=data.get("priority", old_card.get("priority", "medium")),
            is_new=False,
        )

    # Notify card creator & assignees if due_date changed or card moved into Done column
    try:
        new_due = str(data.get("due_date") if "due_date" in data else (old_card.get("due_date") or "")).strip()[:10]
        old_due = str(old_card.get("due_date") or "").strip()[:10]
        card_title = data.get("title") or old_card.get("title") or "งานในกระดาน"
        if "due_date" in data and new_due != old_due:
            due_desc = f"กำหนดส่งใหม่: {new_due}" if new_due else "ยกเลิกวันกำหนดส่ง"
            if old_due:
                due_desc += f" (เดิม {old_due})"
            _notify_kanban_card_event(
                old_card,
                org_id=org_id,
                actor=current_user,
                title=f"เปลี่ยนวันกำหนดส่งงาน: {card_title}",
                detail=due_desc,
                send_line=False,
                extra_assignees=new_assignee_list,
            )
        old_col_obj = database.kanban_get_column(old_card.get("column_id"), org_id=org_id)
        if (
            target_col_obj
            and int(target_col_obj.get("id") or 0) != int(old_card.get("column_id") or 0)
            and _is_done_column(target_col_obj)
            and not _is_done_column(old_col_obj)
        ):
            _notify_kanban_card_event(
                old_card,
                org_id=org_id,
                actor=current_user,
                title=f"งานเสร็จสมบูรณ์แล้ว: {card_title}",
                detail=f"ย้ายไปที่คอลัมน์ '{target_col_obj.get('title') or 'เสร็จแล้ว'}'",
                send_line=True,
                extra_assignees=new_assignee_list,
            )
    except Exception as _kne:
        logger.debug(f"kanban_update_card event notify skipped: {_kne}")

    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": True})


@social_bp.route("/api/kanban/cards/<int:card_id>", methods=["DELETE"])
@login_required
def kanban_delete_card(card_id):
    org_id = get_current_org_id()
    if not check_card_access(card_id, org_id):
        return jsonify({"ok": False, "error": "ไม่พบการ์ดนี้ในองค์กรของคุณ"}), 404

    user = session.get("user")
    card = database.kanban_get_card(card_id)
    if not card:
        return jsonify({"ok": False, "error": "ไม่พบงานนี้"}), 404
    if not database.kanban_can_delete_card(
        org_id, user, card, is_admin_override=_is_kanban_board_admin(org_id, user)
    ):
        return jsonify({"ok": False, "error": "คุณยังไม่ได้รับสิทธิ์ลบงานในกระดานนี้ (ต้องได้รับสิทธิ์จากผู้ดูแลองค์กรก่อน)"}), 403
    ok = database.kanban_delete_card(card_id)
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": ok})


@social_bp.route("/api/kanban/cards/<int:card_id>/move", methods=["POST"])
@login_required
def kanban_move_card(card_id):
    org_id = get_current_org_id()
    if not check_card_access(card_id, org_id):
        return jsonify({"ok": False, "error": "ไม่พบการ์ดนี้ในองค์กรของคุณ"}), 404

    card = database.kanban_get_card(card_id)
    user = session.get("user")
    if not card or not database.kanban_can_edit_card(org_id, user, card, is_admin_override=_is_kanban_board_admin(org_id, user)):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ย้ายหรือลากการ์ดงานนี้"}), 403

    data = request.json or {}
    new_column_id = data.get("column_id")
    new_position = data.get("position", 0)
    if new_column_id is None:
        return jsonify({"ok": False, "error": "Missing column_id"}), 400
    # column ปลายทางต้องเป็นของ org เดียวกันและผู้ใช้มีสิทธิ์เข้าถึงบอร์ดนั้น — กันย้ายการ์ดข้ามองค์กร/ข้ามโปรเจกต์ลับ
    dest_col = database.kanban_get_column(int(new_column_id), org_id=org_id)
    if not _check_column_board_access(dest_col, org_id, user=user):
        return jsonify({"ok": False, "error": "ไม่พบ column ปลายทางในองค์กรของคุณ"}), 403
    old_col_obj = database.kanban_get_column(card.get("column_id"), org_id=org_id)
    ok = database.kanban_move_card(card_id, int(new_column_id), int(new_position))
    
    # Also update 'is_done' if passed (for automatic status on move to Done column)
    is_done = data.get("is_done")
    if is_done is not None:
        database.kanban_update_card(card_id, is_done=int(is_done))

    # Notify card creator & assignees when card is moved to Done column
    try:
        moved_to_done = (
            ok
            and int(new_column_id) != int(card.get("column_id") or 0)
            and (_is_done_column(dest_col) or (is_done is not None and int(is_done) == 1))
            and not _is_done_column(old_col_obj)
        )
        if moved_to_done:
            _notify_kanban_card_event(
                card,
                org_id=org_id,
                actor=user,
                title=f"งานเสร็จสมบูรณ์แล้ว: {card.get('title') or 'Kanban'}",
                detail=f"ย้ายไปที่คอลัมน์ '{(dest_col or {}).get('title') or 'เสร็จแล้ว'}'",
                send_line=True,
            )
    except Exception as _mne:
        logger.debug(f"kanban_move_card done notify skipped: {_mne}")
        
    # Broadcast board update via socketio
    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": ok})


@social_bp.route("/api/kanban/cards/<int:card_id>/comments", methods=["GET"])
@login_required
def kanban_get_card_comments_route(card_id):
    org_id = get_current_org_id()
    if not check_card_access(card_id, org_id):
        return jsonify({"ok": False, "error": "ไม่พบการ์ดงานนี้หรือไม่มีสิทธิ์เข้าถึง"}), 404
    comments = database.kanban_get_card_comments(card_id, org_id)
    return jsonify({"ok": True, "comments": comments})


@social_bp.route("/api/kanban/cards/<int:card_id>/comments", methods=["POST"])
@login_required
@_limiter.limit("40 per minute")
def kanban_add_card_comment_route(card_id):
    org_id = get_current_org_id()
    user = session.get("user")
    if not check_card_access(card_id, org_id, user=user):
        return jsonify({"ok": False, "error": "ไม่พบการ์ดงานนี้หรือไม่มีสิทธิ์เข้าถึง"}), 404
    data = request.get_json(silent=True) or {}
    content = str(data.get("content") or "").strip()
    if not content:
        return jsonify({"ok": False, "error": "กรุณากรอกข้อความอัปเดตความคืบหน้า"}), 400
    if len(content) > 1000:
        return jsonify({"ok": False, "error": "ข้อความยาวเกินไป (สูงสุด 1,000 ตัวอักษร)"}), 400

    card = database.kanban_get_card(card_id)
    comment = database.kanban_add_card_comment(card_id, org_id, user, content)

    # Notify card assignees & creator (except commenter) via in-app bell + LINE
    try:
        targets = set()
        for a in (card.get("assignee") or "").split(","):
            if a.strip():
                targets.add(a.strip())
        if card.get("created_by") and card["created_by"] != "System":
            targets.add(card["created_by"].strip())
        org_members = {str(m.get("username") or "").strip().lower(): m.get("username") for m in (database.get_org_members(org_id) or [])}
        prof = database.get_user_profile(user, org_id=org_id) or {}
        sender_name = prof.get("display_name") or user
        snippet = content if len(content) <= 90 else content[:90] + "..."
        notified = set()
        for raw_t in targets:
            key = raw_t.lower()
            if key == (user or "").lower() or key in notified:
                continue
            resolved = org_members.get(key)
            if not resolved:
                continue
            notified.add(key)
            n_title = f"อัปเดตความคืบหน้างาน: {card.get('title') or 'Kanban'}"
            n_body = f"{sender_name}: {snippet}"
            notification_db.add_notification(resolved, "kanban", n_title, n_body, link="#kanban", org_id=org_id)
            batch_send_push_notification([resolved], n_title, n_body, url="/#kanban")
            threading.Thread(
                target=send_line_push_notification,
                args=(resolved, "💬 อัปเดตความคืบหน้า (Kanban)", f"{sender_name} อัปเดตงาน '{card.get('title')}': {snippet}"),
                kwargs={
                    "fields": {"ชื่องาน": card.get("title") or "-", "โดย": sender_name, "ข้อความ": snippet},
                    "org_id": org_id,
                },
                daemon=True,
            ).start()
    except Exception as _ce:
        logger.debug(f"kanban comment notify skipped: {_ce}")

    socketio.emit("kanban_update", {}, room="kanban_board")
    return jsonify({"ok": True, "comment": comment}), 201


@social_bp.route("/api/wiki/pages", methods=["GET"])
@login_required
def wiki_list_pages():
    if not can_view_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ดูวิกิองค์กร"}), 403
    q = request.args.get("q", "").strip()
    org_id = get_current_org_id()
    if q:
        pages = database.wiki_search(q, org_id=org_id)
    else:
        pages = database.wiki_get_all_pages(org_id=org_id)
    return jsonify({"ok": True, "pages": pages})


@social_bp.route("/api/wiki/pages", methods=["POST"])
@login_required
def wiki_create_page():
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์สร้างบทความวิกิ"}), 403
    data = request.json or {}
    title = data.get("title", "").strip()
    content = data.get("content", "")
    if not title:
        return jsonify({"ok": False, "error": "กรุณาระบุหัวข้อบทความ"}), 400
    org_id = get_current_org_id()
    page_id, slug = database.wiki_create_page(
        title=title,
        content=content,
        author=session.get("user", "Anonymous"),
        category_id=data.get("category_id"),
        org_id=org_id
    )
    try:
        if content.strip():
            rag_engine.ingest_text(content, source_name=f"Wiki: {title}", category_id=data.get("category_id"), org_id=org_id)
    except Exception:
        pass
    return jsonify({"ok": True, "id": page_id, "slug": slug})


@social_bp.route("/api/wiki/pages/<int:page_id>", methods=["GET"])
@login_required
def wiki_get_page(page_id):
    if not can_view_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ดูวิกิองค์กร"}), 403
    org_id = get_current_org_id()
    page = database.wiki_get_page(page_id=page_id, org_id=org_id)
    if not page:
        return jsonify({"ok": False, "error": "ไม่พบบทความ"}), 404
    return jsonify({"ok": True, "page": page})


@social_bp.route("/api/wiki/pages/<int:page_id>", methods=["PUT"])
@login_required
def wiki_update_page(page_id):
    if not can_edit_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์แก้ไขบทความวิกิ"}), 403
    data = request.json or {}
    org_id = get_current_org_id()
    database.wiki_update_page(page_id, title=data.get("title"), content=data.get("content"), category_id=data.get("category_id"), org_id=org_id)
    try:
        if (data.get("title") or "").strip() and (data.get("content") or "").strip():
            rag_engine.ingest_text(data["content"], source_name=f"Wiki: {data['title'].strip()}", category_id=data.get("category_id"), org_id=org_id)
    except Exception:
        pass
    return jsonify({"ok": True})


@social_bp.route("/api/wiki/pages/<int:page_id>", methods=["DELETE"])
@login_required
def wiki_delete_page(page_id):
    if not can_delete_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ลบหน้าวิกิ"}), 403
    org_id = get_current_org_id()
    ok = database.wiki_delete_page(page_id, org_id=org_id)
    return jsonify({"ok": ok})


@social_bp.route("/api/wiki/pages/<int:page_id>/export", methods=["GET"])
@login_required
def export_wiki_page(page_id):
    if not can_view_knowledge_base():
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ส่งออกวิกิ"}), 403
    export_format = request.args.get("format", "txt").lower()
    org_id = get_current_org_id()
    page = database.wiki_get_page(page_id=page_id, org_id=org_id)
    if not page:
        return jsonify({"ok": False, "error": "ไม่พบบทความ"}), 404

    title = page.get("title", "wiki_export")
    content = page.get("content", "")
    author = page.get("author", "Unknown")
    updated_at = page.get("updated_at", "")

    from flask import Response
    ext = "md" if export_format == "md" else "txt"
    safe_title = secure_filename(title) or "wiki_export"
    download_name = f"{safe_title}_{page_id}.{ext}"
    export_text = f"# {title}\nAuthor: {author}\nUpdated: {updated_at}\n\n{content}"
    return Response(
        export_text.encode("utf-8"),
        mimetype="text/markdown; charset=utf-8" if ext == "md" else "text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
    )

