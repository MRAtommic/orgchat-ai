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

from .chat import get_poll_for_post
# --- Wiki Functions ---

def create_wiki_page(title, content, author, category_id=None, org_id=1):
    import re
    slug = re.sub(r'[^\w\s-]', '', title.lower()).strip().replace(' ', '-')
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO wiki_pages (slug, title, content, author, category_id, org_id, organization_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (slug, title, content, author, category_id, org_id, org_id)
        )
        page_id = cursor.lastrowid
        conn.commit()
        return page_id, slug
    except sqlite3.IntegrityError:
        # Slug collision, append random chars
        import uuid
        slug = f"{slug}-{str(uuid.uuid4())[:4]}"
        cursor.execute(
            "INSERT INTO wiki_pages (slug, title, content, author, category_id, org_id, organization_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (slug, title, content, author, category_id, org_id, org_id)
        )
        page_id = cursor.lastrowid
        conn.commit()
        return page_id, slug
    finally:
        conn.close()

def update_wiki_page(slug, title, content, category_id=None, org_id=1):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE wiki_pages SET title = ?, content = ?, category_id = ?, updated_at = CURRENT_TIMESTAMP WHERE slug = ? AND organization_id = ?",
        (title, content, category_id, slug, org_id)
    )
    ok = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return ok

def get_wiki_pages(org_id=1):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT slug, title, author, updated_at FROM wiki_pages WHERE organization_id = ? ORDER BY updated_at DESC", (org_id,))
    rows = cursor.fetchall()
    conn.close()
    return [{"slug": r[0], "title": r[1], "author": r[2], "updated_at": r[3]} for r in rows]

def get_wiki_page(slug, org_id=1):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT title, content, author, category_id, updated_at FROM wiki_pages WHERE slug = ? AND organization_id = ?", (slug, org_id))
    row = cursor.fetchone()
    conn.close()
    if row:
        return {"title": row[0], "content": row[1], "author": row[2], "category_id": row[3], "updated_at": row[4]}
    return None

def delete_wiki_page(slug, org_id=1):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM wiki_pages WHERE slug = ? AND organization_id = ?", (slug, org_id))
    ok = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return ok



# --- Social Feed ---
@db_transaction_retry()
def add_post(content, author="Anonymous", category="General", link=None, attachments=None, org_id=1,
             location_name=None, latitude=None, longitude=None):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO posts (content, author, category, link, attachments, organization_id, location_name, latitude, longitude)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (content, author, category, link, json.dumps(attachments) if attachments else None, org_id,
          location_name, latitude, longitude))
    conn.commit()
    post_id = cursor.lastrowid
    conn.close()
    return post_id

def get_posts(category=None, org_id=1):
    conn = _get_conn()
    cursor = conn.cursor()
    base_query = """
        SELECT p.id, p.content, p.author, p.category, p.summary, p.timestamp, p.link, p.attachments, p.is_pinned,
               up.display_name, up.avatar_url,
               (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) as like_count,
               (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) as comment_count,
               p.location_name, p.latitude, p.longitude
        FROM posts p
        LEFT JOIN user_profiles up ON p.author = up.username
        WHERE p.organization_id = ?
    """
    cat_clean = str(category).strip() if category else ""
    if cat_clean and cat_clean.lower() not in ["all", "ทั้งหมด", "ทุกหมวดหมู่", "none", ""]:
        if cat_clean.lower() in ["general", "ทั่วไป"]:
            cursor.execute(base_query + " AND (p.category = 'General' OR p.category = 'ทั่วไป' OR p.category IS NULL OR p.category = '') ORDER BY p.is_pinned DESC, p.timestamp DESC", (org_id,))
        else:
            cursor.execute(base_query + " AND p.category = ? ORDER BY p.is_pinned DESC, p.timestamp DESC", (org_id, category))
    else:
        cursor.execute(base_query + " ORDER BY p.is_pinned DESC, p.timestamp DESC", (org_id,))

    rows = cursor.fetchall()
    conn.close()

    posts = []
    for r in rows:
        p = {
            "id": r[0], "content": r[1], "author": r[2], "category": r[3],
            "summary": r[4], "timestamp": r[5], "link": r[6],
            "attachments": json.loads(r[7]) if r[7] else [],
            "is_pinned": bool(r[8]),
            "display_name": r[9] or r[2].capitalize(),
            "avatar_url": r[10],
            "likes": r[11], "comments": r[12],
            "location_name": r[13],
            "latitude": r[14],
            "longitude": r[15]
        }
        p["poll"] = get_poll_for_post(p["id"])
        posts.append(p)
    return posts

def get_post(post_id: int) -> dict | None:
    """ดึงโพสต์เดียว — ใช้ตรวจ ownership ก่อน update/delete"""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT id, author, content, category, link, attachments, organization_id, location_name, latitude, longitude FROM posts WHERE id=?", (post_id,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    if d.get("attachments") and isinstance(d["attachments"], str):
        try:
            d["attachments"] = json.loads(d["attachments"])
        except Exception:
            d["attachments"] = []
    elif not d.get("attachments"):
        d["attachments"] = []
    return d


def check_post_access(post_id: int, org_id: int = 1) -> bool:
    """Fast indexed check if a post belongs to the organization."""
    conn = _get_conn()
    row = conn.execute(
        "SELECT 1 FROM posts WHERE id = ? AND organization_id = ? LIMIT 1",
        (post_id, org_id)
    ).fetchone()
    conn.close()
    return row is not None


def update_post(post_id, content, category, link=None, location_name=None, latitude=None, longitude=None):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE posts SET content = ?, category = ?, link = ?, location_name = ?, latitude = ?, longitude = ? WHERE id = ?
    """, (content, category, link, location_name, latitude, longitude, post_id))
    conn.commit()
    conn.close()

def delete_post(post_id, username=None, is_admin=False):
    """Delete a post, verifying ownership or admin status."""
    conn = _get_conn()
    cursor = conn.cursor()
    if is_admin:
        cursor.execute("DELETE FROM posts WHERE id = ?", (post_id,))
    else:
        cursor.execute("DELETE FROM posts WHERE id = ? AND author = ?", (post_id, username))
    ok = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return ok

def toggle_pin(post_id):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT is_pinned FROM posts WHERE id = ?", (post_id,))
    row = cursor.fetchone()
    if row:
        # Pinned logic: 1 if not previously pinned (0 or None), else 0
        new_val = 1 if not row[0] else 0
        cursor.execute("UPDATE posts SET is_pinned = ? WHERE id = ?", (new_val, post_id))
        conn.commit()
    conn.close()

def update_post_summary(post_id, summary):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("UPDATE posts SET summary = ? WHERE id = ?", (summary, post_id))
    conn.commit()
    conn.close()

@db_transaction_retry()
def add_comment(post_id, content, author="Anonymous"):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO comments (post_id, content, author) VALUES (?, ?, ?)", (post_id, content, author))
    cid = cursor.lastrowid
    conn.commit()
    conn.close()
    return cid

def delete_comment(comment_id, username=None, is_admin=False):
    """Delete a comment, verifying ownership or admin status."""
    conn = _get_conn()
    cursor = conn.cursor()
    if is_admin:
        cursor.execute("DELETE FROM comments WHERE id = ?", (comment_id,))
    else:
        cursor.execute("DELETE FROM comments WHERE id = ? AND author = ?", (comment_id, username))
    ok = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return ok

def get_comments(post_id):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT c.id, c.content, c.author, c.timestamp, p.display_name, p.avatar_url
        FROM comments c
        LEFT JOIN user_profiles p ON c.author = p.username
        WHERE c.post_id = ? 
        ORDER BY c.timestamp ASC
    """, (post_id,))
    rows = cursor.fetchall()
    conn.close()
    return [{
        "id": r[0],
        "content": r[1], 
        "author": r[2], 
        "timestamp": r[3],
        "display_name": r[4] or r[2].capitalize(),
        "avatar_url": r[5]
    } for r in rows]

