"""Tests for custom date-range HR attendance summary and CSV/Excel export."""

from __future__ import annotations

import io
import os
import sys

import openpyxl

WEBAI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WEBAI_DIR not in sys.path:
    sys.path.insert(0, WEBAI_DIR)


def test_parse_payroll_period_variants():
    from routes.org_admin import _parse_payroll_period

    # Cross-month payroll cycle (26 Dec -> 25 Jan)
    sd, ed, tag, err = _parse_payroll_period({"start_date": "2026-12-26", "end_date": "2027-01-25"})
    assert err is None
    assert sd == "2026-12-26"
    assert ed == "2027-01-25"
    assert tag == "2026-12-26_to_2027-01-25"

    # Single day range
    sd, ed, tag, err = _parse_payroll_period({"start_date": "2027-01-02"})
    assert err is None
    assert sd == ed == tag == "2027-01-02"

    # Legacy month parameter
    sd, ed, tag, err = _parse_payroll_period({"month": "2027-02"})
    assert err is None
    assert sd == "2027-02-01"
    assert ed == "2027-02-28"
    assert tag == "2027-02"

    # Reversed dates rejected
    _, _, _, err = _parse_payroll_period({"start_date": "2027-01-10", "end_date": "2027-01-01"})
    assert err is not None

    # Range > 366 days rejected
    _, _, _, err = _parse_payroll_period({"start_date": "2025-01-01", "end_date": "2027-01-01"})
    assert err is not None


def test_payroll_export_date_range_csv_and_xlsx(monkeypatch):
    from db import attendance_settings
    from flask import Flask
    from routes import org_admin as oa
    from routes import shared as shared_mod

    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(oa.org_admin_bp)

    sample_report = {
        "month": "2026-12-26..2027-01-25",
        "start_date": "2026-12-26",
        "end_date": "2027-01-25",
        "period_label": "2026-12-26 ถึง 2027-01-25",
        "work_start": "09:15",
        "work_end": "18:00",
        "totals": {
            "members": 1,
            "working_days_in_month": 21,
            "working_days_in_range": 21,
            "working_days_elapsed": 10,
            "present_days": 8,
            "late_count": 1,
            "late_minutes_total": 12,
            "leave_total_days": 1,
            "absent_days": 1,
            "missing_checkout_days": 0,
            "work_hours_total": 64.0,
        },
        "employees": [{
            "username": "alice",
            "display_name": "อลิซ ทดสอบ",
            "department": "บัญชี",
            "position": "เจ้าหน้าที่",
            "present_days": 8,
            "on_time_days": 7,
            "late_count": 1,
            "late_minutes_total": 12,
            "outside_days": 0,
            "missing_checkout_days": 0,
            "leave_sick_days": 1,
            "leave_personal_days": 0,
            "leave_vacation_days": 0,
            "leave_other_days": 0,
            "leave_total_days": 1,
            "absent_days": 1,
            "work_hours_total": 64.0,
        }],
        "daily_logs": [{
            "date": "2026-12-28",
            "display_name": "อลิซ ทดสอบ",
            "username": "alice",
            "department": "บัญชี",
            "position": "เจ้าหน้าที่",
            "status_label": "มาสาย",
            "check_in": "09:27:00",
            "check_out": "18:05:00",
            "late_minutes": 12,
            "work_hours": 8.63,
            "note": "",
        }],
    }

    monkeypatch.setattr(oa, "get_current_org_id", lambda: 1)
    monkeypatch.setattr(shared_mod, "can_manage_attendance", lambda oid, u: True)
    monkeypatch.setattr(attendance_settings, "build_payroll_attendance_range", lambda oid, sd, ed: dict(sample_report))

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user"] = "hr_admin"
        sess["org_id"] = 1

    # 1. Summary CSV
    r_csv = client.get("/api/org/attendance/payroll-export?start_date=2026-12-26&end_date=2027-01-25&format=csv")
    assert r_csv.status_code == 200
    assert "payroll_attendance_2026-12-26_to_2027-01-25.csv" in r_csv.headers["Content-Disposition"]
    txt = r_csv.data.decode("utf-8-sig")
    assert "2026-12-26 ถึง 2027-01-25" in txt
    assert "อลิซ ทดสอบ" in txt

    # 2. Daily CSV
    r_daily = client.get("/api/org/attendance/payroll-export?start_date=2026-12-26&end_date=2027-01-25&format=csv&scope=daily")
    assert r_daily.status_code == 200
    assert "attendance_daily_2026-12-26_to_2027-01-25.csv" in r_daily.headers["Content-Disposition"]
    assert "2026-12-28" in r_daily.data.decode("utf-8-sig")

    # 3. 2-sheet Excel workbook
    r_xlsx = client.get("/api/org/attendance/payroll-export?start_date=2026-12-26&end_date=2027-01-25&format=xlsx")
    assert r_xlsx.status_code == 200
    assert "payroll_attendance_2026-12-26_to_2027-01-25.xlsx" in r_xlsx.headers["Content-Disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.data))
    assert wb.sheetnames == ["สรุปรายคน", "รายละเอียดรายวัน"]
    assert wb["สรุปรายคน"].cell(2, 1).value == "2026-12-26 ถึง 2027-01-25"
    assert wb["รายละเอียดรายวัน"].cell(2, 1).value == "2026-12-28"

    # 4. Invalid range returns 400
    r_bad = client.get("/api/org/attendance/payroll-export?start_date=2027-02-01&end_date=2027-01-01&format=csv")
    assert r_bad.status_code == 400
