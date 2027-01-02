# -*- coding: utf-8 -*-
"""
live_org_context.py — Live Operational Context Builder for Web AI Chat & LINE Bot

ดึงข้อมูลปฏิบัติการสดขององค์กร (เวลาเข้างาน, วันลา, Kanban, คำขอเบิก/การเงิน, ใบเสนอราคา/CRM)
โดยเคารพสิทธิ์ RBAC, disabled_modules, ความเป็นส่วนตัวของบอร์ด Kanban, และ org_id isolation 100%

กฎเหล็ก:
1. ถ้าคำถามไม่เกี่ยวข้องกับข้อมูลปฏิบัติการ (เช่น ถามเอกสาร KB ทั่วไปหรือทักทาย) -> คืนค่าว่างทันที (0 query)
2. พนักงานทั่วไปจะเห็นเฉพาะข้อมูลของตนเอง + บอร์ด Kanban ที่ตนมีสิทธิ์เข้าถึงเท่านั้น
   และจะมีป้าย [RBAC_SCOPE] แนบท้ายเพื่อห้าม LLM คาดเดาหรือเปิดเผยข้อมูลองค์กรนอกสิทธิ์
3. ข้อมูลทั้งหมดถูกจำกัดความยาวให้กระชับ (~2,600 ตัวอักษร) เพื่อไม่กิน token เกินจำเป็น
"""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone

import database

logger = logging.getLogger("OrgChatAI.LiveOrgContext")

BKK_TZ = timezone(timedelta(hours=7))

# Fast zero-LLM keyword patterns for operational intent detection
_INTENT_PATTERNS: dict[str, tuple[str, ...]] = {
    "attendance": (
        "เข้างาน", "ออกงาน", "ตอกบัตร", "เช็คอิน", "เช็กอิน", "เช็คเอาต์", "เช็กเอาต์",
        "เช็คชื่อ", "เช็กชื่อ", "มาสาย", "เข้าสาย", "ขาดงาน", "เวลาทำงาน", "แก้เวลา",
        "ลงเวลา", "attendance", "check in", "check-in", "clock in", "clock-in", "late",
    ),
    "leaves": (
        "ลางาน", "ลาป่วย", "ลากิจ", "ลาพักร้อน", "วันลา", "ใบลา", "ใครลา", "คนลา",
        "สิทธิ์ลา", "สิทธิลา", "โควตาลา", "โควต้าลา", "หยุดงาน", "leave", "vacation",
    ),
    "kanban": (
        "kanban", "แคนแบน", "กระดานงาน", "โปรเจกต์", "โปรเจค", "งานค้าง", "งานของฉัน",
        "งานที่ค้าง", "เลยกำหนด", "เดดไลน์", "deadline", "overdue", "บอร์ดงาน", "มอบหมายงาน",
        "การ์ดงาน", "งานเสร็จ", "งานทั้งหมด", "สถานะงาน", "ค้างงาน",
    ),
    "approvals": (
        "รออนุมัติ", "ค้างอนุมัติ", "ขอเบิก", "เบิกเงิน", "ใบเบิก", "เบิกจ่าย", "โอนคืน",
        "คำขอ", "อนุมัติ", "approval", "reimburse", "expense claim", "pending",
    ),
    "finance": (
        "รายจ่าย", "ค่าใช้จ่าย", "ยอดเบิก", "ยอดใช้จ่าย", "การเงิน", "งบประมาณ",
        "สลิป", "หัก ณ ที่จ่าย", "ภาษี", "expense", "spending", "finance", "budget",
    ),
    "sales": (
        "ใบเสนอราคา", "ใบแจ้งหนี้", "ใบเสร็จ", "quotation", "invoice", "receipt",
        "ลูกค้า", "ดีล", "ยอดขาย", "crm", "ติดตามลูกค้า", "รอชำระ", "ค้างชำระ", "pipeline",
    ),
    "overview": (
        "ภาพรวม", "สรุปวันนี้", "สรุปความเคลื่อนไหว", "สถานะบริษัท", "สถานะองค์กร",
        "วันนี้มีอะไร", "อัพเดตวันนี้", "อัปเดตวันนี้", "วันนี้เป็นไง", "เช็กบริษัท", "เช็คบริษัท",
        "daily summary", "status today", "overview",
    ),
}