@db_transaction_retry()


def record_post_view(post_id, username):
    """Record that a user has viewed a post."""
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT OR IGNORE INTO post_views (post_id, username) VALUES (?, ?)", (post_id, username))
        conn.commit()
    finally:
        conn.close()

def get_post_views(post_id):
    """Get list of users who viewed a post with their avatars."""
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT v.username, COALESCE(p.display_name, v.username), p.avatar_url, v.timestamp
        FROM post_views v
        LEFT JOIN user_profiles p ON v.username = p.username COLLATE NOCASE
        WHERE v.post_id = ?
        ORDER BY v.timestamp DESC
    """, (post_id,))
    rows = cursor.fetchall()
    conn.close()
    return [{"username": r[0], "display_name": r[1], "avatar": r[2], "time": r[3]} for r in rows]

# ─── Admin Dashboard Stats ─────────────────────


def kanban_init_db():
    """Ensure kanban tables exist (idempotent)."""
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS kanban_columns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL DEFAULT 1,
            title TEXT NOT NULL,
            position INTEGER DEFAULT 0,
            color TEXT DEFAULT '#6366f1',
            created_by TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS kanban_cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            column_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            priority TEXT DEFAULT 'medium',
            assignee TEXT,
            due_date TEXT,
            position INTEGER DEFAULT 0,
            color TEXT,
            labels TEXT,
            is_done INTEGER DEFAULT 0,
            checklist TEXT DEFAULT '[]',
            created_by TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(column_id) REFERENCES kanban_columns(id) ON DELETE CASCADE
        )
    """)
    # Migrations
    try: cursor.execute("ALTER TABLE kanban_cards ADD COLUMN updated_at DATETIME DEFAULT CURRENT_TIMESTAMP")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE kanban_cards ADD COLUMN is_done INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE kanban_cards ADD COLUMN checklist TEXT DEFAULT '[]'")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE kanban_columns ADD COLUMN org_id INTEGER NOT NULL DEFAULT 1")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE kanban_columns ADD COLUMN board_id INTEGER")
    except sqlite3.OperationalError: pass
    # คอลัมน์เริ่มต้นเดิมเป็นภาษาอังกฤษ เปลี่ยนเฉพาะชุดที่ระบบสร้างและยังไม่มีใครแก้ชื่อ
    for old, new in (("To Do", "รอทำ"), ("In Progress", "กำลังทำ"), ("Done", "เสร็จแล้ว")):
        cursor.execute("UPDATE kanban_columns SET title=? WHERE title=? AND created_by='System'", (new, old))

    _ensure_kanban_boards_and_comments(cursor)
    _ensure_kanban_permissions_table(cursor)
    conn.commit()
    conn.close()


KANBAN_BOARD_VISIBILITIES = ("org", "members")


