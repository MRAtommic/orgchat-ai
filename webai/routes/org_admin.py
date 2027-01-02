# -*- coding: utf-8 -*-
"""
routes/org_admin.py — Organization security policy, member lifecycle and admin overview.

  GET/POST /api/org/security/policy         นโยบายความปลอดภัยขององค์กร
  GET      /api/org/security/my-status      สถานะของผู้ใช้เอง (ต้องตั้งค่า 2FA หรือไม่)
  GET      /api/org/security/members        สถานะ 2FA + สิทธิ์ของสมาชิกทุกคน (ตารางสิทธิ์)
  GET      /api/org/overview                แดชบอร์ดภาพรวม
  GET      /api/org/invites                 คำเชิญที่ค้างอยู่
  DELETE   /api/org/invites/<token>         ยกเลิกคำเชิญ
  POST     /api/org/members/import          นำเข้าสมาชิกหลายคน
  POST     /api/org/members/<u>/offboard    ขั้นตอนเมื่อพนักงานลาออก
  GET      /api/org/audit(+/export)         Audit log แบบกรองได้ + ส่งออก CSV
"""
import csv
import io
import mimetypes
import os
import re
import secrets
import string
import uuid
from datetime import datetime
from pathlib import Path

from flask import Blueprint, Response, jsonify, request, send_file, session

import database
from db import org_security, org_features
from routes.shared import (
    can_access_financial,
    detect_safe_image_format,
    get_client_ip,
    get_current_org_id,
    is_effective_org_admin,
    logger,
    login_required,
    org_admin_required,
    qint,
    validate_uploaded_file,
)

org_admin_bp = Blueprint("org_admin", __name__)

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,32}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_IMPORT_ROWS = 200


def _ip():
    return get_client_ip()


def _audit(action, details):
    try:
        database.log_audit_event(session.get("user"), action, details, _ip(), get_current_org_id() or 1)
    except Exception:
        pass


# ───────────────────────── Security policy ─────────────────────────
@org_admin_bp.route("/api/org/security/policy", methods=["GET"])
@org_admin_required
def get_security_policy():
    return jsonify({"ok": True, "policy": org_security.get_policy(get_current_org_id())})


@org_admin_bp.route("/api/org/security/policy", methods=["POST"])
@org_admin_required
def save_security_policy():
    org_id = get_current_org_id()
    data = request.get_json(silent=True) or {}
    ok, err = org_security.set_policy(org_id, data, session.get("user"))
    if not ok:
        return jsonify({"ok": False, "error": err}), 400
    _audit("ORG_SECURITY_POLICY_UPDATED",
           f"require_2fa={data.get('require_2fa')} idle={data.get('session_timeout_min')}m "
           f"min_pw={data.get('min_password_length')} methods={','.join(data.get('allowed_login_methods') or [])}")
    session.pop("_2fa_need", None)
    return jsonify({"ok": True, "policy": org_security.get_policy(org_id),
                    "message": "บันทึกนโยบายความปลอดภัยเรียบร้อยแล้ว"})


@org_admin_bp.route("/api/org/security/my-status", methods=["GET"])
@login_required
def my_security_status():
    me = session.get("user")
    need = org_security.needs_2fa_setup(me)
    return jsonify({
        "ok": True,
        "must_setup_2fa": need,
        "idle_timeout_min": org_security.idle_seconds_for_user(me) // 60,
        "min_password_length": org_security.min_password_length_for(me),
    })


@org_admin_bp.route("/api/org/security/members", methods=["GET"])
@org_admin_required
def security_members():
    return jsonify({"ok": True, "members": org_security.members_security(get_current_org_id())})


@org_admin_bp.route("/api/org/overview", methods=["GET"])
@org_admin_required
def org_overview():
    org_id = get_current_org_id()
    data = org_security.overview(org_id)
    try:
        data["quota"] = database.get_org_quota_info(org_id)
    except Exception:
        data["quota"] = {}
    return jsonify(data)


# ───────────────────────── Invites ─────────────────────────
@org_admin_bp.route("/api/org/invites", methods=["GET"])
@org_admin_required
def list_invites():
    return jsonify({"ok": True, "invites": org_security.pending_invites(get_current_org_id())})


@org_admin_bp.route("/api/org/invites/<token>", methods=["DELETE"])
@org_admin_required
def revoke_invite(token):
    org_id = get_current_org_id()
    if org_security.revoke_invite(org_id, token):
        _audit("ORG_INVITE_REVOKED", f"token={token[:8]}…")
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "ไม่พบคำเชิญนี้"}), 404


# ───────────────────────── Bulk import ─────────────────────────
def _temp_password(length: int) -> str:
    alphabet_l, alphabet_u, digits, sym = string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%&*"
    pw = [secrets.choice(alphabet_l), secrets.choice(alphabet_u), secrets.choice(digits), secrets.choice(sym)]
    pool = alphabet_l + alphabet_u + digits + sym
    pw += [secrets.choice(pool) for _ in range(max(length, 12) - 4)]
    secrets.SystemRandom().shuffle(pw)
    return "".join(pw)