_DONE_COL_KEYWORDS = ("done", "เสร็จ", "complete", "finished", "ปิดงาน", "เรียบร้อย")


def _bkk_today(today: date | None = None) -> date:
    if today is not None:
        return today
    return datetime.now(BKK_TZ).date()


def _is_done_column(title: str) -> bool:
    t = (title or "").strip().lower()
    return any(k in t for k in _DONE_COL_KEYWORDS)


def detect_operational_intents(question: str) -> set[str]:
    """Fast keyword-based intent detector (<1ms). Returns empty set for non-operational questions."""
    q = (question or "").strip().lower()
    if len(q) < 2:
        return set()
    matched: set[str] = set()
    for domain, keywords in _INTENT_PATTERNS.items():
        if any(kw in q for kw in keywords):
            matched.add(domain)
    return matched


def _get_disabled_modules(org_id: int) -> set[str]:
    try:
        from db import org_security
        return set(org_security.get_disabled_modules(int(org_id)) or [])
    except Exception:
        return set()


def get_user_operational_scope(org_id: int, username: str) -> dict:
    """Resolve user's exact RBAC capabilities in org_id using routes.shared single source of truth."""
    from routes.shared import (
        is_effective_org_admin,
        has_org_permission,
        can_access_financial,
        can_access_sales,
        can_manage_attendance,
    )
    oid = int(org_id)
    u = (username or "").strip()
    is_admin = bool(is_effective_org_admin(oid, u))
    can_att = bool(can_manage_attendance(oid, u))
    can_leave_mgr = bool(has_org_permission(oid, u, "can_manage_leave"))
    can_leave_cal = bool(can_leave_mgr or has_org_permission(oid, u, "can_view_leave_calendar"))
    can_fin = bool(can_access_financial(oid, u))
    can_sales = bool(can_access_sales(oid, u))
    disabled = _get_disabled_modules(oid)
    return {
        "is_admin": is_admin,
        "can_manage_attendance": can_att,
        "can_manage_leave": can_leave_mgr,
        "can_view_leave_calendar": can_leave_cal,
        "can_access_financial": can_fin,
        "can_access_sales": can_sales,
        "disabled_modules": sorted(disabled),
    }


def _display_name_map(org_id: int) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for m in (database.get_org_members(int(org_id)) or []):
            u = (m.get("username") or "").strip()
            if u:
                out[u.lower()] = (m.get("display_name") or u).strip()
    except Exception:
        pass
    return out


