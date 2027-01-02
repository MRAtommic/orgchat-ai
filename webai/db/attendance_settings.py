# -*- coding: utf-8 -*-
"""
db/attendance_settings.py — ตั้งค่าการเช็คชื่อเข้างาน "ต่อองค์กร" + คำขอแก้ไขเวลา + สรุปคิดเงินเดือนรายเดือน

- พิกัดสำนักงาน / รัศมี / เวลาเข้างาน (work_start) / เวลาเลิกงาน (work_end)
- คำขอแก้ไขเวลาเข้า-ออกงาน (attendance_correction_requests) พร้อมหลักฐานแนบและการอนุมัติ
- สรุปขาด-ลา-มาสาย รายเดือนสำหรับคิดเงินเดือน (รวม attendance + วันลาที่อนุมัติ + นาทีสาย + ชั่วโมงทำงาน)
"""
from __future__ import annotations

import calendar
import json
import os
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from db.connection import _get_conn

DEFAULT_START = (9, 15)
DEFAULT_END = (18, 0)
BKK_TZ = timezone(timedelta(hours=7))


def _ensure(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS org_attendance_settings (
            org_id INTEGER PRIMARY KEY,
            office_lat REAL,
            office_lng REAL,
            radius_m REAL DEFAULT 200,
            work_start_h INTEGER DEFAULT 9,
            work_start_m INTEGER DEFAULT 15,
            work_end_h INTEGER DEFAULT 18,
            work_end_m INTEGER DEFAULT 0,
            updated_by TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # Additive migrations for existing installations
    for col, ddl in (
        ("work_end_h", "ALTER TABLE org_attendance_settings ADD COLUMN work_end_h INTEGER DEFAULT 18"),
        ("work_end_m", "ALTER TABLE org_attendance_settings ADD COLUMN work_end_m INTEGER DEFAULT 0"),
    ):
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(org_attendance_settings)").fetchall()]
            if col not in cols:
                conn.execute(ddl)
        except Exception:
            pass

    conn.execute("""
        CREATE TABLE IF NOT EXISTS attendance_correction_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            target_date TEXT NOT NULL,
            requested_check_in TEXT DEFAULT '',
            requested_check_out TEXT DEFAULT '',
            reason TEXT NOT NULL,
            attachments TEXT DEFAULT '[]',
            status TEXT DEFAULT 'pending',
            approver TEXT,
            approver_note TEXT DEFAULT '',
            decided_at DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_att_corr_org_status ON attendance_correction_requests(org_id, status)"
    )


def _env_start():
    try:
        return int(os.getenv("WORK_START_HOUR", DEFAULT_START[0])), int(os.getenv("WORK_START_MINUTE", DEFAULT_START[1]))
    except ValueError:
        return DEFAULT_START


def get_settings(org_id) -> dict:
    """คืนค่าตั้งของ org; configured=False เมื่อยังไม่ได้ตั้งพิกัด"""
    h, m = _env_start()
    eh, em = DEFAULT_END
    base = {
        "configured": False,
        "office_lat": None,
        "office_lng": None,
        "radius_m": 200.0,
        "work_start_h": h,
        "work_start_m": m,
        "work_end_h": eh,
        "work_end_m": em,
    }
    if org_id is None:
        return base
    conn = _get_conn()
    try:
        _ensure(conn)
        conn.commit()
        r = conn.execute(
            """SELECT office_lat, office_lng, radius_m, work_start_h, work_start_m, work_end_h, work_end_m
               FROM org_attendance_settings WHERE org_id = ?""",
            (int(org_id),),
        ).fetchone()
    finally:
        conn.close()
    if not r:
        return base
    lat, lng, rad, sh, sm, weh, wem = r
    return {
        "configured": lat is not None and lng is not None,
        "office_lat": lat,
        "office_lng": lng,
        "radius_m": float(rad or 200),
        "work_start_h": int(sh if sh is not None else h),
        "work_start_m": int(sm if sm is not None else m),
        "work_end_h": int(weh if weh is not None else eh),
        "work_end_m": int(wem if wem is not None else em),
    }


def validate(data: dict):
    """คืน (clean_dict, error_text)"""
    try:
        lat = float(data.get("office_lat"))
        lng = float(data.get("office_lng"))
    except (TypeError, ValueError):
        return None, "พิกัดสำนักงานไม่ถูกต้อง"
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None, "พิกัดอยู่นอกช่วงที่เป็นไปได้"
    try:
        radius = float(data.get("radius_m", 200))
    except (TypeError, ValueError):
        return None, "รัศมีไม่ถูกต้อง"
    if not (20 <= radius <= 20000):
        return None, "รัศมีต้องอยู่ระหว่าง 20 ถึง 20,000 เมตร (GPS ในอาคารคลาดเคลื่อนได้หลายสิบเมตร)"
    st = str(data.get("work_start", "09:15"))
    try:
        hh, mm = [int(x) for x in st.split(":")[:2]]
        assert 0 <= hh <= 23 and 0 <= mm <= 59
    except Exception:
        return None, "เวลาเข้างานต้องเป็นรูปแบบ HH:MM"
    et = str(data.get("work_end", "18:00") or "18:00")
    try:
        ehh, emm = [int(x) for x in et.split(":")[:2]]
        assert 0 <= ehh <= 23 and 0 <= emm <= 59
    except Exception:
        return None, "เวลาเลิกงานต้องเป็นรูปแบบ HH:MM"
    return {
        "office_lat": lat,
        "office_lng": lng,
        "radius_m": radius,
        "work_start_h": hh,
        "work_start_m": mm,
        "work_end_h": ehh,
        "work_end_m": emm,
    }, None


def save_settings(org_id: int, clean: dict, updated_by: str):
    conn = _get_conn()
    try:
        _ensure(conn)
        conn.execute(
            """INSERT INTO org_attendance_settings
               (org_id, office_lat, office_lng, radius_m, work_start_h, work_start_m, work_end_h, work_end_m, updated_by, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(org_id) DO UPDATE SET
                   office_lat=excluded.office_lat,
                   office_lng=excluded.office_lng,
                   radius_m=excluded.radius_m,
                   work_start_h=excluded.work_start_h,
                   work_start_m=excluded.work_start_m,
                   work_end_h=excluded.work_end_h,
                   work_end_m=excluded.work_end_m,
                   updated_by=excluded.updated_by,
                   updated_at=CURRENT_TIMESTAMP""",
            (
                int(org_id),
                clean["office_lat"],
                clean["office_lng"],
                clean["radius_m"],
                clean["work_start_h"],
                clean["work_start_m"],
                clean.get("work_end_h", DEFAULT_END[0]),
                clean.get("work_end_m", DEFAULT_END[1]),
                updated_by,
            ),
        )
        conn.commit()
    finally:
        conn.close()


# ───────────────────────── คำขอแก้ไขเวลาเข้า-ออกงาน (Time Correction Requests) ─────────────────────────

_CORR_COLS = (
    "id, org_id, username, target_date, requested_check_in, requested_check_out, "
    "reason, COALESCE(attachments, '[]'), status, approver, COALESCE(approver_note, ''), decided_at, created_at"
)


def _row_to_correction(r) -> dict | None:
    if not r:
        return None
    try:
        atts = json.loads(r[7] or "[]")
        if not isinstance(atts, list):
            atts = []
    except Exception:
        atts = []
    return {
        "id": int(r[0]),
        "org_id": int(r[1]),
        "username": r[2] or "",
        "target_date": r[3] or "",
        "requested_check_in": r[4] or "",
        "requested_check_out": r[5] or "",
        "reason": r[6] or "",
        "attachments": atts,
        "status": (r[8] or "pending").lower(),
        "approver": r[9] or "",
        "approver_note": r[10] or "",
        "decided_at": str(r[11] or ""),
        "created_at": str(r[12] or ""),
    }


def create_correction_request(
    org_id: int,
    username: str,
    target_date: str,
    requested_check_in: str,
    requested_check_out: str,
    reason: str,
    attachments: list | None = None,
) -> int:
    conn = _get_conn()
    try:
        _ensure(conn)
        cur = conn.execute(
            """INSERT INTO attendance_correction_requests
               (org_id, username, target_date, requested_check_in, requested_check_out, reason, attachments)
               VALUES (?,?,?,?,?,?,?)""",
            (
                int(org_id),
                str(username).strip(),
                str(target_date).strip(),
                str(requested_check_in or "").strip(),
                str(requested_check_out or "").strip(),
                str(reason or "").strip()[:500],
                json.dumps(attachments or [], ensure_ascii=False),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def get_correction_request(cid: int, org_id: int | None = None) -> dict | None:
    conn = _get_conn()
    try:
        _ensure(conn)
        if org_id is not None:
            r = conn.execute(
                f"SELECT {_CORR_COLS} FROM attendance_correction_requests WHERE id = ? AND org_id = ?",
                (int(cid), int(org_id)),
            ).fetchone()
        else:
            r = conn.execute(
                f"SELECT {_CORR_COLS} FROM attendance_correction_requests WHERE id = ?",
                (int(cid),),
            ).fetchone()
        return _row_to_correction(r)
    finally:
        conn.close()


def list_correction_requests(
    org_id: int,
    username: str | None = None,
    status: str | None = None,
    limit: int = 80,
) -> list[dict]:
    conn = _get_conn()
    try:
        _ensure(conn)
        sql = f"SELECT {_CORR_COLS} FROM attendance_correction_requests WHERE org_id = ?"
        params: list = [int(org_id)]
        if username:
            sql += " AND LOWER(username) = LOWER(?)"
            params.append(username.strip())
        if status:
            sql += " AND status = ?"
            params.append(status.strip().lower())
        sql += " ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END, id DESC LIMIT ?"
        params.append(int(limit))
        rows = conn.execute(sql, params).fetchall()
        return [_row_to_correction(r) for r in rows]
    finally:
        conn.close()


def decide_correction_request(cid: int, org_id: int, status: str, approver: str, note: str = "") -> bool:
    if status not in ("approved", "rejected"):
        return False
    conn = _get_conn()
    try:
        _ensure(conn)
        cur = conn.execute(
            """UPDATE attendance_correction_requests
               SET status = ?, approver = ?, approver_note = ?, decided_at = CURRENT_TIMESTAMP
               WHERE id = ? AND org_id = ? AND status = 'pending'""",
            (status, str(approver).strip(), str(note or "").strip()[:300], int(cid), int(org_id)),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


# ───────────────────────── สรุปเช็กชื่อรายเดือน & สรุปขาด-ลา-มาสายสำหรับคิดเงินเดือน ─────────────────────────

def _parse_secs(t):
    try:
        p = [int(x) for x in str(t).split(":")[:3]] + [0, 0]
        return p[0] * 3600 + p[1] * 60 + p[2]
    except Exception:
        return None


def month_summary(org_id: int, ym: str) -> dict:
    """สรุปการเช็คชื่อรายเดือนทั้งองค์กร: รวม / รายคน / รายวัน (ใช้กับแท็บ 'เวลาเข้างาน' ในหน้าจัดการองค์กร)"""
    conn = _get_conn()
    try:
        rows = conn.execute(
            "SELECT username, check_date, check_time, check_type, status FROM time_attendance "
            "WHERE org_id = ? AND check_date LIKE ? ORDER BY check_date, check_time",
            (int(org_id), ym + "-%"),
        ).fetchall()
        members = conn.execute(
            "SELECT COUNT(*) FROM organization_members WHERE organization_id = ?",
            (int(org_id),),
        ).fetchone()[0]
    finally:
        conn.close()

    per = defaultdict(lambda: {"days": {}})
    for u, d, t, ty, st in rows:
        day = per[u]["days"].setdefault(d, {"in": None, "out": None, "status": None})
        if ty == "check_in" and day["in"] is None:
            day["in"], day["status"] = t, st
        elif ty == "check_out":
            day["out"] = t
    employees, by_day = [], defaultdict(lambda: {"present": 0, "late": 0, "outside": 0})
    tot = {"checkins": 0, "on_time": 0, "late": 0, "outside": 0, "hours": 0.0}
    for u, info in per.items():
        e = {"username": u, "days": 0, "on_time": 0, "late": 0, "outside": 0, "hours": 0.0}
        for d, v in info["days"].items():
            if v["in"] is None:
                continue
            e["days"] += 1
            st = v["status"] or "on_time"
            if st == "late":
                e["late"] += 1
            elif st == "outside_geofence":
                e["outside"] += 1
            else:
                e["on_time"] += 1
            a, b = _parse_secs(v["in"]), _parse_secs(v["out"]) if v["out"] else None
            if a is not None and b is not None and b > a:
                e["hours"] += (b - a) / 3600.0
            bd = by_day[d]
            bd["present"] += 1
            bd["late"] += 1 if st == "late" else 0
            bd["outside"] += 1 if st == "outside_geofence" else 0
        e["hours"] = round(e["hours"], 1)
        tot["checkins"] += e["days"]
        tot["on_time"] += e["on_time"]
        tot["late"] += e["late"]
        tot["outside"] += e["outside"]
        tot["hours"] += e["hours"]
        employees.append(e)
    employees.sort(key=lambda x: (-x["late"], -x["days"], x["username"]))
    tot["hours"] = round(tot["hours"], 1)
    tot["people"] = len(employees)
    tot["members"] = members
    tot["on_time_pct"] = round(100 * tot["on_time"] / tot["checkins"]) if tot["checkins"] else 0
    tot["avg_hours_per_day"] = round(tot["hours"] / tot["checkins"], 1) if tot["checkins"] else 0
    days = [{"date": d, **v} for d, v in sorted(by_day.items())]
    return {"month": ym, "totals": tot, "employees": employees, "days": days}


def _classify_leave_bucket(raw_type: str) -> str:
    t = str(raw_type or "").strip().lower()
    if "ป่วย" in t or "sick" in t:
        return "sick"
    if "กิจ" in t or "personal" in t:
        return "personal"
    if "พักร้อน" in t or "annual" in t or "vacation" in t:
        return "vacation"
    return "other"


def build_payroll_attendance_range(
    org_id: int,
    start_date: str | date,
    end_date: str | date,
    as_of_date: date | None = None,
) -> dict:
    """สรุปขาด-ลา-มาสาย ตามช่วงวันที่กำหนด (start_date ถึง end_date) พร้อมบันทึกเวลาเข้า-ออกรายวัน"""
    import database
    from db import autopilot as autopilot_db

    oid = int(org_id)
    sd_d = start_date if isinstance(start_date, date) else date.fromisoformat(str(start_date)[:10])
    ed_d = end_date if isinstance(end_date, date) else date.fromisoformat(str(end_date)[:10])
    if sd_d > ed_d:
        raise ValueError("วันที่เริ่มต้นต้องไม่มากกว่าวันที่สิ้นสุด")
    if (ed_d - sd_d).days > 366:
        raise ValueError("ช่วงวันที่ต้องไม่เกิน 366 วัน")

    sd_str = sd_d.strftime("%Y-%m-%d")
    ed_str = ed_d.strftime("%Y-%m-%d")
    today_d = as_of_date or datetime.now(BKK_TZ).date()
    today_str = today_d.strftime("%Y-%m-%d")

    ap_cfg = autopilot_db.get_settings(oid)
    work_days_set = set(ap_cfg.get("work_days") or [1, 2, 3, 4, 5])  # ISO weekday 1..7
    att_cfg = get_settings(oid)
    start_secs = int(att_cfg.get("work_start_h", 9)) * 3600 + int(att_cfg.get("work_start_m", 15)) * 60

    all_work_dates: list[str] = []
    elapsed_work_dates: set[str] = set()
    d = sd_d
    while d <= ed_d:
        if d.isoweekday() in work_days_set:
            ds = d.strftime("%Y-%m-%d")
            all_work_dates.append(ds)
            if d <= today_d:
                elapsed_work_dates.add(ds)
        d += timedelta(days=1)

    members = database.get_org_members(oid) or []
    active_members = [m for m in members if m.get("username") and database.is_org_member_active(oid, m["username"])]

    conn = _get_conn()
    try:
        att_rows = conn.execute(
            """SELECT username, check_date, check_time, check_type, status, note
               FROM time_attendance
               WHERE org_id = ? AND check_date >= ? AND check_date <= ?
               ORDER BY check_date, check_time""",
            (oid, sd_str, ed_str),
        ).fetchall()
        leave_rows = conn.execute(
            """SELECT username, COALESCE(leave_type, type, 'อื่นๆ'), start_date, end_date
               FROM leave_requests
               WHERE org_id = ? AND status = 'approved'
                 AND start_date <= ? AND end_date >= ?""",
            (oid, ed_str, sd_str),
        ).fetchall()
    finally:
        conn.close()

    att_by_user: dict[str, dict[str, dict]] = defaultdict(dict)
    for u, dt_s, tm_s, ctype, st, note_s in att_rows:
        ul = (u or "").strip().lower()
        day = att_by_user[ul].setdefault(dt_s, {"in": None, "out": None, "status": None, "note": ""})
        if ctype == "check_in" and day["in"] is None:
            day["in"], day["status"] = tm_s, st
            if note_s:
                day["note"] = note_s
        elif ctype == "check_out":
            day["out"] = tm_s
            if note_s and not day["note"]:
                day["note"] = note_s

    # Map approved leave dates per user (clamped to selected range & work days)
    leave_by_user: dict[str, dict[str, str]] = defaultdict(dict)
    for u, ltype, lsd_s, led_s in leave_rows:
        ul = (u or "").strip().lower()
        bucket = _classify_leave_bucket(ltype)
        try:
            lsd = max(sd_d, date.fromisoformat(str(lsd_s)[:10]))
            led = min(ed_d, date.fromisoformat(str(led_s or lsd_s)[:10]))
        except Exception:
            continue
        cur_d = lsd
        while cur_d <= led:
            if cur_d.isoweekday() in work_days_set:
                leave_by_user[ul][cur_d.strftime("%Y-%m-%d")] = bucket
            cur_d += timedelta(days=1)

    status_labels = {
        "on_time": "ตรงเวลา",
        "present": "ตรงเวลา",
        "late": "มาสาย",
        "manual_admin": "แอดมินบันทึกแทน",
        "outside_geofence": "นอกพื้นที่ GPS",
    }
    leave_bucket_labels = {
        "sick": "ลาป่วย",
        "personal": "ลากิจ",
        "vacation": "ลาพักร้อน",
        "other": "ลาอื่นๆ",
    }

    employees = []
    daily_logs = []
    totals = {
        "members": len(active_members),
        "working_days_in_month": len(all_work_dates),
        "working_days_in_range": len(all_work_dates),
        "working_days_elapsed": len(elapsed_work_dates),
        "present_days": 0,
        "late_count": 0,
        "late_minutes_total": 0,
        "leave_total_days": 0,
        "absent_days": 0,
        "missing_checkout_days": 0,
        "work_hours_total": 0.0,
    }

    for m in active_members:
        u = m["username"]
        ul = u.lower()
        disp = m.get("display_name") or u
        dept = m.get("department") or "-"
        pos = m.get("position") or "-"
        u_days = att_by_user.get(ul, {})
        u_leaves = leave_by_user.get(ul, {})

        present = 0
        on_time = 0
        late_cnt = 0
        late_mins = 0
        outside = 0
        missing_out = 0
        hours = 0.0
        present_workdays = set()

        for dt_s, v in sorted(u_days.items()):
            if not v["in"]:
                continue
            present += 1
            if dt_s in elapsed_work_dates:
                present_workdays.add(dt_s)
            st = v["status"] or "on_time"
            in_sec = _parse_secs(v["in"])
            day_late_min = 0
            if st == "late":
                late_cnt += 1
                if in_sec is not None and in_sec > start_secs:
                    day_late_min = int((in_sec - start_secs) // 60)
                    late_mins += day_late_min
            elif st == "outside_geofence":
                outside += 1
            else:
                on_time += 1

            out_sec = _parse_secs(v["out"]) if v["out"] else None
            day_hrs = 0.0
            if out_sec is None:
                if dt_s < today_str:
                    missing_out += 1
            elif in_sec is not None and out_sec > in_sec:
                day_hrs = (out_sec - in_sec) / 3600.0
                hours += day_hrs

            daily_logs.append({
                "date": dt_s,
                "display_name": disp,
                "username": u,
                "department": dept,
                "position": pos,
                "status_label": status_labels.get(st, st),
                "check_in": (v["in"] or "")[:8],
                "check_out": (v["out"] or "")[:8] or "-",
                "late_minutes": day_late_min,
                "work_hours": round(day_hrs, 2) if day_hrs > 0 else 0.0,
                "note": v.get("note") or "",
            })

        # Add approved leave days to daily_logs for dates without check-in
        for dt_s, bucket in sorted(u_leaves.items()):
            if dt_s not in u_days or not u_days[dt_s].get("in"):
                daily_logs.append({
                    "date": dt_s,
                    "display_name": disp,
                    "username": u,
                    "department": dept,
                    "position": pos,
                    "status_label": leave_bucket_labels.get(bucket, "ลางาน"),
                    "check_in": "-",
                    "check_out": "-",
                    "late_minutes": 0,
                    "work_hours": 0.0,
                    "note": "อนุมัติลางาน",
                })

        sick_d = sum(1 for b in u_leaves.values() if b == "sick")
        pers_d = sum(1 for b in u_leaves.values() if b == "personal")
        vac_d = sum(1 for b in u_leaves.values() if b == "vacation")
        oth_d = sum(1 for b in u_leaves.values() if b == "other")
        leave_tot = sick_d + pers_d + vac_d + oth_d

        absent_d = sum(
            1 for wd in elapsed_work_dates
            if wd not in present_workdays and wd not in u_leaves
        )

        rec = {
            "username": u,
            "display_name": disp,
            "department": dept,
            "position": pos,
            "present_days": present,
            "on_time_days": on_time,
            "late_count": late_cnt,
            "late_minutes_total": late_mins,
            "outside_days": outside,
            "missing_checkout_days": missing_out,
            "leave_sick_days": sick_d,
            "leave_personal_days": pers_d,
            "leave_vacation_days": vac_d,
            "leave_other_days": oth_d,
            "leave_total_days": leave_tot,
            "absent_days": absent_d,
            "work_hours_total": round(hours, 1),
        }
        employees.append(rec)
        totals["present_days"] += present
        totals["late_count"] += late_cnt
        totals["late_minutes_total"] += late_mins
        totals["leave_total_days"] += leave_tot
        totals["absent_days"] += absent_d
        totals["missing_checkout_days"] += missing_out
        totals["work_hours_total"] += hours

    employees.sort(key=lambda x: (-x["absent_days"], -x["late_count"], x["display_name"].lower()))
    daily_logs.sort(key=lambda x: (x["date"], x["display_name"].lower()))
    totals["work_hours_total"] = round(totals["work_hours_total"], 1)

    is_full_month = (
        sd_d.day == 1
        and sd_d.year == ed_d.year
        and sd_d.month == ed_d.month
        and ed_d.day == calendar.monthrange(sd_d.year, sd_d.month)[1]
    )
    ym_label = sd_d.strftime("%Y-%m") if is_full_month else f"{sd_str}..{ed_str}"
    period_label = f"{sd_str} ถึง {ed_str}"

    return {
        "month": ym_label,
        "start_date": sd_str,
        "end_date": ed_str,
        "period_label": period_label,
        "work_start": f"{att_cfg['work_start_h']:02d}:{att_cfg['work_start_m']:02d}",
        "work_end": f"{att_cfg['work_end_h']:02d}:{att_cfg['work_end_m']:02d}",
        "totals": totals,
        "employees": employees,
        "daily_logs": daily_logs,
    }


def build_monthly_payroll_attendance(org_id: int, ym: str, as_of_date: date | None = None) -> dict:
    """สรุปขาด-ลา-มาสาย รายเดือนครบวงจรสำหรับส่งฝ่ายบัญชีคิดเงินเดือน (รวมทุกสมาชิกที่ active)"""
    year, month = [int(x) for x in ym.split("-")[:2]]
    last_dom = calendar.monthrange(year, month)[1]
    return build_payroll_attendance_range(
        org_id,
        date(year, month, 1),
        date(year, month, last_dom),
        as_of_date=as_of_date,
    )
