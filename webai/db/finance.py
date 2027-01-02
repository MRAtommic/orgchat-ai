import sqlite3
import json
import os
import re
import random
import time
import threading
import logging
import secrets
import uuid
import hmac
import hashlib
from pathlib import Path
from datetime import datetime, date, timedelta
from functools import wraps

from .connection import *
from .connection import (
    _get_conn, _get_pg_pool, _pg_pool, _pg_pool_initialized, _pg_pool_lock,
    _db_url, _dt, _dt_mod, _j, _json, _re, _t_mod, _time_mod
)


def _ensure_drive_logs_filing_columns(conn):
    """Idempotently ensure extended filing/OCR tracking columns exist on drive_logs."""
    for ddl in (
        "ALTER TABLE drive_logs ADD COLUMN doc_uid TEXT",
        "ALTER TABLE drive_logs ADD COLUMN drive_file_id TEXT",
        "ALTER TABLE drive_logs ADD COLUMN folder_id TEXT",
        "ALTER TABLE drive_logs ADD COLUMN folder_name TEXT",
        "ALTER TABLE drive_logs ADD COLUMN sheet_name TEXT",
        "ALTER TABLE drive_logs ADD COLUMN file_sha256 TEXT",
        "ALTER TABLE drive_logs ADD COLUMN ai_confidence REAL",
        "ALTER TABLE drive_logs ADD COLUMN ai_reason TEXT",
    ):
        try:
            conn.execute(ddl)
        except Exception:
            pass


def add_drive_log(
    filename,
    category=None,
    amount=None,
    doc_date=None,
    summary=None,
    file_link=None,
    user_id=None,
    org_id=1,
    sync_status="synced",
    local_filepath=None,
    doc_uid=None,
    drive_file_id=None,
    folder_id=None,
    folder_name=None,
    sheet_name=None,
    file_sha256=None,
    ai_confidence=None,
    ai_reason=None,
):
    """Log a file upload/analysis event to the database with connection safety."""
    try:
        with _get_conn() as conn:
            _ensure_drive_logs_filing_columns(conn)
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO drive_logs (
                    filename, category, amount, doc_date, summary, file_link, user_id,
                    org_id, sync_status, local_filepath,
                    doc_uid, drive_file_id, folder_id, folder_name, sheet_name,
                    file_sha256, ai_confidence, ai_reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                filename, category, amount, doc_date, summary, file_link, user_id,
                org_id or 1, sync_status, local_filepath,
                doc_uid, drive_file_id, folder_id, folder_name, sheet_name,
                file_sha256, ai_confidence, ai_reason,
            ))
            log_id = cursor.lastrowid
            return log_id
    except Exception as e:
        print(f"❌ Error adding drive log: {e}")
        return None


def get_drive_log_by_uid(doc_uid: str, org_id: int | None = None) -> dict | None:
    """Lookup a drive_logs entry by its immutable doc_uid (scoped to org_id if provided)."""
    if not doc_uid:
        return None
    try:
        with _get_conn() as conn:
            _ensure_drive_logs_filing_columns(conn)
            cursor = conn.cursor()
            if org_id is not None:
                cursor.execute(
                    "SELECT * FROM drive_logs WHERE doc_uid = ? AND org_id = ? ORDER BY id DESC LIMIT 1",
                    (doc_uid, org_id),
                )
            else:
                cursor.execute(
                    "SELECT * FROM drive_logs WHERE doc_uid = ? ORDER BY id DESC LIMIT 1",
                    (doc_uid,),
                )
            row = cursor.fetchone()
            if not row:
                return None
            cols = [c[0] for c in cursor.description]
            return dict(zip(cols, row))
    except Exception as e:
        print(f"❌ Error fetching drive log by uid: {e}")
        return None