def _ensure_kanban_boards_and_comments(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS kanban_boards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            visibility TEXT NOT NULL DEFAULT 'org',
            members TEXT DEFAULT '[]',
            is_default INTEGER NOT NULL DEFAULT 0,
            created_by TEXT DEFAULT 'System',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kanban_boards_org ON kanban_boards(org_id)")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS kanban_card_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            card_id INTEGER NOT NULL,
            org_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(card_id) REFERENCES kanban_cards(id) ON DELETE CASCADE
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kanban_comments_card ON kanban_card_comments(card_id, id)")
    try:
        cursor.execute("ALTER TABLE kanban_columns ADD COLUMN board_id INTEGER")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE kanban_cards ADD COLUMN checklist TEXT DEFAULT '[]'")
    except Exception:
        pass


def _kanban_seed_defaults(cursor, org_id: int, board_id: int = None):
    """Seed 3 default columns for a board (or org default board)."""
    defaults = [
        ("รอทำ", 0, "#6366f1"),
        ("กำลังทำ", 1, "#f59e0b"),
        ("เสร็จแล้ว", 2, "#10b981"),
    ]
    for title, pos, color in defaults:
        cursor.execute(
            "INSERT INTO kanban_columns (org_id, board_id, title, position, color, created_by) VALUES (?, ?, ?, ?, ?, ?)",
            (org_id, board_id, title, pos, color, "System")
        )


def _ensure_default_board(cursor, org_id: int) -> int:
    """Guarantee that org_id has a default board and all legacy columns are attached to it."""
    _ensure_kanban_boards_and_comments(cursor)
    oid = int(org_id or 1)
    row = cursor.execute(
        "SELECT id FROM kanban_boards WHERE org_id = ? AND is_default = 1 ORDER BY id ASC LIMIT 1",
        (oid,),
    ).fetchone()
    if row:
        default_id = int(row[0])
    else:
        cursor.execute(
            """
            INSERT INTO kanban_boards (org_id, title, description, visibility, members, is_default, created_by)
            VALUES (?, ?, '', 'org', '[]', 1, 'System')
            """,
            (oid, "งานทั่วไป"),
        )
        default_id = int(cursor.lastrowid)
    # Attach any legacy columns without board_id to the org's default board
    cursor.execute(
        "UPDATE kanban_columns SET board_id = ? WHERE org_id = ? AND board_id IS NULL",
        (default_id, oid),
    )
    return default_id


def _row_to_board(row) -> dict:
    d = dict(row)
    d["visibility"] = d.get("visibility") if d.get("visibility") in KANBAN_BOARD_VISIBILITIES else "org"
    d["members"] = _parse_user_list_json(d.get("members"))
    d["is_default"] = bool(d.get("is_default"))
    return d


def kanban_can_view_board(board: dict, username: str, is_admin_override: bool = False) -> bool:
    """Return True if username is allowed to view this Kanban board."""
    if not board:
        return False
    if is_admin_override:
        return True
    vis = board.get("visibility") or "org"
    if vis == "org":
        return True
    if not username:
        return False
    u_low = username.strip().lower()
    if (board.get("created_by") or "").strip().lower() == u_low:
        return True
    members_low = {str(m).strip().lower() for m in (board.get("members") or [])}
    return u_low in members_low


def kanban_list_boards(org_id: int, username: str = None, is_admin_override: bool = False) -> list[dict]:
    """List Kanban boards for an organization (filtered to boards visible to username if provided)."""
    oid = int(org_id or 1)
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        default_id = _ensure_default_board(cursor, oid)
        # Ensure default board has starter columns if completely empty
        col_cnt = cursor.execute(
            "SELECT COUNT(*) FROM kanban_columns WHERE org_id = ? AND board_id = ?",
            (oid, default_id),
        ).fetchone()[0]
        if col_cnt == 0:
            _kanban_seed_defaults(cursor, oid, board_id=default_id)
        conn.commit()

        rows = cursor.execute(
            "SELECT * FROM kanban_boards WHERE org_id = ? ORDER BY is_default DESC, id ASC",
            (oid,),
        ).fetchall()
        boards = []
        for r in rows:
            b = _row_to_board(r)
            if username is not None and not kanban_can_view_board(b, username, is_admin_override=is_admin_override):
                continue
            stats = cursor.execute(
                """
                SELECT COUNT(c.id),
                       SUM(CASE WHEN c.id IS NOT NULL AND (
                                  COALESCE(c.is_done, 0) = 1
                                  OR LOWER(col.title) LIKE '%done%'
                                  OR col.title LIKE '%เสร็จ%'
                                  OR col.title LIKE '%สำเร็จ%'
                           ) THEN 1 ELSE 0 END)
                FROM kanban_columns col
                LEFT JOIN kanban_cards c ON c.column_id = col.id
                WHERE col.org_id = ? AND col.board_id = ?
                """,
                (oid, b["id"]),
            ).fetchone()
            b["total_cards"] = int(stats[0] or 0) if stats else 0
            b["done_cards"] = int(stats[1] or 0) if stats else 0
            boards.append(b)
        return boards
    finally:
        conn.close()


def kanban_get_board_meta(board_id: int, org_id: int = None) -> dict | None:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        if org_id is not None:
            row = cursor.execute(
                "SELECT * FROM kanban_boards WHERE id = ? AND org_id = ?",
                (int(board_id), int(org_id)),
            ).fetchone()
        else:
            row = cursor.execute("SELECT * FROM kanban_boards WHERE id = ?", (int(board_id),)).fetchone()
        return _row_to_board(row) if row else None
    finally:
        conn.close()


def kanban_create_board(
    org_id: int,
    title: str,
    description: str = "",
    visibility: str = "org",
    members: list = None,
    created_by: str = "System",
) -> dict:
    oid = int(org_id or 1)
    vis = str(visibility or "org").strip().lower()
    if vis not in KANBAN_BOARD_VISIBILITIES:
        vis = "org"
    clean_members = _dedupe_users(members)
    if vis == "members" and created_by and created_by.lower() not in {m.lower() for m in clean_members}:
        clean_members.insert(0, created_by)
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        _ensure_default_board(cursor, oid)
        cursor.execute(
            """
            INSERT INTO kanban_boards (org_id, title, description, visibility, members, is_default, created_by)
            VALUES (?, ?, ?, ?, ?, 0, ?)
            """,
            (oid, str(title).strip()[:120], str(description or "").strip()[:400], vis,
             json.dumps(clean_members, ensure_ascii=False), created_by or "System"),
        )
        bid = int(cursor.lastrowid)
        _kanban_seed_defaults(cursor, oid, board_id=bid)
        conn.commit()
        row = cursor.execute("SELECT * FROM kanban_boards WHERE id = ?", (bid,)).fetchone()
        return _row_to_board(row)
    finally:
        conn.close()


def kanban_update_board(
    board_id: int,
    org_id: int,
    title: str = None,
    description: str = None,
    visibility: str = None,
    members: list = None,
) -> dict | None:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        existing = cursor.execute(
            "SELECT * FROM kanban_boards WHERE id = ? AND org_id = ?",
            (int(board_id), int(org_id)),
        ).fetchone()
        if not existing:
            return None
        b = _row_to_board(existing)
        new_title = str(title).strip()[:120] if (title is not None and str(title).strip()) else b["title"]
        new_desc = str(description).strip()[:400] if description is not None else (b.get("description") or "")
        # Default board stays org-wide so no one is locked out of the main board
        if b["is_default"]:
            new_vis = "org"
            new_members = []
        else:
            new_vis = str(visibility).strip().lower() if visibility is not None else b["visibility"]
            if new_vis not in KANBAN_BOARD_VISIBILITIES:
                new_vis = b["visibility"]
            new_members = _dedupe_users(members) if members is not None else (b.get("members") or [])
            creator = b.get("created_by") or ""
            if new_vis == "members" and creator and creator.lower() not in {m.lower() for m in new_members}:
                new_members.insert(0, creator)
        cursor.execute(
            "UPDATE kanban_boards SET title = ?, description = ?, visibility = ?, members = ? WHERE id = ? AND org_id = ?",
            (new_title, new_desc, new_vis, json.dumps(new_members, ensure_ascii=False), int(board_id), int(org_id)),
        )
        conn.commit()
        row = cursor.execute("SELECT * FROM kanban_boards WHERE id = ?", (int(board_id),)).fetchone()
        return _row_to_board(row) if row else None
    finally:
        conn.close()


def kanban_delete_board(board_id: int, org_id: int) -> bool:
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        row = cursor.execute(
            "SELECT is_default FROM kanban_boards WHERE id = ? AND org_id = ?",
            (int(board_id), int(org_id)),
        ).fetchone()
        if not row or int(row[0] or 0) == 1:
            return False
        cursor.execute("PRAGMA foreign_keys = ON")
        # Delete columns (and cascade cards/comments) belonging to this board
        col_ids = [r[0] for r in cursor.execute(
            "SELECT id FROM kanban_columns WHERE org_id = ? AND board_id = ?",
            (int(org_id), int(board_id)),
        ).fetchall()]
        if col_ids:
            ph = ",".join(["?"] * len(col_ids))
            cursor.execute(f"DELETE FROM kanban_card_comments WHERE card_id IN (SELECT id FROM kanban_cards WHERE column_id IN ({ph}))", col_ids)
            cursor.execute(f"DELETE FROM kanban_cards WHERE column_id IN ({ph})", col_ids)
            cursor.execute(f"DELETE FROM kanban_columns WHERE id IN ({ph})", col_ids)
        cursor.execute("DELETE FROM kanban_boards WHERE id = ? AND org_id = ?", (int(board_id), int(org_id)))
        ok = cursor.rowcount > 0
        conn.commit()
        return ok
    finally:
        conn.close()


def _parse_checklist_json(raw) -> list:
    if isinstance(raw, list):
        items = raw
    else:
        try:
            items = json.loads(raw) if raw else []
            if not isinstance(items, list):
                items = []
        except Exception:
            items = []
    clean = []
    for idx, it in enumerate(items[:40]):
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()[:200]
        if not text:
            continue
        clean.append({
            "id": str(it.get("id") or f"s{idx + 1}")[:40],
            "text": text,
            "done": bool(it.get("done")),
        })
    return clean


def kanban_get_board(org_id: int, board_id: int = None):
    """Return all columns with their cards for a specific org (and optional board_id; defaults to org's default board)."""
    oid = int(org_id or 1)
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        default_id = _ensure_default_board(cursor, oid)
        target_board_id = int(board_id) if board_id is not None else default_id
        cursor.execute(
            "SELECT * FROM kanban_columns WHERE org_id=? AND board_id=? ORDER BY position ASC, id ASC",
            (oid, target_board_id),
        )
        columns = [dict(row) for row in cursor.fetchall()]
        if not columns and target_board_id == default_id:
            _kanban_seed_defaults(cursor, oid, board_id=default_id)
            conn.commit()
            cursor.execute(
                "SELECT * FROM kanban_columns WHERE org_id=? AND board_id=? ORDER BY position ASC, id ASC",
                (oid, target_board_id),
            )
            columns = [dict(row) for row in cursor.fetchall()]
        else:
            conn.commit()

        # Preload comment counts for all cards on this board
        comment_counts = {}
        col_ids = [c["id"] for c in columns]
        if col_ids:
            ph = ",".join(["?"] * len(col_ids))
            for r in cursor.execute(
                f"""
                SELECT cc.card_id, COUNT(*)
                FROM kanban_card_comments cc
                JOIN kanban_cards kc ON kc.id = cc.card_id
                WHERE kc.column_id IN ({ph})
                GROUP BY cc.card_id
                """,
                col_ids,
            ).fetchall():
                comment_counts[int(r[0])] = int(r[1])

        for col in columns:
            cursor.execute(
                "SELECT * FROM kanban_cards WHERE column_id=? ORDER BY position ASC, id ASC",
                (col["id"],),
            )
            cards = []
            for r in cursor.fetchall():
                card = dict(r)
                cl = _parse_checklist_json(card.get("checklist"))
                card["checklist"] = cl
                card["checklist_total"] = len(cl)
                card["checklist_done"] = sum(1 for x in cl if x["done"])
                card["comment_count"] = comment_counts.get(int(card["id"]), 0)
                cards.append(card)
            col["cards"] = cards
        return columns
    finally:
        conn.close()


kanban_get_or_create_board = kanban_get_board


def kanban_add_column(title, color="#6366f1", created_by="System", org_id: int = 1, board_id: int = None):
    oid = int(org_id or 1)
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        default_id = _ensure_default_board(cursor, oid)
        target_bid = int(board_id) if board_id is not None else default_id
        cursor.execute(
            "SELECT COALESCE(MAX(position),0)+1 FROM kanban_columns WHERE org_id=? AND board_id=?",
            (oid, target_bid),
        )
        pos = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO kanban_columns (org_id, board_id, title, position, color, created_by) VALUES (?, ?, ?, ?, ?, ?)",
            (oid, target_bid, title, pos, color, created_by),
        )
        col_id = cursor.lastrowid
        conn.commit()
        return col_id
    finally:
        conn.close()


