# -*- coding: utf-8 -*-
"""
OrgChat AI — HR Documents Database Helpers (Salary Certificates)
All queries are strictly scoped by org_id for multi-tenant isolation.
"""
from datetime import datetime
from .connection import _get_conn


def _row_to_dict(cur, row):
    if not row:
        return None
    if isinstance(row, dict):
        return row
    cols = [c[0] for c in (cur.description or [])]
    if cols:
        return dict(zip(cols, row))
    return dict(row)


def salary_cert_next_no(org_id: int, year: int | None = None) -> str:
    """Generate the next sequential document number SC-YYYY-XXXX scoped per organization."""
    if not year:
        year = datetime.now().year
    prefix = f"SC-{year}-"
    conn = _get_conn()
    try:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT doc_no FROM salary_certificates WHERE org_id = ? AND doc_no LIKE ? ORDER BY id DESC",
            (int(org_id), f"{prefix}%"),
        ).fetchall()
        max_seq = 0
        for r in rows:
            doc_no = r[0] if isinstance(r, tuple) else r["doc_no"]
            if doc_no and doc_no.startswith(prefix):
                tail = doc_no[len(prefix):]
                try:
                    seq = int(tail)
                    if seq > max_seq:
                        max_seq = seq
                except ValueError:
                    pass
        return f"{prefix}{max_seq + 1:04d}"
    finally:
        conn.close()


def salary_cert_create(org_id: int, data: dict) -> dict:
    """Insert a new salary certificate record for the organization."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    doc_no = (data.get("doc_no") or "").strip() or salary_cert_next_no(org_id)
    base_salary = max(0.0, float(data.get("base_salary") or 0))
    allowance_position = max(0.0, float(data.get("allowance_position") or 0))
    allowance_other = max(0.0, float(data.get("allowance_other") or 0))
    total_income = round(base_salary + allowance_position + allowance_other, 2)

    conn = _get_conn()
    try:
        cur = conn.cursor()
        # Avoid duplicate doc_no within the same org
        existing = cur.execute(
            "SELECT id FROM salary_certificates WHERE org_id = ? AND doc_no = ?",
            (int(org_id), doc_no),
        ).fetchone()
        if existing:
            doc_no = salary_cert_next_no(org_id)

        # Ensure purpose_custom column exists for custom salary cert purposes
        cols = [r[1] for r in cur.execute("PRAGMA table_info(salary_certificates)").fetchall()]
        if "purpose_custom" not in cols:
            try:
                cur.execute("ALTER TABLE salary_certificates ADD COLUMN purpose_custom TEXT DEFAULT ''")
            except Exception:
                pass

        cur.execute(
            """
            INSERT INTO salary_certificates (
                org_id, doc_no, lang, issue_date,
                employee_username, employee_prefix, employee_name,
                id_card_or_passport, nationality, position, department,
                employment_type, start_date,
                base_salary, allowance_position, allowance_other, allowance_other_label, total_income,
                addressee, purpose, purpose_custom, visa_leave_start, visa_leave_end, visa_return_date,
                signatory_name, signatory_position, hr_phone, sign_mode,
                drive_file_link, issued_by, created_at
            ) VALUES (
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?
            )
            """,
            (
                int(org_id),
                doc_no,
                "en" if (data.get("lang") or "th").lower() == "en" else "th",
                (data.get("issue_date") or datetime.now().strftime("%Y-%m-%d")).strip(),
                (data.get("employee_username") or "").strip(),
                (data.get("employee_prefix") or "").strip(),
                (data.get("employee_name") or "").strip(),
                (data.get("id_card_or_passport") or "").strip(),
                (data.get("nationality") or "").strip(),
                (data.get("position") or "").strip(),
                (data.get("department") or "").strip(),
                (data.get("employment_type") or "full_time").strip(),
                (data.get("start_date") or "").strip(),
                base_salary,
                allowance_position,
                allowance_other,
                (data.get("allowance_other_label") or "").strip(),
                total_income,
                (data.get("addressee") or "").strip(),
                (data.get("purpose") or "bank_loan").strip(),
                (data.get("purpose_custom") or "").strip(),
                (data.get("visa_leave_start") or "").strip(),
                (data.get("visa_leave_end") or "").strip(),
                (data.get("visa_return_date") or "").strip(),
                (data.get("signatory_name") or "").strip(),
                (data.get("signatory_position") or "").strip(),
                (data.get("hr_phone") or "").strip(),
                "digital" if (data.get("sign_mode") or "wet").lower() == "digital" else "wet",
                (data.get("drive_file_link") or "").strip(),
                (data.get("issued_by") or "").strip(),
                now_str,
            ),
        )
        cert_id = cur.lastrowid
        conn.commit()
        row = cur.execute(
            "SELECT * FROM salary_certificates WHERE id = ? AND org_id = ?",
            (cert_id, int(org_id)),
        ).fetchone()
        return _row_to_dict(cur, row)
    finally:
        conn.close()


def salary_cert_list(org_id: int, limit: int = 100) -> list[dict]:
    """List salary certificates strictly scoped to the given organization."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT * FROM salary_certificates WHERE org_id = ? ORDER BY id DESC LIMIT ?",
            (int(org_id), max(1, min(int(limit or 100), 500))),
        ).fetchall()
        return [_row_to_dict(cur, r) for r in rows]
    finally:
        conn.close()