def find_drive_log_by_sha256(org_id: int, file_sha256: str) -> dict | None:
    """Find an already-synced upload in the same org with the exact same SHA-256 content hash."""
    if not file_sha256:
        return None
    try:
        with _get_conn() as conn:
            _ensure_drive_logs_filing_columns(conn)
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT * FROM drive_logs
                WHERE org_id = ? AND file_sha256 = ? AND (sync_status IS NULL OR sync_status = 'synced')
                ORDER BY id DESC LIMIT 1
                """,
                (org_id or 1, file_sha256),
            )
            row = cursor.fetchone()
            if not row:
                return None
            cols = [c[0] for c in cursor.description]
            return dict(zip(cols, row))
    except Exception as e:
        print(f"❌ Error searching drive log by sha256: {e}")
        return None


def update_drive_log_filing(
    doc_uid: str,
    category: str,
    folder_id: str | None = None,
    folder_name: str | None = None,
    sheet_name: str | None = None,
    org_id: int | None = None,
) -> bool:
    """Update category/folder/sheet metadata on drive_logs after user re-files a document."""
    if not doc_uid:
        return False
    try:
        with _get_conn() as conn:
            _ensure_drive_logs_filing_columns(conn)
            cursor = conn.cursor()
            if org_id is not None:
                cursor.execute(
                    """
                    UPDATE drive_logs
                    SET category = ?,
                        folder_id = COALESCE(?, folder_id),
                        folder_name = COALESCE(?, folder_name),
                        sheet_name = COALESCE(?, sheet_name)
                    WHERE doc_uid = ? AND org_id = ?
                    """,
                    (category, folder_id, folder_name, sheet_name, doc_uid, org_id),
                )
            else:
                cursor.execute(
                    """
                    UPDATE drive_logs
                    SET category = ?,
                        folder_id = COALESCE(?, folder_id),
                        folder_name = COALESCE(?, folder_name),
                        sheet_name = COALESCE(?, sheet_name)
                    WHERE doc_uid = ?
                    """,
                    (category, folder_id, folder_name, sheet_name, doc_uid),
                )
            return cursor.rowcount > 0
    except Exception as e:
        print(f"❌ Error updating drive log filing: {e}")
        return False

def add_offline_upload(org_id=1, username=None, user_id=None, original_filename="", local_filepath="",
                       mimetype=None, folder_id=None, folder_name=None, analysis=None,
                       extracted_data=None, verification_status="-", line_sender_name=None):
    """Register an offline or local receipt upload for subsequent cloud sync."""
    try:
        import json
        analysis_json = json.dumps(analysis, ensure_ascii=False) if analysis else None
        extracted_data_json = json.dumps(extracted_data, ensure_ascii=False) if extracted_data else None
        with _get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO offline_upload_queue (
                    org_id, username, user_id, original_filename, local_filepath,
                    mimetype, folder_id, folder_name, analysis_json, extracted_data_json,
                    verification_status, line_sender_name, sync_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
            """, (
                org_id or 1, username, user_id, original_filename, local_filepath,
                mimetype, folder_id, folder_name, analysis_json, extracted_data_json,
                verification_status, line_sender_name
            ))
            return cursor.lastrowid
    except Exception as e:
        print(f"❌ Error adding offline upload queue item: {e}")
        return None

def get_pending_offline_uploads(limit=20):
    """Retrieve pending offline uploads that need syncing to Google Drive/Sheets."""
    try:
        import json
        with _get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM offline_upload_queue
                WHERE sync_status = 'pending' OR (sync_status = 'failed' AND retry_count < 10)
                ORDER BY id ASC LIMIT ?
            """, (limit,))
            columns = [col[0] for col in cursor.description]
            rows = cursor.fetchall()
            items = []
            for row in rows:
                d = dict(zip(columns, row))
                if d.get("analysis_json"):
                    try: d["analysis"] = json.loads(d["analysis_json"])
                    except (ValueError, TypeError): d["analysis"] = None
                else:
                    d["analysis"] = None
                if d.get("extracted_data_json"):
                    try: d["extracted_data"] = json.loads(d["extracted_data_json"])
                    except (ValueError, TypeError): d["extracted_data"] = None
                else:
                    d["extracted_data"] = None
                items.append(d)
            return items
    except Exception as e:
        print(f"❌ Error retrieving pending offline uploads: {e}")
        return []

def update_offline_upload_status(upload_id: int, sync_status: str, drive_link: str = None, sheets_row: int = None, error_message: str = None):
    """Update sync status of an item in the offline upload queue, and update drive_logs if synced."""
    try:
        with _get_conn() as conn:
            cursor = conn.cursor()
            if sync_status == 'synced':
                cursor.execute("""
                    UPDATE offline_upload_queue
                    SET sync_status = ?, drive_link = COALESCE(?, drive_link),
                        sheets_row = COALESCE(?, sheets_row), error_message = NULL,
                        synced_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (sync_status, drive_link, sheets_row, upload_id))
                if drive_link:
                    cursor.execute("""
                        SELECT local_filepath FROM offline_upload_queue WHERE id = ?
                    """, (upload_id,))
                    lfp_row = cursor.fetchone()
                    if lfp_row and lfp_row[0]:
                        cursor.execute("""
                            UPDATE drive_logs
                            SET file_link = ?, sync_status = 'synced'
                            WHERE local_filepath = ?
                        """, (drive_link, lfp_row[0]))
            elif sync_status == 'failed':
                cursor.execute("""
                    UPDATE offline_upload_queue
                    SET sync_status = ?, error_message = ?, retry_count = retry_count + 1
                    WHERE id = ?
                """, (sync_status, str(error_message)[:500] if error_message else None, upload_id))
            else:
                cursor.execute("""
                    UPDATE offline_upload_queue
                    SET sync_status = ?
                    WHERE id = ?
                """, (sync_status, upload_id))
            return True
    except Exception as e:
        print(f"❌ Error updating offline upload status: {e}")
        return False

def get_offline_queue_stats(org_id=None):
    """Get counts of pending, synced, and failed items in offline upload queue."""
    try:
        with _get_conn() as conn:
            cursor = conn.cursor()
            if org_id is not None:
                cursor.execute("""
                    SELECT sync_status, COUNT(*) FROM offline_upload_queue
                    WHERE org_id = ? GROUP BY sync_status
                """, (org_id,))
            else:
                cursor.execute("SELECT sync_status, COUNT(*) FROM offline_upload_queue GROUP BY sync_status")
            rows = cursor.fetchall()
            counts = {"pending": 0, "synced": 0, "failed": 0, "total": 0}
            for status, cnt in rows:
                if status in counts:
                    counts[status] = cnt
                counts["total"] += cnt
            return counts
    except Exception as e:
        print(f"❌ Error getting offline queue stats: {e}")
        return {"pending": 0, "synced": 0, "failed": 0, "total": 0}


