# -*- coding: utf-8 -*-
"""
OrgChat AI — Isolated Playwright E2E Flow Runner (Windows/Cross-Platform)

Runs the full Playwright E2E flow suite against a completely isolated temporary
test instance (never touching your real webai/chat_history.db or webai/.env),
or runs against a custom target URL when --url is provided.

Usage:
    python run_playwright_flow.py
    python run_playwright_flow.py --headed --slowmo 200
    python run_playwright_flow.py --smoke --url https://openchat.sbs
"""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

FLOW_DIR = Path(__file__).resolve().parent
ROOT_DIR = FLOW_DIR.parent
WEBAI_DIR = ROOT_DIR / "webai"
MJS_PATH = FLOW_DIR / "e2e_flow.mjs"


def get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def find_python() -> str:
    venv_py = WEBAI_DIR / ".venv" / "Scripts" / "python.exe"
    if venv_py.exists():
        return str(venv_py)
    return sys.executable


def prepare_isolated_app(tmp_dir: Path, port: int) -> tuple[Path, Path]:
    app_dir = tmp_dir / "app"
    data_dir = tmp_dir / "data"
    app_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    # Copy app code without .env or real DB so live keys & data are never touched
    for item in WEBAI_DIR.iterdir():
        if item.is_file() and item.suffix == ".py":
            shutil.copy2(item, app_dir / item.name)
    for sub in ("db", "routes", "tasks", "config", "templates", "static"):
        src = WEBAI_DIR / sub
        if src.exists():
            shutil.copytree(
                src,
                app_dir / sub,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "uploads"),
            )

    db_path = tmp_dir / "test.db"
    env = dict(os.environ)
    env["DB_PATH"] = str(db_path)
    env["DATA_DIR"] = str(data_dir)
    env["VECTOR_BACKEND"] = "python"
    env["SKIP_SYNC"] = "1"
    env["RATELIMIT_ENABLED"] = "false"
    env["TEST_PORT"] = str(port)
    env["PORT"] = str(port)
    env["FLASK_SECRET_KEY"] = "playwright-isolated-secret"
    env["SUPERADMIN_USERS"] = "somchai"
    env["PYTHONUTF8"] = "1"
    for k in ("GEMINI_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY", "REDIS_URL", "STRIPE_SECRET_KEY"):
        env.pop(k, None)

    py_exe = find_python()
    seed_code = """
import sys, datetime as dt
sys.path.insert(0, '.')
import database as d
d.init_db()
users = [
    ("somchai", "สมชาย ใจดี", "admin"),
    ("nok", "นก พงษ์ไพร", "user"),
    ("ploy", "พลอย ศรีสุข", "user"),
    ("bank", "แบงค์ วัฒนา", "user"),
]
for u, n, r in users:
    d.admin_create_user(u, "Passw0rd!123", role=r, email=f"{u}@example.com", display_name=n)
oid, _ = d.create_organization("บริษัท ตัวอย่าง จำกัด", "somchai")
for u, _, _ in users[1:]:
    d.add_org_member(oid, u, "member", "somchai")
from db.connection import _get_conn
c = _get_conn()
c.execute("UPDATE organizations SET plan='business' WHERE id=?", (oid,))
c.commit()
c.close()
d.create_room("ทีมการตลาด", "somchai", [u[0] for u in users], org_id=oid)
d.add_post("ยินดีต้อนรับสู่ระบบ OrgChat AI ครับ", "somchai", org_id=oid)
today = dt.date.today()
d.add_schedule("somchai", "ประชุมทีมประจำสัปดาห์", str(today), category="Meeting", start_time="10:00", is_public=1, org_id=oid)
d.add_category("นโยบายบริษัท", created_by="somchai", org_id=oid)
print("Seeded isolated DB OK, org_id=", oid)
"""
    res = subprocess.run([py_exe, "-c", seed_code], cwd=str(app_dir), env=env, capture_output=True, text=True, encoding="utf-8")
    if res.returncode != 0:
        raise RuntimeError(f"Seed failed:\n{res.stdout}\n{res.stderr}")

    log_path = tmp_dir / "test_server.log"
    log_f = open(log_path, "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        [py_exe, "-u", "app_server.py"],
        cwd=str(app_dir),
        env=env,
        stdout=log_f,
        stderr=subprocess.STDOUT,
    )

    base_url = f"http://127.0.0.1:{port}"
    for _ in range(60):
        if proc.poll() is not None:
            log_f.close()
            raise RuntimeError(f"Test server exited early:\n{log_path.read_text(encoding='utf-8', errors='replace')}")
        try:
            with urllib.request.urlopen(f"{base_url}/login", timeout=2) as r:
                if r.status == 200:
                    print(f"[+] Isolated test server ready at {base_url}")
                    return proc, log_f
        except Exception:
            time.sleep(0.5)

    proc.terminate()
    log_f.close()
    raise RuntimeError(f"Timed out waiting for isolated test server on {base_url}")


def main():
    parser = argparse.ArgumentParser(description="Run OrgChat AI Playwright E2E Flow")
    parser.add_argument("--url", help="Target URL (if omitted, starts an isolated test server)")
    parser.add_argument("--user", default="somchai", help="Login username (default: somchai)")
    parser.add_argument("--pass", dest="password", default="Passw0rd!123", help="Login password")
    parser.add_argument("--headed", action="store_true", help="Show browser window while running")
    parser.add_argument("--slowmo", type=int, default=0, help="Slow motion delay in ms")
    parser.add_argument("--smoke", action="store_true", help="Run public/login smoke check only")
    args = parser.parse_args()

    tmp_dir = None
    proc = None
    log_f = None
    try:
        if args.url:
            target_url = args.url.rstrip("/")
        else:
            port = get_free_port()
            tmp_dir = Path(tempfile.mkdtemp(prefix="orgchat_pw_flow_"))
            print(f"[*] Starting isolated OrgChat test server in {tmp_dir} (port {port})...")
            proc, log_f = prepare_isolated_app(tmp_dir, port)
            target_url = f"http://127.0.0.1:{port}"

        cmd = ["node", str(MJS_PATH), "--url", target_url, "--user", args.user, "--pass", args.password]
        if args.headed:
            cmd.append("--headed")
        if args.slowmo > 0:
            cmd.extend(["--slowmo", str(args.slowmo)])
        if args.smoke:
            cmd.append("--smoke")

        print(f"[*] Executing Playwright flow: {' '.join(cmd)}")
        res = subprocess.run(cmd, cwd=str(FLOW_DIR), timeout=180)
        sys.exit(res.returncode)
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
        if log_f is not None:
            try:
                log_f.close()
            except Exception:
                pass
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