def _fmt_name(uname: str, name_map: dict[str, str]) -> str:
    u = (uname or "").strip()
    if not u:
        return "-"
    d = name_map.get(u.lower())
    return d if d else u


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _build_attendance_section(
    conn: sqlite3.Connection,
    org_id: int,
    username: str,
    scope: dict,
    today_d: date,
    name_map: dict[str, str],
) -> str:
    today_str = today_d.strftime("%Y-%m-%d")
    ym = today_d.strftime("%Y-%m")
    lines = [f"### เวลาเข้า-ออกงาน (ณ วันที่ {today_str})"]

    if scope["can_manage_attendance"]:
        try:
            daily = database.get_daily_org_attendance(org_id=org_id, target_date=today_str) or {}
            records = daily.get("members") or daily.get("records") or []
            summary = daily.get("summary") or {}
        except Exception as e:
            logger.debug(f"[live_org_context] daily attendance err: {e}")
            records, summary = [], {}

        # Active approved leaves today so we distinguish on-leave vs not-checked-in
        leave_rows = conn.execute(
            """SELECT DISTINCT LOWER(username) FROM leave_requests
               WHERE org_id = ? AND status = 'approved'
                 AND start_date <= ? AND end_date >= ?""",
            (org_id, today_str, today_str),
        ).fetchall()
        on_leave_low = {r[0] for r in leave_rows if r[0]}

        def _cin_time(rec):
            if rec.get("check_in_time"):
                return str(rec["check_in_time"])
            ci = rec.get("check_in")
            if isinstance(ci, dict) and ci.get("check_time"):
                return str(ci["check_time"])
            return ""

        checked_in = [r for r in records if r.get("attended") or _cin_time(r)]
        late_list = [r for r in checked_in if r.get("status") == "late"]
        not_in = [
            r for r in records
            if not (r.get("attended") or _cin_time(r)) and (r.get("username") or "").lower() not in on_leave_low
        ]
        on_leave_today = [
            r for r in records
            if (r.get("username") or "").lower() in on_leave_low
        ]

        total_staff = len(records) or int(summary.get("total_members") or 0)
        lines.append(
            f"- ภาพรวมทั้งองค์กร ({total_staff} คน): เข้างานแล้ว {len(checked_in)} คน "
            f"(สาย {len(late_list)} คน), ลาอนุมัติ {len(on_leave_today)} คน, ยังไม่ลงเวลาเข้างาน {len(not_in)} คน"
        )
        if late_list:
            late_txt = ", ".join(
                f"{r.get('display_name') or r.get('username')} ({_cin_time(r)[:5]})"
                for r in late_list[:8]
            )
            lines.append(f"- มาสายวันนี้: {late_txt}")
        if not_in:
            not_in_txt = ", ".join(
                f"{r.get('display_name') or r.get('username')}" for r in not_in[:10]
            )
            if len(not_in) > 10:
                not_in_txt += f" (+อีก {len(not_in) - 10} คน)"
            lines.append(f"- ยังไม่ลงเวลาเข้างานวันนี้: {not_in_txt}")
        if on_leave_today:
            lv_txt = ", ".join(
                f"{r.get('display_name') or r.get('username')}" for r in on_leave_today[:8]
            )
            lines.append(f"- ลางานวันนี้: {lv_txt}")

        # Monthly late ranking
        late_month = conn.execute(
            """SELECT username, COUNT(*) AS cnt FROM time_attendance
               WHERE org_id = ? AND check_date LIKE ? AND check_type = 'check_in' AND status = 'late'
               GROUP BY LOWER(username) ORDER BY cnt DESC LIMIT 6""",
            (org_id, f"{ym}-%"),
        ).fetchall()
        if late_month:
            rank_txt = ", ".join(f"{_fmt_name(u, name_map)} ({c} ครั้ง)" for u, c in late_month)
            lines.append(f"- สถิติมาสายเดือน {ym}: {rank_txt}")
        else:
            lines.append(f"- สถิติมาสายเดือน {ym}: ยังไม่มีรายการมาสาย")

        # Pending time correction requests (Phase 4 forward-compatible)
        if _table_exists(conn, "attendance_correction_requests"):
            pc = conn.execute(
                "SELECT COUNT(*) FROM attendance_correction_requests WHERE org_id = ? AND status = 'pending'",
                (org_id,),
            ).fetchone()[0]
            if pc:
                lines.append(f"- คำขอแก้ไขเวลาเข้า-ออกงานที่รออนุมัติ: {pc} รายการ")
    else:
        # Strictly self-only scope
        rows_today = conn.execute(
            """SELECT check_type, check_time, status FROM time_attendance
               WHERE org_id = ? AND LOWER(username) = LOWER(?) AND check_date = ?
               ORDER BY check_time ASC""",
            (org_id, username, today_str),
        ).fetchall()
        in_t = next((r[1] for r in rows_today if r[0] == "check_in"), None)
        out_t = next((r[1] for r in reversed(rows_today) if r[0] == "check_out"), None)
        st_today = next((r[2] for r in rows_today if r[0] == "check_in"), None)
        if in_t:
            lines.append(
                f"- ข้อมูลของคุณวันนี้: เข้างาน {str(in_t)[:5]} ({st_today or 'on_time'})"
                + (f", ออกงาน {str(out_t)[:5]}" if out_t else ", ยังไม่ลงเวลาออกงาน")
            )
        else:
            lines.append("- ข้อมูลของคุณวันนี้: ยังไม่ได้ลงเวลาเข้างาน")

        m_rows = conn.execute(
            """SELECT COUNT(DISTINCT check_date),
                      SUM(CASE WHEN status = 'late' THEN 1 ELSE 0 END)
               FROM time_attendance
               WHERE org_id = ? AND LOWER(username) = LOWER(?)
                 AND check_date LIKE ? AND check_type = 'check_in'""",
            (org_id, username, f"{ym}-%"),
        ).fetchone()
        present_d = int((m_rows[0] if m_rows else 0) or 0)
        late_c = int((m_rows[1] if m_rows else 0) or 0)
        lines.append(f"- สถิติของคุณเดือน {ym}: มาทำงาน {present_d} วัน, มาสาย {late_c} ครั้ง")
        lines.append("[RBAC: ผู้ถามดูได้เฉพาะข้อมูลเวลาเข้างานของตนเอง ห้ามตอบหรือเดาข้อมูลของพนักงานคนอื่น]")

    return "\n".join(lines)