def optimize_and_checkpoint_db():
    """Performs WAL checkpoint (TRUNCATE), PRAGMA optimize, and incremental vacuum to maintain SQLite health."""
    try:
        with _get_conn() as conn:
            # Commit pending WAL frames back to main database file and truncate WAL to 0 bytes
            res = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            res_row = res.fetchone() if res else None
            # Analyze query planner stats
            conn.execute("PRAGMA optimize")
            # Free unused pages
            try:
                conn.execute("PRAGMA incremental_vacuum(500)")
            except Exception:
                pass
            import logging
            logger = logging.getLogger("database")
            logger.info(f"🧹 [DB Maintenance] SQLite WAL Checkpoint (TRUNCATE) & Optimize completed. Status: {res_row}")
            return {"ok": True, "wal_checkpoint": list(res_row) if res_row else None}
    except Exception as e:
        import logging
        logger = logging.getLogger("database")
        logger.warning(f"⚠️ [DB Maintenance] Optimization error: {e}")
        return {"ok": False, "error": str(e)}


def get_drive_logs(limit=50, offset=0, user_id=None, org_id=None):
    """Retrieve recent drive logs filtered by org."""
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        where_clauses = []
        params = []
        if org_id is not None:
            where_clauses.append("org_id = ?")
            params.append(org_id)
        if user_id:
            where_clauses.append("user_id = ?")
            params.append(user_id)
        query = "SELECT * FROM drive_logs"
        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)
        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        cursor.execute(query, params)
        columns = [col[0] for col in cursor.description]
        rows = cursor.fetchall()
        conn.close()
        return [dict(zip(columns, row)) for row in rows]
    except Exception as e:
        print(f"❌ Error fetching drive logs: {e}")
        return []

def search_drive_logs(search_query: str, limit: int = 20, org_id: int | None = None) -> list[dict]:
    """Search drive logs by filename, summary, or category, optionally scoped to an org."""
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        like_query = f"%{search_query}%"
        if org_id is not None:
            query = """
                SELECT * FROM drive_logs 
                WHERE org_id = ? AND (filename LIKE ? OR summary LIKE ? OR category LIKE ?)
                ORDER BY created_at DESC LIMIT ?
            """
            cursor.execute(query, (org_id, like_query, like_query, like_query, limit))
        else:
            query = """
                SELECT * FROM drive_logs 
                WHERE filename LIKE ? OR summary LIKE ? OR category LIKE ?
                ORDER BY created_at DESC LIMIT ?
            """
            cursor.execute(query, (like_query, like_query, like_query, limit))
        columns = [col[0] for col in cursor.description]
        rows = cursor.fetchall()
        conn.close()
        return [dict(zip(columns, row)) for row in rows]
    except Exception as e:
        logger.error(f"Error searching drive logs: {e}")
        return []

def get_drive_stats(org_id=None):
    """Get statistics for the dashboard, scoped to a specific org."""
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        where = "WHERE org_id = ?" if org_id is not None else ""
        base_params = (org_id,) if org_id is not None else ()

        cursor.execute(f"SELECT COUNT(*) FROM drive_logs {where}", base_params)
        total_files = cursor.fetchone()[0]

        amt_where = "WHERE org_id = ? AND amount IS NOT NULL" if org_id is not None else "WHERE amount IS NOT NULL"
        amt_params = (org_id,) if org_id is not None else ()
        cursor.execute(f"SELECT SUM(amount) FROM drive_logs {amt_where}", amt_params)
        total_amount = cursor.fetchone()[0] or 0

        cat_where = "WHERE org_id = ?" if org_id is not None else ""
        cursor.execute(f"SELECT category, COUNT(*) as count FROM drive_logs {cat_where} GROUP BY category", base_params)
        categories = dict(cursor.fetchall())

        recent_where = "WHERE org_id = ? AND created_at > datetime('now', '-1 day')" if org_id is not None else "WHERE created_at > datetime('now', '-1 day')"
        cursor.execute(f"SELECT COUNT(*) FROM drive_logs {recent_where}", base_params)
        recent_count = cursor.fetchone()[0]

        conn.close()
        return {
            "total_files": total_files,
            "total_amount": total_amount,
            "categories": categories,
            "recent_count": recent_count
        }
    except Exception as e:
        print(f"❌ Error fetching drive stats: {e}")
        return {}





