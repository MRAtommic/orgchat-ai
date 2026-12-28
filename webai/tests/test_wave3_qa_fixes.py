# -*- coding: utf-8 -*-
"""Regression tests for Wave 3 Chrome QA Remediation Plan (W3-1 to W3-9)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WEBAI = Path(__file__).resolve().parent.parent


def test_wave3_qa_fixes():
    script = r"""
import os, sys, sqlite3
from pathlib import Path

WEBAI = Path(os.environ["WEBAI_DIR"])
sys.path.insert(0, str(WEBAI))

import database
import db.org_features as org_features
import app_server

def check(name, cond, detail=""):
    if not cond:
        print(f"FAIL {name}: {detail}")
        raise SystemExit(1)
    print(f"PASS {name}")

# Seed an owner with user_profiles.department='General' and create an org
database.signup_create_user_and_org("w3_owner", "Pass12345!", "W3 Owner", "W3 Init Org")
org_id, _ = database.create_organization("W3 Test Co", "w3_owner")

# W3-6: create_organization sets oms.department='ผู้บริหาร' AND creates org department row
depts = database.get_org_departments(org_id)
dept_names = [d["name"] for d in depts]
check("W3-6a create_organization seeds ผู้บริหาร department", "ผู้บริหาร" in dept_names, str(dept_names))
exec_dept = next(d for d in depts if d["name"] == "ผู้บริหาร")
check("W3-6b get_org_departments counts owner from oms.department", exec_dept["member_count"] == 1, str(exec_dept))

# Also verify discovery when organization_departments is empty
conn = database._get_conn()
conn.execute("DELETE FROM organization_departments WHERE organization_id = ?", (org_id,))
conn.commit()
conn.close()
depts2 = database.get_org_departments(org_id)
check("W3-6c empty dept discovery prefers oms.department over General",
      [d["name"] for d in depts2] == ["ผู้บริหาร"] and depts2[0]["member_count"] == 1,
      str(depts2))

# Verify org_features.get_user_department prefers org_member_settings when org_id passed
check("W3-6d get_user_department with org_id returns ผู้บริหาร",
      org_features.get_user_department("w3_owner", org_id=org_id) == "ผู้บริหาร",
      org_features.get_user_department("w3_owner", org_id=org_id))

# Verify department_usage groups by org_member_settings.department
conn = database._get_conn()
conn.execute(
    "INSERT INTO messages (username, role, text, organization_id, timestamp) VALUES (?, 'user', ?, ?, datetime('now'))",
    ("w3_owner", "ทดสอบสรุปยอดขายประจำเดือน", org_id),
)
conn.commit()
conn.close()
usage = org_features.department_usage(org_id, days=30)
usage_depts = [d["department"] for d in usage["departments"]]
check("W3-6e department_usage groups by oms.department", usage_depts == ["ผู้บริหาร"], str(usage_depts))

# Verify superadmin_get_all_users returns ผู้บริหาร and deduplicates orgs cleanly
users = database.superadmin_get_all_users()
u_owner = next((u for u in users if u["username"] == "w3_owner"), None)
check("W3-6f superadmin_get_all_users returns ผู้บริหาร",
      u_owner is not None and u_owner["department"] == "ผู้บริหาร",
      str(u_owner))
org_ids = [o["id"] for o in u_owner["orgs"]]
check("W3-6g superadmin_get_all_users orgs has no duplicates",
      len(org_ids) == len(set(org_ids)) and org_id in org_ids,
      str(u_owner["orgs"]))

# W3-1: list_org_categories includes authorized_count for restricted categories
conn = database._get_conn()
cur = conn.execute(
    "INSERT INTO kb_categories (name, description, created_by, visibility, access_level, organization_id) VALUES (?, '', 'w3_owner', 'restricted', 'public', ?)",
    ("W3 Secret", org_id),
)
cat_restricted = cur.lastrowid
cur2 = conn.execute(
    "INSERT INTO kb_categories (name, description, created_by, visibility, access_level, organization_id) VALUES (?, '', 'w3_owner', 'public', 'public', ?)",
    ("W3 Public", org_id),
)
cat_public = cur2.lastrowid
conn.execute("INSERT INTO user_category_access (category_id, username) VALUES (?, 'alice')", (cat_restricted,))
conn.execute("INSERT INTO user_category_access (category_id, username) VALUES (?, 'ALICE')", (cat_restricted,))
conn.execute("INSERT INTO user_category_access (category_id, username) VALUES (?, 'bob')", (cat_restricted,))
conn.commit()
conn.close()
cats = org_features.list_org_categories(org_id)
c_res = next(c for c in cats if c["id"] == cat_restricted)
c_pub = next(c for c in cats if c["id"] == cat_public)
check("W3-1a list_org_categories counts distinct users case-insensitively",
      c_res["visibility"] == "restricted" and c_res["authorized_count"] == 2 and c_pub["authorized_count"] == 0,
      f"res={c_res} pub={c_pub}")