def _build_leaves_section(
    conn: sqlite3.Connection,
    org_id: int,
    username: str,
    scope: dict,
    today_d: date,
    name_map: dict[str, str],
) -> str:
    today_str = today_d.strftime("%Y-%m-%d")
    next7_str = (today_d + timedelta(days=7)).strftime("%Y-%m-%d")
    lines = ["### การลางานและวันลา"]

    # Always include requester's own balance & pending leaves
    try:
        bal = database.get_user_leave_balance(username, org_id=org_id, year=today_d.year) or {}
        if bal:
            parts = []
            for k, label in (("sick", "ลาป่วย"), ("personal", "ลากิจ"), ("vacation", "ลาพักร้อน")):
                info = bal.get(k)
                if isinstance(info, dict):
                    parts.append(f"{label} คงเหลือ {info.get('remaining', 0)}/{info.get('quota', 0)} วัน")
            if parts:
                lines.append("- สิทธิ์วันลาของคุณปีนี้: " + ", ".join(parts))
    except Exception:
        pass

    my_leaves = conn.execute(
        """SELECT COALESCE(leave_type, type, 'ลา'), start_date, end_date, status
           FROM leave_requests
           WHERE org_id = ? AND LOWER(username) = LOWER(?)
           ORDER BY id DESC LIMIT 4""",
        (org_id, username),
    ).fetchall()
    if my_leaves:
        st_th = {"pending": "รออนุมัติ", "approved": "อนุมัติแล้ว", "rejected": "ไม่อนุมัติ"}
        ml_txt = "; ".join(
            f"{lt} ({sd}" + (f"–{ed}" if ed and ed != sd else "") + f": {st_th.get(st, st)})"
            for lt, sd, ed, st in my_leaves
        )
        lines.append(f"- คำขอลาล่าสุดของคุณ: {ml_txt}")

    if scope["can_view_leave_calendar"]:
        on_today = conn.execute(
            """SELECT username, COALESCE(leave_type, type, 'ลา'), start_date, end_date
               FROM leave_requests
               WHERE org_id = ? AND status = 'approved'
                 AND start_date <= ? AND end_date >= ?
               ORDER BY start_date ASC LIMIT 12""",
            (org_id, today_str, today_str),
        ).fetchall()
        if on_today:
            txt = ", ".join(f"{_fmt_name(u, name_map)} ({lt})" for u, lt, _, _ in on_today)
            lines.append(f"- พนักงานที่ลาอนุมัติวันนี้ ({len(on_today)} คน): {txt}")
        else:
            lines.append("- พนักงานที่ลาอนุมัติวันนี้: ไม่มี")

        upcoming = conn.execute(
            """SELECT username, COALESCE(leave_type, type, 'ลา'), start_date, end_date
               FROM leave_requests
               WHERE org_id = ? AND status = 'approved'
                 AND start_date > ? AND start_date <= ?
               ORDER BY start_date ASC LIMIT 8""",
            (org_id, today_str, next7_str),
        ).fetchall()
        if upcoming:
            up_txt = ", ".join(
                f"{_fmt_name(u, name_map)} ({lt} {sd}" + (f"–{ed}" if ed and ed != sd else "") + ")"
                for u, lt, sd, ed in upcoming
            )
            lines.append(f"- ลาที่อนุมัติแล้วใน 7 วันข้างหน้า: {up_txt}")

    if scope["can_manage_leave"]:
        pend = conn.execute(
            """SELECT id, username, COALESCE(leave_type, type, 'ลา'), start_date, end_date, reason
               FROM leave_requests
               WHERE org_id = ? AND status = 'pending'
               ORDER BY id DESC LIMIT 8""",
            (org_id,),
        ).fetchall()
        if pend:
            lines.append(f"- ใบลาที่รออนุมัติในองค์กร ({len(pend)} รายการ):")
            for lid, u, lt, sd, ed, rsn in pend:
                rng = sd if (not ed or ed == sd) else f"{sd}–{ed}"
                lines.append(f"  * #{lid} {_fmt_name(u, name_map)}: {lt} ({rng})" + (f" — {str(rsn)[:40]}" if rsn else ""))
        else:
            lines.append("- ใบลาที่รออนุมัติในองค์กร: ไม่มี")
    elif not scope["can_view_leave_calendar"]:
        lines.append("[RBAC: ผู้ถามดูได้เฉพาะวันลาของตนเอง ไม่มีสิทธิ์ดูใบลาของพนักงานคนอื่น]")

    return "\n".join(lines)