def _parse_csv_text(text: str) -> list:
    rows = []
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    for r in reader:
        rows.append({(k or "").strip().lower(): (v or "").strip() for k, v in r.items()})
    return rows


@org_admin_bp.route("/api/org/members/import", methods=["POST"])
@org_admin_required
def import_members():
    """Create many accounts at once. Accepts {rows:[...]} or {csv:"username,email,display_name,department,role\\n..."}.
    A temporary password is generated per account and returned ONCE in the report."""
    org_id = get_current_org_id()
    me = session.get("user")
    data = request.get_json(silent=True) or {}
    rows = data.get("rows")
    if rows is None and data.get("csv"):
        rows = _parse_csv_text(str(data["csv"]))
    if not isinstance(rows, list) or not rows:
        return jsonify({"ok": False, "error": "ไม่พบข้อมูลสมาชิกที่จะนำเข้า"}), 400
    if len(rows) > MAX_IMPORT_ROWS:
        return jsonify({"ok": False, "error": f"นำเข้าได้ครั้งละไม่เกิน {MAX_IMPORT_ROWS} รายการ"}), 400

    quota = database.get_org_quota_info(org_id) or {}
    max_users = -1 if quota.get("is_unlimited") else int(quota.get("max_users") or 5)
    min_len = org_security.get_policy(org_id)["min_password_length"]

    from routes.shared import is_platform_superadmin
    _is_owner = is_platform_superadmin(me) or database.is_org_owner(org_id, me)
    report, created = [], 0
    for i, raw in enumerate(rows, start=1):
        row = {str(k).strip().lower(): (str(v).strip() if v is not None else "") for k, v in (raw or {}).items()}
        username = row.get("username") or row.get("ชื่อผู้ใช้") or ""
        email = (row.get("email") or row.get("อีเมล") or "").lower()
        display = row.get("display_name") or row.get("name") or row.get("ชื่อ") or username
        dept = row.get("department") or row.get("แผนก") or "General"
        want_admin = (row.get("role") or "").lower() == "admin"
        role = "admin" if (want_admin and _is_owner) else "member"
        entry = {"row": i, "username": username, "email": email, "status": "", "temp_password": ""}
        if not _USERNAME_RE.match(username):
            entry["status"] = "ข้าม: ชื่อผู้ใช้ต้องเป็น a-z 0-9 _ . - ยาว 3-32 ตัว"
        elif email and not _EMAIL_RE.match(email):
            entry["status"] = "ข้าม: รูปแบบอีเมลไม่ถูกต้อง"
        else:
            pw = _temp_password(min_len)
            try:
                if not database.admin_create_user(username, pw, role="user", display_name=display, department=dept, email=email or None):
                    entry["status"] = "ข้าม: มีชื่อผู้ใช้นี้อยู่แล้ว"
                else:
                    ok, why = database.add_org_member_with_quota(org_id, username, role, me, max_users)
                    if not ok:
                        entry["status"] = "ข้าม: " + ("จำนวนสมาชิกเต็มโควตาแพ็กเกจ" if why == "quota_exceeded" else "เพิ่มเข้าองค์กรไม่สำเร็จ")
                    else:
                        entry["status"] = "สร้างแล้ว"
                        entry["temp_password"] = pw
                        created += 1
            except Exception as e:  # keep going; report the row
                entry["status"] = f"ผิดพลาด: {e}"
        report.append(entry)
    _audit("ORG_MEMBERS_IMPORTED", f"created={created} total_rows={len(rows)}")
    return jsonify({"ok": True, "created": created, "skipped": len(rows) - created, "report": report,
                    "note": "รหัสผ่านชั่วคราวแสดงครั้งเดียว กรุณาแจ้งสมาชิกให้เปลี่ยนรหัสผ่านหลังเข้าสู่ระบบครั้งแรก"})