def salary_cert_get(cert_id: int, org_id: int) -> dict | None:
    """Get a single salary certificate strictly scoped to the given organization."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT * FROM salary_certificates WHERE id = ? AND org_id = ?",
            (int(cert_id), int(org_id)),
        ).fetchone()
        return _row_to_dict(cur, row)
    finally:
        conn.close()


def salary_cert_update_drive_link(cert_id: int, org_id: int, drive_file_link: str) -> bool:
    """Update the Google Drive link for a salary certificate in this organization."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE salary_certificates SET drive_file_link = ? WHERE id = ? AND org_id = ?",
            ((drive_file_link or "").strip(), int(cert_id), int(org_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def salary_cert_delete(cert_id: int, org_id: int) -> bool:
    """Delete a salary certificate strictly scoped to the given organization."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM salary_certificates WHERE id = ? AND org_id = ?",
            (int(cert_id), int(org_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def salary_cert_list_for_user(org_id: int, username: str, limit: int = 50) -> list[dict]:
    """List ONLY salary certificates issued to this specific user inside this organization."""
    if not org_id or not username:
        return []
    conn = _get_conn()
    try:
        cur = conn.cursor()
        rows = cur.execute(
            """SELECT * FROM salary_certificates
               WHERE org_id = ? AND LOWER(TRIM(COALESCE(employee_username, ''))) = LOWER(TRIM(?))
               ORDER BY id DESC LIMIT ?""",
            (int(org_id), str(username), max(1, min(int(limit or 50), 200))),
        ).fetchall()
        return [_row_to_dict(cur, r) for r in rows]
    finally:
        conn.close()


def _ensure_sc_requests_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS salary_cert_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            lang TEXT DEFAULT 'th',
            purpose TEXT DEFAULT 'bank_loan',
            purpose_custom TEXT DEFAULT '',
            addressee TEXT DEFAULT '',
            note TEXT DEFAULT '',
            status TEXT DEFAULT 'pending',
            issued_cert_id INTEGER,
            decided_by TEXT DEFAULT '',
            decided_note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            decided_at TEXT DEFAULT ''
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sc_req_org_status ON salary_cert_requests(org_id, status, id DESC)"
    )


def salary_cert_request_create(org_id: int, username: str, data: dict) -> dict:
    """Create a new employee salary certificate request scoped to (org_id, username)."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lang = "en" if str(data.get("lang") or "th").strip().lower() == "en" else "th"
    purpose = str(data.get("purpose") or "bank_loan").strip()[:40]
    if purpose not in ("bank_loan", "visa", "general", "custom"):
        purpose = "general"
    purpose_custom = str(data.get("purpose_custom") or "").strip()[:200]
    addressee = str(data.get("addressee") or "").strip()[:200]
    note = str(data.get("note") or "").strip()[:500]

    conn = _get_conn()
    try:
        _ensure_sc_requests_table(conn)
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO salary_cert_requests
               (org_id, username, lang, purpose, purpose_custom, addressee, note, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
            (int(org_id), str(username).strip(), lang, purpose, purpose_custom, addressee, note, now_str),
        )
        rid = cur.lastrowid
        conn.commit()
        row = cur.execute(
            "SELECT * FROM salary_cert_requests WHERE id = ? AND org_id = ?",
            (rid, int(org_id)),
        ).fetchone()
        return _row_to_dict(cur, row)
    finally:
        conn.close()


def salary_cert_request_list(
    org_id: int,
    username: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[dict]:
    """List salary certificate requests scoped strictly by org_id (and optional username/status)."""
    conn = _get_conn()
    try:
        _ensure_sc_requests_table(conn)
        cur = conn.cursor()
        where = ["org_id = ?"]
        params: list = [int(org_id)]
        if username:
            where.append("LOWER(username) = LOWER(?)")
            params.append(str(username).strip())
        if status:
            where.append("LOWER(status) = LOWER(?)")
            params.append(str(status).strip())
        params.append(max(1, min(int(limit or 100), 300)))
        rows = cur.execute(
            f"SELECT * FROM salary_cert_requests WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [_row_to_dict(cur, r) for r in rows]
    finally:
        conn.close()


def salary_cert_request_get(req_id: int, org_id: int) -> dict | None:
    conn = _get_conn()
    try:
        _ensure_sc_requests_table(conn)
        cur = conn.cursor()
        row = cur.execute(
            "SELECT * FROM salary_cert_requests WHERE id = ? AND org_id = ?",
            (int(req_id), int(org_id)),
        ).fetchone()
        return _row_to_dict(cur, row)
    finally:
        conn.close()


def salary_cert_request_decide(
    req_id: int,
    org_id: int,
    status: str,
    decided_by: str,
    note: str = "",
    issued_cert_id: int | None = None,
) -> bool:
    """Atomically transition a pending salary certificate request to 'issued' or 'rejected'."""
    if status not in ("issued", "rejected"):
        return False
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = _get_conn()
    try:
        _ensure_sc_requests_table(conn)
        cur = conn.cursor()
        cur.execute(
            """UPDATE salary_cert_requests
               SET status = ?, decided_by = ?, decided_note = ?, issued_cert_id = ?, decided_at = ?
               WHERE id = ? AND org_id = ? AND status = 'pending'""",
            (
                status,
                str(decided_by or "").strip(),
                str(note or "").strip()[:300],
                int(issued_cert_id) if issued_cert_id else None,
                now_str,
                int(req_id),
                int(org_id),
            ),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