def _build_kanban_section(
    conn: sqlite3.Connection,
    org_id: int,
    username: str,
    scope: dict,
    today_d: date,
    name_map: dict[str, str],
) -> str:
    if "kanban" in scope["disabled_modules"]:
        return ""
    today_str = today_d.strftime("%Y-%m-%d")
    soon_str = (today_d + timedelta(days=3)).strftime("%Y-%m-%d")

    boards = database.kanban_list_boards(
        org_id,
        username=username,
        is_admin_override=scope["is_admin"],
    ) or []
    if not boards:
        return "### กระดานงาน Kanban\n- ยังไม่มีโปรเจกต์ที่เข้าถึงได้"

    board_map = {int(b["id"]): b for b in boards}
    board_ids = list(board_map.keys())
    placeholders = ",".join("?" for _ in board_ids)

    rows = conn.execute(
        f"""SELECT c.id, c.title, c.assignee, c.due_date, c.priority, c.is_done,
                   col.title AS col_title, col.board_id
            FROM kanban_cards c
            JOIN kanban_columns col ON c.column_id = col.id
            WHERE col.org_id = ? AND col.board_id IN ({placeholders})
            ORDER BY CASE WHEN c.due_date IS NULL OR c.due_date = '' THEN 1 ELSE 0 END,
                     c.due_date ASC, c.id DESC""",
        [org_id, *board_ids],
    ).fetchall()

    open_cards = []
    overdue_cards = []
    due_soon_cards = []
    per_board_open: dict[int, int] = {bid: 0 for bid in board_ids}
    done_total = 0

    for cid, title, assignee, due_date, priority, is_done, col_title, bid in rows:
        if is_done or _is_done_column(col_title):
            done_total += 1
            continue
        item = {
            "id": cid,
            "title": title,
            "assignee": assignee or "",
            "due_date": (due_date or "").strip(),
            "priority": priority or "medium",
            "col_title": col_title or "",
            "board_title": board_map.get(int(bid), {}).get("title", "งานทั่วไป"),
            "visibility": board_map.get(int(bid), {}).get("visibility", "org"),
        }
        open_cards.append(item)
        per_board_open[int(bid)] = per_board_open.get(int(bid), 0) + 1
        d = item["due_date"]
        if d and len(d) >= 10:
            d10 = d[:10]
            if d10 < today_str:
                overdue_cards.append(item)
            elif d10 <= soon_str:
                due_soon_cards.append(item)

    lines = [
        f"### กระดานงาน Kanban (เฉพาะบอร์ดที่คุณมีสิทธิ์เห็น {len(boards)} โปรเจกต์)",
        f"- สรุปรวม: งานค้าง {len(open_cards)} การ์ด (เลยกำหนด {len(overdue_cards)}, ใกล้ครบกำหนด 3 วัน {len(due_soon_cards)}), เสร็จแล้ว {done_total} การ์ด",
    ]
    proj_parts = [
        f"{board_map[bid]['title']}: ค้าง {per_board_open.get(bid, 0)}"
        + (" [ส่วนตัว]" if board_map[bid].get("visibility") == "members" else "")
        for bid in board_ids[:6]
    ]
    lines.append("- แยกตามโปรเจกต์: " + ", ".join(proj_parts))

    if overdue_cards:
        lines.append("- งานที่เลยกำหนด:")
        for c in overdue_cards[:6]:
            who = ", ".join(_fmt_name(x, name_map) for x in c["assignee"].split(",") if x.strip()) or "ยังไม่ระบุผู้รับผิดชอบ"
            lines.append(f"  * [{c['board_title']}] {c['title']} (กำหนด {c['due_date'][:10]}, ผู้รับผิดชอบ: {who}, สถานะ: {c['col_title']})")
    if due_soon_cards:
        lines.append("- งานใกล้ครบกำหนด (ภายใน 3 วัน):")
        for c in due_soon_cards[:5]:
            who = ", ".join(_fmt_name(x, name_map) for x in c["assignee"].split(",") if x.strip()) or "ยังไม่ระบุ"
            lines.append(f"  * [{c['board_title']}] {c['title']} (กำหนด {c['due_date'][:10]}, ผู้รับผิดชอบ: {who})")
    elif open_cards and not overdue_cards:
        lines.append("- งานค้างล่าสุด:")
        for c in open_cards[:5]:
            who = ", ".join(_fmt_name(x, name_map) for x in c["assignee"].split(",") if x.strip()) or "ยังไม่ระบุ"
            due_txt = f", กำหนด {c['due_date'][:10]}" if c["due_date"] else ""
            lines.append(f"  * [{c['board_title']}] {c['title']} (ผู้รับผิดชอบ: {who}{due_txt}, สถานะ: {c['col_title']})")

    return "\n".join(lines)


