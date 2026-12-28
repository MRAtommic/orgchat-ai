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