def get_cash_flow_projection(org_id=1):
    """
    Analyzes last 3 months of expenses and predicts next month's spending.
    """
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    # Get last 4 months of data (including current)
    cursor.execute("""
        SELECT strftime('%Y-%m', created_at) as month, SUM(amount) as total
        FROM drive_logs
        WHERE org_id = ? AND created_at >= date('now', '-4 months')
        GROUP BY month
        ORDER BY month DESC
    """, (org_id,))
    history = cursor.fetchall()
    
    # Get top 3 expense categories
    cursor.execute("""
        SELECT category, SUM(amount) as total
        FROM drive_logs
        WHERE org_id = ? AND created_at >= date('now', '-1 month')
        GROUP BY category
        ORDER BY total DESC LIMIT 3
    """, (org_id,))
    top_categories = cursor.fetchall()
    
    conn.close()
    
    totals = [r['total'] for r in history if r['total']]
    avg_projection = sum(totals) / len(totals) if totals else 0
    
    return {
        "history": [dict(r) for r in history],
        "projection": avg_projection,
        "top_categories": [dict(r) for r in top_categories]
    }



def add_expense_claim(line_user_id, username, vendor, amount, expense_date, file_link, org_id=1,
                      vendor_name=None, vendor_tax_id=None, wht_type=None, wht_rate=0, wht_amount=0, description=""):
    try:
        amt = float(amount or 0)
    except (TypeError, ValueError):
        raise ValueError("จำนวนเงินไม่ถูกต้อง")
    if amt < 0:
        raise ValueError("จำนวนเงินต้องไม่ติดลบ")
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO expense_claims (org_id, line_user_id, username, vendor, vendor_name, vendor_tax_id,
                amount, wht_type, wht_rate, wht_amount, expense_date, description, file_link)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (org_id, line_user_id, username, vendor, vendor_name or vendor, vendor_tax_id or "",
              amt, wht_type or "", float(wht_rate or 0), float(wht_amount or 0), expense_date, description or "", file_link))
        claim_id = cursor.lastrowid
        conn.commit()
        return claim_id
    finally:
        conn.close()


def _recalculate_quotation_totals(data: dict) -> dict:
    """Server-side authoritative calculation of subtotal, VAT, WHT, and total using Decimal."""
    from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
    def _dec(v, default="0"):
        try:
            d = Decimal(str(v if v is not None and str(v).strip() != "" else default))
            return d
        except (InvalidOperation, ValueError, TypeError):
            return Decimal(default)

    items = data.get("items") or []
    if not isinstance(items, list):
        items = []
    q2 = Decimal("0.01")
    subtotal = Decimal("0")
    clean_items = []
    for it in items:
        if not isinstance(it, dict):
            continue
        qty = _dec(it.get("qty", it.get("quantity", 1)), "1")
        price = _dec(it.get("price", it.get("unit_price", 0)), "0")
        if qty < 0 or price < 0:
            raise ValueError("จำนวนสินค้าและราคาต่อหน่วยต้องไม่ติดลบ")
        line_total = (qty * price).quantize(q2, rounding=ROUND_HALF_UP)
        subtotal += line_total
        c_it = dict(it)
        c_it["qty"] = float(qty)
        c_it["price"] = float(price)
        c_it["amount"] = float(line_total)
        clean_items.append(c_it)

    if not clean_items and data.get("subtotal") is not None:
        subtotal = _dec(data.get("subtotal"), "0")
        if subtotal < 0:
            raise ValueError("ยอดรวมย่อยต้องไม่ติดลบ")

    discount = _dec(data.get("discount", 0), "0")
    if discount < 0:
        raise ValueError("ส่วนลดต้องไม่ติดลบ")
    if discount > subtotal:
        discount = subtotal

    vat_rate = _dec(data.get("vat_rate", 7), "7")
    wht_rate = _dec(data.get("wht_rate", 0), "0")
    if vat_rate < 0 or vat_rate > 100 or wht_rate < 0 or wht_rate > 100:
        raise ValueError("อัตราภาษีไม่ถูกต้อง")

    after_discount = (subtotal - discount).quantize(q2, rounding=ROUND_HALF_UP)
    vat_amount = (after_discount * vat_rate / Decimal("100")).quantize(q2, rounding=ROUND_HALF_UP)
    wht_amount = (after_discount * wht_rate / Decimal("100")).quantize(q2, rounding=ROUND_HALF_UP)
    total = (after_discount + vat_amount - wht_amount).quantize(q2, rounding=ROUND_HALF_UP)

    out = dict(data)
    out["items"] = clean_items
    out["subtotal"] = float(subtotal)
    out["discount"] = float(discount)
    out["vat_rate"] = float(vat_rate)
    out["vat_amount"] = float(vat_amount)
    out["wht_rate"] = float(wht_rate)
    out["wht_amount"] = float(wht_amount)
    out["total"] = float(total)
    return out


def _ensure_sales_e2e_columns(conn):
    """Additive schema upgrades for QT->IV->RC document chaining, payment tracking & CRM follow-ups."""
    for ddl in (
        "ALTER TABLE quotations ADD COLUMN parent_id INTEGER",
        "ALTER TABLE quotations ADD COLUMN parent_no TEXT DEFAULT ''",
        "ALTER TABLE quotations ADD COLUMN paid_amount REAL DEFAULT 0",
        "ALTER TABLE quotations ADD COLUMN payment_status TEXT DEFAULT 'unpaid'",
        "ALTER TABLE quotations ADD COLUMN paid_at DATETIME",
        "ALTER TABLE quotations ADD COLUMN payment_method TEXT DEFAULT ''",
        "ALTER TABLE quotations ADD COLUMN payment_note TEXT DEFAULT ''",
        "ALTER TABLE crm_deals ADD COLUMN next_followup_date TEXT DEFAULT ''",
    ):
        try:
            conn.execute(ddl)
        except Exception:
            pass