# ───────────────────────── Offboarding ─────────────────────────
@org_admin_bp.route("/api/org/members/<username>/offboard", methods=["POST"])
@org_admin_required
def offboard_member(username):
    """พนักงานลาออก: ระงับบัญชี, ตัดการผูก LINE, ออกจากระบบทุกอุปกรณ์, โอนลูกทีมให้หัวหน้าใหม่, (เลือก) ถอดออกจากองค์กร"""
    org_id = get_current_org_id()
    me = session.get("user")
    data = request.get_json(silent=True) or {}
    remove_from_org = bool(data.get("remove_from_org"))
    reassign_to = (data.get("reassign_to") or "").strip()

    if username.lower() == (me or "").lower():
        return jsonify({"ok": False, "error": "ไม่สามารถดำเนินการกับบัญชีของตัวเองได้"}), 400
    if not database.is_org_member(org_id, username):
        return jsonify({"ok": False, "error": "ไม่พบสมาชิกคนนี้ในองค์กร"}), 404
    if database.is_org_owner(org_id, username):
        return jsonify({"ok": False, "error": "ไม่สามารถทำกับเจ้าขององค์กรได้ ต้องโอนความเป็นเจ้าของก่อน"}), 400
    from routes.shared import is_platform_superadmin
    _is_owner = database.is_org_owner(org_id, me) or is_platform_superadmin(me)
    if database.is_org_admin(org_id, username) and not _is_owner:
        return jsonify({"ok": False, "error": "เฉพาะเจ้าขององค์กร (Owner) เท่านั้นที่ดำเนินการลาออกให้ผู้ดูแลองค์กรท่านอื่นได้"}), 403
    if reassign_to and not database.is_org_member(org_id, reassign_to):
        return jsonify({"ok": False, "error": "ผู้รับช่วงงานต้องเป็นสมาชิกขององค์กร"}), 400

    steps = []
    # บัญชีหนึ่งอาจอยู่หลายองค์กร: ห้ามระงับบัญชี/ตัดการผูก LINE ทั้งระบบ เพราะจะกระทบองค์กรอื่นที่ไม่ใช่ของแอดมินคนนี้
    other_orgs = [o for o in database.get_user_orgs(username) if int(o["id"]) != int(org_id)]
    shared_account = bool(other_orgs)
    if shared_account:
        remove_from_org = True
    conn = database._get_conn()
    try:
        if not shared_account:
            conn.execute("UPDATE user_settings SET is_active = 0 WHERE username = ? COLLATE NOCASE", (username,))
            steps.append("ระงับบัญชีแล้ว")
        reports = conn.execute(
            "SELECT username FROM organization_members WHERE organization_id = ? AND manager_username = ? COLLATE NOCASE",
            (org_id, username)).fetchall()
        new_mgr = reassign_to or ""
        conn.execute(
            "UPDATE organization_members SET manager_username = ? WHERE organization_id = ? AND manager_username = ? COLLATE NOCASE",
            (new_mgr or None, org_id, username))
        if reports:
            steps.append(f"โอนลูกทีม {len(reports)} คนให้ {new_mgr or 'ไม่มีหัวหน้า'}")
        conn.commit()
    finally:
        conn.close()
    if shared_account:
        steps.append(f"บัญชีนี้ยังเป็นสมาชิกอีก {len(other_orgs)} องค์กร จึงไม่ระงับบัญชีและไม่ตัดการผูก LINE (ถอดออกจากองค์กรนี้เท่านั้น)")
    else:
        try:
            if database.unlink_line_user(username):
                steps.append("ตัดการผูกบัญชี LINE แล้ว")
        except Exception:
            pass
        try:
            database.increment_user_session_version(username)
            steps.append("ออกจากระบบทุกอุปกรณ์แล้ว")
        except Exception:
            pass
    if remove_from_org:
        if database.remove_org_member(org_id, username):
            steps.append("ถอดออกจากองค์กรแล้ว")
    _audit("ORG_MEMBER_OFFBOARDED", f"user={username} remove={remove_from_org} reassign={reassign_to or '-'}")
    return jsonify({"ok": True, "steps": steps})


# ───────────────────────── Audit log (filter + export) ─────────────────────────
def _audit_query(org_id):
    args = request.args
    where, params = ["org_id = ?"], [org_id]
    user = (args.get("user") or "").strip()
    action = (args.get("action") or "").strip()
    category = (args.get("category") or "").strip().lower()
    d_from, d_to = (args.get("from") or "").strip(), (args.get("to") or "").strip()
    if user:
        where.append("username LIKE ? COLLATE NOCASE")
        params.append(f"%{user}%")
    if action:
        where.append("(action LIKE ? OR details LIKE ?)")
        params += [f"%{action}%", f"%{action}%"]
    if category == "auth":
        where.append("(action LIKE '%LOGIN%' OR action IN ('USER_LOGOUT','ACCOUNT_LOCKOUT','2FA_ENABLED','2FA_DISABLED','PASSWORD_RESET','ORG_SWITCH') OR action LIKE 'Logged in%')")
    elif category == "security":
        where.append("(action LIKE 'SECURITY_%' OR action LIKE 'WAF_%' OR action IN ('LOGIN_FAILED','LOGIN_2FA_FAILED','ACCOUNT_LOCKOUT','ORG_SECURITY_POLICY_UPDATED'))")
    elif category == "admin":
        where.append("(action LIKE 'ORG_%' OR action LIKE 'Permissions%' OR action LIKE 'Role%' OR action LIKE 'Created%' OR action LIKE 'Deleted%')")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", d_from):
        where.append("timestamp >= ?")
        params.append(d_from + " 00:00:00")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", d_to):
        where.append("timestamp <= ?")
        params.append(d_to + " 23:59:59")
    return " AND ".join(where), params


@org_admin_bp.route("/api/org/audit", methods=["GET"])
@org_admin_required
def org_audit():
    org_id = get_current_org_id()
    try:
        limit = max(1, min(200, qint("limit", 50, 1, 500)))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        limit, offset = 50, 0
    where, params = _audit_query(org_id)
    conn = database._get_conn()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM audit_logs WHERE {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT id, username, action, details, ip_address, timestamp FROM audit_logs WHERE {where} "
            f"ORDER BY id DESC LIMIT ? OFFSET ?", params + [limit, offset]).fetchall()
    finally:
        conn.close()
    return jsonify({"ok": True, "total": total, "logs": [
        {"id": r[0], "username": r[1], "action": r[2], "details": r[3], "ip": r[4], "time": r[5]} for r in rows]})