def _build_approvals_finance_section(
    conn: sqlite3.Connection,
    org_id: int,
    username: str,
    scope: dict,
    today_d: date,
    name_map: dict[str, str],
) -> str:
    ym = today_d.strftime("%Y-%m")
    lines = ["### คำขอเบิกเงินและการเงินองค์กร"]
    st_th = {"pending": "รออนุมัติ", "approved": "อนุมัติแล้ว (รอโอน)", "paid": "โอนเงินแล้ว", "rejected": "ไม่อนุมัติ"}

    # Always show requester's own recent expense requests
    if _table_exists(conn, "approval_requests"):
        my_reqs = conn.execute(
            """SELECT id, title, amount, status, created_at
               FROM approval_requests
               WHERE org_id = ? AND LOWER(requester) = LOWER(?)
               ORDER BY id DESC LIMIT 5""",
            (org_id, username),
        ).fetchall()
        if my_reqs:
            txt = "; ".join(
                f"#{rid} {t} ฿{float(amt or 0):,.2f} ({st_th.get(st, st)})"
                for rid, t, amt, st, _ in my_reqs
            )
            lines.append(f"- คำขอเบิกเงินล่าสุดของคุณ: {txt}")
        else:
            lines.append("- คำขอเบิกเงินของคุณ: ยังไม่มีรายการ")

    if scope["can_access_financial"] and "dashboard" not in scope["disabled_modules"]:
        if _table_exists(conn, "approval_requests"):
            pend_rows = conn.execute(
                """SELECT id, requester, title, amount, created_at
                   FROM approval_requests
                   WHERE org_id = ? AND status = 'pending'
                   ORDER BY id DESC LIMIT 10""",
                (org_id,),
            ).fetchall()
            pend_sum = sum(float(r[3] or 0) for r in pend_rows)
            # Get exact org-wide pending count & sum
            agg = conn.execute(
                """SELECT COUNT(*), COALESCE(SUM(amount), 0)
                   FROM approval_requests WHERE org_id = ? AND status = 'pending'""",
                (org_id,),
            ).fetchone()
            total_pend_cnt = int(agg[0] or 0)
            total_pend_amt = float(agg[1] or 0.0)
            lines.append(f"- คำขอเบิกเงินค้างอนุมัติทั้งองค์กร: {total_pend_cnt} รายการ รวม ฿{total_pend_amt:,.2f}")
            for rid, req_u, title, amt, _ in pend_rows[:6]:
                lines.append(f"  * #{rid} {_fmt_name(req_u, name_map)} — {title} (฿{float(amt or 0):,.2f})")

            # Approved waiting payout vs Paid this month
            m_agg = conn.execute(
                """SELECT status, COUNT(*), COALESCE(SUM(amount), 0)
                   FROM approval_requests
                   WHERE org_id = ? AND strftime('%Y-%m', created_at) = ?
                   GROUP BY status""",
                (org_id, ym),
            ).fetchall()
            if m_agg:
                m_parts = [f"{st_th.get(st, st)} {cnt} รายการ (฿{float(amt):,.2f})" for st, cnt, amt in m_agg]
                lines.append(f"- สรุปคำขอเบิกเดือน {ym}: " + ", ".join(m_parts))

        if _table_exists(conn, "drive_logs"):
            d_agg = conn.execute(
                """SELECT COUNT(*), COALESCE(SUM(CAST(amount AS REAL)), 0)
                   FROM drive_logs
                   WHERE org_id = ? AND (doc_date LIKE ? OR created_at LIKE ?)""",
                (org_id, f"{ym}%", f"{ym}%"),
            ).fetchone()
            if d_agg and int(d_agg[0] or 0) > 0:
                lines.append(f"- เอกสารรายจ่ายที่บันทึกเดือน {ym}: {int(d_agg[0])} รายการ รวม ฿{float(d_agg[1] or 0):,.2f}")
    else:
        lines.append("[RBAC: ผู้ถามไม่มีสิทธิ์การเงิน ดูได้เฉพาะคำขอเบิกของตนเอง ห้ามเปิดเผยยอดเบิกหรือรายจ่ายขององค์กร/คนอื่น]")

    return "\n".join(lines)