# W3-8: /api/superadmin/system/health returns fallback info even without psutil
database.admin_update_user("w3_owner", role="superadmin")
client = app_server.app.test_client()
with client.session_transaction() as sess:
    sess["user"] = "w3_owner"
    sess["role"] = "superadmin"
    sess["organization_id"] = org_id
r_health = client.get("/api/superadmin/system/health")
d_health = r_health.get_json()
check("W3-8a /api/superadmin/system/health returns python/platform/disk/db_size_mb",
      r_health.status_code == 200 and d_health.get("ok") and d_health.get("python_version") and d_health.get("platform") and d_health.get("disk_pct") is not None and d_health.get("db_size_mb") is not None,
      str(d_health))

# Static / source checks for frontend & scheduler fixes
idx = (WEBAI / "templates" / "index.html").read_text(encoding="utf-8")
sa = (WEBAI / "templates" / "superadmin.html").read_text(encoding="utf-8")
chat_js = (WEBAI / "static" / "js" / "chat.js").read_text(encoding="utf-8")
org_js = (WEBAI / "static" / "js" / "org.js").read_text(encoding="utf-8")
org_co = (WEBAI / "static" / "js" / "org_company.js").read_text(encoding="utf-8")
page_css = (WEBAI / "static" / "css" / "page.css").read_text(encoding="utf-8")
app_py = (WEBAI / "app_server.py").read_text(encoding="utf-8")

check("W3-1b org_company.js shows user-restricted lock badge",
      "เฉพาะคนที่เลือก" in org_co and "authorized_count" in org_co and "folder-lock" in org_co)
check("W3-2 superadmin.html separates SuperAdmin role count",
      "label:'SuperAdmin'" in sa and "toLowerCase()==='superadmin'" in sa)
check("W3-3 chat.js guards fetchUserStatusMap before login",
      "if (!state.user && !window._userAuthed) return;" in chat_js)
check("W3-4 index.html removed mobile-drag-drop ORB CDN",
      "mobile-drag-drop" not in idx and "MobileDragDrop" not in idx)
check("W3-5 chat.js resets hash on logout and syncs #messages",
      "window.location.href = '/';" in chat_js and "#messages" in chat_js and "view === 'messages'" in chat_js)
check("W3-7 superadmin.html selectDbTable toggles active class without re-fetching",
      "data-table=" in sa and "btn.dataset.table === tableName" in sa)
check("W3-8b app_server.py names weather_update scheduler job",
      "id='weather_update'" in app_py and "name='อัปเดตสภาพอากาศ'" in app_py)
check("W3-8c superadmin.html escapes scheduler job label",
      "_JOB_LABELS" in sa and "escHtml(label)" in sa)
check("W3-9a chat.js greeting has space after คุณ",
      "คุณ ${state.displayName" in chat_js)
check("W3-9b chat.js sets title on sidebarOrgName",
      "sbNameEl.title = label" in chat_js)
check("W3-9c org.js invite tabs stay on single line",
      "flex-wrap:nowrap;overflow-x:auto" in org_js)
check("W3-9d page.css has textarea helper spacing and mobile head padding-top",
      "textarea.ui-input + small" in page_css and "padding-top: calc(16px + env(safe-area-inset-top))" in page_css)
"""
    with tempfile.TemporaryDirectory(prefix="orgchat_tests_w3_") as tmp:
        env = os.environ.copy()
        env["WEBAI_DIR"] = str(WEBAI)
        env["DB_PATH"] = os.path.join(tmp, "orgchat_tests_w3.db")
        env["DATA_DIR"] = tmp
        env["ORGCHAT_SKIP_BG"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        res = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(WEBAI),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