@org_admin_bp.route("/api/org/audit/export", methods=["GET"])
@org_admin_required
def org_audit_export():
    org_id = get_current_org_id()
    where, params = _audit_query(org_id)
    conn = database._get_conn()
    try:
        rows = conn.execute(
            f"SELECT timestamp, username, action, details, ip_address FROM audit_logs WHERE {where} "
            f"ORDER BY id DESC LIMIT 5000", params).fetchall()
    finally:
        conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["เวลา", "ผู้ใช้", "กิจกรรม", "รายละเอียด", "IP"])
    for r in rows:
        # กัน CSV/Excel formula injection
        w.writerow([("'" + str(c) if isinstance(c, str) and c[:1] in "=+-@" else c) for c in r])
    _audit("ORG_AUDIT_EXPORTED", f"rows={len(rows)}")
    fn = f"org_{org_id}_audit_{datetime.now():%Y%m%d_%H%M}.csv"
    return Response(("﻿" + buf.getvalue()).encode("utf-8"), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={fn}"})


# ───────────────────────── สิทธิ์เอกสารตามแผนก ─────────────────────────
@org_admin_bp.route("/api/org/access/categories", methods=["GET"])
@org_admin_required
def access_categories():
    org_id = get_current_org_id()
    depts = [d.get("name") for d in (database.get_org_departments(org_id) or []) if d.get("name")]
    return jsonify({"ok": True, "categories": org_features.list_org_categories(org_id), "departments": depts})


@org_admin_bp.route("/api/org/access/categories/<int:cat_id>/departments", methods=["POST"])
@org_admin_required
def set_access_departments(cat_id):
    org_id = get_current_org_id()
    if not org_features.category_in_org(cat_id, org_id):
        return jsonify({"ok": False, "error": "ไม่พบหมวดนี้ในองค์กร"}), 404
    data = request.get_json(silent=True) or {}
    deps = data.get("departments")
    if not isinstance(deps, list):
        return jsonify({"ok": False, "error": "รูปแบบข้อมูลไม่ถูกต้อง"}), 400
    saved = org_features.set_category_departments(cat_id, deps)
    _audit("CATEGORY_DEPT_ACCESS", f"category={cat_id} departments={','.join(saved) or '(ทุกคน)'}")
    return jsonify({"ok": True, "departments": saved})


# ───────────────────────── แดชบอร์ดการใช้งานต่อแผนก ─────────────────────────
@org_admin_bp.route("/api/org/usage-dashboard", methods=["GET"])
@org_admin_required
def usage_dashboard():
    try:
        days = int(request.args.get("days", 30))
        minutes = int(request.args.get("minutes", 5))
    except ValueError:
        return jsonify({"ok": False, "error": "พารามิเตอร์ไม่ถูกต้อง"}), 400
    return jsonify({"ok": True, **org_features.department_usage(get_current_org_id(), days, minutes)})


# ───────────────────────── คำขออนุมัติ (เว็บ) ─────────────────────────
_APPROVAL_MAX_FILES = 5
_APPROVAL_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB per file
_APPROVAL_IMAGE_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif"}
_APPROVAL_ALLOWED_EXTS = _APPROVAL_IMAGE_EXTS | {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt"}


def _approval_upload_dir(org_id: int) -> Path:
    base = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent.parent)
    d = base / "uploads" / "approvals" / f"org_{int(org_id)}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sanitize_approval_attachments(req: dict) -> list:
    req_id = req.get("id")
    raw = req.get("attachments") or []
    out = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or f"file_{idx + 1}")[:180]
        ext = os.path.splitext(name)[1].lower()
        mime = str(item.get("mime") or mimetypes.guess_type(name)[0] or "application/octet-stream")
        out.append({
            "index": idx,
            "name": name,
            "size": int(item.get("size") or 0),
            "mime": mime,
            "is_image": ext in _APPROVAL_IMAGE_EXTS or mime.startswith("image/"),
            "is_pdf": ext == ".pdf" or mime == "application/pdf",
            "url": f"/api/org/approvals/{req_id}/files/{idx}",
        })
    return out


def _enrich_approval_requests(reqs: list, org_id: int, viewer: str) -> list:
    if not reqs:
        return []
    usernames = set()
    for r in reqs:
        if r.get("requester"):
            usernames.add(str(r["requester"]).strip())
        if r.get("approver"):
            usernames.add(str(r["approver"]).strip())
    display_map = {}
    if usernames:
        conn = database._get_conn()
        try:
            for u in usernames:
                row = conn.execute(
                    "SELECT display_name FROM user_profiles WHERE LOWER(username) = LOWER(?) LIMIT 1",
                    (u,),
                ).fetchone()
                if row and row[0]:
                    display_map[u.lower()] = row[0]
        except Exception:
            pass
        finally:
            conn.close()

    can_fin = bool(viewer and org_id and can_access_financial(org_id, viewer))
    enriched = []
    for r in reqs:
        item = dict(r)
        atts = _sanitize_approval_attachments(r)
        req_u = str(r.get("requester") or "")
        app_u = str(r.get("approver") or "")
        item["attachments"] = atts
        item["attachment_count"] = len(atts)
        item["requester_name"] = display_map.get(req_u.lower(), req_u) if req_u else ""
        item["approver_name"] = display_map.get(app_u.lower(), app_u) if app_u else ""
        item["can_decide"] = bool(
            can_fin
            and (r.get("status") or "") == "pending"
            and org_features.can_decide(org_id, viewer, r)
        )
        enriched.append(item)
    return enriched


