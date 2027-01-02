# -*- coding: utf-8 -*-
"""
db/autopilot.py — การตั้งค่าระบบอัตโนมัติต่อองค์กร (Autopilot Settings)
                  + ตารางกันส่งแจ้งเตือนซ้ำ (scheduler_dispatch_log)

ออกแบบมาสำหรับการปล่อยรัน 24/7 โดยไม่ต้องดูแล:
- ทุกงานตั้งเวลา (Escalation, Weekly Digest, Attendance Reminder, Kanban Deadline, Sales Follow-up)
  ต้องขอสิทธิ์ผ่าน claim_dispatch_slot() ก่อนส่งจริง เพื่อรับประกันว่าไม่ส่งซ้ำแม้เซิร์ฟเวอร์รีสตาร์ต
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from db.connection import _get_conn

VALID_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

DEFAULT_SETTINGS = {
    "escalation_enabled": True,
    "escalation_remind_hours": 24,
    "escalation_escalate_hours": 48,
    "backup_approvers": [],
    "weekly_digest_enabled": True,
    "weekly_digest_day": "fri",
    "weekly_digest_hour": 17,
    "weekly_digest_minute": 30,
    "weekly_digest_recipients": [],
    "work_days": [1, 2, 3, 4, 5],  # 1=Mon .. 7=Sun
    "remind_clock_in": True,
    "remind_clock_out": True,
    "remind_kanban_deadline": True,
    "remind_sales_followup": True,
}


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS org_autopilot_settings (
            org_id INTEGER PRIMARY KEY,
            escalation_enabled INTEGER DEFAULT 1,
            escalation_remind_hours INTEGER DEFAULT 24,
            escalation_escalate_hours INTEGER DEFAULT 48,
            backup_approvers TEXT DEFAULT '[]',
            weekly_digest_enabled INTEGER DEFAULT 1,
            weekly_digest_day TEXT DEFAULT 'fri',
            weekly_digest_hour INTEGER DEFAULT 17,
            weekly_digest_minute INTEGER DEFAULT 30,
            weekly_digest_recipients TEXT DEFAULT '[]',
            work_days TEXT DEFAULT '[1,2,3,4,5]',
            remind_clock_in INTEGER DEFAULT 1,
            remind_clock_out INTEGER DEFAULT 1,
            remind_kanban_deadline INTEGER DEFAULT 1,
            remind_sales_followup INTEGER DEFAULT 1,
            updated_by TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scheduler_dispatch_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            job_key TEXT NOT NULL,
            target_key TEXT NOT NULL,
            period_key TEXT NOT NULL,
            sent_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(org_id, job_key, target_key, period_key)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sched_dispatch_sent_at ON scheduler_dispatch_log(sent_at)"
    )


def _parse_json_list(raw, default):
    if isinstance(raw, list):
        return raw
    try:
        val = json.loads(raw or "[]")
        return val if isinstance(val, list) else list(default)
    except Exception:
        return list(default)


def get_settings(org_id: int) -> dict:
    """Return autopilot settings for org_id merged with safe defaults."""
    base = dict(DEFAULT_SETTINGS)
    base["backup_approvers"] = []
    base["weekly_digest_recipients"] = []
    base["work_days"] = [1, 2, 3, 4, 5]
    if not org_id:
        return base
    conn = _get_conn()
    try:
        _ensure(conn)
        conn.commit()
        row = conn.execute(
            """SELECT escalation_enabled, escalation_remind_hours, escalation_escalate_hours,
                      backup_approvers, weekly_digest_enabled, weekly_digest_day,
                      weekly_digest_hour, weekly_digest_minute, weekly_digest_recipients,
                      work_days, remind_clock_in, remind_clock_out,
                      remind_kanban_deadline, remind_sales_followup, updated_by, updated_at
               FROM org_autopilot_settings WHERE org_id = ?""",
            (int(org_id),),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return base
    wd = [int(d) for d in _parse_json_list(row[9], [1, 2, 3, 4, 5]) if str(d).isdigit() and 1 <= int(d) <= 7]
    return {
        "escalation_enabled": bool(row[0]),
        "escalation_remind_hours": int(row[1] or 24),
        "escalation_escalate_hours": int(row[2] or 48),
        "backup_approvers": [str(u).strip() for u in _parse_json_list(row[3], []) if str(u).strip()],
        "weekly_digest_enabled": bool(row[4]),
        "weekly_digest_day": (row[5] if row[5] in VALID_WEEKDAYS else "fri"),
        "weekly_digest_hour": int(row[6] if row[6] is not None else 17),
        "weekly_digest_minute": int(row[7] if row[7] is not None else 30),
        "weekly_digest_recipients": [str(u).strip() for u in _parse_json_list(row[8], []) if str(u).strip()],
        "work_days": sorted(set(wd)) or [1, 2, 3, 4, 5],
        "remind_clock_in": bool(row[10]),
        "remind_clock_out": bool(row[11]),
        "remind_kanban_deadline": bool(row[12]),
        "remind_sales_followup": bool(row[13]),
        "updated_by": row[14] or "",
        "updated_at": str(row[15] or ""),
    }


def validate_settings(data: dict, valid_usernames: set[str] | None = None):
    """Validate & normalize autopilot settings payload. Returns (clean_dict, error_or_none)."""
    if not isinstance(data, dict):
        return None, "ข้อมูลตั้งค่าไม่ถูกต้อง"
    try:
        remind_h = int(data.get("escalation_remind_hours", 24))
        esc_h = int(data.get("escalation_escalate_hours", 48))
    except (TypeError, ValueError):
        return None, "ชั่วโมงการเตือนซ้ำต้องเป็นตัวเลข"
    if not (1 <= remind_h <= 168):
        return None, "ชั่วโมงเตือนซ้ำรอบแรกต้องอยู่ระหว่าง 1–168 ชั่วโมง"
    if not (2 <= esc_h <= 336) or esc_h <= remind_h:
        return None, "ชั่วโมงยกระดับแจ้งผู้ดูแลสำรองต้องมากกว่าชั่วโมงเตือนรอบแรก (2–336 ชม.)"

    day = str(data.get("weekly_digest_day", "fri")).strip().lower()
    if day not in VALID_WEEKDAYS:
        return None, "วันส่งสรุปรายสัปดาห์ไม่ถูกต้อง"

    time_str = data.get("weekly_digest_time")
    if time_str and ":" in str(time_str):
        try:
            hh, mm = [int(p) for p in str(time_str).split(":")[:2]]
        except Exception:
            return None, "เวลาส่งสรุปรายสัปดาห์ต้องเป็นรูปแบบ HH:MM"
    else:
        try:
            hh = int(data.get("weekly_digest_hour", 17))
            mm = int(data.get("weekly_digest_minute", 30))
        except (TypeError, ValueError):
            return None, "เวลาส่งสรุปรายสัปดาห์ไม่ถูกต้อง"
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None, "เวลาส่งสรุปรายสัปดาห์ต้องอยู่ระหว่าง 00:00–23:59"

    raw_wd = data.get("work_days", [1, 2, 3, 4, 5])
    if not isinstance(raw_wd, list):
        return None, "วันทำงานไม่ถูกต้อง"
    work_days = sorted({int(d) for d in raw_wd if str(d).isdigit() and 1 <= int(d) <= 7})
    if not work_days:
        return None, "กรุณาเลือกวันทำงานอย่างน้อย 1 วัน"

    def _clean_users(raw_list):
        if not isinstance(raw_list, list):
            return []
        seen = set()
        out = []
        valid_low = {u.lower() for u in valid_usernames} if valid_usernames is not None else None
        for u in raw_list:
            s = str(u or "").strip()
            if not s or s.lower() in seen:
                continue
            if valid_low is not None and s.lower() not in valid_low:
                continue
            seen.add(s.lower())
            out.append(s)
        return out[:20]

    clean = {
        "escalation_enabled": bool(data.get("escalation_enabled", True)),
        "escalation_remind_hours": remind_h,
        "escalation_escalate_hours": esc_h,
        "backup_approvers": _clean_users(data.get("backup_approvers", [])),
        "weekly_digest_enabled": bool(data.get("weekly_digest_enabled", True)),
        "weekly_digest_day": day,
        "weekly_digest_hour": hh,
        "weekly_digest_minute": mm,
        "weekly_digest_recipients": _clean_users(data.get("weekly_digest_recipients", [])),
        "work_days": work_days,
        "remind_clock_in": bool(data.get("remind_clock_in", True)),
        "remind_clock_out": bool(data.get("remind_clock_out", True)),
        "remind_kanban_deadline": bool(data.get("remind_kanban_deadline", True)),
        "remind_sales_followup": bool(data.get("remind_sales_followup", True)),
    }
    return clean, None


def save_settings(org_id: int, clean: dict, updated_by: str) -> dict:
    conn = _get_conn()
    try:
        _ensure(conn)
        conn.execute(
            """INSERT INTO org_autopilot_settings (
                   org_id, escalation_enabled, escalation_remind_hours, escalation_escalate_hours,
                   backup_approvers, weekly_digest_enabled, weekly_digest_day,
                   weekly_digest_hour, weekly_digest_minute, weekly_digest_recipients,
                   work_days, remind_clock_in, remind_clock_out,
                   remind_kanban_deadline, remind_sales_followup, updated_by, updated_at
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(org_id) DO UPDATE SET
                   escalation_enabled=excluded.escalation_enabled,
                   escalation_remind_hours=excluded.escalation_remind_hours,
                   escalation_escalate_hours=excluded.escalation_escalate_hours,
                   backup_approvers=excluded.backup_approvers,
                   weekly_digest_enabled=excluded.weekly_digest_enabled,
                   weekly_digest_day=excluded.weekly_digest_day,
                   weekly_digest_hour=excluded.weekly_digest_hour,
                   weekly_digest_minute=excluded.weekly_digest_minute,
                   weekly_digest_recipients=excluded.weekly_digest_recipients,
                   work_days=excluded.work_days,
                   remind_clock_in=excluded.remind_clock_in,
                   remind_clock_out=excluded.remind_clock_out,
                   remind_kanban_deadline=excluded.remind_kanban_deadline,
                   remind_sales_followup=excluded.remind_sales_followup,
                   updated_by=excluded.updated_by,
                   updated_at=CURRENT_TIMESTAMP""",
            (
                int(org_id),
                int(bool(clean["escalation_enabled"])),
                int(clean["escalation_remind_hours"]),
                int(clean["escalation_escalate_hours"]),
                json.dumps(clean["backup_approvers"], ensure_ascii=False),
                int(bool(clean["weekly_digest_enabled"])),
                clean["weekly_digest_day"],
                int(clean["weekly_digest_hour"]),
                int(clean["weekly_digest_minute"]),
                json.dumps(clean["weekly_digest_recipients"], ensure_ascii=False),
                json.dumps(clean["work_days"]),
                int(bool(clean["remind_clock_in"])),
                int(bool(clean["remind_clock_out"])),
                int(bool(clean["remind_kanban_deadline"])),
                int(bool(clean["remind_sales_followup"])),
                updated_by or "",
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_settings(org_id)


def claim_dispatch_slot(org_id: int, job_key: str, target_key: str, period_key: str) -> bool:
    """Atomically claim a dedup slot. Returns True ONLY on the first call for this tuple."""
    conn = _get_conn()
    try:
        _ensure(conn)
        cur = conn.execute(
            """INSERT OR IGNORE INTO scheduler_dispatch_log (org_id, job_key, target_key, period_key)
               VALUES (?, ?, ?, ?)""",
            (int(org_id), str(job_key), str(target_key), str(period_key)),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def has_dispatched(org_id: int, job_key: str, target_key: str, period_key: str) -> bool:
    conn = _get_conn()
    try:
        _ensure(conn)
        r = conn.execute(
            """SELECT 1 FROM scheduler_dispatch_log
               WHERE org_id = ? AND job_key = ? AND target_key = ? AND period_key = ?""",
            (int(org_id), str(job_key), str(target_key), str(period_key)),
        ).fetchone()
        return r is not None
    finally:
        conn.close()


def prune_old_dispatch_logs(days: int = 60) -> int:
    """Keep scheduler_dispatch_log compact for multi-month unattended operation."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
    conn = _get_conn()
    try:
        _ensure(conn)
        cur = conn.execute("DELETE FROM scheduler_dispatch_log WHERE sent_at < ?", (cutoff,))
        conn.commit()
        return int(cur.rowcount or 0)
    finally:
        conn.close()
