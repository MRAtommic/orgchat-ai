# -*- coding: utf-8 -*-
"""
Tests for Phase 4 — HR & Attendance E2E:
- Time Correction Requests (submit with image, reject future date, block self-approval, approve updates time_attendance, shows in Home pending & my-requests)
- Auto Clock-in / Clock-out Reminders (skips weekends, skips approved leave, deduped 1x/day)
- Monthly Payroll Attendance + Leave Consolidated Report & CSV/XLSX Export
"""
import io
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

WEBAI_DIR = Path(__file__).resolve().parent.parent
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

if not os.environ.get("DB_PATH"):
    _tmp = tempfile.mkdtemp(prefix="hr_att_e2e_test_")
    os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")
    os.environ["DATA_DIR"] = os.path.join(_tmp, "data")
    os.environ["VECTOR_BACKEND"] = "python"

import app_server
import autopilot_service as aps
import database
import routes.auth as RA
from db import attendance_settings
from tests.test_helpers import BaseTestCase

PW = "Passw0rd!HrAtt1"
HEADERS = {"User-Agent": "hr-att-e2e-test"}
BKK = timezone(timedelta(hours=7))

# Minimal valid 1x1 PNG bytes
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class TestHRAttendanceE2E(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        RA._limiter.enabled = False
        app_server.app.config["TESTING"] = True
        cls.app = app_server.app

        database.admin_create_user("hr_owner", PW, role="user", email="hr_owner@example.com", display_name="HR Owner")
        cls.org_a, _ = database.create_organization("HR E2E Corp", "hr_owner")

        for u, dn in [("hr_emp1", "Somchai Emp"), ("hr_emp2", "Suda Leave"), ("hr_mgr", "Nida HR")]:
            database.admin_create_user(u, PW, role="user", email=f"{u}@example.com", display_name=dn)
            database.add_org_member(cls.org_a, u, "member", "hr_owner")

        database.apply_org_member_permissions_preset(
            cls.org_a, "hr_emp1", {"can_manage_attendance": False, "can_manage_leave": False}
        )
        database.apply_org_member_permissions_preset(
            cls.org_a, "hr_mgr", {"can_manage_attendance": True, "can_manage_leave": True}
        )

    def _login(self, username: str):
        client = self.app.test_client()
        r = client.post("/api/login", json={"username": username, "password": PW}, headers=HEADERS)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        csrf = client.get("/api/csrf-token", headers=HEADERS).get_json()["csrf_token"]
        return client, csrf

    def test_time_correction_workflow_with_attachment_and_home_sync(self):
        c_emp, csrf_emp = self._login("hr_emp1")
        hdr_emp = dict(HEADERS, **{"X-CSRF-Token": csrf_emp})

        # 1) Reject future date
        future_d = (datetime.now(BKK).date() + timedelta(days=5)).strftime("%Y-%m-%d")
        r_fut = c_emp.post("/api/attendance/corrections", json={
            "target_date": future_d, "requested_check_in": "09:00", "reason": "ล่วงหน้า"
        }, headers=hdr_emp)
        self.assertEqual(r_fut.status_code, 400)

        # 2) Submit valid correction with a PNG-disguised-as-.jpg proof photo
        past_d = (datetime.now(BKK).date() - timedelta(days=1)).strftime("%Y-%m-%d")
        r_sub = c_emp.post(
            "/api/attendance/corrections",
            data={
                "target_date": past_d,
                "requested_check_in": "08:55",
                "requested_check_out": "18:05",
                "reason": "ออกไปพบลูกค้านอกสถานที่",
                "files": (io.BytesIO(PNG_1X1), "client_visit.jpg"),
            },
            content_type="multipart/form-data",
            headers=hdr_emp,
        )
        self.assertEqual(r_sub.status_code, 201, r_sub.get_data(as_text=True))
        cid = r_sub.get_json()["id"]
        self.assertEqual(r_sub.get_json()["correction"]["attachment_count"], 1)

        # Attachment downloadable by requester & HR manager
        r_file = c_emp.get(f"/api/attendance/corrections/{cid}/files/0", headers=HEADERS)
        self.assertEqual(r_file.status_code, 200)
        self.assertEqual(r_file.mimetype, "image/png")

        # Appears in Employee's Home "คำขอของฉัน"
        r_my = c_emp.get("/api/home/my-requests", headers=HEADERS).get_json()
        self.assertTrue(any(it.get("kind") == "time_correction" and it.get("id") == cid for it in r_my["items"]))

        # Appears in HR Manager's Home "รออนุมัติ"
        c_mgr, csrf_mgr = self._login("hr_mgr")
        r_pend = c_mgr.get("/api/home/pending-approvals", headers=HEADERS).get_json()
        self.assertGreaterEqual(r_pend["correction_count"], 1)

        # Regular employee cannot decide (403)
        r_403 = c_emp.post(f"/api/attendance/corrections/{cid}/decide", json={"decision": "approve"}, headers=hdr_emp)
        self.assertEqual(r_403.status_code, 403)

        # HR manager approves -> time_attendance is updated automatically!
        r_app = c_mgr.post(
            f"/api/attendance/corrections/{cid}/decide",
            json={"decision": "approve", "note": "ตรวจสอบหลักฐานแล้ว"},
            headers=dict(HEADERS, **{"X-CSRF-Token": csrf_mgr}),
        )
        self.assertEqual(r_app.status_code, 200, r_app.get_data(as_text=True))
        att_rows = database.get_today_attendance("hr_emp1", org_id=self.org_a, date_str=past_d) or []
        cin_rec = next((r for r in att_rows if r.get("check_type") == "check_in"), None)
        cout_rec = next((r for r in att_rows if r.get("check_type") == "check_out"), None)
        self.assertIsNotNone(cin_rec)
        self.assertEqual(str(cin_rec["check_time"])[:5], "08:55")
        self.assertIsNotNone(cout_rec)
        self.assertEqual(str(cout_rec["check_time"])[:5], "18:05")

    def test_auto_attendance_reminders_skip_weekends_and_leaves_and_dedup(self):
        # Configure work_start=09:00, work_end=18:00
        clean, err = attendance_settings.validate({
            "office_lat": 13.75, "office_lng": 100.5, "radius_m": 200,
            "work_start": "09:00", "work_end": "18:00",
        })
        self.assertIsNone(err)
        attendance_settings.save_settings(self.org_a, clean, "hr_owner")

        # Saturday 2027-03-06 09:20 -> weekend skipped!
        sat = datetime(2027, 3, 6, 9, 20, tzinfo=BKK)
        res_sat = aps.run_attendance_reminders(org_id=self.org_a, now=sat)
        self.assertEqual(res_sat["reminded_in"], 0)

        # Monday 2027-03-08: hr_emp2 is on approved leave, hr_mgr clocked in, hr_emp1 forgot!
        mon_str = "2027-03-08"
        lv = database.create_leave_request("hr_emp2", "ลาพักร้อน", mon_str, mon_str, "เที่ยว", org_id=self.org_a)
        database.update_leave_status(lv, "approved", "hr_owner", "ok")
        database.record_attendance("hr_mgr", self.org_a, "check_in", status="on_time", custom_date=mon_str, custom_time="08:50:00")

        pushed = []
        def fake_push(username, title, message, flex_bubble=None, org_id=None):
            pushed.append((username, title))

        # 09:20 -> reminds hr_emp1 (and hr_owner), SKIPS hr_emp2 (on leave) & hr_mgr (already clocked in)
        res_in = aps.run_attendance_reminders(org_id=self.org_a, now=datetime(2027, 3, 8, 9, 20, tzinfo=BKK), push_fn=fake_push)
        rem_in_users = [u for u, _ in pushed]
        self.assertIn("hr_emp1", rem_in_users)
        self.assertNotIn("hr_emp2", rem_in_users)
        self.assertNotIn("hr_mgr", rem_in_users)
        self.assertGreaterEqual(res_in["reminded_in"], 1)

        # Repeat at 09:30 -> 0 duplicates!
        pushed.clear()
        res_in_dup = aps.run_attendance_reminders(org_id=self.org_a, now=datetime(2027, 3, 8, 9, 30, tzinfo=BKK), push_fn=fake_push)
        self.assertEqual(res_in_dup["reminded_in"], 0)

        # 18:20 -> reminds hr_mgr (checked in, NOT checked out), skips hr_emp1 (never checked in)
        pushed.clear()
        res_out = aps.run_attendance_reminders(org_id=self.org_a, now=datetime(2027, 3, 8, 18, 20, tzinfo=BKK), push_fn=fake_push)
        rem_out_users = [u for u, _ in pushed]
        self.assertEqual(rem_out_users, ["hr_mgr"])
        self.assertEqual(res_out["reminded_out"], 1)

    def test_monthly_payroll_report_and_exports(self):
        ym = "2027-04"
        # Seed 2 days in April 2027 (2027-04-01 Thu, 2027-04-02 Fri)
        database.record_attendance("hr_emp1", self.org_a, "check_in", status="late", custom_date="2027-04-01", custom_time="09:35:00")
        database.record_attendance("hr_emp1", self.org_a, "check_out", status="on_time", custom_date="2027-04-01", custom_time="18:35:00")
        lv = database.create_leave_request("hr_emp1", "ลาป่วย", "2027-04-02", "2027-04-02", "ป่วย", org_id=self.org_a)
        database.update_leave_status(lv, "approved", "hr_owner", "ok")

        rep = attendance_settings.build_monthly_payroll_attendance(self.org_a, ym, as_of_date=date(2027, 4, 2))
        emp1 = next(e for e in rep["employees"] if e["username"] == "hr_emp1")
        self.assertEqual(emp1["present_days"], 1)
        self.assertEqual(emp1["late_count"], 1)
        self.assertEqual(emp1["late_minutes_total"], 35)
        self.assertEqual(emp1["leave_sick_days"], 1)
        self.assertEqual(emp1["absent_days"], 0)
        self.assertAlmostEqual(emp1["work_hours_total"], 9.0, places=1)

        # HTTP API RBAC + CSV/XLSX export
        c_emp, _ = self._login("hr_emp1")
        self.assertEqual(c_emp.get(f"/api/org/attendance/payroll-report?month={ym}", headers=HEADERS).status_code, 403)

        c_mgr, _ = self._login("hr_mgr")
        r_csv = c_mgr.get(f"/api/org/attendance/payroll-export?month={ym}&format=csv", headers=HEADERS)
        self.assertEqual(r_csv.status_code, 200)
        csv_txt = r_csv.get_data(as_text=True)
        self.assertIn("Somchai Emp", csv_txt)
        self.assertIn("สายรวม (นาที)", csv_txt)

        r_xlsx = c_mgr.get(f"/api/org/attendance/payroll-export?month={ym}&format=xlsx", headers=HEADERS)
        self.assertEqual(r_xlsx.status_code, 200)
        self.assertGreater(len(r_xlsx.data), 100)


if __name__ == "__main__":
    unittest.main()