def quotation_create(org_id: int, data: dict) -> int:
    data = _recalculate_quotation_totals(data)
    conn = _get_conn()
    try:
        _ensure_sales_e2e_columns(conn)
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS doc_sequences (
                org_id INTEGER NOT NULL,
                prefix TEXT NOT NULL,
                ym TEXT NOT NULL,
                last_seq INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (org_id, prefix, ym)
            )
        """)
        ym = __import__('datetime').date.today().strftime('%Y%m')
        doc_type = str(data.get('type') or 'quotation').strip().lower()
        if doc_type not in ('quotation', 'invoice', 'receipt'):
            doc_type = 'quotation'
        prefix = 'RC' if doc_type == 'receipt' else ('INV' if doc_type == 'invoice' else 'QT')
        if data.get('quotation_no'):
            qno = str(data['quotation_no']).strip()
        else:
            # Atomic monotonic sequence (never reuses numbers after deletion or concurrent creates)
            cur.execute("SELECT last_seq FROM doc_sequences WHERE org_id=? AND prefix=? AND ym=?", (org_id, prefix, ym))
            row_seq = cur.fetchone()
            if row_seq is None:
                # Seed from highest existing number in quotations for this org/prefix/ym
                cur.execute(
                    "SELECT quotation_no FROM quotations WHERE org_id=? AND quotation_no LIKE ?",
                    (org_id, f"{prefix}{ym}%"),
                )
                max_existing = 0
                for (existing_no,) in cur.fetchall():
                    tail = str(existing_no or "")[len(prefix) + len(ym):]
                    if tail.isdigit():
                        max_existing = max(max_existing, int(tail))
                seq = max_existing + 1
                cur.execute(
                    "INSERT INTO doc_sequences (org_id, prefix, ym, last_seq) VALUES (?,?,?,?)",
                    (org_id, prefix, ym, seq),
                )
            else:
                seq = int(row_seq[0]) + 1
                cur.execute(
                    "UPDATE doc_sequences SET last_seq = ? WHERE org_id=? AND prefix=? AND ym=?",
                    (seq, org_id, prefix, ym),
                )
            qno = f"{prefix}{ym}{seq:03d}"
        paid_amount = float(data.get('paid_amount') or (data.get('total', 0) if doc_type == 'receipt' else 0))
        payment_status = str(data.get('payment_status') or ('paid' if doc_type == 'receipt' else 'unpaid'))
        cur.execute("""
            INSERT INTO quotations (org_id, quotation_no, type, customer_name, customer_company,
                customer_address, customer_tax_id, customer_email, customer_phone,
                items, subtotal, discount, vat_rate, vat_amount, wht_rate, wht_amount, total,
                status, notes, valid_until, created_by,
                parent_id, parent_no, paid_amount, payment_status, payment_method, payment_note)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (org_id, qno, doc_type, data.get('customer_name',''),
             data.get('customer_company',''), data.get('customer_address',''),
             data.get('customer_tax_id',''), data.get('customer_email',''), data.get('customer_phone',''),
             __import__('json').dumps(data.get('items',[])),
             data.get('subtotal',0), data.get('discount',0), data.get('vat_rate',7),
             data.get('vat_amount',0), data.get('wht_rate',0), data.get('wht_amount',0),
             data.get('total',0), data.get('status', 'paid' if doc_type == 'receipt' else 'draft'),
             data.get('notes',''), data.get('valid_until',''), data.get('created_by',''),
             data.get('parent_id'), data.get('parent_no', ''),
             paid_amount, payment_status,
             data.get('payment_method', ''), data.get('payment_note', ''))
        )
        qid = cur.lastrowid
        conn.commit()
        return qid
    finally:
        conn.close()

def quotation_list(org_id: int, status: str = None, type_: str = None) -> list:
    conn = _get_conn(); conn.row_factory = sqlite3.Row; cur = conn.cursor()
    q = "SELECT * FROM quotations WHERE org_id=?"
    params = [org_id]
    if status: q += " AND status=?"; params.append(status)
    if type_:  q += " AND type=?";   params.append(type_)
    q += " ORDER BY created_at DESC"
    rows = [dict(r) for r in cur.execute(q, params).fetchall()]
    conn.close()
    for r in rows:
        try: r['items'] = json.loads(r.get('items') or '[]')
        except (ValueError, TypeError): r['items'] = []
    return rows

def quotation_get(qid: int, org_id: int) -> dict | None:
    conn = _get_conn(); conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM quotations WHERE id=? AND org_id=?", (qid, org_id)).fetchone()
    conn.close()
    if not row: return None
    r = dict(row)
    try: r['items'] = json.loads(r.get('items') or '[]')
    except (ValueError, TypeError): r['items'] = []
    return r