def _build_sales_section(
    conn: sqlite3.Connection,
    org_id: int,
    scope: dict,
    today_d: date,
) -> str:
    if not scope["can_access_sales"]:
        return (
            "### งานขาย ใบเสนอราคา และ CRM\n"
            "[RBAC: ผู้ถามไม่มีสิทธิ์เข้าถึงข้อมูลงานขาย/ใบเสนอราคา/CRM ขององค์กร]"
        )
    if "quotation" in scope["disabled_modules"] and "crm" in scope["disabled_modules"]:
        return ""

    today_str = today_d.strftime("%Y-%m-%d")
    soon_str = (today_d + timedelta(days=7)).strftime("%Y-%m-%d")
    lines = ["### งานขาย ใบเสนอราคา และ CRM"]

    if "quotation" not in scope["disabled_modules"] and _table_exists(conn, "quotations"):
        q_rows = conn.execute(
            """SELECT type, status, COUNT(*), COALESCE(SUM(total), 0)
               FROM quotations WHERE org_id = ?
               GROUP BY type, status""",
            (org_id,),
        ).fetchall()
        if q_rows:
            summary_parts = [f"{tp}/{st}: {cnt} ใบ (฿{float(tot):,.2f})" for tp, st, cnt, tot in q_rows[:8]]
            lines.append("- เอกสารขายในระบบ: " + ", ".join(summary_parts))
        expiring = conn.execute(
            """SELECT quotation_no, customer_name, total, valid_until
               FROM quotations
               WHERE org_id = ? AND type = 'quotation' AND status = 'sent'
                 AND valid_until != '' AND valid_until >= ? AND valid_until <= ?
               ORDER BY valid_until ASC LIMIT 5""",
            (org_id, today_str, soon_str),
        ).fetchall()
        if expiring:
            ex_txt = ", ".join(f"{no} {cust} (฿{float(tot):,.0f}, หมดอายุ {vu})" for no, cust, tot, vu in expiring)
            lines.append(f"- ใบเสนอราคาใกล้หมดอายุ (7 วัน): {ex_txt}")

    if "crm" not in scope["disabled_modules"] and _table_exists(conn, "crm_deals"):
        open_deals = conn.execute(
            """SELECT COUNT(*), COALESCE(SUM(value), 0)
               FROM crm_deals
               WHERE org_id = ? AND LOWER(COALESCE(stage, '')) NOT IN ('won', 'lost', 'closed_won', 'closed_lost')""",
            (org_id,),
        ).fetchone()
        if open_deals:
            lines.append(
                f"- ดีล CRM ที่กำลังติดตาม: {int(open_deals[0] or 0)} ดีล มูลค่ารวม ฿{float(open_deals[1] or 0):,.2f}"
            )

    return "\n".join(lines)