def kanban_get_column(col_id: int, org_id: int = None) -> dict | None:
    """ดึงข้อมูล column เดียว — ถ้าระบุ org_id จะตรวจ ownership ด้วย"""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    try:
        if org_id is not None:
            row = conn.execute("SELECT * FROM kanban_columns WHERE id=? AND org_id=?", (col_id, org_id)).fetchone()
        else:
            row = conn.execute("SELECT * FROM kanban_columns WHERE id=?", (col_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def kanban_update_column(col_id, title=None, color=None):
    conn = _get_conn()
    cursor = conn.cursor()
    if title is not None:
        cursor.execute("UPDATE kanban_columns SET title=? WHERE id=?", (title, col_id))
    if color is not None:
        cursor.execute("UPDATE kanban_columns SET color=? WHERE id=?", (color, col_id))
    conn.commit()
    conn.close()


def kanban_delete_column(col_id):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.execute("DELETE FROM kanban_columns WHERE id=?", (col_id,))
    ok = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return ok


def kanban_add_card(column_id, title, description="", priority="medium", assignee="", due_date="", labels="", color="", created_by="System", is_done=0, checklist=None):
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        cl_json = json.dumps(_parse_checklist_json(checklist), ensure_ascii=False)
        cursor.execute("SELECT COALESCE(MAX(position),0)+1 FROM kanban_cards WHERE column_id=?", (column_id,))
        pos = cursor.fetchone()[0]
        cursor.execute(
            """INSERT INTO kanban_cards (column_id, title, description, priority, assignee, due_date, position, labels, color, created_by, is_done, checklist)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (column_id, title, description, priority, assignee, due_date, pos, labels, color, created_by, int(is_done), cl_json),
        )
        card_id = cursor.lastrowid
        conn.commit()
        return card_id
    finally:
        conn.close()


def kanban_update_card(card_id, **kwargs):
    allowed = {"title", "description", "priority", "assignee", "due_date", "labels", "color", "column_id", "position", "is_done", "checklist"}
    updates = {}
    for k, v in kwargs.items():
        if k not in allowed:
            continue
        if k == "checklist":
            updates[k] = json.dumps(_parse_checklist_json(v), ensure_ascii=False)
        else:
            updates[k] = v
    if not updates:
        return False
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        set_clause = ", ".join(f"{k}=?" for k in updates)
        values = list(updates.values()) + [card_id]
        cursor.execute(f"UPDATE kanban_cards SET {set_clause}, updated_at=CURRENT_TIMESTAMP WHERE id=?", values)
        ok = cursor.rowcount > 0
        conn.commit()
        return ok
    finally:
        conn.close()


def kanban_delete_card(card_id):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM kanban_card_comments WHERE card_id=?", (card_id,))
    cursor.execute("DELETE FROM kanban_cards WHERE id=?", (card_id,))
    ok = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return ok


def kanban_get_card(card_id):
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        cursor.execute("SELECT * FROM kanban_cards WHERE id=?", (card_id,))
        row = cursor.fetchone()
        if not row:
            return None
        card = dict(row)
        cl = _parse_checklist_json(card.get("checklist"))
        card["checklist"] = cl
        card["checklist_total"] = len(cl)
        card["checklist_done"] = sum(1 for x in cl if x["done"])
        return card
    finally:
        conn.close()


def kanban_get_card_comments(card_id: int, org_id: int) -> list[dict]:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        rows = cursor.execute(
            """
            SELECT cc.id, cc.card_id, cc.username, cc.content, cc.created_at,
                   COALESCE(up.display_name, cc.username) AS display_name,
                   COALESCE(up.avatar_url, '') AS avatar_url
            FROM kanban_card_comments cc
            LEFT JOIN user_profiles up ON LOWER(up.username) = LOWER(cc.username)
            WHERE cc.card_id = ? AND cc.org_id = ?
            ORDER BY cc.id ASC
            LIMIT 100
            """,
            (int(card_id), int(org_id)),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def kanban_add_card_comment(card_id: int, org_id: int, username: str, content: str) -> dict:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        _ensure_kanban_boards_and_comments(cursor)
        cursor.execute(
            "INSERT INTO kanban_card_comments (card_id, org_id, username, content) VALUES (?, ?, ?, ?)",
            (int(card_id), int(org_id), username, str(content).strip()[:1000]),
        )
        cid = cursor.lastrowid
        conn.commit()
        row = cursor.execute(
            """
            SELECT cc.id, cc.card_id, cc.username, cc.content, cc.created_at,
                   COALESCE(up.display_name, cc.username) AS display_name,
                   COALESCE(up.avatar_url, '') AS avatar_url
            FROM kanban_card_comments cc
            LEFT JOIN user_profiles up ON LOWER(up.username) = LOWER(cc.username)
            WHERE cc.id = ?
            """,
            (cid,),
        ).fetchone()
        return dict(row) if row else {"id": cid, "card_id": card_id, "username": username, "content": content}
    finally:
        conn.close()

def kanban_move_card(card_id, new_column_id, new_position):
    """Move card and perform full re-index of affected columns to prevent gaps/duplicates."""
    conn = _get_conn()
    cursor = conn.cursor()
    
    # 1. Get current card info
    cursor.execute("SELECT column_id FROM kanban_cards WHERE id=?", (card_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return False
    old_column_id = row[0]

    # 2. Extract the card from everywhere & temporarily set its position to a safe virtual spot
    cursor.execute("UPDATE kanban_cards SET column_id = ?, position = -1 WHERE id = ?", (new_column_id, card_id))

    # 3. Helper to re-index a column
    def reindex_column(col_id, target_card_id=None, target_pos=None):
        cursor.execute("SELECT id FROM kanban_cards WHERE column_id = ? AND id != ? ORDER BY position ASC, id ASC", 
                       (col_id, target_card_id if target_card_id else -1))
        cards = [r[0] for r in cursor.fetchall()]
        
        # Insert target card at target position if this is the new column
        if target_card_id and target_pos is not None:
            cards.insert(max(0, min(len(cards), target_pos)), target_card_id)
            
        # Write back new positions
        for idx, cid in enumerate(cards):
            cursor.execute("UPDATE kanban_cards SET position = ? WHERE id = ?", (idx, cid))

    # 4. Re-index affected columns
    reindex_column(old_column_id)
    if old_column_id != new_column_id:
        reindex_column(new_column_id, card_id, new_position)
    else:
        # If same column, we need to re-index differently because the card is still there
        # but with position -1. The first reindex_column call already ignored it.
        # So we just re-run with the target insertion.
        reindex_column(new_column_id, card_id, new_position)

    conn.commit()
    conn.close()
    return True

def kanban_reorder_columns(order_list, org_id=None):
    """order_list: list of {id, position}"""
    conn = _get_conn()
    cursor = conn.cursor()
    for item in order_list:
        if org_id is not None:
            cursor.execute("UPDATE kanban_columns SET position=? WHERE id=? AND org_id=?", (item["position"], item["id"], org_id))
        else:
            cursor.execute("UPDATE kanban_columns SET position=? WHERE id=?", (item["position"], item["id"]))
    conn.commit()
    conn.close()


KANBAN_EDIT_MODES = ("all", "assignee", "selected", "admin")
KANBAN_DELETE_MODES = ("admin", "selected", "creator")


def _ensure_kanban_permissions_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS kanban_permissions (
            org_id INTEGER PRIMARY KEY,
            edit_mode TEXT NOT NULL DEFAULT 'all',
            allowed_users TEXT DEFAULT '[]',
            allow_member_create INTEGER NOT NULL DEFAULT 1,
            delete_mode TEXT NOT NULL DEFAULT 'admin',
            delete_allowed_users TEXT DEFAULT '[]',
            updated_by TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    for ddl in (
        "ALTER TABLE kanban_permissions ADD COLUMN delete_mode TEXT NOT NULL DEFAULT 'admin'",
        "ALTER TABLE kanban_permissions ADD COLUMN delete_allowed_users TEXT DEFAULT '[]'",
    ):
        try:
            conn.execute(ddl)
        except Exception:
            pass


def _parse_user_list_json(raw) -> list:
    try:
        items = json.loads(raw) if raw else []
        if not isinstance(items, list):
            return []
    except Exception:
        return []
    return [str(u).strip() for u in items if str(u).strip()]


def kanban_get_permissions(org_id: int) -> dict:
    """Return Kanban edit/drag/delete permission settings for an organization."""
    oid = int(org_id or 1)
    conn = _get_conn()
    try:
        _ensure_kanban_permissions_table(conn)
        row = conn.execute(
            "SELECT edit_mode, allowed_users, allow_member_create, delete_mode, delete_allowed_users, updated_by, updated_at "
            "FROM kanban_permissions WHERE org_id = ?",
            (oid,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        return {
            "org_id": oid,
            "edit_mode": "all",
            "allowed_users": [],
            "allow_member_create": True,
            "delete_mode": "admin",
            "delete_allowed_users": [],
            "updated_by": None,
            "updated_at": None,
        }

    mode = row[0] if row[0] in KANBAN_EDIT_MODES else "all"
    users = _parse_user_list_json(row[1])
    del_mode = row[3] if row[3] in KANBAN_DELETE_MODES else "admin"
    del_users = _parse_user_list_json(row[4])
    return {
        "org_id": oid,
        "edit_mode": mode,
        "allowed_users": users,
        "allow_member_create": bool(row[2]) if row[2] is not None else True,
        "delete_mode": del_mode,
        "delete_allowed_users": del_users,
        "updated_by": row[5],
        "updated_at": row[6],
    }


def _dedupe_users(raw_users) -> list:
    seen = set()
    clean = []
    for u in (raw_users or []):
        name = str(u).strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            clean.append(name)
    return clean


def kanban_set_permissions(
    org_id: int,
    edit_mode: str,
    allowed_users: list = None,
    allow_member_create: bool = True,
    updated_by: str = None,
    delete_mode: str = None,
    delete_allowed_users: list = None,
) -> dict:
    """Save Kanban edit/drag/delete permission settings for an organization."""
    oid = int(org_id or 1)
    mode = str(edit_mode or "all").strip().lower()
    if mode not in KANBAN_EDIT_MODES:
        raise ValueError(f"Invalid Kanban edit_mode: {mode}")

    existing = kanban_get_permissions(oid)
    del_mode = str(delete_mode if delete_mode is not None else existing.get("delete_mode", "admin")).strip().lower()
    if del_mode not in KANBAN_DELETE_MODES:
        raise ValueError(f"Invalid Kanban delete_mode: {del_mode}")

    clean_users = _dedupe_users(allowed_users)
    clean_del_users = _dedupe_users(
        delete_allowed_users if delete_allowed_users is not None else existing.get("delete_allowed_users", [])
    )

    conn = _get_conn()
    try:
        _ensure_kanban_permissions_table(conn)
        conn.execute(
            """
            INSERT INTO kanban_permissions (
                org_id, edit_mode, allowed_users, allow_member_create,
                delete_mode, delete_allowed_users, updated_by, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(org_id) DO UPDATE SET
                edit_mode = excluded.edit_mode,
                allowed_users = excluded.allowed_users,
                allow_member_create = excluded.allow_member_create,
                delete_mode = excluded.delete_mode,
                delete_allowed_users = excluded.delete_allowed_users,
                updated_by = excluded.updated_by,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                oid,
                mode,
                json.dumps(clean_users, ensure_ascii=False),
                1 if allow_member_create else 0,
                del_mode,
                json.dumps(clean_del_users, ensure_ascii=False),
                updated_by,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return kanban_get_permissions(oid)


def kanban_can_delete_card(
    org_id: int,
    username: str,
    card: dict,
    policy: dict = None,
    is_admin_override: bool = False,
) -> bool:
    """Check whether username has permission to delete a Kanban card.
    Safe default: delete_mode='admin' means ONLY org admins/owners can delete
    until an org admin explicitly grants delete rights via Kanban permissions."""
    if is_admin_override:
        return True
    if not username or not card:
        return False
    pol = policy or kanban_get_permissions(org_id)
    del_mode = pol.get("delete_mode", "admin")
    u_low = username.strip().lower()
    allowed = {str(x).strip().lower() for x in (pol.get("delete_allowed_users") or [])}

    if del_mode == "admin":
        return False
    if del_mode == "selected":
        return u_low in allowed
    if del_mode == "creator":
        creator = (card.get("created_by") or "").strip().lower()
        return (bool(creator) and creator == u_low) or (u_low in allowed)
    return False


def kanban_can_edit_card(
    org_id: int,
    username: str,
    card: dict,
    policy: dict = None,
    is_admin_override: bool = False,
) -> bool:
    """Check whether username can edit/drag a specific Kanban card under org policy."""
    if is_admin_override:
        return True
    if not username or not card:
        return False
    pol = policy or kanban_get_permissions(org_id)
    mode = pol.get("edit_mode", "all")
    u_low = username.strip().lower()

    if mode == "all":
        return True
    if mode == "admin":
        return False
    if mode == "selected":
        allowed = {str(x).strip().lower() for x in (pol.get("allowed_users") or [])}
        return u_low in allowed
    if mode == "assignee":
        creator = (card.get("created_by") or "").strip().lower()
        if creator and creator == u_low:
            return True
        assignees = {a.strip().lower() for a in (card.get("assignee") or "").split(",") if a.strip()}
        return u_low in assignees
    return False


def kanban_can_create_card(
    org_id: int,
    username: str,
    policy: dict = None,
    is_admin_override: bool = False,
) -> bool:
    """Check whether username can create new Kanban cards in this organization."""
    if is_admin_override:
        return True
    if not username:
        return False
    pol = policy or kanban_get_permissions(org_id)
    mode = pol.get("edit_mode", "all")
    u_low = username.strip().lower()

    if mode == "admin":
        return False
    if mode == "selected":
        allowed = {str(x).strip().lower() for x in (pol.get("allowed_users") or [])}
        return u_low in allowed
    if mode in ("all", "assignee"):
        return bool(pol.get("allow_member_create", True))
    return False


def kanban_can_manage_columns(
    org_id: int,
    username: str,
    policy: dict = None,
    is_admin_override: bool = False,
) -> bool:
    """Check whether username can add or reorder Kanban columns in this organization."""
    if is_admin_override:
        return True
    if not username:
        return False
    pol = policy or kanban_get_permissions(org_id)
    mode = pol.get("edit_mode", "all")
    if mode == "all":
        return True
    if mode == "selected":
        u_low = username.strip().lower()
        return u_low in {str(x).strip().lower() for x in (pol.get("allowed_users") or [])}
    return False

# ─── Wiki CRUD ────────────────────────────────────────

def wiki_get_all_pages(org_id: int = 1) -> list[dict]:
    """Retrieve all wiki pages scoped to an organization."""
    conn = _get_conn()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, slug, title, author, category_id, views, created_at, updated_at FROM wiki_pages WHERE COALESCE(organization_id, org_id) = ? ORDER BY updated_at DESC",
            (org_id,)
        )
        return [dict(r) for r in cursor.fetchall()]
    finally:
        conn.close()

def wiki_get_page(page_id: int = None, slug: str = None, org_id: int = 1) -> dict | None:
    """Retrieve a wiki page by ID or slug within an organization and increment views."""
    conn = _get_conn()
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if page_id:
            cursor.execute("SELECT * FROM wiki_pages WHERE id = ? AND COALESCE(organization_id, org_id) = ?", (page_id, org_id))
        elif slug:
            cursor.execute("SELECT * FROM wiki_pages WHERE slug = ? AND COALESCE(organization_id, org_id) = ?", (slug, org_id))
        else:
            return None
        row = cursor.fetchone()
        res = dict(row) if row else None
        if res:
            cursor.execute("UPDATE wiki_pages SET views = COALESCE(views, 0) + 1 WHERE id = ?", (res["id"],))
            conn.commit()
            res["views"] = (res.get("views") or 0) + 1
        return res
    finally:
        conn.close()

def wiki_create_page(title: str, content: str = "", author: str = "System", category_id: int = None, org_id: int = 1) -> tuple[int, str]:
    """Create a new wiki page with unique slug scoped to an organization."""
    import re, datetime
    slug = re.sub(r"[^a-z0-9-]", "-", title.lower())
    slug = re.sub(r"-+", "-", slug).strip("-") or f"page-{int(datetime.datetime.now().timestamp())}"
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        base_slug = slug
        i = 1
        while True:
            cursor.execute("SELECT id FROM wiki_pages WHERE slug = ? AND COALESCE(organization_id, org_id) = ?", (slug, org_id))
            if not cursor.fetchone():
                break
            slug = f"{base_slug}-{i}"
            i += 1
        cursor.execute(
            "INSERT INTO wiki_pages (slug, title, content, author, category_id, org_id, organization_id, views) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (slug, title, content, author, category_id, org_id, org_id)
        )
        page_id = cursor.lastrowid
        conn.commit()
        return page_id, slug
    finally:
        conn.close()

def wiki_update_page(page_id: int, title: str = None, content: str = None, category_id: int = None, org_id: int = 1) -> bool:
    """Update fields of an existing wiki page belonging to the specified org."""
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        updates = []
        values = []
        if title is not None:
            updates.append("title = ?")
            values.append(title)
        if content is not None:
            updates.append("content = ?")
            values.append(content)
        if category_id is not None:
            updates.append("category_id = ?")
            values.append(category_id)
        if not updates:
            return False
        updates.append("updated_at = CURRENT_TIMESTAMP")
        values.extend([page_id, org_id])
        cursor.execute(f"UPDATE wiki_pages SET {', '.join(updates)} WHERE id = ? AND COALESCE(organization_id, org_id) = ?", values)
        ok = cursor.rowcount > 0
        conn.commit()
        return ok
    finally:
        conn.close()

def wiki_delete_page(page_id: int, org_id: int = 1) -> bool:
    """Delete a wiki page belonging to the specified org."""
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM wiki_pages WHERE id = ? AND COALESCE(organization_id, org_id) = ?", (page_id, org_id))
        ok = cursor.rowcount > 0
        conn.commit()
        return ok
    finally:
        conn.close()
    return ok

def wiki_search(query: str, org_id: int = 1) -> list[dict]:
    """Search wiki pages by title or content within an organization."""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    q = f"%{query}%"
    cursor.execute(
        "SELECT id, slug, title, author, views, updated_at FROM wiki_pages WHERE (title LIKE ? OR content LIKE ?) AND (org_id = ? OR organization_id = ?) ORDER BY updated_at DESC LIMIT 20",
        (q, q, org_id, org_id)
    )
    results = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return results


def get_all_lunch_places():
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM lunch_places ORDER BY id DESC")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_random_lunch():
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM lunch_places ORDER BY RANDOM() LIMIT 1")
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def add_lunch_place(name, type_str="", location="", added_by="Admin"):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO lunch_places (name, type, location, added_by) VALUES (?,?,?,?)", (name, type_str, location, added_by))
    conn.commit()
    conn.close()



# ══════════════════════════════════════════════════════════════
# MEETING NOTES CRUD
# ══════════════════════════════════════════════════════════════

_VALID_MEETING_VISIBILITY = ("org", "admins", "private")


def _clean_meeting_visibility(val: str) -> str:
    v = str(val or "org").strip().lower()
    return v if v in _VALID_MEETING_VISIBILITY else "org"


def meeting_note_can_view(record: dict, viewer: str = "", is_admin: bool = False, is_owner: bool = False) -> bool:
    if not record:
        return False
    if is_owner:
        return True
    vis = _clean_meeting_visibility(record.get("visibility") or "org")
    creator = str(record.get("created_by") or "").strip().lower()
    me = str(viewer or "").strip().lower()
    if vis == "org":
        return True
    if vis == "admins":
        return bool(is_admin) or (bool(me) and creator == me)
    # private: creator or owner only
    return bool(me) and creator == me


def meeting_note_create(org_id: int, data: dict) -> int:
    import json as _j
    vis = _clean_meeting_visibility(data.get("visibility"))
    conn = _get_conn(); cur = conn.cursor()
    cur.execute("""INSERT INTO meeting_notes (org_id, title, audio_filename, transcript, summary, action_items, participants, meeting_date, created_by, visibility)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (org_id, data.get('title',''), data.get('audio_filename',''),
                 data.get('transcript',''), data.get('summary',''),
                 _j.dumps(data.get('action_items',[])),
                 data.get('participants',''), data.get('meeting_date',''), data.get('created_by',''), vis))
    mid = cur.lastrowid; conn.commit(); conn.close(); return mid

def meeting_note_list(org_id: int, viewer: str = None, is_admin: bool = False, is_owner: bool = False) -> list:
    import json as _j
    conn = _get_conn(); conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM meeting_notes WHERE org_id=? ORDER BY created_at DESC", (org_id,)).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d['visibility'] = _clean_meeting_visibility(d.get('visibility'))
        if viewer is not None and not meeting_note_can_view(d, viewer=viewer, is_admin=is_admin, is_owner=is_owner):
            continue
        try: d['action_items'] = _j.loads(d.get('action_items') or '[]')
        except (ValueError, TypeError): d['action_items'] = []
        result.append(d)
    return result

def meeting_note_get(mid: int, org_id: int) -> dict | None:
    conn = _get_conn(); conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM meeting_notes WHERE id=? AND org_id=?", (mid, org_id)).fetchone()
    conn.close()
    if not row: return None
    d = dict(row)
    d['visibility'] = _clean_meeting_visibility(d.get('visibility'))
    try: d['action_items'] = _j.loads(d.get('action_items') or '[]')
    except (ValueError, TypeError): d['action_items'] = []
    return d

def meeting_note_update(mid: int, org_id: int, data: dict) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    existing = cur.execute("SELECT title, transcript, summary, action_items, participants, meeting_date, wiki_page_id, visibility FROM meeting_notes WHERE id=? AND org_id=?", (mid, org_id)).fetchone()
    if not existing:
        conn.close()
        return False
    title = data.get('title', existing[0])
    transcript = data.get('transcript', existing[1])
    summary = data.get('summary', existing[2])
    action_items_raw = _j.dumps(data['action_items']) if 'action_items' in data else (existing[3] or '[]')
    participants = data.get('participants', existing[4])
    meeting_date = data.get('meeting_date', existing[5])
    wiki_page_id = data.get('wiki_page_id', existing[6])
    visibility = _clean_meeting_visibility(data.get('visibility', existing[7]))
    cur.execute("""UPDATE meeting_notes SET title=?, transcript=?, summary=?, action_items=?, participants=?, meeting_date=?, wiki_page_id=?, visibility=?
                   WHERE id=? AND org_id=?""",
                (title, transcript, summary, action_items_raw, participants, meeting_date, wiki_page_id, visibility, mid, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok

def meeting_note_delete(mid: int, org_id: int) -> bool:
    conn = _get_conn(); cur = conn.cursor()
    cur.execute("DELETE FROM meeting_notes WHERE id=? AND org_id=?", (mid, org_id))
    ok = cur.rowcount > 0; conn.commit(); conn.close(); return ok




# ══════════════════════════════════════════════════════
# Wiki & Kanban & Posts Database Helpers
# ══════════════════════════════════════════════════════

def get_all_posts(org_id: int = 1) -> list[dict]:
    """Retrieve social posts for an organization."""
    return get_posts(category=None, org_id=org_id)

def get_post_by_id(pid: int) -> dict | None:
    return get_post(pid)



# NOTE: kanban_get_card / kanban_get_column / kanban_update_card are defined once above.
# (Duplicate definitions were removed: the later get_column returned a fake column for any
# id, defeating org-ownership checks, and the later update_card dropped labels/color.)


# ══════════════════════════════════════════════════════
# Per-Org Custom Content Categories (Feed & Calendar)
# ══════════════════════════════════════════════════════

_VALID_CONTENT_SCOPES = ("feed", "calendar")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_CONTENT_CATEGORIES = {
    "feed": [
        # (slug, label, color, sort_order, is_system, is_default)
        ("General", "ทั่วไป", "#64748b", 10, 1, 1),
        ("Meeting", "ประชุม", "#3b82f6", 20, 0, 0),
        ("Event", "กิจกรรม", "#8b5cf6", 30, 0, 0),
        ("Holiday", "วันหยุด", "#ef4444", 40, 0, 0),
    ],
    "calendar": [
        ("Meeting", "ประชุม", "#3b82f6", 10, 0, 0),
        ("Task", "งาน", "#10b981", 20, 1, 0),
        ("Event", "กิจกรรม", "#8b5cf6", 30, 1, 1),
        ("Holiday", "วันหยุด", "#ef4444", 40, 0, 0),
    ],
}

_BUILTIN_CATEGORY_LABELS = {
    "General": "ทั่วไป",
    "Meeting": "ประชุม",
    "Event": "กิจกรรม",
    "Task": "งาน",
    "Holiday": "วันหยุด",
    "Announcement": "ประกาศ",
}


def _ensure_org_content_categories_cur(cur, org_id: int, scope: str) -> None:
    """Seed default categories once per (org_id, scope); always guarantee locked system rows exist."""
    if scope not in _VALID_CONTENT_SCOPES or not org_id:
        return
    defaults = DEFAULT_CONTENT_CATEGORIES[scope]
    cnt = cur.execute(
        "SELECT COUNT(*) FROM org_content_categories WHERE organization_id = ? AND scope = ?",
        (org_id, scope),
    ).fetchone()[0]
    if cnt == 0:
        for slug, label, color, sort_order, is_system, is_default in defaults:
            cur.execute("""
                INSERT OR IGNORE INTO org_content_categories
                    (organization_id, scope, slug, label, color, sort_order, is_system, is_default, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'system')
            """, (org_id, scope, slug, label, color, sort_order, is_system, is_default))
    else:
        # Always guarantee locked system/default rows exist (never re-add user-deleted non-system rows)
        for slug, label, color, sort_order, is_system, is_default in defaults:
            if is_system or is_default:
                cur.execute("""
                    INSERT OR IGNORE INTO org_content_categories
                        (organization_id, scope, slug, label, color, sort_order, is_system, is_default, created_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'system')
                """, (org_id, scope, slug, label, color, sort_order, is_system, is_default))


def get_org_content_categories(org_id: int, scope: str) -> list[dict]:
    """Return per-org categories for scope ('feed' or 'calendar') with live item_count."""
    if scope not in _VALID_CONTENT_SCOPES or not org_id:
        return []
    conn = _get_conn()
    cur = conn.cursor()
    try:
        _ensure_org_content_categories_cur(cur, org_id, scope)
        conn.commit()
        rows = cur.execute("""
            SELECT id, organization_id, scope, slug, label, color, sort_order, is_system, is_default, created_by, created_at
            FROM org_content_categories
            WHERE organization_id = ? AND scope = ?
            ORDER BY sort_order ASC, id ASC
        """, (org_id, scope)).fetchall()

        # Live item counts scoped strictly to this org_id
        counts = {}
        if scope == "feed":
            for cat, cnt in cur.execute(
                "SELECT COALESCE(NULLIF(TRIM(category), ''), 'General'), COUNT(*) FROM posts WHERE organization_id = ? GROUP BY 1",
                (org_id,),
            ).fetchall():
                counts[cat] = int(cnt)
        else:
            for cat, cnt in cur.execute(
                "SELECT COALESCE(NULLIF(TRIM(category), ''), 'Event'), COUNT(*) FROM schedules WHERE organization_id = ? GROUP BY 1",
                (org_id,),
            ).fetchall():
                counts[cat] = int(cnt)

        out = []
        for r in rows:
            slug = r[3]
            item_cnt = counts.get(slug, 0)
            if scope == "feed" and slug == "General":
                item_cnt += counts.get("ทั่วไป", 0)
            out.append({
                "id": r[0],
                "organization_id": r[1],
                "scope": r[2],
                "slug": slug,
                "label": r[4],
                "color": r[5] or "#3b82f6",
                "sort_order": int(r[6] or 0),
                "is_system": bool(r[7]),
                "is_default": bool(r[8]),
                "created_by": r[9] or "",
                "created_at": r[10] or "",
                "item_count": item_cnt,
            })
        return out
    finally:
        conn.close()


def create_org_content_category(org_id: int, scope: str, label: str, color: str = "#3b82f6", created_by: str = "") -> tuple[dict | None, str | None]:
    """Create a new custom category strictly inside org_id for scope ('feed' or 'calendar')."""
    if scope not in _VALID_CONTENT_SCOPES:
        return None, "ประเภทหมวดหมู่ไม่ถูกต้อง (ต้องเป็น feed หรือ calendar)"
    if not org_id:
        return None, "ไม่พบองค์กร"
    from db.sanitize import clean_label
    label_clean = (clean_label(label, 40) or "").strip()
    if not label_clean:
        return None, "กรุณาระบุชื่อหมวดหมู่"
    if len(label_clean) > 40:
        label_clean = label_clean[:40]
    color_clean = (color or "#3b82f6").strip()
    if not _HEX_COLOR_RE.match(color_clean):
        color_clean = "#3b82f6"

    conn = _get_conn()
    cur = conn.cursor()
    try:
        _ensure_org_content_categories_cur(cur, org_id, scope)
        total = cur.execute(
            "SELECT COUNT(*) FROM org_content_categories WHERE organization_id = ? AND scope = ?",
            (org_id, scope),
        ).fetchone()[0]
        if total >= 30:
            return None, "สร้างหมวดหมู่ได้สูงสุด 30 หมวดต่อองค์กร"
        dup = cur.execute(
            "SELECT id FROM org_content_categories WHERE organization_id = ? AND scope = ? AND LOWER(TRIM(label)) = LOWER(?)",
            (org_id, scope, label_clean),
        ).fetchone()
        if dup:
            return None, f"มีหมวดหมู่ชื่อ '{label_clean}' อยู่แล้วในองค์กรนี้"

        max_sort = cur.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM org_content_categories WHERE organization_id = ? AND scope = ?",
            (org_id, scope),
        ).fetchone()[0]
        slug = f"cat_{secrets.token_hex(4)}"
        cur.execute("""
            INSERT INTO org_content_categories
                (organization_id, scope, slug, label, color, sort_order, is_system, is_default, created_by)
            VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?)
        """, (org_id, scope, slug, label_clean, color_clean, int(max_sort) + 10, created_by or ""))
        cat_id = cur.lastrowid
        conn.commit()
        return {
            "id": cat_id,
            "organization_id": org_id,
            "scope": scope,
            "slug": slug,
            "label": label_clean,
            "color": color_clean,
            "sort_order": int(max_sort) + 10,
            "is_system": False,
            "is_default": False,
            "created_by": created_by or "",
            "item_count": 0,
        }, None
    except Exception as e:
        conn.rollback()
        return None, str(e)
    finally:
        conn.close()


def update_org_content_category(org_id: int, cat_id: int, label: str = None, color: str = None, sort_order: int = None) -> tuple[dict | None, str | None]:
    """Rename or recolor a category inside org_id. Immutable slug ensures existing items never orphan."""
    if not org_id or not cat_id:
        return None, "ข้อมูลไม่ครบถ้วน"
    conn = _get_conn()
    cur = conn.cursor()
    try:
        row = cur.execute(
            "SELECT id, scope, slug, label, color, sort_order, is_system, is_default FROM org_content_categories WHERE id = ? AND organization_id = ?",
            (cat_id, org_id),
        ).fetchone()
        if not row:
            return None, "ไม่พบหมวดหมู่ในองค์กรนี้"
        scope, slug, cur_label, cur_color, cur_sort, is_sys, is_def = row[1], row[2], row[3], row[4], row[5], row[6], row[7]

        new_label = cur_label
        if label is not None:
            from db.sanitize import clean_label
            cleaned = (clean_label(label, 40) or "").strip()
            if not cleaned:
                return None, "ชื่อหมวดหมู่ห้ามว่าง"
            if cleaned.lower() != (cur_label or "").lower():
                dup = cur.execute(
                    "SELECT id FROM org_content_categories WHERE organization_id = ? AND scope = ? AND LOWER(TRIM(label)) = LOWER(?) AND id != ?",
                    (org_id, scope, cleaned, cat_id),
                ).fetchone()
                if dup:
                    return None, f"มีหมวดหมู่ชื่อ '{cleaned}' อยู่แล้วในองค์กรนี้"
            new_label = cleaned

        new_color = cur_color or "#3b82f6"
        if color is not None:
            c_clean = str(color).strip()
            if _HEX_COLOR_RE.match(c_clean):
                new_color = c_clean

        new_sort = int(cur_sort or 0)
        if sort_order is not None:
            try:
                new_sort = int(sort_order)
            except (TypeError, ValueError):
                pass

        cur.execute(
            "UPDATE org_content_categories SET label = ?, color = ?, sort_order = ? WHERE id = ? AND organization_id = ?",
            (new_label, new_color, new_sort, cat_id, org_id),
        )
        conn.commit()
        return {
            "id": cat_id,
            "organization_id": org_id,
            "scope": scope,
            "slug": slug,
            "label": new_label,
            "color": new_color,
            "sort_order": new_sort,
            "is_system": bool(is_sys),
            "is_default": bool(is_def),
        }, None
    except Exception as e:
        conn.rollback()
        return None, str(e)
    finally:
        conn.close()


def delete_org_content_category(org_id: int, cat_id: int, reassign_to: str = None, actor: str = "") -> tuple[dict | None, str | None]:
    """Atomically move all posts/schedules in org_id from this category to reassign_to (or default),
    then delete the category. Never deletes posts or schedules; never touches other organizations.
    """
    if not org_id or not cat_id:
        return None, "ข้อมูลไม่ครบถ้วน"

    from .connection import _resolve_db_path
    conn = sqlite3.connect(_resolve_db_path(), timeout=30, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()
    try:
        cur.execute("BEGIN IMMEDIATE")
        row = cur.execute(
            "SELECT id, scope, slug, label, is_system, is_default FROM org_content_categories WHERE id = ? AND organization_id = ?",
            (cat_id, org_id),
        ).fetchone()
        if not row:
            cur.execute("ROLLBACK")
            return None, "ไม่พบหมวดหมู่ที่ต้องการลบในองค์กรนี้"

        _, scope, slug, label, is_system, is_default = row
        if is_system or is_default:
            cur.execute("ROLLBACK")
            return None, f"หมวดหมู่ระบบ '{label}' ไม่สามารถลบได้ (สามารถเปลี่ยนชื่อหรือสีแทนได้)"

        # Resolve target category strictly within the same (org_id, scope)
        target_slug = (reassign_to or "").strip()
        target_label = ""
        if target_slug:
            if target_slug == slug:
                cur.execute("ROLLBACK")
                return None, "ไม่สามารถย้ายรายการไปยังหมวดหมู่ที่กำลังจะลบได้"
            trow = cur.execute(
                "SELECT slug, label FROM org_content_categories WHERE organization_id = ? AND scope = ? AND slug = ?",
                (org_id, scope, target_slug),
            ).fetchone()
            if not trow:
                cur.execute("ROLLBACK")
                return None, "ไม่พบหมวดหมู่ปลายทางในองค์กรนี้"
            target_slug, target_label = trow[0], trow[1]
        else:
            drow = cur.execute(
                "SELECT slug, label FROM org_content_categories WHERE organization_id = ? AND scope = ? AND is_default = 1 LIMIT 1",
                (org_id, scope),
            ).fetchone()
            if drow:
                target_slug, target_label = drow[0], drow[1]
            else:
                target_slug = "General" if scope == "feed" else "Event"
                target_label = _BUILTIN_CATEGORY_LABELS.get(target_slug, target_slug)

        # Move all items in THIS org ONLY before deleting the category
        if scope == "feed":
            cur.execute(
                "UPDATE posts SET category = ? WHERE organization_id = ? AND category = ?",
                (target_slug, org_id, slug),
            )
            moved_count = cur.rowcount
        else:
            cur.execute(
                "UPDATE schedules SET category = ? WHERE organization_id = ? AND category = ?",
                (target_slug, org_id, slug),
            )
            moved_count = cur.rowcount

        cur.execute(
            "DELETE FROM org_content_categories WHERE id = ? AND organization_id = ?",
            (cat_id, org_id),
        )
        cur.execute("COMMIT")

        # Audit log outside the IMMEDIATE lock
        try:
            from db.settings import log_event
            log_event(
                "CONTENT_CATEGORY_DELETED",
                user=actor or "System",
                org_id=org_id,
                details=f"Deleted {scope} category '{label}' ({slug}), moved {moved_count} items -> '{target_label}' ({target_slug})",
            )
        except Exception:
            pass

        return {
            "deleted_id": cat_id,
            "deleted_slug": slug,
            "deleted_label": label,
            "scope": scope,
            "moved_count": moved_count,
            "reassigned_to": target_slug,
            "reassigned_label": target_label,
        }, None
    except Exception as e:
        try:
            cur.execute("ROLLBACK")
        except Exception:
            pass
        return None, str(e)
    finally:
        conn.close()


def resolve_category_label(org_id: int, scope: str, slug: str) -> str:
    """Resolve human-readable Thai/custom label for a category slug inside org_id."""
    s = (slug or "").strip()
    if not s:
        return "ทั่วไป" if scope == "feed" else "กิจกรรม"
    if org_id and scope in _VALID_CONTENT_SCOPES:
        try:
            conn = _get_conn()
            row = conn.execute(
                "SELECT label FROM org_content_categories WHERE organization_id = ? AND scope = ? AND slug = ? LIMIT 1",
                (org_id, scope, s),
            ).fetchone()
            conn.close()
            if row and row[0]:
                return row[0]
        except Exception:
            pass
    return _BUILTIN_CATEGORY_LABELS.get(s, s)