def quotation_update(qid: int, org_id: int, data: dict) -> bool:
    data = _recalculate_quotation_totals(data)
    conn = _get_conn(); cur = conn.cursor()
    items = data.get('items', [])
    cur.execute("""UPDATE quotations SET
        customer_name=?, customer_company=?, customer_address=?, customer_tax_id=?,
        customer_email=?, customer_phone=?, items=?, subtotal=?, discount=?,
        vat_rate=?, vat_amount=?, wht_rate=?, wht_amount=?, total=?,
        status=?, notes=?, valid_until=?, type=?, updated_at=CURRENT_TIMESTAMP
        WHERE id=? AND org_id=?""",
        (data.get('customer_name',''), data.get('customer_company',''),
         data.get('customer_address',''), data.get('customer_tax_id',''),
         data.get('customer_email',''), data.get('customer_phone',''),
         _json.dumps(items), data.get('subtotal',0), data.get('discount',0),
         data.get('vat_rate',7), data.get('vat_amount',0), data.get('wht_rate',0),
         data.get('wht_amount',0), data.get('total',0),
         data.get('status','draft'), data.get('notes',''), data.get('valid_until',''),
         data.get('type','quotation'), qid, org_id)
    )
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok

def quotation_delete(qid: int, org_id: int) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    cur.execute("DELETE FROM quotations WHERE id=? AND org_id=?", (qid, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok

def quotation_set_status(qid: int, org_id: int, status: str) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    _ensure_sales_e2e_columns(conn)
    cur.execute("UPDATE quotations SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=? AND org_id=?",
                (status, qid, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok


def quotation_find_child(parent_id: int, org_id: int, target_type: str) -> dict | None:
    conn = _get_conn(); conn.row_factory = sqlite3.Row
    try:
        _ensure_sales_e2e_columns(conn)
        row = conn.execute(
            "SELECT * FROM quotations WHERE org_id=? AND parent_id=? AND type=? ORDER BY id DESC LIMIT 1",
            (int(org_id), int(parent_id), str(target_type)),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    r = dict(row)
    try:
        r['items'] = json.loads(r.get('items') or '[]')
    except (ValueError, TypeError):
        r['items'] = []
    return r


def quotation_convert(qid: int, org_id: int, target_type: str, created_by: str, allow_duplicate: bool = False) -> dict:
    """แปลงเอกสาร 1 คลิก: QT -> IV, QT -> RC, หรือ IV -> RC (เก็บ parent_id / parent_no กันซ้ำ)"""
    t_type = str(target_type or "").strip().lower()
    if t_type not in ("invoice", "receipt"):
        raise ValueError("target_type ต้องเป็น invoice หรือ receipt")
    src = quotation_get(qid, org_id)
    if not src:
        raise ValueError("ไม่พบเอกสารต้นทาง")
    if not allow_duplicate:
        existing_child = quotation_find_child(qid, org_id, t_type)
        if existing_child:
            return {"quotation": existing_child, "already_existed": True}

    new_payload = {
        "type": t_type,
        "customer_name": src.get("customer_name", ""),
        "customer_company": src.get("customer_company", ""),
        "customer_address": src.get("customer_address", ""),
        "customer_tax_id": src.get("customer_tax_id", ""),
        "customer_email": src.get("customer_email", ""),
        "customer_phone": src.get("customer_phone", ""),
        "items": src.get("items") or [],
        "discount": float(src.get("discount") or 0),
        "vat_rate": float(src.get("vat_rate") or 0),
        "wht_rate": float(src.get("wht_rate") or 0),
        "status": "paid" if t_type == "receipt" else "sent",
        "notes": src.get("notes", ""),
        "valid_until": "" if t_type == "receipt" else src.get("valid_until", ""),
        "created_by": created_by,
        "parent_id": int(qid),
        "parent_no": src.get("quotation_no", ""),
        "paid_amount": float(src.get("total") or 0) if t_type == "receipt" else 0.0,
        "payment_status": "paid" if t_type == "receipt" else "unpaid",
        "payment_method": src.get("payment_method", "") if t_type == "receipt" else "",
        "payment_note": src.get("payment_note", "") if t_type == "receipt" else "",
    }
    new_id = quotation_create(org_id, new_payload)
    if src.get("type") == "quotation" and t_type == "invoice" and src.get("status") in ("draft", "sent"):
        quotation_set_status(qid, org_id, "approved")
    elif t_type == "receipt" and src.get("status") != "paid":
        conn = _get_conn()
        try:
            _ensure_sales_e2e_columns(conn)
            conn.execute(
                """UPDATE quotations SET status='paid', payment_status='paid',
                   paid_amount=total, paid_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP
                   WHERE id=? AND org_id=?""",
                (int(qid), int(org_id)),
            )
            conn.commit()
        finally:
            conn.close()
    return {"quotation": quotation_get(new_id, org_id), "already_existed": False}


def quotation_record_payment(
    qid: int,
    org_id: int,
    amount: float,
    method: str = "transfer",
    note: str = "",
    actor: str = "",
    issue_receipt: bool = False,
) -> dict:
    """บันทึกการรับชำระเงิน (รองรับจ่ายบางส่วน partial และจ่ายครบ paid + ออกใบเสร็จ RC อัตโนมัติ)"""
    amt = float(amount or 0)
    if amt <= 0:
        raise ValueError("ยอดชำระต้องมากกว่า 0 บาท")
    q = quotation_get(qid, org_id)
    if not q:
        raise ValueError("ไม่พบเอกสาร")
    total = float(q.get("total") or 0)
    prev_paid = float(q.get("paid_amount") or 0)
    new_paid = round(prev_paid + amt, 2)
    if total > 0 and new_paid > total + 0.01:
        new_paid = round(total, 2)
    is_full = total <= 0 or new_paid >= (total - 0.01)
    pay_status = "paid" if is_full else "partial"
    new_doc_status = "paid" if is_full else (q.get("status") if q.get("status") != "draft" else "sent")

    conn = _get_conn()
    try:
        _ensure_sales_e2e_columns(conn)
        conn.execute(
            """UPDATE quotations
               SET paid_amount = ?, payment_status = ?, status = ?,
                   payment_method = ?, payment_note = ?,
                   paid_at = CASE WHEN ? = 'paid' THEN CURRENT_TIMESTAMP ELSE paid_at END,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ? AND org_id = ?""",
            (new_paid, pay_status, new_doc_status, str(method or "transfer")[:60], str(note or "")[:300], pay_status, int(qid), int(org_id)),
        )
        conn.commit()
    finally:
        conn.close()

    receipt_doc = None
    if issue_receipt and q.get("type") != "receipt":
        conv = quotation_convert(qid, org_id, "receipt", created_by=actor or q.get("created_by") or "")
        receipt_doc = conv.get("quotation")

    return {"quotation": quotation_get(qid, org_id), "receipt": receipt_doc}


# ══════════════════════════════════════════════════════════════
# CRM CRUD
# ══════════════════════════════════════════════════════════════

def crm_customer_list(org_id: int, q: str = '') -> list:
    conn = _get_conn(); conn.row_factory = sqlite3.Row; cur = conn.cursor()
    if q:
        rows = cur.execute("SELECT * FROM crm_customers WHERE org_id=? AND (name LIKE ? OR company LIKE ? OR email LIKE ? OR phone LIKE ?) ORDER BY name",
                           (org_id, f'%{q}%', f'%{q}%', f'%{q}%', f'%{q}%')).fetchall()
    else:
        rows = cur.execute("SELECT * FROM crm_customers WHERE org_id=? ORDER BY name", (org_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def crm_customer_get(cid: int, org_id: int) -> dict | None:
    conn = _get_conn(); conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM crm_customers WHERE id=? AND org_id=?", (cid, org_id)).fetchone()
    conn.close()
    return dict(row) if row else None

def crm_customer_create(org_id: int, data: dict) -> int:
    conn = _get_conn(); cur = conn.cursor()
    name = (data.get('name') or '').strip()
    company = (data.get('company') or '').strip()
    email = (data.get('email') or '').strip()
    phone = (data.get('phone') or '').strip()
    address = (data.get('address') or '').strip()
    tax_id = (data.get('tax_id') or '').strip()
    notes = (data.get('notes') or '').strip()
    created_by = (data.get('created_by') or '').strip()
    tags = data.get('tags') if isinstance(data.get('tags'), (list, dict)) else []
    cur.execute("""INSERT INTO crm_customers (org_id, name, company, email, phone, address, tax_id, tags, notes, created_by)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (org_id, name, company, email, phone, address, tax_id,
                 __import__('json').dumps(tags), notes, created_by))
    cid = cur.lastrowid; conn.commit(); conn.close(); return cid

def crm_customer_update(cid: int, org_id: int, data: dict) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    name = (data.get('name') or '').strip()
    if not name:
        existing = cur.execute("SELECT name FROM crm_customers WHERE id=? AND org_id=?", (cid, org_id)).fetchone()
        name = existing[0] if existing else "Customer"
    company = (data.get('company') or '').strip()
    email = (data.get('email') or '').strip()
    phone = (data.get('phone') or '').strip()
    address = (data.get('address') or '').strip()
    tax_id = (data.get('tax_id') or '').strip()
    notes = (data.get('notes') or '').strip()
    tags = data.get('tags') if isinstance(data.get('tags'), (list, dict)) else []
    cur.execute("""UPDATE crm_customers SET name=?, company=?, email=?, phone=?, address=?, tax_id=?, tags=?, notes=?, updated_at=CURRENT_TIMESTAMP
                   WHERE id=? AND org_id=?""",
                (name, company, email, phone, address, tax_id,
                 __import__('json').dumps(tags), notes, cid, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok

def crm_customer_delete(cid: int, org_id: int) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    cur.execute("DELETE FROM crm_customers WHERE id=? AND org_id=?", (cid, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok

def crm_deal_list(org_id: int, customer_id: int = None, stage: str = None) -> list:
    conn = _get_conn(); conn.row_factory = sqlite3.Row; cur = conn.cursor()
    q = """SELECT d.*, c.name as customer_name, c.company as customer_company
           FROM crm_deals d LEFT JOIN crm_customers c ON d.customer_id=c.id
           WHERE d.org_id=?"""
    params = [org_id]
    if customer_id: q += " AND d.customer_id=?"; params.append(customer_id)
    if stage: q += " AND d.stage=?"; params.append(stage)
    q += " ORDER BY d.created_at DESC"
    rows = cur.execute(q, params).fetchall()
    conn.close(); return [dict(r) for r in rows]

def crm_deal_create(org_id: int, data: dict) -> int:
    conn = _get_conn(); cur = conn.cursor()
    _ensure_sales_e2e_columns(conn)
    cur.execute("""INSERT INTO crm_deals (org_id, customer_id, title, value, stage, probability, expected_close, assigned_to, notes, created_by, next_followup_date)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (org_id, data.get('customer_id'), data.get('title',''), data.get('value',0),
                 data.get('stage','lead'), data.get('probability',50), data.get('expected_close',''),
                 data.get('assigned_to',''), data.get('notes',''), data.get('created_by',''),
                 str(data.get('next_followup_date') or '')[:10]))
    did = cur.lastrowid; conn.commit(); conn.close(); return did

def crm_deal_update(did: int, org_id: int, data: dict) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    _ensure_sales_e2e_columns(conn)
    cur.execute("""UPDATE crm_deals SET customer_id=?, title=?, value=?, stage=?, probability=?, expected_close=?, assigned_to=?, notes=?, next_followup_date=?, updated_at=CURRENT_TIMESTAMP
                   WHERE id=? AND org_id=?""",
                (data.get('customer_id'), data.get('title',''), data.get('value',0),
                 data.get('stage','lead'), data.get('probability',50), data.get('expected_close',''),
                 data.get('assigned_to',''), data.get('notes',''),
                 str(data.get('next_followup_date') or '')[:10], did, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok

def crm_deal_delete(did: int, org_id: int) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    cur.execute("DELETE FROM crm_deals WHERE id=? AND org_id=?", (did, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok

def crm_activity_add(org_id: int, data: dict) -> int:
    conn = _get_conn(); cur = conn.cursor()
    cur.execute("INSERT INTO crm_activities (org_id, deal_id, customer_id, type, content, created_by) VALUES (?,?,?,?,?,?)",
                (org_id, data.get('deal_id'), data.get('customer_id'), data.get('type','note'),
                 data.get('content',''), data.get('created_by','')))
    aid = cur.lastrowid; conn.commit(); conn.close(); return aid

def crm_activities_get(org_id: int, deal_id: int = None, customer_id: int = None) -> list:
    conn = _get_conn(); conn.row_factory = sqlite3.Row; cur = conn.cursor()
    q = "SELECT * FROM crm_activities WHERE org_id=?"
    params = [org_id]
    if deal_id: q += " AND deal_id=?"; params.append(deal_id)
    if customer_id: q += " AND customer_id=?"; params.append(customer_id)
    q += " ORDER BY created_at DESC LIMIT 50"
    rows = cur.execute(q, params).fetchall()
    conn.close(); return [dict(r) for r in rows]




def get_custom_categories(org_id: int) -> list[dict]:
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, category_name, account_code, parent_id, created_at
            FROM custom_expense_categories
            WHERE org_id = ?
            ORDER BY category_name ASC
        """, (str(org_id),))
        return [
            {
                "id": r[0],
                "category_name": r[1],
                "account_code": r[2] or "",
                "parent_id": r[3],
                "created_at": str(r[4])
            }
            for r in cursor.fetchall()
        ]
    finally:
        conn.close()

def add_custom_category(org_id: int, category_name: str, account_code: str = "", parent_id: int = None) -> int:
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO custom_expense_categories (org_id, category_name, account_code, parent_id)
            VALUES (?, ?, ?, ?)
        """, (str(org_id), category_name.strip(), account_code.strip(), parent_id))
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()

def delete_custom_category(org_id: int, category_id: int) -> bool:
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM custom_expense_categories WHERE id = ? AND org_id = ?", (category_id, str(org_id)))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()

def get_ai_category_rules(org_id: int) -> list[dict]:
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, keyword, category_name, rule_type, created_at
            FROM ai_category_rules
            WHERE org_id = ?
            ORDER BY id DESC
        """, (str(org_id),))
        return [
            {
                "id": r[0],
                "keyword": r[1],
                "category_name": r[2],
                "rule_type": r[3] or "contains",
                "created_at": str(r[4])
            }
            for r in cursor.fetchall()
        ]
    finally:
        conn.close()

def add_ai_category_rule(org_id: int, keyword: str, category_name: str, rule_type: str = "contains") -> int:
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ai_category_rules (org_id, keyword, category_name, rule_type)
            VALUES (?, ?, ?, ?)
        """, (str(org_id), keyword.strip().lower(), category_name.strip(), rule_type))
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()

def delete_ai_category_rule(org_id: int, rule_id: int) -> bool:
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM ai_category_rules WHERE id = ? AND org_id = ?", (rule_id, str(org_id)))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════
# Account Lockout & Brute-Force Protection Functions
# ═══════════════════════════════════════════════════════════════