def build_live_org_context(
    org_id: int,
    username: str,
    question: str,
    channel: str = "web",
    today: date | None = None,
    max_chars: int = 2600,
) -> dict:
    """Build RBAC-enforced live operational context for Web AI Chat or LINE Bot.

    Returns:
        {
            "context_text": str,
            "domains": list[str],
            "scope_flags": dict,
            "has_data": bool,
        }
    """
    if not org_id or not username:
        return {"context_text": "", "domains": [], "scope_flags": {}, "has_data": False}

    intents = detect_operational_intents(question)
    if not intents:
        return {"context_text": "", "domains": [], "scope_flags": {}, "has_data": False}

    oid = int(org_id)
    scope = get_user_operational_scope(oid, username)
    today_d = _bkk_today(today)

    # Expand 'overview' to relevant domains (without triggering unauthorized sales block unless asked)
    active_domains = set(intents)
    if "overview" in active_domains:
        active_domains.update({"attendance", "leaves", "kanban", "approvals"})
        if scope["can_access_sales"]:
            active_domains.add("sales")

    name_map = _display_name_map(oid)
    sections: list[str] = []
    used_domains: list[str] = []

    conn = database._get_conn()
    try:
        if "attendance" in active_domains:
            sec = _build_attendance_section(conn, oid, username, scope, today_d, name_map)
            if sec:
                sections.append(sec)
                used_domains.append("attendance")

        if "leaves" in active_domains or ("approvals" in active_domains and scope["can_manage_leave"]):
            sec = _build_leaves_section(conn, oid, username, scope, today_d, name_map)
            if sec:
                sections.append(sec)
                used_domains.append("leaves")

        if "kanban" in active_domains:
            sec = _build_kanban_section(conn, oid, username, scope, today_d, name_map)
            if sec:
                sections.append(sec)
                used_domains.append("kanban")

        if "approvals" in active_domains or "finance" in active_domains:
            sec = _build_approvals_finance_section(conn, oid, username, scope, today_d, name_map)
            if sec:
                sections.append(sec)
                used_domains.append("approvals_finance")

        if "sales" in active_domains:
            sec = _build_sales_section(conn, oid, scope, today_d)
            if sec:
                sections.append(sec)
                used_domains.append("sales")
    except Exception as e:
        logger.warning(f"[live_org_context] query error org={oid} user={username}: {e}", exc_info=True)
    finally:
        conn.close()

    if not sections:
        return {"context_text": "", "domains": [], "scope_flags": scope, "has_data": False}

    header = (
        f"=== ข้อมูลปฏิบัติการสดขององค์กร (Live Operational Data · {today_d.strftime('%Y-%m-%d')} · ช่องทาง: {channel}) ===\n"
    )
    footer = (
        "\n=== กฎการใช้ข้อมูลสด (RBAC_SCOPE) ===\n"
        "- ตอบด้วยตัวเลขและรายชื่อจริงจากข้อมูลสดด้านบนเท่านั้น ห้ามเดาหรือแต่งตัวเลขเพิ่ม\n"
        "- หากมีป้าย [RBAC: ...] ระบุว่าผู้ถามไม่มีสิทธิ์ในส่วนนั้น ให้แจ้งอย่างสุภาพว่าสิทธิ์ปัจจุบันดูได้เฉพาะข้อมูลของตนเอง\n"
        "=== สิ้นสุดข้อมูลปฏิบัติการสด ==="
    )

    body = "\n\n".join(sections)
    budget = max(400, int(max_chars) - len(header) - len(footer) - 20)
    if len(body) > budget:
        body = body[:budget].rstrip() + "\n...(ตัดบางส่วนเพื่อความกระชับ)"

    full_text = header + body + footer
    return {
        "context_text": full_text,
        "domains": used_domains,
        "scope_flags": scope,
        "has_data": True,
    }
