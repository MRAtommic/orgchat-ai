# -*- coding: utf-8 -*-
"""
autopilot_service.py — โหมดรันองค์กรอัตโนมัติ (Autopilot Engine)

รวมงานอัตโนมัติสำหรับปล่อยรัน 24/7 (ทุกฟังก์ชันรองรับการส่ง `now` และ `push_fn` เข้ามาเพื่อทดสอบได้ 100%):
1. Pending Approval Escalation — เตือนซ้ำใบลา / ใบขอเบิก / คำขอแก้เวลาที่ค้างเกิน 24 ชม. และยกระดับแจ้งผู้ดูแลสำรองที่ 48 ชม.
2. Weekly Executive Digest — การ์ดสรุปผู้บริหารรายสัปดาห์ (HR + การเงิน + Kanban + งานขาย + สุขภาพระบบ 24/7)
3. (ขยายใน Phase 3–5) Kanban Deadlines, Attendance Clock-in/out Reminders, Sales/CRM Follow-up Reminders
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone

import database
import notification_db
from db import autopilot as autopilot_db
from db import org_features, org_security
from db.connection import _resolve_db_path

logger = logging.getLogger("OrgChatAI.Autopilot")

BKK_TZ = timezone(timedelta(hours=7))
_WEEKDAY_CODE = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DONE_COL_KEYWORDS = ("done", "เสร็จ", "complete", "finished", "ปิดงาน", "เรียบร้อย")


def _now_bkk(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(BKK_TZ)
    if now.tzinfo is None:
        return now.replace(tzinfo=BKK_TZ)
    return now.astimezone(BKK_TZ)


def _parse_created_utc(ts_raw) -> datetime | None:
    """SQLite CURRENT_TIMESTAMP stores UTC 'YYYY-MM-DD HH:MM:SS'."""
    if not ts_raw:
        return None
    if isinstance(ts_raw, datetime):
        return ts_raw.astimezone(timezone.utc) if ts_raw.tzinfo else ts_raw.replace(tzinfo=timezone.utc)
    s = str(ts_raw).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.strptime(s[:26], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)).fetchone()
        is not None
    )


def _is_done_column(title: str) -> bool:
    t = (title or "").strip().lower()
    return any(k in t for k in _DONE_COL_KEYWORDS)


def _default_line_push(username: str, title: str, message: str, flex_bubble=None, org_id: int | None = None):
    try:
        from routes.line_webhook import send_line_push_notification
        send_line_push_notification(username, title, message, flex_bubble=flex_bubble, org_id=org_id)
    except Exception as e:
        logger.debug(f"[Autopilot] LINE push skipped for {username}: {e}")


def _dispatch_user_alert(
    org_id: int,
    usernames: list[str],
    notif_type: str,
    title: str,
    message: str,
    link: str = "#home",
    flex_bubble=None,
    push_fn=None,
) -> list[str]:
    """Send In-App notification + Web Push + LINE Push to deduplicated usernames."""
    clean_users = []
    seen = set()
    for u in (usernames or []):
        s = str(u or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            clean_users.append(s)
    if not clean_users:
        return []

    for u in clean_users:
        try:
            notification_db.add_notification(u, notif_type, title, message, link=link, org_id=int(org_id))
        except Exception as ne:
            logger.debug(f"[Autopilot] in-app notify failed ({u}): {ne}")
        try:
            from routes.shared import send_push_notification
            send_push_notification(u, title, message, url="/" + link.lstrip("/"))
        except Exception:
            pass
        if push_fn is not None:
            try:
                push_fn(u, title, message, flex_bubble=flex_bubble, org_id=int(org_id))
            except Exception as pe:
                logger.debug(f"[Autopilot] custom push_fn err ({u}): {pe}")
        else:
            threading.Thread(
                target=_default_line_push,
                args=(u, title, message),
                kwargs={"flex_bubble": flex_bubble, "org_id": int(org_id)},
                daemon=True,
            ).start()
    return clean_users


def _platform_superadmin_usernames() -> list[str]:
    """Return strictly Platform Super Admin (Dev) usernames — never regular customer Org Admins."""
    from routes.shared import is_superadmin_user
    found: list[str] = []
    seen: set[str] = set()
    conn = database._get_conn()
    try:
        rows = conn.execute("SELECT username FROM user_settings WHERE COALESCE(is_active, 1) = 1").fetchall()
        for r in rows:
            u = (r[0] or "").strip()
            if u and u.lower() not in seen and is_superadmin_user(u):
                seen.add(u.lower())
                found.append(u)
    except Exception:
        pass
    finally:
        conn.close()
    return found


def _org_admin_and_owner_usernames(org_id: int) -> list[str]:
    """Return active Owner + Admin usernames of org_id."""
    out = []
    seen = set()
    try:
        org = database.get_org(int(org_id)) or {}
        owner = (org.get("owner_username") or "").strip()
        if owner:
            out.append(owner)
            seen.add(owner.lower())
        for m in (database.get_org_members(int(org_id)) or []):
            u = (m.get("username") or "").strip()
            if not u or u.lower() in seen:
                continue
            if m.get("role") == "admin" or m.get("is_owner"):
                if database.is_org_member_active(int(org_id), u):
                    out.append(u)
                    seen.add(u.lower())
    except Exception:
        pass
    return out


def _perm_holders_in_org(org_id: int, perm_key: str) -> list[str]:
    """Return active org members who hold perm_key (including owner)."""
    from routes.shared import has_org_permission
    out = []
    seen = set()
    for m in (database.get_org_members(int(org_id)) or []):
        u = (m.get("username") or "").strip()
        if not u or u.lower() in seen:
            continue
        if not database.is_org_member_active(int(org_id), u):
            continue
        if has_org_permission(int(org_id), u, perm_key):
            out.append(u)
            seen.add(u.lower())
    return out


def _display_map(org_id: int) -> dict[str, str]:
    m = {}
    for row in (database.get_org_members(int(org_id)) or []):
        u = (row.get("username") or "").strip()
        if u:
            m[u.lower()] = (row.get("display_name") or u).strip()
    return m


# ═══════════════════════════════════════════════════════════════════════════
# 1. Pending Approval Escalation (24h Remind -> 48h Escalate to Backup Caretaker)
# ═══════════════════════════════════════════════════════════════════════════

def run_pending_approval_escalation(
    org_id: int | None = None,
    now: datetime | None = None,
    force: bool = False,
    push_fn=None,
) -> dict:
    """Scan pending leaves, expense claims, and time corrections across org(s) and send deduped reminders/escalations."""
    now_bkk = _now_bkk(now)
    now_utc = now_bkk.astimezone(timezone.utc)

    # Respect quiet hours (20:00–08:00 BKK) unless manually triggered via force=True
    if not force and not (8 <= now_bkk.hour < 20):
        return {"ok": True, "skipped": "outside_business_hours", "stage1": 0, "stage2": 0, "events": []}

    org_ids = [int(org_id)] if org_id else [int(o["id"]) for o in (database.get_all_orgs_with_stats() or [])]
    total_s1 = 0
    total_s2 = 0
    events: list[dict] = []

    for oid in org_ids:
        try:
            cfg = autopilot_db.get_settings(oid)
            if not cfg.get("escalation_enabled") and not force:
                continue
            remind_h = int(cfg.get("escalation_remind_hours") or 24)
            escalate_h = int(cfg.get("escalation_escalate_hours") or 48)
            backups = [u for u in (cfg.get("backup_approvers") or []) if database.is_org_member_active(oid, u)]
            admins = _org_admin_and_owner_usernames(oid)
            escalate_targets = list(dict.fromkeys(admins + backups))
            names = _display_map(oid)
            disabled = set(org_security.get_disabled_modules(oid) or [])

            pending_items: list[dict] = []
            conn = database._get_conn()
            try:
                # 1) Pending leaves
                l_rows = conn.execute(
                    """SELECT id, username, COALESCE(leave_type, type, 'ลางาน'), start_date, end_date, timestamp
                       FROM leave_requests WHERE org_id = ? AND status = 'pending'""",
                    (oid,),
                ).fetchall()
                for rid, req_u, ltype, sd, ed, ts in l_rows:
                    pending_items.append({
                        "kind": "leave",
                        "id": rid,
                        "requester": req_u or "",
                        "summary": f"ใบลา {ltype} ({sd}" + (f"–{ed}" if ed and ed != sd else "") + ")",
                        "created_utc": _parse_created_utc(ts),
                        "link": "#org",
                        "approvers": [u for u in _perm_holders_in_org(oid, "can_manage_leave") if u.lower() != (req_u or "").lower()],
                    })

                # 2) Pending expense claims
                if "dashboard" not in disabled and _table_exists(conn, "approval_requests"):
                    e_rows = conn.execute(
                        """SELECT id, requester, title, amount, created_at
                           FROM approval_requests WHERE org_id = ? AND status = 'pending'""",
                        (oid,),
                    ).fetchall()
                    for rid, req_u, title, amt, ts in e_rows:
                        approvers = [
                            u for u in (org_features.find_approvers(oid, req_u) or _perm_holders_in_org(oid, "can_view_financial"))
                            if u.lower() != (req_u or "").lower()
                        ]
                        pending_items.append({
                            "kind": "expense",
                            "id": rid,
                            "requester": req_u or "",
                            "summary": f"ขอเบิกเงิน #{rid} {title} (฿{float(amt or 0):,.2f})",
                            "created_utc": _parse_created_utc(ts),
                            "link": "#dashboard",
                            "approvers": approvers,
                        })

                # 3) Pending attendance time corrections (Phase 4)
                if _table_exists(conn, "attendance_correction_requests"):
                    c_rows = conn.execute(
                        """SELECT id, username, target_date, requested_check_in, requested_check_out, created_at
                           FROM attendance_correction_requests WHERE org_id = ? AND status = 'pending'""",
                        (oid,),
                    ).fetchall()
                    for rid, req_u, tdate, rin, rout, ts in c_rows:
                        approvers = [
                            u for u in _perm_holders_in_org(oid, "can_manage_attendance")
                            if u.lower() != (req_u or "").lower()
                        ]
                        pending_items.append({
                            "kind": "time_correction",
                            "id": rid,
                            "requester": req_u or "",
                            "summary": f"คำขอแก้เวลา {tdate} ({rin or '-'}–{rout or '-'})",
                            "created_utc": _parse_created_utc(ts),
                            "link": "#attendance",
                            "approvers": approvers,
                        })
            finally:
                conn.close()

            for item in pending_items:
                created_utc = item.get("created_utc")
                if not created_utc:
                    continue
                age_hours = (now_utc - created_utc).total_seconds() / 3600.0
                if age_hours < remind_h:
                    continue

                req_name = names.get(item["requester"].lower(), item["requester"])
                t_key = f"{item['kind']}:{item['id']}"

                # Stage 2: Escalate to Owner/Admins/Backup Caretakers (>= escalate_h)
                if age_hours >= escalate_h:
                    targets = [u for u in escalate_targets if u.lower() != item["requester"].lower()]
                    if targets and autopilot_db.claim_dispatch_slot(oid, "approval_escalation", t_key, "stage2"):
                        title = f"คำขอค้างอนุมัติเกิน {int(age_hours)} ชม. (ยกระดับถึงผู้ดูแล)"
                        msg = f"{item['summary']} ของ {req_name} ยังไม่ได้รับการพิจารณา กรุณาตรวจสอบในระบบ"
                        sent = _dispatch_user_alert(oid, targets, "system", title, msg, link=item["link"], push_fn=push_fn)
                        if sent:
                            total_s2 += 1
                            events.append({"org_id": oid, "stage": "stage2", "target": t_key, "recipients": sent})
                    continue

                # Stage 1: Gentle reminder to standard approvers (>= remind_h)
                targets = item["approvers"] or [u for u in admins if u.lower() != item["requester"].lower()]
                if targets and autopilot_db.claim_dispatch_slot(oid, "approval_escalation", t_key, "stage1"):
                    title = f"เตือนคำขอค้างอนุมัติ ({int(age_hours)} ชม.)"
                    msg = f"{item['summary']} ของ {req_name} รอการพิจารณาอยู่ค่ะ"
                    sent = _dispatch_user_alert(oid, targets, "system", title, msg, link=item["link"], push_fn=push_fn)
                    if sent:
                        total_s1 += 1
                        events.append({"org_id": oid, "stage": "stage1", "target": t_key, "recipients": sent})
        except Exception as e:
            logger.warning(f"[Autopilot] escalation failed org={oid}: {e}", exc_info=True)

    return {"ok": True, "stage1": total_s1, "stage2": total_s2, "events": events}


# ═══════════════════════════════════════════════════════════════════════════
# 2. Weekly Executive Digest (HR + Finance + Kanban + Sales + System Health 24/7)
# ═══════════════════════════════════════════════════════════════════════════

def _collect_system_health() -> dict:
    """Safe, fast local health snapshot (disk free MB, DB size MB, latest SQLite backup)."""
    db_path = _resolve_db_path()
    data_dir = os.path.dirname(db_path) or "."
    disk_free_mb = 0.0
    try:
        usage = shutil.disk_usage(data_dir)
        disk_free_mb = round(usage.free / (1024 * 1024), 1)
    except Exception:
        pass

    db_size_mb = 0.0
    try:
        if os.path.exists(db_path):
            db_size_mb = round(os.path.getsize(db_path) / (1024 * 1024), 2)
    except Exception:
        pass

    backup_dir = os.path.join(data_dir, "backups")
    backup_count = 0
    last_backup_at = ""
    try:
        if os.path.isdir(backup_dir):
            bfiles = sorted(
                [os.path.join(backup_dir, f) for f in os.listdir(backup_dir) if f.endswith(".db") or f.endswith(".sqlite") or f.endswith(".gz")],
                key=lambda p: os.path.getmtime(p),
                reverse=True,
            )
            backup_count = len(bfiles)
            if bfiles:
                last_backup_at = datetime.fromtimestamp(os.path.getmtime(bfiles[0]), BKK_TZ).strftime("%Y-%m-%d %H:%M")
    except Exception:
        pass

    return {
        "disk_free_mb": disk_free_mb,
        "disk_low": disk_free_mb > 0 and disk_free_mb < 200.0,
        "db_size_mb": db_size_mb,
        "backup_count": backup_count,
        "last_backup_at": last_backup_at or "ยังไม่มีประวัติสำรอง",
    }


def build_weekly_digest_data(org_id: int, now: datetime | None = None) -> dict:
    """Aggregate 7-day org metrics + 24/7 system health for Weekly Executive Digest."""
    oid = int(org_id)
    now_bkk = _now_bkk(now)
    end_d = now_bkk.date()
    start_d = end_d - timedelta(days=6)
    start_str = start_d.strftime("%Y-%m-%d")
    end_str = end_d.strftime("%Y-%m-%d")
    org = database.get_org(oid) or {}
    org_name = org.get("name") or f"Org #{oid}"
    disabled = set(org_security.get_disabled_modules(oid) or [])
    members = database.get_org_members(oid) or []
    active_member_count = len(members)
    names = _display_map(oid)

    conn = database._get_conn()
    try:
        # 1) HR & Attendance (7 days)
        att_rows = conn.execute(
            """SELECT check_date, COUNT(DISTINCT LOWER(username)) AS present_cnt,
                      SUM(CASE WHEN status = 'late' THEN 1 ELSE 0 END) AS late_cnt
               FROM time_attendance
               WHERE org_id = ? AND check_type = 'check_in' AND check_date >= ? AND check_date <= ?
               GROUP BY check_date""",
            (oid, start_str, end_str),
        ).fetchall()
        days_with_att = len(att_rows)
        total_checkins = sum(int(r[1] or 0) for r in att_rows)
        late_count = sum(int(r[2] or 0) for r in att_rows)
        avg_present = round(total_checkins / days_with_att, 1) if days_with_att else 0.0

        approved_leaves = conn.execute(
            """SELECT COUNT(*) FROM leave_requests
               WHERE org_id = ? AND status = 'approved'
                 AND start_date <= ? AND end_date >= ?""",
            (oid, end_str, start_str),
        ).fetchone()[0]
        pending_leaves = conn.execute(
            "SELECT COUNT(*) FROM leave_requests WHERE org_id = ? AND status = 'pending'",
            (oid,),
        ).fetchone()[0]

        pending_time_corr = 0
        if _table_exists(conn, "attendance_correction_requests"):
            pending_time_corr = conn.execute(
                "SELECT COUNT(*) FROM attendance_correction_requests WHERE org_id = ? AND status = 'pending'",
                (oid,),
            ).fetchone()[0]

        # 2) Finance & Approvals
        exp_pending_cnt, exp_pending_amt = 0, 0.0
        exp_approved_cnt, exp_approved_amt = 0, 0.0
        if "dashboard" not in disabled and _table_exists(conn, "approval_requests"):
            r1 = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM approval_requests WHERE org_id = ? AND status = 'pending'",
                (oid,),
            ).fetchone()
            exp_pending_cnt, exp_pending_amt = int(r1[0] or 0), float(r1[1] or 0.0)
            r2 = conn.execute(
                """SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM approval_requests
                   WHERE org_id = ? AND status IN ('approved', 'paid')
                     AND substr(COALESCE(decided_at, created_at), 1, 10) >= ?
                     AND substr(COALESCE(decided_at, created_at), 1, 10) <= ?""",
                (oid, start_str, end_str),
            ).fetchone()
            exp_approved_cnt, exp_approved_amt = int(r2[0] or 0), float(r2[1] or 0.0)

        drive_cnt, drive_amt = 0, 0.0
        if "dashboard" not in disabled and _table_exists(conn, "drive_logs"):
            r3 = conn.execute(
                """SELECT COUNT(*), COALESCE(SUM(CAST(amount AS REAL)), 0) FROM drive_logs
                   WHERE org_id = ?
                     AND substr(COALESCE(NULLIF(doc_date, ''), created_at), 1, 10) >= ?
                     AND substr(COALESCE(NULLIF(doc_date, ''), created_at), 1, 10) <= ?""",
                (oid, start_str, end_str),
            ).fetchone()
            drive_cnt, drive_amt = int(r3[0] or 0), float(r3[1] or 0.0)

        # 3) Kanban
        kanban_done = 0
        kanban_open = 0
        kanban_overdue = 0
        top_overdue = []
        if "kanban" not in disabled and _table_exists(conn, "kanban_cards"):
            k_rows = conn.execute(
                """SELECT c.id, c.title, c.assignee, c.due_date, c.is_done, col.title AS col_title
                   FROM kanban_cards c
                   JOIN kanban_columns col ON c.column_id = col.id
                   WHERE col.org_id = ?""",
                (oid,),
            ).fetchall()
            for cid, title, assignee, due_date, is_done, col_title in k_rows:
                if is_done or _is_done_column(col_title):
                    kanban_done += 1
                else:
                    kanban_open += 1
                    d10 = str(due_date or "")[:10]
                    if d10 and len(d10) == 10 and d10 < end_str:
                        kanban_overdue += 1
                        top_overdue.append({
                            "id": cid,
                            "title": title,
                            "due_date": d10,
                            "assignee": names.get(str(assignee or "").split(",")[0].strip().lower(), assignee or "-"),
                        })
            top_overdue.sort(key=lambda x: x["due_date"])
            top_overdue = top_overdue[:3]

        # 4) Sales / Quotations (if enabled)
        sales_data = None
        if "quotation" not in disabled and _table_exists(conn, "quotations"):
            unpaid_inv = conn.execute(
                """SELECT COUNT(*), COALESCE(SUM(total), 0) FROM quotations
                   WHERE org_id = ? AND type = 'invoice' AND status NOT IN ('paid', 'rejected')""",
                (oid,),
            ).fetchone()
            sent_qt = conn.execute(
                """SELECT COUNT(*), COALESCE(SUM(total), 0) FROM quotations
                   WHERE org_id = ? AND type = 'quotation' AND status = 'sent'""",
                (oid,),
            ).fetchone()
            sales_data = {
                "sent_quotes_count": int(sent_qt[0] or 0),
                "sent_quotes_amount": float(sent_qt[1] or 0.0),
                "unpaid_invoices_count": int(unpaid_inv[0] or 0),
                "unpaid_invoices_amount": float(unpaid_inv[1] or 0.0),
            }
    finally:
        conn.close()

    health = _collect_system_health()
    total_pending = int(pending_leaves) + int(exp_pending_cnt) + int(pending_time_corr)

    return {
        "org_id": oid,
        "org_name": org_name,
        "period_start": start_str,
        "period_end": end_str,
        "generated_at": now_bkk.strftime("%Y-%m-%d %H:%M"),
        "hr": {
            "active_members": active_member_count,
            "days_with_attendance": days_with_att,
            "avg_present_per_day": avg_present,
            "late_count": late_count,
            "approved_leaves": int(approved_leaves),
            "pending_leaves": int(pending_leaves),
            "pending_time_corrections": int(pending_time_corr),
        },
        "finance": {
            "pending_expenses_count": exp_pending_cnt,
            "pending_expenses_amount": round(exp_pending_amt, 2),
            "approved_expenses_count": exp_approved_cnt,
            "approved_expenses_amount": round(exp_approved_amt, 2),
            "drive_expenses_count": drive_cnt,
            "drive_expenses_amount": round(drive_amt, 2),
        },
        "kanban": {
            "enabled": "kanban" not in disabled,
            "open_count": kanban_open,
            "done_count": kanban_done,
            "overdue_count": kanban_overdue,
            "top_overdue": top_overdue,
        },
        "sales": sales_data,
        "total_pending_approvals": total_pending,
        "system_health": health,
    }


def build_weekly_digest_flex(data: dict, include_server_health: bool = False) -> dict:
    """Clean OrgChat Flex Bubble for Weekly Executive Digest.
    Server disk / backup internals are included ONLY for Platform Super Admins (Dev)."""
    from routes.line_design_system import ds_bubble, ds_kv_list, ds_button, ds_action_row

    hr = data["hr"]
    fin = data["finance"]
    kb = data["kanban"]
    hl = data["system_health"]

    rows = [
        ("ช่วงสรุป", f"{data['period_start']} ถึง {data['period_end']}"),
        ("เข้างานเฉลี่ย", f"{hr['avg_present_per_day']} / {hr['active_members']} คน (มาสาย {hr['late_count']} ครั้ง)"),
        ("การลาสัปดาห์นี้", f"อนุมัติ {hr['approved_leaves']} · รออนุมัติ {hr['pending_leaves']}"),
        ("เบิกเงิน (7 วัน)", f"อนุมัติ/โอน ฿{fin['approved_expenses_amount']:,.0f} ({fin['approved_expenses_count']} ใบ)"),
        ("คำขอค้างทั้งหมด", f"{data['total_pending_approvals']} รายการ (เบิก ฿{fin['pending_expenses_amount']:,.0f})"),
    ]
    if kb.get("enabled"):
        rows.append(("Kanban", f"ค้าง {kb['open_count']} · เลยกำหนด {kb['overdue_count']} · เสร็จ {kb['done_count']}"))
    if data.get("sales"):
        s = data["sales"]
        rows.append(("งานขาย", f"รอชำระ {s['unpaid_invoices_count']} ใบ (฿{s['unpaid_invoices_amount']:,.0f})"))
    if include_server_health:
        disk_txt = f"ว่าง {hl['disk_free_mb']:,.0f} MB" + (" (ใกล้เต็ม)" if hl.get("disk_low") else " (ปกติ)")
        rows.append(("สุขภาพเซิร์ฟเวอร์ (Dev)", f"ดิสก์ {disk_txt} · Backup: {hl['last_backup_at']}"))

    needs_attention = (
        data["total_pending_approvals"] > 0
        or kb.get("overdue_count", 0) > 0
        or (include_server_health and bool(hl.get("disk_low")))
    )
    pill_label = "ต้องตรวจสอบ" if needs_attention else "ปกติ"
    pill_tone = "warn" if pill_label == "ต้องตรวจสอบ" else "ok"

    base_url = (os.environ.get("BASE_URL") or "https://openchat.sbs").rstrip("/")
    return ds_bubble(
        theme="briefing",
        category_label="สรุปผู้บริหารรายสัปดาห์",
        title=f"Weekly Digest · {data['org_name']}",
        status_pill=(pill_label, pill_tone),
        body_blocks=[ds_kv_list(rows, label_flex=4, value_flex=6)],
        footer_actions=[
            ds_action_row([
                ds_button("เปิดหน้าหลักระบบ", {"type": "uri", "uri": f"{base_url}/#home"}, variant="primary"),
            ])
        ],
    )


def run_weekly_executive_digest(
    org_id: int | None = None,
    now: datetime | None = None,
    force: bool = False,
    target_users: list[str] | None = None,
    push_fn=None,
) -> dict:
    """Send Weekly Executive Digest strictly to Org Owner, Admins, and configured executive recipients."""
    now_bkk = _now_bkk(now)
    today_code = _WEEKDAY_CODE[now_bkk.weekday()]
    iso_year, iso_week, _ = now_bkk.isocalendar()
    week_key = f"{iso_year}-W{iso_week:02d}"

    org_ids = [int(org_id)] if org_id else [int(o["id"]) for o in (database.get_all_orgs_with_stats() or [])]
    sent_orgs = 0
    results = []

    for oid in org_ids:
        try:
            cfg = autopilot_db.get_settings(oid)
            if not force:
                if not cfg.get("weekly_digest_enabled"):
                    continue
                if cfg.get("weekly_digest_day", "fri") != today_code:
                    continue
                target_mins = int(cfg.get("weekly_digest_hour", 17)) * 60 + int(cfg.get("weekly_digest_minute", 30))
                now_mins = now_bkk.hour * 60 + now_bkk.minute
                if not (0 <= (now_mins - target_mins) < 35):
                    continue
                if not autopilot_db.claim_dispatch_slot(oid, "weekly_digest", "org", week_key):
                    continue

            if target_users is not None:
                recipients = [u for u in target_users if database.is_org_member(oid, u)]
            else:
                configured = [u for u in (cfg.get("weekly_digest_recipients") or []) if database.is_org_member_active(oid, u)]
                admins = _org_admin_and_owner_usernames(oid)
                recipients = list(dict.fromkeys(configured or admins))

            if not recipients:
                continue

            data = build_weekly_digest_data(oid, now=now_bkk)
            from routes.shared import is_superadmin_user
            sa_recips = [u for u in recipients if is_superadmin_user(u)]
            org_recips = [u for u in recipients if u not in sa_recips]

            base_summary = (
                f"สรุปรายสัปดาห์ {data['org_name']} ({data['period_start']}–{data['period_end']}): "
                f"มาสาย {data['hr']['late_count']} ครั้ง, ค้างอนุมัติ {data['total_pending_approvals']} รายการ, "
                f"Kanban เลยกำหนด {data['kanban']['overdue_count']} งาน"
            )
            delivered = []
            if org_recips:
                flex_org = build_weekly_digest_flex(data, include_server_health=False)
                delivered.extend(_dispatch_user_alert(
                    oid,
                    org_recips,
                    "exec_brief",
                    f"สรุปผู้บริหารรายสัปดาห์ · {data['org_name']}",
                    base_summary,
                    link="#org",
                    flex_bubble=flex_org,
                    push_fn=push_fn,
                ))
            if sa_recips:
                flex_sa = build_weekly_digest_flex(data, include_server_health=True)
                sa_summary = base_summary + f", ดิสก์เซิร์ฟเวอร์ว่าง {data['system_health']['disk_free_mb']:,.0f} MB"
                delivered.extend(_dispatch_user_alert(
                    oid,
                    sa_recips,
                    "exec_brief",
                    f"สรุปผู้บริหารรายสัปดาห์ · {data['org_name']}",
                    sa_summary,
                    link="#org",
                    flex_bubble=flex_sa,
                    push_fn=push_fn,
                ))
            if delivered:
                sent_orgs += 1
                results.append({"org_id": oid, "recipients": delivered, "week": week_key})
        except Exception as e:
            logger.warning(f"[Autopilot] weekly digest failed org={oid}: {e}", exc_info=True)

    return {"ok": True, "sent_orgs": sent_orgs, "results": results}


# ═══════════════════════════════════════════════════════════════════════════
# 3. Kanban Deadline Reminders (Due Tomorrow / Today / Overdue — Privacy-Safe)
# ═══════════════════════════════════════════════════════════════════════════

def run_kanban_deadline_reminders(
    org_id: int | None = None,
    now: datetime | None = None,
    force: bool = False,
    push_fn=None,
) -> dict:
    """Send deduped daily Kanban deadline alerts (due tomorrow, today, overdue).
    Strictly respects private board membership ('members' boards NEVER notify non-members)."""
    now_bkk = _now_bkk(now)
    today_d = now_bkk.date()
    today_str = today_d.strftime("%Y-%m-%d")
    tmrw_str = (today_d + timedelta(days=1)).strftime("%Y-%m-%d")

    org_ids = [int(org_id)] if org_id else [int(o["id"]) for o in (database.get_all_orgs_with_stats() or [])]
    sent_count = 0
    events: list[dict] = []

    for oid in org_ids:
        try:
            disabled = set(org_security.get_disabled_modules(oid) or [])
            if "kanban" in disabled:
                continue
            cfg = autopilot_db.get_settings(oid)
            if not force and not cfg.get("remind_kanban_deadline", True):
                continue

            conn = database._get_conn()
            try:
                if not _table_exists(conn, "kanban_cards"):
                    continue
                rows = conn.execute(
                    """SELECT c.id, c.title, c.assignee, c.due_date, c.priority, c.is_done, c.created_by,
                              col.title AS col_title, col.board_id
                       FROM kanban_cards c
                       JOIN kanban_columns col ON c.column_id = col.id
                       WHERE col.org_id = ? AND COALESCE(c.is_done, 0) = 0
                         AND c.due_date IS NOT NULL AND TRIM(c.due_date) != ''""",
                    (oid,),
                ).fetchall()
            finally:
                conn.close()

            if not rows:
                continue

            board_cache: dict[int, dict | None] = {}
            admins = _org_admin_and_owner_usernames(oid)
            names = _display_map(oid)

            for cid, title, assignee_raw, due_raw, priority, is_done, created_by, col_title, bid in rows:
                if is_done or _is_done_column(col_title):
                    continue
                d10 = str(due_raw or "").strip()[:10]
                if len(d10) != 10:
                    continue
                if d10 == tmrw_str:
                    bucket = "due_tomorrow"
                elif d10 == today_str:
                    bucket = "due_today"
                elif d10 < today_str:
                    bucket = "overdue"
                else:
                    continue

                bid_int = int(bid or 0)
                if bid_int not in board_cache:
                    board_cache[bid_int] = database.kanban_get_board_meta(bid_int, org_id=oid) if bid_int else None
                bmeta = board_cache[bid_int] or {"visibility": "org", "title": "งานทั่วไป", "members": [], "created_by": ""}
                btitle = bmeta.get("title") or "งานทั่วไป"
                is_private = (bmeta.get("visibility") or "org") == "members"

                assignees = [a.strip() for a in str(assignee_raw or "").split(",") if a.strip()]
                candidate_targets: list[str] = list(assignees)
                if bucket == "overdue":
                    if created_by and created_by != "System":
                        candidate_targets.append(created_by)
                    if not is_private:
                        candidate_targets.extend(admins)

                # Filter strictly to active members allowed to view this board (NO private board leak!)
                targets = []
                seen = set()
                for u in candidate_targets:
                    ul = u.lower()
                    if ul in seen:
                        continue
                    if not database.is_org_member_active(oid, u):
                        continue
                    if is_private and not database.kanban_can_view_board(bmeta, u, is_admin_override=False):
                        continue
                    seen.add(ul)
                    targets.append(u)

                if not targets:
                    continue

                t_key = f"card:{cid}:{bucket}"
                if not force and not autopilot_db.claim_dispatch_slot(oid, "kanban_deadline", t_key, today_str):
                    continue

                who_txt = ", ".join(names.get(a.lower(), a) for a in assignees) if assignees else "ยังไม่ระบุ"
                if bucket == "due_tomorrow":
                    n_title = f"งาน Kanban ใกล้ครบกำหนดพรุ่งนี้ ({d10})"
                    n_msg = f"[{btitle}] {title} · ผู้รับผิดชอบ: {who_txt}"
                elif bucket == "due_today":
                    n_title = f"งาน Kanban ครบกำหนดวันนี้ ({d10})"
                    n_msg = f"[{btitle}] {title} · สถานะ: {col_title}"
                else:
                    n_title = f"งาน Kanban เลยกำหนด (ครบ {d10})"
                    n_msg = f"[{btitle}] {title} · ผู้รับผิดชอบ: {who_txt} · สถานะ: {col_title}"

                delivered = _dispatch_user_alert(
                    oid, targets, "system", n_title, n_msg, link="#kanban", push_fn=push_fn,
                )
                if delivered:
                    sent_count += 1
                    events.append({"org_id": oid, "card_id": cid, "bucket": bucket, "recipients": delivered})
        except Exception as e:
            logger.warning(f"[Autopilot] kanban deadline reminder err org={oid}: {e}", exc_info=True)

    return {"ok": True, "sent_cards": sent_count, "events": events}


# ═══════════════════════════════════════════════════════════════════════════
# 4. Attendance Clock-In & Clock-Out Auto Reminders (Skips Weekends & Approved Leaves)
# ═══════════════════════════════════════════════════════════════════════════

def run_attendance_reminders(
    org_id: int | None = None,
    now: datetime | None = None,
    force_kind: str | None = None,  # None | "in" | "out"
    push_fn=None,
) -> dict:
    """Remind employees who forgot to clock in (+15m after work_start) or clock out (+15m after work_end).
    Skips non-working days and employees on approved leave today. Deduped 1x/user/type/day."""
    from db import attendance_settings

    now_bkk = _now_bkk(now)
    today_d = now_bkk.date()
    today_str = today_d.strftime("%Y-%m-%d")
    iso_wd = today_d.isoweekday()  # 1=Mon .. 7=Sun
    now_mins = now_bkk.hour * 60 + now_bkk.minute

    org_ids = [int(org_id)] if org_id else [int(o["id"]) for o in (database.get_all_orgs_with_stats() or [])]
    reminded_in = 0
    reminded_out = 0
    events: list[dict] = []

    for oid in org_ids:
        try:
            ap_cfg = autopilot_db.get_settings(oid)
            work_days = set(ap_cfg.get("work_days") or [1, 2, 3, 4, 5])
            if not force_kind and iso_wd not in work_days:
                continue

            att_cfg = attendance_settings.get_settings(oid)
            start_mins = int(att_cfg.get("work_start_h", 9)) * 60 + int(att_cfg.get("work_start_m", 15))
            end_mins = int(att_cfg.get("work_end_h", 18)) * 60 + int(att_cfg.get("work_end_m", 0))

            do_in = (force_kind == "in") or (
                not force_kind and ap_cfg.get("remind_clock_in", True) and (start_mins + 15 <= now_mins <= start_mins + 45)
            )
            do_out = (force_kind == "out") or (
                not force_kind and ap_cfg.get("remind_clock_out", True) and (end_mins + 15 <= now_mins <= end_mins + 60)
            )
            if not do_in and not do_out:
                continue

            members = [
                m["username"] for m in (database.get_org_members(oid) or [])
                if m.get("username") and database.is_org_member_active(oid, m["username"])
            ]
            if not members:
                continue

            conn = database._get_conn()
            try:
                t_rows = conn.execute(
                    "SELECT LOWER(username), check_type FROM time_attendance WHERE org_id = ? AND check_date = ?",
                    (oid, today_str),
                ).fetchall()
                l_rows = conn.execute(
                    """SELECT DISTINCT LOWER(username) FROM leave_requests
                       WHERE org_id = ? AND status = 'approved'
                         AND start_date <= ? AND end_date >= ?""",
                    (oid, today_str, today_str),
                ).fetchall()
            finally:
                conn.close()

            checked_in = {u for u, ct in t_rows if u and ct == "check_in"}
            checked_out = {u for u, ct in t_rows if u and ct == "check_out"}
            on_leave = {r[0] for r in l_rows if r[0]}

            if do_in:
                for u in members:
                    ul = u.lower()
                    if ul in checked_in or ul in on_leave:
                        continue
                    if not force_kind and not autopilot_db.claim_dispatch_slot(oid, "attendance_remind_in", ul, today_str):
                        continue
                    title = "แจ้งเตือนลงเวลาเข้างาน"
                    msg = f"ยังไม่พบการลงเวลาเข้างานวันนี้ (เวลาเข้างาน {att_cfg['work_start_h']:02d}:{att_cfg['work_start_m']:02d} น.) หากทำงานนอกสถานที่สามารถส่งคำขอแก้เวลาได้ค่ะ"
                    if _dispatch_user_alert(oid, [u], "system", title, msg, link="#attendance", push_fn=push_fn):
                        reminded_in += 1
                        events.append({"org_id": oid, "kind": "in", "user": u})

            if do_out:
                for u in members:
                    ul = u.lower()
                    if ul not in checked_in or ul in checked_out:
                        continue
                    if not force_kind and not autopilot_db.claim_dispatch_slot(oid, "attendance_remind_out", ul, today_str):
                        continue
                    title = "แจ้งเตือนลงเวลาออกงาน"
                    msg = f"คุณยังไม่ได้ลงเวลาออกงานวันนี้ (เวลาเลิกงาน {att_cfg['work_end_h']:02d}:{att_cfg['work_end_m']:02d} น.) อย่าลืมกดลงเวลาออกก่อนกลับนะคะ"
                    if _dispatch_user_alert(oid, [u], "system", title, msg, link="#attendance", push_fn=push_fn):
                        reminded_out += 1
                        events.append({"org_id": oid, "kind": "out", "user": u})
        except Exception as e:
            logger.warning(f"[Autopilot] attendance reminder err org={oid}: {e}", exc_info=True)

    return {"ok": True, "reminded_in": reminded_in, "reminded_out": reminded_out, "events": events}


# ═══════════════════════════════════════════════════════════════════════════
# 5. Sales & CRM Follow-Up Reminders (Expiring Quotes + Due Deal Follow-Ups)
# ═══════════════════════════════════════════════════════════════════════════

def run_sales_followup_reminders(
    org_id: int | None = None,
    now: datetime | None = None,
    force: bool = False,
    push_fn=None,
) -> dict:
    """Alert sales owners on quotations expiring within 3 days and CRM deals due for follow-up."""
    now_bkk = _now_bkk(now)
    today_d = now_bkk.date()
    today_str = today_d.strftime("%Y-%m-%d")
    soon3_str = (today_d + timedelta(days=3)).strftime("%Y-%m-%d")

    org_ids = [int(org_id)] if org_id else [int(o["id"]) for o in (database.get_all_orgs_with_stats() or [])]
    sent_quotes = 0
    sent_invoices = 0
    sent_deals = 0
    events: list[dict] = []

    for oid in org_ids:
        try:
            disabled = set(org_security.get_disabled_modules(oid) or [])
            cfg = autopilot_db.get_settings(oid)
            if not force and not cfg.get("remind_sales_followup", True):
                continue

            sales_holders = _perm_holders_in_org(oid, "can_manage_sales")
            conn = database._get_conn()
            try:
                # 1) Expiring quotations (status='sent', valid_until within 3 days)
                if "quotation" not in disabled and _table_exists(conn, "quotations"):
                    q_rows = conn.execute(
                        """SELECT id, quotation_no, customer_name, total, valid_until, created_by
                           FROM quotations
                           WHERE org_id = ? AND type = 'quotation' AND status = 'sent'
                             AND valid_until IS NOT NULL AND TRIM(valid_until) != ''
                             AND substr(valid_until, 1, 10) >= ? AND substr(valid_until, 1, 10) <= ?""",
                        (oid, today_str, soon3_str),
                    ).fetchall()
                    for qid, qno, cust, total, vu, created_by in q_rows:
                        targets = [created_by] if (created_by and database.is_org_member_active(oid, created_by)) else sales_holders[:3]
                        if not targets:
                            continue
                        if not force and not autopilot_db.claim_dispatch_slot(oid, "sales_quote_expiry", f"qt:{qid}", today_str):
                            continue
                        n_title = f"ใบเสนอราคาใกล้หมดอายุ ({qno})"
                        n_msg = f"ลูกค้า {cust} ยอด ฿{float(total or 0):,.2f} หมดอายุวันที่ {str(vu)[:10]} — ติดตามลูกค้าเพื่อปิดการขาย"
                        if _dispatch_user_alert(oid, targets, "quotation", n_title, n_msg, link="#quotation", push_fn=push_fn):
                            sent_quotes += 1
                            events.append({"org_id": oid, "kind": "quote_expiry", "id": qid, "recipients": targets})

                    # 1b) Overdue unpaid invoices (type='invoice', status not paid/cancelled, valid_until < today)
                    iv_rows = conn.execute(
                        """SELECT id, quotation_no, customer_name, total, COALESCE(paid_amount, 0), valid_until, created_by
                           FROM quotations
                           WHERE org_id = ? AND type = 'invoice'
                             AND LOWER(COALESCE(status, '')) NOT IN ('paid', 'cancelled', 'rejected')
                             AND valid_until IS NOT NULL AND TRIM(valid_until) != ''
                             AND substr(valid_until, 1, 10) < ?""",
                        (oid, today_str),
                    ).fetchall()
                    finance_holders = _perm_holders_in_org(oid, "can_view_financial") or sales_holders
                    for iid, ino, cust, total, paid_amt, due_v, created_by in iv_rows:
                        targets = list(dict.fromkeys(([created_by] if (created_by and database.is_org_member_active(oid, created_by)) else []) + finance_holders[:3]))
                        if not targets:
                            continue
                        if not force and not autopilot_db.claim_dispatch_slot(oid, "sales_invoice_overdue", f"iv:{iid}", today_str):
                            continue
                        rem = max(0.0, float(total or 0) - float(paid_amt or 0))
                        n_title = f"ใบแจ้งหนี้เกินกำหนดชำระ ({ino})"
                        n_msg = f"ลูกค้า {cust} ค้างชำระ ฿{rem:,.2f} (ครบกำหนด {str(due_v)[:10]}) — กรุณาติดตามยอดชำระ"
                        if _dispatch_user_alert(oid, targets, "invoice", n_title, n_msg, link="#quotation", push_fn=push_fn):
                            sent_invoices += 1
                            events.append({"org_id": oid, "kind": "invoice_overdue", "id": iid, "recipients": targets})

                # 2) Open CRM deals reaching next_followup_date
                if "crm" not in disabled and _table_exists(conn, "crm_deals"):
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(crm_deals)").fetchall()}
                    if "next_followup_date" in cols:
                        d_rows = conn.execute(
                            """SELECT id, title, value, stage, assigned_to, created_by, next_followup_date
                               FROM crm_deals
                               WHERE org_id = ?
                                 AND LOWER(COALESCE(stage, '')) NOT IN ('won', 'lost', 'closed_won', 'closed_lost')
                                 AND next_followup_date IS NOT NULL AND TRIM(next_followup_date) != ''
                                 AND substr(next_followup_date, 1, 10) <= ?""",
                            (oid, today_str),
                        ).fetchall()
                        for did, title, val, stage, assigned_to, created_by, fdate in d_rows:
                            owner = assigned_to or created_by
                            targets = [owner] if (owner and database.is_org_member_active(oid, owner)) else sales_holders[:3]
                            if not targets:
                                continue
                            if not force and not autopilot_db.claim_dispatch_slot(oid, "sales_crm_followup", f"deal:{did}", today_str):
                                continue
                            n_title = f"ถึงวันนัดติดตามลูกค้า CRM ({str(fdate)[:10]})"
                            n_msg = f"ดีล: {title} (มูลค่า ฿{float(val or 0):,.0f}, ขั้น: {stage})"
                            if _dispatch_user_alert(oid, targets, "crm", n_title, n_msg, link="#crm", push_fn=push_fn):
                                sent_deals += 1
                                events.append({"org_id": oid, "kind": "crm_followup", "id": did, "recipients": targets})
            finally:
                conn.close()
        except Exception as e:
            logger.warning(f"[Autopilot] sales reminder err org={oid}: {e}", exc_info=True)

    return {"ok": True, "sent_quotes": sent_quotes, "sent_invoices": sent_invoices, "sent_deals": sent_deals, "events": events}


def run_system_health_alerts(
    org_id: int | None = None,
    now: datetime | None = None,
    force: bool = False,
    push_fn=None,
    disk_warn_mb: float = 300.0,
    drive_warn_pct: float = 85.0,
) -> dict:
    """Strictly separate platform-level vs organization-level health alerts:
    - Server disk low (<300 MB): sent ONLY to Platform Super Admins (Dev), NEVER customer Org Admins.
    - Org Google Drive storage >= 85%: sent to that organization's Admins/Owner/Caretakers.
    """
    import shutil
    now_bkk = _now_bkk(now)
    today_str = now_bkk.date().strftime("%Y-%m-%d")

    org_ids = [int(org_id)] if org_id else [int(o["id"]) for o in (database.get_all_orgs_with_stats() or [])]
    sent_disk = 0
    sent_drive = 0
    events: list[dict] = []

    # 1) Platform-level server disk check -> STRICTLY Platform Super Admins (Dev) ONLY
    disk_free_mb = None
    try:
        target_dir = os.environ.get("DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
        disk_free_mb = shutil.disk_usage(target_dir).free / (1024 * 1024)
    except Exception:
        disk_free_mb = None

    if disk_free_mb is not None and disk_free_mb < float(disk_warn_mb):
        sa_users = _platform_superadmin_usernames()
        if sa_users and (force or autopilot_db.claim_dispatch_slot(0, "sys_disk_low", "server_disk", today_str)):
            n_title = "[Platform] พื้นที่ดิสก์เซิร์ฟเวอร์เหลือน้อย"
            n_msg = f"พื้นที่ว่างเซิร์ฟเวอร์คงเหลือ {disk_free_mb:.0f} MB (ต่ำกว่าเกณฑ์ {int(disk_warn_mb)} MB) — ควรตรวจสอบไฟล์สำรองและพื้นที่ Volume"
            delivered_sa = []
            for sa_u in sa_users:
                sa_orgs = database.get_user_orgs(sa_u) or []
                target_oid = int(org_id) if org_id else (int(sa_orgs[0]["id"]) if sa_orgs else 1)
                delivered_sa.extend(
                    _dispatch_user_alert(target_oid, [sa_u], "system", n_title, n_msg, link="#super-admin", push_fn=push_fn)
                )
            if delivered_sa:
                sent_disk += len(delivered_sa)
                events.append({"scope": "platform", "kind": "disk_low", "free_mb": round(disk_free_mb, 1), "recipients": delivered_sa})

    # 2) Organization-level Google Drive storage >= 85% -> Org Admins/Owner/Caretakers of THAT org
    for oid in org_ids:
        try:
            cfg = autopilot_db.get_settings(oid)
            caretakers = [u for u in (cfg.get("caretaker_usernames") or []) if database.is_org_member_active(oid, u)]
            recipients = list(dict.fromkeys(_org_admin_and_owner_usernames(oid) + caretakers))
            if not recipients:
                continue

            try:
                import google_drive_service
                q = google_drive_service.get_storage_quota(org_id=oid) or {}
                if q.get("connected"):
                    pct = q.get("used_percent")
                    limit_b = float(q.get("limit_bytes") or q.get("limit") or 0)
                    usage_b = float(q.get("usage_bytes") or q.get("usage") or 0)
                    if pct is None and limit_b > 0:
                        pct = (usage_b / limit_b) * 100.0
                    if pct is not None and float(pct) >= float(drive_warn_pct):
                        if force or autopilot_db.claim_dispatch_slot(oid, "sys_drive_quota", "drive", today_str):
                            n_title = f"พื้นที่ Google Drive องค์กรใกล้เต็ม ({float(pct):.0f}%)"
                            n_msg = (
                                q.get("warning_msg")
                                or f"ใช้ไปแล้ว {usage_b / (1024 ** 3):.2f} / {limit_b / (1024 ** 3):.2f} GB — ควรลบไฟล์เก่าหรือเพิ่มพื้นที่เพื่อไม่ให้การอัปโหลดเอกสาร/สลิปสะดุด"
                            )
                            if _dispatch_user_alert(oid, recipients, "system", n_title, n_msg, link="#dashboard", push_fn=push_fn):
                                sent_drive += 1
                                events.append({"org_id": oid, "kind": "drive_quota", "pct": round(float(pct), 1), "recipients": recipients})
            except Exception as _de:
                logger.debug(f"[Autopilot] drive quota check skipped org={oid}: {_de}")
        except Exception as e:
            logger.warning(f"[Autopilot] health alert err org={oid}: {e}")

    return {"ok": True, "sent_disk": sent_disk, "sent_drive": sent_drive, "events": events}