def _can_view_approval(org_id: int, user: str, req: dict) -> bool:
    if not org_id or not user or not req:
        return False
    if int(req.get("org_id") or 0) != int(org_id):
        return False
    if (req.get("requester") or "").strip().lower() == user.strip().lower():
        return True
    return bool(can_access_financial(org_id, user) or is_effective_org_admin(org_id, user))


@org_admin_bp.route("/api/org/approvals", methods=["GET"])
@login_required
def list_approvals():
    org_id = get_current_org_id()
    me = session.get("user")
    if not org_id or not can_access_financial(org_id, me):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์เข้าถึงคำขอเบิกเงิน (ต้องมีสิทธิ์การเงินและบัญชี)"}), 403
    status = request.args.get("status") or None
    if status and status not in ("pending", "approved", "rejected"):
        return jsonify({"ok": False, "error": "สถานะไม่ถูกต้อง"}), 400
    reqs = org_features.list_requests(org_id, status)
    return jsonify({"ok": True, "requests": _enrich_approval_requests(reqs, org_id, me)})


@org_admin_bp.route("/api/org/approvals", methods=["POST"])
@login_required
def create_approval_request():
    """Allow any org member with can_claim_expense permission to submit an expense claim
    (JSON or multipart/form-data with up to 5 evidence files) from web/mobile."""
    org_id = get_current_org_id()
    me = session.get("user")
    if not org_id or not me:
        return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อน"}), 401
    if "dashboard" in set(org_security.get_disabled_modules(org_id)):
        return jsonify({"ok": False, "error": "องค์กรนี้ปิดใช้งานโมดูลการเงินและเบิกเงิน"}), 403
    if not is_effective_org_admin(org_id, me):
        perms = database.get_user_setting(me, org_id=org_id) or {}
        if perms.get("can_claim_expense") is False or perms.get("can_claim_expense") == 0:
            return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ยื่นคำขอเบิกเงินในองค์กรนี้"}), 403

    is_multipart = bool(request.files) or (request.content_type or "").lower().startswith("multipart/form-data")
    data = request.form if is_multipart else (request.get_json(silent=True) or {})
    title = str(data.get("title") or "").strip()[:120]
    detail = str(data.get("detail") or "").strip()[:500]
    raw_amount = data.get("amount")
    if not title:
        return jsonify({"ok": False, "error": "กรุณาระบุรายการที่ขอเบิก"}), 400
    try:
        amount = round(float(raw_amount), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "กรุณาระบุจำนวนเงินเป็นตัวเลข"}), 400
    if not (0 < amount <= 10_000_000):
        return jsonify({"ok": False, "error": "จำนวนเงินต้องมากกว่า 0 และไม่เกิน 10,000,000 บาท"}), 400

    # Validate & persist optional multi-file attachments (up to 5 files, 10 MB each)
    uploaded_files = [
        f for f in request.files.getlist("files")
        if f and (f.filename or "").strip()
    ] if is_multipart else []
    if len(uploaded_files) > _APPROVAL_MAX_FILES:
        return jsonify({"ok": False, "error": f"แนบหลักฐานได้สูงสุด {_APPROVAL_MAX_FILES} ไฟล์ต่อคำขอ"}), 400

    validated_files = []
    for f in uploaded_files:
        orig_name = os.path.basename((f.filename or "").replace("\\", "/")).strip()[:160]
        ext = os.path.splitext(orig_name)[1].lower()
        f.stream.seek(0, os.SEEK_END)
        size = f.stream.tell()
        f.stream.seek(0)
        if size <= 0:
            return jsonify({"ok": False, "error": f"ไฟล์ {orig_name} ว่างเปล่า"}), 400
        if size > _APPROVAL_MAX_FILE_BYTES:
            return jsonify({"ok": False, "error": f"ไฟล์ {orig_name} มีขนาดเกิน 10 MB"}), 400

        header = f.stream.read(2048)
        f.stream.seek(0)
        detected_img = detect_safe_image_format(header)
        # Mobile browsers sometimes send camera photos without an extension (e.g. "image")
        if not ext and detected_img:
            ext = detected_img[0]
            orig_name = f"{orig_name or 'receipt'}{ext}"

        if ext not in _APPROVAL_ALLOWED_EXTS:
            return jsonify({
                "ok": False,
                "error": f"ไฟล์ {orig_name} ไม่รองรับ (รองรับรูปภาพ JPG/PNG/WebP/HEIC, PDF, DOC/DOCX, XLS/XLSX, CSV, TXT)",
            }), 400
        valid, err_msg = validate_uploaded_file(f.stream, orig_name)
        if not valid:
            return jsonify({"ok": False, "error": f"ไฟล์ {orig_name}: {err_msg}"}), 400

        # If a phone/bank app saved PNG/WebP bytes with a .jpg filename, store the real MIME & ext for crisp browser preview
        store_ext = ext
        mime = mimetypes.guess_type(orig_name)[0] or f.mimetype or "application/octet-stream"
        if ext in _APPROVAL_IMAGE_EXTS and detected_img:
            store_ext, mime = detected_img
        validated_files.append((f, orig_name, store_ext, size, mime))

    saved_attachments = []
    written_paths = []
    if validated_files:
        upload_dir = _approval_upload_dir(org_id)
        try:
            for f, orig_name, ext, size, mime in validated_files:
                stored_name = f"{uuid.uuid4().hex}{ext}"
                dest = upload_dir / stored_name
                f.stream.seek(0)
                f.save(str(dest))
                written_paths.append(dest)
                saved_attachments.append({
                    "stored_name": stored_name,
                    "name": orig_name,
                    "size": int(size),
                    "mime": mime,
                })
        except Exception as e:
            for p in written_paths:
                try:
                    p.unlink(missing_ok=True)
                except Exception:
                    pass
            logger.error(f"create_approval_request save attachment error: {e}")
            return jsonify({"ok": False, "error": "บันทึกไฟล์แนบไม่สำเร็จ กรุณาลองใหม่"}), 500

    req_id = org_features.create_request(
        org_id, me, title, amount, detail=detail, kind="expense", attachments=saved_attachments
    )
    req_obj = org_features.get_request(req_id)

    # Notify approvers (in-app) without blocking response
    try:
        import notification_db
        approvers = org_features.find_approvers(org_id, me) or []
        amt_fmt = f"{amount:,.2f}"
        att_suffix = f" (แนบหลักฐาน {len(saved_attachments)} ไฟล์)" if saved_attachments else ""
        for ap in approvers[:10]:
            if ap.lower() != me.lower():
                notification_db.add_notification(
                    ap, "system",
                    "คำขอเบิกเงินใหม่",
                    f"{me} ขอเบิกเงิน {amt_fmt} บาท — {title}{att_suffix}",
                    link="#dashboard",
                    org_id=org_id,
                )
    except Exception as _ne:
        logger.debug(f"create_approval_request notify skipped: {_ne}")

    _audit("EXPENSE_CLAIM_CREATED", f"request={req_id} amount={amount:.2f} files={len(saved_attachments)}")
    enriched = _enrich_approval_requests([req_obj], org_id, me)[0] if req_obj else None
    return jsonify({"ok": True, "id": req_id, "request": enriched}), 201


@org_admin_bp.route("/api/org/approvals/<int:req_id>", methods=["GET"])
@login_required
def get_approval_detail(req_id):
    org_id = get_current_org_id()
    me = session.get("user")
    req = org_features.get_request(req_id)
    if not req or not org_id or int(req["org_id"]) != int(org_id):
        return jsonify({"ok": False, "error": "ไม่พบคำขอเบิกเงินนี้"}), 404
    if not _can_view_approval(org_id, me, req):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์ดูรายละเอียดคำขอเบิกเงินนี้"}), 403
    enriched = _enrich_approval_requests([req], org_id, me)[0]
    return jsonify({"ok": True, "request": enriched})


@org_admin_bp.route("/api/org/approvals/<int:req_id>/files/<int:file_idx>", methods=["GET"])
@login_required
def serve_approval_file(req_id, file_idx):
    org_id = get_current_org_id()
    me = session.get("user")
    req = org_features.get_request(req_id)
    if not req or not org_id or int(req["org_id"]) != int(org_id):
        return jsonify({"ok": False, "error": "ไม่พบคำขอเบิกเงินนี้"}), 404
    if not _can_view_approval(org_id, me, req):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์เปิดดูเอกสารแนบนี้"}), 403

    raw_atts = req.get("attachments") or []
    if file_idx < 0 or file_idx >= len(raw_atts) or not isinstance(raw_atts[file_idx], dict):
        return jsonify({"ok": False, "error": "ไม่พบเอกสารแนบที่ระบุ"}), 404

    att = raw_atts[file_idx]
    stored_name = os.path.basename(str(att.get("stored_name") or ""))
    orig_name = str(att.get("name") or f"attachment_{file_idx + 1}")
    if not stored_name:
        return jsonify({"ok": False, "error": "ไม่พบไฟล์เอกสารแนบ"}), 404

    base_dir = _approval_upload_dir(org_id).resolve()
    target = (base_dir / stored_name).resolve()
    if target.parent != base_dir or not target.is_file():
        return jsonify({"ok": False, "error": "ไม่พบไฟล์เอกสารแนบบนเซิร์ฟเวอร์"}), 404

    ext = target.suffix.lower()
    mime = str(att.get("mime") or mimetypes.guess_type(orig_name)[0] or "application/octet-stream")
    force_download = request.args.get("download") in ("1", "true", "yes")
    inline_safe = (ext in _APPROVAL_IMAGE_EXTS or ext == ".pdf") and not force_download

    resp = send_file(
        str(target),
        mimetype=mime,
        as_attachment=not inline_safe,
        download_name=orig_name,
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, max-age=300"
    if inline_safe:
        resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self' data:; style-src 'none'; script-src 'none'"
    return resp


@org_admin_bp.route("/api/org/approvals/<int:req_id>/decide", methods=["POST"])
@login_required
def decide_approval(req_id):
    from routes.shared import can_access_financial
    org_id = get_current_org_id()
    if not org_id or not can_access_financial(org_id, session.get("user")):
        return jsonify({"ok": False, "error": "คุณไม่มีสิทธิ์อนุมัติคำขอเบิกเงิน (ต้องมีสิทธิ์การเงินและบัญชี)"}), 403
    req = org_features.get_request(req_id)
    if not req or int(req["org_id"]) != int(org_id):
        return jsonify({"ok": False, "error": "ไม่พบคำขอ"}), 404
    data = request.get_json(silent=True) or {}
    status = "approved" if data.get("decision") == "approve" else "rejected" if data.get("decision") == "reject" else None
    if not status:
        return jsonify({"ok": False, "error": "ต้องระบุ decision เป็น approve หรือ reject"}), 400
    me = session.get("user")
    if not org_features.can_decide(org_id, me, req):
        return jsonify({"ok": False, "error": "ไม่มีสิทธิ์พิจารณาคำขอนี้ (หรือเป็นคำขอของตัวเอง)"}), 403
    note_clean = str(data.get("note") or "").strip()[:300]
    if not org_features.decide_request(req_id, status, me, note=note_clean):
        return jsonify({"ok": False, "error": "คำขอนี้ถูกพิจารณาไปแล้ว"}), 409
    try:
        import notification_db
        from routes.shared import send_push_notification
        approver_prof = database.get_user_profile(me, org_id=org_id) or {}
        approver_name = approver_prof.get("display_name") or me
        amt_fmt = f"฿{float(req.get('amount') or 0):,.2f}"
        n_title = "อนุมัติคำขอเบิกเงินแล้ว" if status == "approved" else "ไม่อนุมัติคำขอเบิกเงิน"
        n_msg = f"{req.get('title') or 'คำขอเบิกเงิน'} ({amt_fmt}) · โดย {approver_name}" + (f" · หมายเหตุ: {note_clean}" if note_clean else "")
        requester = req.get("requester") or ""
        if requester:
            notification_db.add_notification(requester, "system", n_title, n_msg, link="#home", org_id=org_id)
            send_push_notification(requester, n_title, n_msg, url="/#home")
    except Exception as _ne:
        logger.debug(f"decide_approval notify skipped: {_ne}")
    import threading
    threading.Thread(target=org_features.append_to_sheet, args=(org_features.get_request(req_id),), daemon=True).start()
    _audit("APPROVAL_DECIDED", f"request={req_id} status={status}")
    return jsonify({"ok": True, "status": status})


# ───────────────────────── ตั้งค่าการเช็คชื่อ (พิกัดสำนักงาน / รัศมี / เวลาเข้างาน) ─────────────────────────
@org_admin_bp.route("/api/org/attendance/settings", methods=["GET"])
@org_admin_required
def attendance_settings_get():
    from db import attendance_settings
    return jsonify({"ok": True, "settings": attendance_settings.get_settings(get_current_org_id())})


@org_admin_bp.route("/api/org/attendance/settings", methods=["POST"])
@org_admin_required
def attendance_settings_save():
    from db import attendance_settings
    clean, err = attendance_settings.validate(request.get_json(silent=True) or {})
    if err:
        return jsonify({"ok": False, "error": err}), 400
    attendance_settings.save_settings(get_current_org_id(), clean, session.get("user"))
    _audit("ATTENDANCE_SETTINGS", f"radius={clean['radius_m']:.0f}m start={clean['work_start_h']:02d}:{clean['work_start_m']:02d}")
    return jsonify({"ok": True, "settings": attendance_settings.get_settings(get_current_org_id())})


@org_admin_bp.route("/api/org/attendance/summary", methods=["GET"])
@login_required
def attendance_month_summary():
    from routes.shared import can_manage_attendance
    org_id = get_current_org_id()
    if not org_id or not can_manage_attendance(org_id, session.get("user")):
        return jsonify({"ok": False, "error": "เฉพาะผู้ที่มีสิทธิ์จัดการเวลาเข้างานหรือเจ้าขององค์กรเท่านั้น"}), 403
    from datetime import datetime
    from db import attendance_settings
    ym = request.args.get("month") or datetime.now().strftime("%Y-%m")
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", ym):
        return jsonify({"ok": False, "error": "รูปแบบเดือนต้องเป็น YYYY-MM"}), 400
    return jsonify({"ok": True, **attendance_settings.month_summary(org_id, ym)})


# ───────────────────────── Rich Menu ตามบทบาท ─────────────────────────
@org_admin_bp.route("/api/org/line/richmenus", methods=["GET"])
@org_admin_required
def richmenu_status():
    return jsonify({"ok": True, "menus": org_features.get_menu_ids(get_current_org_id())})


@org_admin_bp.route("/api/org/line/richmenus/setup", methods=["POST"])
@org_admin_required
def richmenu_setup():
    import line_rich_menu
    from routes.line_webhook import get_channel_access_token
    org_id = get_current_org_id()
    token = get_channel_access_token(org_id)
    if not token:
        return jsonify({"ok": False, "error": "ยังไม่ได้ตั้งค่า LINE Channel Access Token"}), 400
    res = line_rich_menu.setup_menus(org_id, token)
    _audit("LINE_RICHMENU_SETUP", f"ok={res['ok']} roles={','.join(res['menus'])}")
    return jsonify(res), (200 if res["menus"] else 502)


# ───────────────────────── Per-Organization Module Toggle ─────────────────────────
@org_admin_bp.route("/api/org/modules", methods=["GET"])
@org_admin_required
def get_org_modules():
    org_id = get_current_org_id()
    return jsonify({
        "ok": True,
        "disabled_modules": org_security.get_disabled_modules(org_id),
        "catalog": org_security.MODULE_CATALOG,
    })


@org_admin_bp.route("/api/org/modules", methods=["POST"])
@org_admin_required
def save_org_modules():
    from routes.shared import notify_user_permissions_updated
    org_id = get_current_org_id()
    data = request.get_json(silent=True) or {}
    disabled = data.get("disabled_modules", [])
    saved, err = org_security.set_disabled_modules(org_id, disabled, session.get("user"))
    if err:
        return jsonify({"ok": False, "error": err}), 400
    _audit("ORG_MODULES_UPDATED", f"disabled={','.join(saved) or 'none'}")
    try:
        members = org_security.get_org_member_usernames(org_id)
        if members:
            notify_user_permissions_updated(members, org_id, reason="org_modules_updated")
    except Exception:
        pass
    return jsonify({
        "ok": True,
        "disabled_modules": saved,
        "message": "บันทึกการเปิด-ปิดโมดูลขององค์กรเรียบร้อยแล้ว",
    })


# ───────────────────────── โหมดรันองค์กรอัตโนมัติ (Autopilot: Escalation & Weekly Digest) ─────────────────────────
@org_admin_bp.route("/api/org/autopilot/settings", methods=["GET"])
@org_admin_required
def autopilot_settings_get():
    from db import autopilot as autopilot_db
    org_id = get_current_org_id()
    members = [
        {
            "username": m.get("username"),
            "display_name": m.get("display_name") or m.get("username"),
            "role": m.get("role") or "member",
            "is_owner": bool(m.get("is_owner")),
            "department": m.get("department") or "",
        }
        for m in (database.get_org_members(org_id) or [])
        if m.get("username")
    ]
    return jsonify({
        "ok": True,
        "settings": autopilot_db.get_settings(org_id),
        "members": members,
    })


@org_admin_bp.route("/api/org/autopilot/settings", methods=["POST"])
@org_admin_required
def autopilot_settings_save():
    from db import autopilot as autopilot_db
    org_id = get_current_org_id()
    data = request.get_json(silent=True) or {}
    valid_unames = {
        (m.get("username") or "").strip()
        for m in (database.get_org_members(org_id) or [])
        if m.get("username")
    }
    clean, err = autopilot_db.validate_settings(data, valid_usernames=valid_unames)
    if err:
        return jsonify({"ok": False, "error": err}), 400
    saved = autopilot_db.save_settings(org_id, clean, session.get("user"))
    _audit(
        "AUTOPILOT_SETTINGS_UPDATED",
        f"esc={saved['escalation_enabled']}({saved['escalation_remind_hours']}/{saved['escalation_escalate_hours']}h) "
        f"digest={saved['weekly_digest_enabled']}({saved['weekly_digest_day']} {saved['weekly_digest_hour']:02d}:{saved['weekly_digest_minute']:02d})",
    )
    return jsonify({"ok": True, "settings": saved})


@org_admin_bp.route("/api/org/autopilot/weekly-digest/preview", methods=["GET"])
@org_admin_required
def autopilot_weekly_digest_preview():
    import autopilot_service
    org_id = get_current_org_id()
    data = autopilot_service.build_weekly_digest_data(org_id)
    return jsonify({"ok": True, "digest": data})


@org_admin_bp.route("/api/org/autopilot/weekly-digest/send-now", methods=["POST"])
@org_admin_required
def autopilot_weekly_digest_send_now():
    import autopilot_service
    org_id = get_current_org_id()
    me = session.get("user")
    body = request.get_json(silent=True) or {}
    targets = None if body.get("send_all") else [me]
    res = autopilot_service.run_weekly_executive_digest(
        org_id=org_id,
        force=True,
        target_users=targets,
    )
    _audit("AUTOPILOT_DIGEST_TRIGGERED", f"send_all={bool(body.get('send_all'))}")
    return jsonify({"ok": True, **res})


@org_admin_bp.route("/api/org/autopilot/escalation/run-now", methods=["POST"])
@org_admin_required
def autopilot_escalation_run_now():
    import autopilot_service
    org_id = get_current_org_id()
    res = autopilot_service.run_pending_approval_escalation(org_id=org_id, force=True)
    _audit("AUTOPILOT_ESCALATION_TRIGGERED", f"s1={res.get('stage1', 0)} s2={res.get('stage2', 0)}")
    return jsonify({"ok": True, **res})


