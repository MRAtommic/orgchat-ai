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


def get_user_orgs(username: str) -> list:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT o.id, o.name, o.slug, o.plan, om.role
        FROM organizations o
        JOIN organization_members om ON o.id = om.organization_id
        WHERE om.username = ? COLLATE NOCASE
        ORDER BY o.id
    """, (username,))
    rows = cursor.fetchall()
    conn.close()
    return [{"id": r[0], "name": r[1], "slug": r[2], "plan": r[3], "role": r[4]} for r in rows]


def get_org(org_id: int) -> dict | None:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, slug, plan, max_users, trial_ends_at, created_at FROM organizations WHERE id = ?", (org_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    return {"id": row[0], "name": row[1], "slug": row[2], "plan": row[3],
            "max_users": row[4], "trial_ends_at": row[5], "created_at": row[6]}

get_organization_by_id = get_org


def get_org_stripe_info(org_id: int) -> dict:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT stripe_customer_id, stripe_subscription_id FROM organizations WHERE id=?",
        (org_id,)
    )
    row = cursor.fetchone()
    conn.close()
    if row:
        return {"customer_id": row[0], "subscription_id": row[1]}
    return {"customer_id": None, "subscription_id": None}


def set_org_stripe_info(org_id: int, customer_id: str, subscription_id: str = None,
                         plan_expires_at: str = None):
    conn = _get_conn()
    conn.execute(
        """UPDATE organizations
           SET stripe_customer_id=?, stripe_subscription_id=?,
               plan_expires_at=COALESCE(?, plan_expires_at)
           WHERE id=?""",
        (customer_id, subscription_id, plan_expires_at, org_id),
    )
    conn.commit()
    conn.close()


def get_org_member_count(org_id: int) -> int:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM organization_members WHERE organization_id = ?", (org_id,))
    count = cursor.fetchone()[0]
    conn.close()
    return count


def get_all_orgs_with_stats() -> list:
    """Admin view: all orgs with plan, member count, and this-month usage."""
    from datetime import date
    ym = date.today().strftime("%Y-%m")
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT
            o.id, o.name, o.slug,
            COALESCE(o.plan, 'free')       AS plan,
            o.plan_expires_at,
            o.stripe_customer_id,
            o.created_at,
            COUNT(DISTINCT om.username)    AS member_count,
            COALESCE(ut.expense_count, 0)  AS expense_count,
            COALESCE(ut.ai_query_count, 0) AS ai_query_count
        FROM organizations o
        LEFT JOIN organization_members om ON om.organization_id = o.id
        LEFT JOIN usage_tracking ut ON ut.org_id = o.id AND ut.year_month = ?
        GROUP BY o.id
        ORDER BY o.id
    """, (ym,))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_org_id_by_line_group(group_id: str) -> int | None:
    """Multi-tenant: map LINE group_id → org_id"""
    conn = _get_conn()
    cur = conn.cursor()
    # First check direct org_id mapping
    cur.execute("SELECT org_id, owner_username FROM line_group_mappings WHERE group_id = ?", (group_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    if row[0]:  # has explicit org_id
        return int(row[0])
    # Fallback: derive from owner's primary org
    return get_user_primary_org_id(row[1])


def get_org_id_by_line_user(line_user_id: str) -> int | None:
    """Multi-tenant: map LINE user_id → active org_id (honors user_profiles.active_line_org_id if still a member)."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT username, active_line_org_id FROM user_profiles WHERE line_user_id = ? OR line_login_id = ?",
        (line_user_id, line_user_id)
    )
    row = cur.fetchone()
    if not row:
        conn.close()
        return None
    username = row[0]
    active_org = row[1]
    if active_org is not None:
        cur.execute(
            "SELECT 1 FROM organization_members WHERE organization_id = ? AND username = ? COLLATE NOCASE",
            (int(active_org), username)
        )
        if cur.fetchone():
            conn.close()
            return int(active_org)
    conn.close()
    return get_user_primary_org_id(username)


def set_user_active_line_org(username: str, org_id: int) -> bool:
    """Persist the active organization for 1-on-1 LINE DM commands/uploads."""
    if not username or not org_id:
        return False
    conn = _get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT 1 FROM organization_members WHERE organization_id = ? AND username = ? COLLATE NOCASE",
            (int(org_id), username)
        )
        if not cur.fetchone():
            return False
        cur.execute("INSERT OR IGNORE INTO user_profiles (username) VALUES (?)", (username,))
        cur.execute(
            "UPDATE user_profiles SET active_line_org_id = ? WHERE username = ? COLLATE NOCASE",
            (int(org_id), username)
        )
        conn.commit()
        return True
    finally:
        conn.close()


def count_orgs_owned_by(username: str) -> int:
    """Count organizations where the user is owner (or earliest admin if owner_username is NULL)."""
    if not username:
        return 0
    conn = _get_conn()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT COUNT(*) FROM organizations
            WHERE owner_username = ? COLLATE NOCASE
        """, (username,))
        row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0
    finally:
        conn.close()


def get_user_primary_org_id(username: str) -> int | None:
    """Get the first (primary) org_id a user belongs to."""
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT organization_id FROM organization_members WHERE username = ? COLLATE NOCASE ORDER BY organization_id LIMIT 1",
        (username,)
    )
    row = cur.fetchone()
    conn.close()
    return int(row[0]) if row else None


@db_transaction_retry()
def register_line_group(group_id: str, org_id: int, owner_username: str, group_name: str = None):
    """Register or update a LINE group → org mapping."""
    conn = _get_conn()
    conn.execute("""
        INSERT INTO line_group_mappings (group_id, org_id, owner_username, group_name)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(group_id) DO UPDATE SET
            org_id = excluded.org_id,
            owner_username = excluded.owner_username,
            group_name = COALESCE(excluded.group_name, group_name)
    """, (group_id, org_id, owner_username, group_name))
    conn.commit()
    conn.close()


def get_line_groups_for_org(org_id: int, only_enabled: bool = True) -> list:
    """List all LINE groups registered to an org."""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    query = "SELECT group_id, group_name, owner_username, created_at, line_real_name, line_picture_url, bot_enabled, default_folder_id, default_folder_name FROM line_group_mappings WHERE org_id = ?"
    if only_enabled:
        query += " AND COALESCE(bot_enabled, 1) = 1"
    query += " ORDER BY created_at DESC"
    cur.execute(query, (org_id,))
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_linked_line_users_for_org(org_id: int = None) -> list:
    """Returns a list of unique line_user_id strings that are linked to active users in the given org (or all orgs if org_id is None)."""
    try:
        conn = _get_conn()
        cur = conn.cursor()
        if org_id is not None:
            cur.execute("""
                SELECT DISTINCT up.line_user_id
                FROM organization_members om
                JOIN user_profiles up ON om.username = up.username
                LEFT JOIN user_settings s ON om.username = s.username
                WHERE om.organization_id = ?
                  AND up.line_user_id IS NOT NULL
                  AND up.line_user_id != ''
                  AND COALESCE(s.is_active, 1) = 1
            """, (org_id,))
        else:
            cur.execute("""
                SELECT DISTINCT up.line_user_id
                FROM user_profiles up
                LEFT JOIN user_settings s ON up.username = s.username
                WHERE up.line_user_id IS NOT NULL
                  AND up.line_user_id != ''
                  AND COALESCE(s.is_active, 1) = 1
            """)
        rows = cur.fetchall()
        conn.close()
        return [r[0] for r in rows if r and r[0]]
    except Exception as e:
        logger.error(f"Error fetching linked line users for org {org_id}: {e}")
        return []



def update_line_group_real_info(group_id: str, real_name: str, picture_url: str = None):
    """Update the real LINE group name and picture fetched from LINE API."""
    conn = _get_conn()
    conn.execute(
        "UPDATE line_group_mappings SET line_real_name=?, line_picture_url=? WHERE group_id=?",
        (real_name, picture_url, group_id)
    )
    conn.commit()
    conn.close()


def signup_create_user_and_org(username: str, password: str, display_name: str, org_name: str) -> tuple:
    """
    Atomically creates user + org in a single transaction.
    Returns (org_id, slug). Raises ValueError("username_exists") or other exceptions on failure.
    """
    import re as _re
    hashed_pw = hash_password(password)
    slug = _re.sub(r'[^a-z0-9]+', '-', org_name.lower()).strip('-') or 'org'

    conn = _get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT username FROM user_profiles WHERE username = ? COLLATE NOCASE", (username,))
        if cursor.fetchone():
            raise ValueError("username_exists")

        base_slug = slug
        suffix = 1
        while True:
            cursor.execute("SELECT id FROM organizations WHERE slug = ?", (slug,))
            if not cursor.fetchone():
                break
            slug = f"{base_slug}-{suffix}"
            suffix += 1

        cursor.execute(
            "INSERT INTO user_profiles (username, display_name, department) VALUES (?, ?, 'General')",
            (username, display_name),
        )
        cursor.execute(
            "INSERT INTO user_settings (username, role, custom_password, can_view_kb, can_edit_kb, can_delete_kb, is_active) VALUES (?, 'user', ?, 1, 1, 1, 1)",
            (username, hashed_pw),
        )
        cursor.execute("INSERT INTO organizations (name, slug, owner_username) VALUES (?, ?, ?)", (org_name, slug, username))
        org_id = cursor.lastrowid
        cursor.execute(
            "INSERT OR IGNORE INTO organization_members (organization_id, username, role) VALUES (?, ?, 'admin')",
            (org_id, username),
        )
        cursor.execute("""
            INSERT OR REPLACE INTO org_member_settings (
                organization_id, username, department, position, is_active,
                can_view_kb, can_edit_kb, can_delete_kb, can_view_financial,
                can_manage_sales, can_manage_leave, can_view_leave_calendar, can_manage_attendance, can_issue_salary_cert,
                can_use_ai, can_claim_expense,
                can_broadcast_line, can_manage_peak, line_permissions
            ) VALUES (?, ?, 'ผู้บริหาร', 'Owner', 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 'report,links,reconcile,search,folder,leave')
        """, (org_id, username))
        try:
            cursor.execute(
                "INSERT OR IGNORE INTO organization_departments (organization_id, name, color) VALUES (?, 'ผู้บริหาร', '#8b5cf6')",
                (org_id,),
            )
        except Exception:
            pass
        # Create organization default room and add the user
        cursor.execute(
            "INSERT INTO chat_rooms (name, owner, organization_id) VALUES ('กลุ่มทั่วไป', 'system', ?)",
            (org_id,)
        )
        default_room_id = cursor.lastrowid
        cursor.execute(
            "INSERT OR IGNORE INTO room_members (room_id, username) VALUES (?, ?)",
            (default_room_id, username)
        )
        conn.commit()
        return org_id, slug
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()



def signup_create_user_and_join_org(
    username: str, password: str, display_name: str,
    org_id: int, role: str = "member", email: str = "", invited_by: str = "system"
) -> None:
    """Creates a user account and adds them to an existing org (no new org created).
    Raises ValueError('username_exists') if taken, or other exceptions on failure.
    """
    hashed_pw = hash_password(password)
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT username FROM user_profiles WHERE username = ? COLLATE NOCASE", (username,))
        if cursor.fetchone():
            raise ValueError("username_exists")
        cursor.execute(
            "INSERT INTO user_profiles (username, display_name, department) VALUES (?, ?, 'General')",
            (username, display_name),
        )
        cursor.execute(
            "INSERT INTO user_settings (username, role, custom_password, email, can_view_kb, can_edit_kb, can_delete_kb, is_active) VALUES (?, 'user', ?, ?, 0, 0, 0, 1)",
            (username, hashed_pw, email),
        )
        cursor.execute(
            "INSERT OR IGNORE INTO organization_members (organization_id, username, role, invited_by) VALUES (?, ?, ?, ?)",
            (org_id, username, role, invited_by),
        )
        is_adm = 1 if role == "admin" else 0
        cursor.execute("""
            INSERT OR IGNORE INTO org_member_settings (
                organization_id, username, department, is_active,
                can_view_kb, can_edit_kb, can_delete_kb, can_view_financial,
                can_manage_sales, can_manage_leave, can_view_leave_calendar, can_manage_attendance, can_issue_salary_cert,
                can_use_ai, can_claim_expense,
                can_broadcast_line, can_manage_peak
            ) VALUES (?, ?, 'General', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
        """, (org_id, username, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm))
        
        # Get default room for this organization or create one if missing
        cursor.execute(
            "SELECT id FROM chat_rooms WHERE organization_id = ? ORDER BY id ASC LIMIT 1",
            (org_id,)
        )
        room_row = cursor.fetchone()
        if room_row:
            default_room_id = room_row[0]
        else:
            cursor.execute(
                "INSERT INTO chat_rooms (name, owner, organization_id) VALUES ('กลุ่มทั่วไป', 'system', ?)",
                (org_id,)
            )
            default_room_id = cursor.lastrowid

        cursor.execute(
            "INSERT OR IGNORE INTO room_members (room_id, username) VALUES (?, ?)",
            (default_room_id, username)
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()



def create_organization(name: str, owner_username: str) -> tuple:
    import re
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'org'
    conn = _get_conn()
    cursor = conn.cursor()
    base_slug = slug
    suffix = 1
    while True:
        cursor.execute("SELECT id FROM organizations WHERE slug = ?", (slug,))
        if not cursor.fetchone():
            break
        slug = f"{base_slug}-{suffix}"
        suffix += 1
    cursor.execute("INSERT INTO organizations (name, slug, owner_username) VALUES (?, ?, ?)", (name, slug, owner_username))
    org_id = cursor.lastrowid
    cursor.execute("""
        INSERT OR IGNORE INTO organization_members (organization_id, username, role)
        VALUES (?, ?, 'admin')
    """, (org_id, owner_username))
    cursor.execute("""
        INSERT OR IGNORE INTO user_settings (username, role, is_active)
        VALUES (?, 'user', 1)
    """, (owner_username,))
    cursor.execute("""
        INSERT OR REPLACE INTO org_member_settings (
            organization_id, username, department, position, is_active,
            can_view_kb, can_edit_kb, can_delete_kb, can_view_financial,
            can_manage_sales, can_manage_leave, can_view_leave_calendar, can_manage_attendance, can_issue_salary_cert,
            can_use_ai, can_claim_expense,
            can_broadcast_line, can_manage_peak, line_permissions
        ) VALUES (?, ?, 'ผู้บริหาร', 'Owner', 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 'report,links,reconcile,search,folder,leave')
    """, (org_id, owner_username))
    try:
        cursor.execute(
            "INSERT OR IGNORE INTO organization_departments (organization_id, name, color) VALUES (?, 'ผู้บริหาร', '#8b5cf6')",
            (org_id,),
        )
    except Exception:
        pass
    
    # Create default room for this organization and add the owner
    cursor.execute(
        "INSERT INTO chat_rooms (name, owner, organization_id) VALUES ('กลุ่มทั่วไป', 'system', ?)",
        (org_id,)
    )
    default_room_id = cursor.lastrowid
    cursor.execute(
        "INSERT OR IGNORE INTO room_members (room_id, username) VALUES (?, ?)",
        (default_room_id, owner_username)
    )
    
    conn.commit()
    conn.close()
    return org_id, slug

create_org = create_organization


ORG_FEATURE_PERMISSIONS = (
    "can_view_kb",
    "can_edit_kb",
    "can_delete_kb",
    "can_view_financial",
    "can_manage_sales",
    "can_manage_leave",
    "can_view_leave_calendar",
    "can_manage_attendance",
    "can_issue_salary_cert",
    "can_broadcast_line",
    "can_manage_peak",
)


def normalize_kb_permissions(perms: dict) -> dict:
    """Enforce KB permission hierarchy: view >= edit >= delete.
    - delete=True  => edit=True, view=True
    - edit=True    => view=True
    - view=False   => edit=False, delete=False
    - edit=False   => delete=False
    Only mutates keys when at least one KB key is present in perms.
    """
    if not isinstance(perms, dict):
        return perms
    kb_keys = ("can_view_kb", "can_edit_kb", "can_delete_kb")
    if not any(k in perms for k in kb_keys):
        return perms
    out = dict(perms)
    v = bool(out.get("can_view_kb", False))
    e = bool(out.get("can_edit_kb", False))
    d = bool(out.get("can_delete_kb", False))
    if d:
        e = True
        v = True
    elif e:
        v = True
    if not v:
        e = False
        d = False
    elif not e:
        d = False
    out["can_view_kb"] = v
    out["can_edit_kb"] = e
    out["can_delete_kb"] = d
    return out


def add_org_member(org_id: int, username: str, role: str = 'member', invited_by: str = None, department: str = None):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR IGNORE INTO organization_members (organization_id, username, role, invited_by)
        VALUES (?, ?, ?, ?)
    """, (org_id, username, role, invited_by))
    cursor.execute("""
        INSERT OR IGNORE INTO user_settings (username, role, is_active)
        VALUES (?, 'user', 1)
    """, (username,))
    is_adm = 1 if role == 'admin' else 0
    cursor.execute("""
        INSERT OR IGNORE INTO org_member_settings (
            organization_id, username, department, is_active,
            can_view_kb, can_edit_kb, can_delete_kb, can_view_financial,
            can_manage_sales, can_manage_leave, can_view_leave_calendar, can_manage_attendance, can_issue_salary_cert,
            can_use_ai, can_claim_expense,
            can_broadcast_line, can_manage_peak
        ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
    """, (org_id, username, department or 'General', is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm))
    conn.commit()
    conn.close()


def add_org_member_with_quota(org_id: int, username: str, role: str,
                               invited_by: str, max_users: int) -> tuple[bool, str]:
    """Atomically check member quota then insert.
    Returns (True, "") on success, (False, reason) if quota exceeded or already member.
    Uses BEGIN IMMEDIATE so concurrent invites can't both slip past the limit.
    """
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()
    try:
        cur.execute("BEGIN IMMEDIATE")
        if max_users != -1:
            count = cur.execute(
                "SELECT COUNT(*) FROM organization_members WHERE organization_id = ?", (org_id,)
            ).fetchone()[0]
            if count >= max_users:
                cur.execute("ROLLBACK")
                return False, "quota_exceeded"
        cur.execute(
            "INSERT OR IGNORE INTO organization_members (organization_id, username, role, invited_by) VALUES (?, ?, ?, ?)",
            (org_id, username, role, invited_by),
        )
        cur.execute(
            "INSERT OR IGNORE INTO user_settings (username, role, is_active) VALUES (?, 'user', 1)",
            (username,),
        )
        is_adm = 1 if role == 'admin' else 0
        cur.execute("""
            INSERT OR IGNORE INTO org_member_settings (
                organization_id, username, department, is_active,
                can_view_kb, can_edit_kb, can_delete_kb, can_view_financial,
                can_manage_sales, can_manage_leave, can_view_leave_calendar, can_manage_attendance, can_issue_salary_cert,
                can_use_ai, can_claim_expense,
                can_broadcast_line, can_manage_peak
            ) VALUES (?, ?, 'General', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
        """, (org_id, username, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm, is_adm))
        # Auto-add to the org's default chat room (matches signup_create_user_and_join_org behavior)
        default_room = cur.execute(
            "SELECT id FROM chat_rooms WHERE organization_id = ? ORDER BY id ASC LIMIT 1",
            (org_id,)
        ).fetchone()
        if default_room:
            cur.execute(
                "INSERT OR IGNORE INTO room_members (room_id, username) VALUES (?, ?)",
                (default_room[0], username)
            )
        cur.execute("COMMIT")
        return True, ""
    except Exception:
        try:
            cur.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()



def get_org_members(org_id: int) -> list:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT om.username, om.role, om.joined_at,
               COALESCE(up.display_name, om.username) as display_name,
               up.avatar_url,
               COALESCE(oms.department, up.department, '') as department,
               COALESCE(oms.position, up.position, '') as position,
               om.invited_by,
               COALESCE(oms.is_active, s.is_active, 1) as is_active,
               COALESCE(oms.can_view_financial, s.can_view_financial, 0) as can_view_financial,
               s.email,
               COALESCE(oms.can_view_kb, s.can_view_kb, 0) as can_view_kb,
               COALESCE(oms.can_edit_kb, s.can_edit_kb, 0) as can_edit_kb,
               COALESCE(oms.can_delete_kb, s.can_delete_kb, 0) as can_delete_kb,
               COALESCE(oms.notes, s.notes, '') as notes,
               CASE WHEN gt.username IS NOT NULL THEN 1 ELSE 0 END as google_connected,
               gt.google_email,
               om.manager_username,
               COALESCE(oms.can_manage_leave, s.can_manage_leave, 0) as can_manage_leave,
               COALESCE(oms.can_broadcast_line, s.can_broadcast_line, 0) as can_broadcast_line,
               COALESCE(oms.can_manage_peak, s.can_manage_peak, 0) as can_manage_peak,
               COALESCE(oms.can_issue_salary_cert, 0) as can_issue_salary_cert,
               COALESCE(oms.can_manage_sales, 0) as can_manage_sales,
               COALESCE(oms.can_view_leave_calendar, 0) as can_view_leave_calendar,
               COALESCE(oms.can_manage_attendance, 0) as can_manage_attendance,
               COALESCE(oms.can_use_ai, s.can_use_ai, 1) as can_use_ai,
               COALESCE(oms.can_claim_expense, s.can_claim_expense, 1) as can_claim_expense
        FROM organization_members om
        LEFT JOIN user_profiles up ON om.username = up.username COLLATE NOCASE
        LEFT JOIN user_settings s ON om.username = s.username COLLATE NOCASE
        LEFT JOIN org_member_settings oms ON oms.organization_id = om.organization_id AND oms.username = om.username COLLATE NOCASE
        LEFT JOIN user_google_tokens gt ON om.username = gt.username COLLATE NOCASE
        WHERE om.organization_id = ?
        ORDER BY CASE om.role WHEN 'admin' THEN 0 ELSE 1 END, om.joined_at
    """, (org_id,))
    rows = cursor.fetchall()

    cursor.execute("SELECT owner_username FROM organizations WHERE id = ?", (org_id,))
    org_row = cursor.fetchone()
    owner_username = org_row[0] if (org_row and org_row[0]) else None
    if not owner_username:
        for r in sorted(rows, key=lambda x: x[2] or ""):
            if r[1] == "admin":
                owner_username = r[0]
                break

    conn.close()

    result = []
    for r in rows:
        is_own = (r[0].lower() == (owner_username or "").lower())
        result.append({
            "username": r[0], "role": r[1], "joined_at": r[2],
            "display_name": r[3], "avatar_url": r[4],
            "department": r[5] or "", "position": r[6] or "", "invited_by": r[7],
            "is_active": bool(r[8]),
            "can_view_financial": True if is_own else bool(r[9]),
            "email": r[10] or "",
            "can_view_kb": True if is_own else bool(r[11]),
            "can_edit_kb": True if is_own else bool(r[12]),
            "can_delete_kb": True if is_own else bool(r[13]),
            "notes": r[14] or "",
            "google_connected": bool(r[15]),
            "google_email": r[16] or "",
            "manager_username": r[17] or "",
            "can_manage_leave": True if is_own else bool(r[18]),
            "can_broadcast_line": True if is_own else bool(r[19]),
            "can_manage_peak": True if is_own else bool(r[20]),
            "can_issue_salary_cert": True if is_own else bool(r[21]),
            "can_manage_sales": True if is_own else bool(r[22]),
            "can_view_leave_calendar": True if is_own else bool(r[23]),
            "can_manage_attendance": True if is_own else bool(r[24]),
            "can_use_ai": True if is_own else bool(r[25]),
            "can_claim_expense": True if is_own else bool(r[26]),
            "is_owner": is_own,
        })
    return result



def is_org_owner(org_id: int, username: str) -> bool:
    """Checks if the user is the owner of the organization."""
    if not username:
        return False
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT owner_username FROM organizations WHERE id = ?", (org_id,))
    org_row = cursor.fetchone()
    if org_row and org_row[0]:
        conn.close()
        return org_row[0].lower() == username.lower()

    # Creator is the earliest admin who joined the organization
    cursor.execute("""
        SELECT username FROM organization_members 
        WHERE organization_id = ? AND role = 'admin' 
        ORDER BY joined_at ASC LIMIT 1
    """, (org_id,))
    row = cursor.fetchone()
    conn.close()
    return row is not None and row[0].lower() == username.lower()


def get_org_owner(org_id: int) -> str | None:
    """Returns the username of the organization's founder / Super Admin."""
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT owner_username FROM organizations WHERE id = ?", (org_id,))
    org_row = cursor.fetchone()
    if org_row and org_row[0]:
        conn.close()
        return org_row[0]

    cursor.execute("""
        SELECT username FROM organization_members 
        WHERE organization_id = ? AND role = 'admin' 
        ORDER BY joined_at ASC LIMIT 1
    """, (org_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None


def transfer_org_ownership(org_id: int, current_owner: str, new_owner: str) -> tuple[bool, str]:
    """Transfers the Owner / Super Admin status of an organization to another existing member."""
    if not current_owner or not new_owner:
        return False, "ระบุชื่อผู้ใช้ไม่ถูกต้อง"
    if current_owner.lower() == new_owner.lower():
        return False, "ไม่สามารถโอนสิทธิ์ให้ตนเองได้"
    if not is_org_owner(org_id, current_owner):
        return False, "เฉพาะ Owner ปัจจุบันเท่านั้นที่มีสิทธิ์โอนความเป็นเจ้าขององค์กร"
    
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        # 1. Verify target is a member of the organization
        cursor.execute("SELECT role, joined_at FROM organization_members WHERE organization_id = ? AND username = ? COLLATE NOCASE", (org_id, new_owner))
        target_row = cursor.fetchone()
        if not target_row:
            return False, f"ไม่พบผู้ใช้ '{new_owner}' ในองค์กรนี้"
        
        # 2. Get current earliest admin joined_at to shift target earlier for legacy fallback
        cursor.execute("""
            SELECT joined_at FROM organization_members 
            WHERE organization_id = ? AND username = ? COLLATE NOCASE
        """, (org_id, current_owner))
        curr_row = cursor.fetchone()
        curr_joined = curr_row[0] if curr_row else "2020-01-01 00:00:00"

        from datetime import datetime as dt, timedelta
        try:
            base_dt = dt.fromisoformat(curr_joined)
            new_joined = (base_dt - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            new_joined = "2019-01-01 00:00:00"

        # 3. Promote target to admin and update joined_at
        cursor.execute("""
            UPDATE organization_members 
            SET role = 'admin', joined_at = ? 
            WHERE organization_id = ? AND username = ? COLLATE NOCASE
        """, (new_joined, org_id, new_owner))

        # 4. Update owner_username in organizations table
        cursor.execute("UPDATE organizations SET owner_username = ? WHERE id = ?", (new_owner, org_id))

        # 5. Ensure current owner remains an admin
        cursor.execute("""
            UPDATE organization_members 
            SET role = 'admin' 
            WHERE organization_id = ? AND username = ? COLLATE NOCASE
        """, (org_id, current_owner))

        conn.commit()
        return True, f"โอนสิทธิ์ความเป็นเจ้าขององค์กรให้คุณ {new_owner} สำเร็จเรียบร้อยแล้ว"
    except Exception as e:
        conn.rollback()
        return False, str(e)
    finally:
        conn.close()



def get_org_quota_info(org_id: int) -> dict:
    """Returns organizational quota usage (members, storage, plan)."""
    try:
        import billing as app_billing
    except ImportError:
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).parent.parent))
        import billing as app_billing

    conn = _get_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT name, plan, max_users, plan_expires_at FROM organizations WHERE id = ?", (org_id,))
        org_row = cur.fetchone()
        if not org_row:
            return {}
        org_name, plan_name, org_max_users, expires_at = org_row
        
        cur.execute("SELECT COUNT(*) FROM organization_members WHERE organization_id = ?", (org_id,))
        member_count = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM organization_members WHERE organization_id = ? AND role = 'admin'", (org_id,))
        admin_count = cur.fetchone()[0]

        active_plan = app_billing.get_effective_plan(org_id)
        plan_config = app_billing.get_plan_config(active_plan)
        limit_users = plan_config.get("limits", {}).get("max_users", org_max_users or 5)
        
        user_percent = 100 if limit_users == -1 else min(100, int((member_count / max(1, limit_users)) * 100))

        return {
            "ok": True,
            "org_name": org_name,
            "plan": active_plan,
            "plan_display": plan_config.get("name", active_plan.capitalize()),
            "member_count": member_count,
            "admin_count": admin_count,
            "max_users": limit_users,
            "is_unlimited": limit_users == -1,
            "usage_percent": user_percent,
            "expires_at": expires_at or "ไม่มีวันหมดอายุ"
        }
    finally:
        conn.close()



def sanitize_invite_permissions(raw_perms) -> dict | None:
    """Filter raw_perms to whitelisted ORG_FEATURE_PERMISSIONS keys and enforce KB hierarchy.
    Returns None when raw_perms is None/not a dict (preserves backwards-compatible role defaults).
    """
    if not isinstance(raw_perms, dict) or not raw_perms:
        return None
    cleaned = {}
    for k in ORG_FEATURE_PERMISSIONS:
        if k in raw_perms:
            cleaned[k] = bool(raw_perms[k])
    if not cleaned:
        return None
    return normalize_kb_permissions(cleaned)


def apply_org_member_permissions_preset(org_id: int, username: str, perms: dict | None) -> bool:
    """Apply pre-configured invite permissions to org_member_settings for (org_id, username)."""
    clean = sanitize_invite_permissions(perms)
    if not clean or not org_id or not username:
        return False
    conn = _get_conn()
    cur = conn.cursor()
    try:
        # Ensure org_member_settings row exists
        cur.execute("""
            INSERT OR IGNORE INTO org_member_settings (organization_id, username, department, is_active)
            VALUES (?, ?, 'General', 1)
        """, (org_id, username))
        sets = [f"{k} = ?" for k in clean.keys()]
        vals = [1 if v else 0 for v in clean.values()]
        sets.append("updated_at = CURRENT_TIMESTAMP")
        vals.extend([org_id, username])
        cur.execute(
            f"UPDATE org_member_settings SET {', '.join(sets)} WHERE organization_id = ? AND username = ? COLLATE NOCASE",
            vals,
        )
        conn.commit()
        return True
    finally:
        conn.close()


def create_org_invite_token(org_id: int, created_by: str, role: str = "member", department: str = None,
                            expires_days: int = 7, max_uses: int = 0, permissions: dict | None = None) -> str:
    import secrets
    from datetime import datetime, timedelta
    token = "inv_" + secrets.token_urlsafe(16)
    expires_at = (datetime.now() + timedelta(days=expires_days)).strftime("%Y-%m-%d %H:%M:%S")
    clean_perms = sanitize_invite_permissions(permissions)
    perms_json = json.dumps(clean_perms, ensure_ascii=False) if clean_perms is not None else None
    safe_max = max(0, int(max_uses or 0))
    conn = _get_conn()
    cur = conn.cursor()
    try:
        try:
            cur.execute("""
                INSERT INTO org_invite_tokens (token, organization_id, created_by, role, department, max_uses, expires_at, permissions_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (token, org_id, created_by, role, department, safe_max, expires_at, perms_json))
        except sqlite3.OperationalError:
            cur.execute("""
                INSERT INTO org_invite_tokens (token, organization_id, created_by, role, department, max_uses, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (token, org_id, created_by, role, department, safe_max, expires_at))
        conn.commit()
        return token
    finally:
        conn.close()


def consume_org_invite_token(token: str) -> bool:
    """Atomically increment used_count iff max_uses == 0 or used_count < max_uses.
    Returns True if slot was consumed, False if token is missing/expired/used_up.
    """
    from datetime import datetime
    from . import connection as _conn_mod
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(_conn_mod.DB_PATH, timeout=30, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=30000")
    cur = conn.cursor()
    try:
        cur.execute("BEGIN IMMEDIATE")
        cur.execute("""
            UPDATE org_invite_tokens
            SET used_count = COALESCE(used_count, 0) + 1
            WHERE token = ?
              AND (expires_at IS NULL OR expires_at >= ?)
              AND (COALESCE(max_uses, 0) <= 0 OR COALESCE(used_count, 0) < max_uses)
        """, (token, now_str))
        ok = cur.rowcount > 0
        cur.execute("COMMIT")
        return ok
    except Exception:
        try:
            cur.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def get_org_invite_token_info(token: str, include_exhausted: bool = False) -> dict | None:
    from datetime import datetime
    conn = _get_conn()
    cur = conn.cursor()
    try:
        try:
            cur.execute("""
                SELECT t.token, t.organization_id, t.created_by, t.role, t.department, t.expires_at,
                       o.name as org_name, COALESCE(t.max_uses, 0), COALESCE(t.used_count, 0), t.permissions_json
                FROM org_invite_tokens t
                JOIN organizations o ON t.organization_id = o.id
                WHERE t.token = ?
            """, (token,))
            row = cur.fetchone()
            if not row:
                return None
            tok, oid, cby, role, dept, exp, org_name, max_uses, used_count, perms_raw = row
        except sqlite3.OperationalError:
            cur.execute("""
                SELECT t.token, t.organization_id, t.created_by, t.role, t.department, t.expires_at,
                       o.name as org_name, COALESCE(t.max_uses, 0), COALESCE(t.used_count, 0)
                FROM org_invite_tokens t
                JOIN organizations o ON t.organization_id = o.id
                WHERE t.token = ?
            """, (token,))
            row = cur.fetchone()
            if not row:
                return None
            tok, oid, cby, role, dept, exp, org_name, max_uses, used_count = row
            perms_raw = None

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        is_expired = bool(exp and exp < now_str)
        is_used_up = bool(max_uses and max_uses > 0 and used_count >= max_uses)
        if not include_exhausted and (is_expired or is_used_up):
            return None

        perms = None
        if perms_raw:
            try:
                perms = sanitize_invite_permissions(json.loads(perms_raw))
            except Exception:
                perms = None

        return {
            "token": tok,
            "org_id": oid,
            "org_name": org_name,
            "created_by": cby,
            "role": role,
            "department": dept,
            "expires_at": exp,
            "max_uses": int(max_uses or 0),
            "used_count": int(used_count or 0),
            "remaining_uses": max(0, int(max_uses) - int(used_count)) if max_uses and max_uses > 0 else None,
            "is_expired": is_expired,
            "is_used_up": is_used_up,
            "permissions": perms,
        }
    finally:
        conn.close()




def is_org_admin(org_id: int, username: str) -> bool:
    if not username:
        return False
    # Org Owner always has full admin authority
    if is_org_owner(org_id, username):
        return True
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT role FROM organization_members WHERE organization_id = ? AND username = ? COLLATE NOCASE", (org_id, username))
    row = cursor.fetchone()
    conn.close()
    return row is not None and row[0] == 'admin'





def is_org_member(org_id: int, username: str) -> bool:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM organization_members WHERE organization_id = ? AND username = ? COLLATE NOCASE", (org_id, username))
    row = cursor.fetchone()
    conn.close()
    return row is not None



def remove_org_member(org_id: int, username: str) -> bool:
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        # 1. Look up user email to remove from whitelist of this org
        u_email = cursor.execute("SELECT email FROM user_settings WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
        if u_email and u_email[0]:
            cursor.execute("DELETE FROM organization_allowed_emails WHERE organization_id = ? AND email = ? COLLATE NOCASE", (org_id, u_email[0].strip().lower()))
        g_email = cursor.execute("SELECT google_email FROM user_google_tokens WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
        if g_email and g_email[0]:
            cursor.execute("DELETE FROM organization_allowed_emails WHERE organization_id = ? AND email = ? COLLATE NOCASE", (org_id, g_email[0].strip().lower()))

        # 2. Remove from room_members of chat rooms belonging to this organization
        cursor.execute("""
            DELETE FROM room_members WHERE username = ? COLLATE NOCASE AND room_id IN (
                SELECT id FROM chat_rooms WHERE organization_id = ?
            )
        """, (username, org_id))

        # 3. Clear manager/department head links & KB category access for this org (prevents ghost approvals)
        cursor.execute(
            "UPDATE organization_members SET manager_username = NULL WHERE organization_id = ? AND manager_username = ? COLLATE NOCASE",
            (org_id, username),
        )
        try:
            cursor.execute(
                "UPDATE organization_departments SET head_username = NULL WHERE organization_id = ? AND head_username = ? COLLATE NOCASE",
                (org_id, username),
            )
        except Exception:
            pass
        try:
            cursor.execute(
                "DELETE FROM user_category_access WHERE username = ? COLLATE NOCASE AND category_id IN (SELECT id FROM kb_categories WHERE organization_id = ?)",
                (username, org_id),
            )
        except Exception:
            pass

        # 4. Delete per-org settings & membership
        cursor.execute("DELETE FROM org_member_settings WHERE organization_id = ? AND username = ? COLLATE NOCASE", (org_id, username))
        cursor.execute("DELETE FROM organization_members WHERE organization_id = ? AND username = ? COLLATE NOCASE", (org_id, username))
        affected = cursor.rowcount
        # Reset active_line_org_id if it was pointing at the removed org
        cursor.execute(
            "UPDATE user_profiles SET active_line_org_id = NULL WHERE username = ? COLLATE NOCASE AND active_line_org_id = ?",
            (username, org_id)
        )
        conn.commit()
        return affected > 0
    finally:
        conn.close()



def update_org_member_role(org_id: int, username: str, new_role: str, apply_admin_defaults: bool = True) -> bool:
    """Change a member's role within an organization. Returns True if a row was updated.
    When promoting member -> admin and apply_admin_defaults=True, grants baseline admin
    permissions across all 9 feature flags in org_member_settings (which Owner can later customize).
    """
    if new_role not in ('admin', 'member'):
        return False
    conn = _get_conn()
    cursor = conn.cursor()
    old_row = cursor.execute(
        "SELECT role FROM organization_members WHERE organization_id = ? AND username = ? COLLATE NOCASE",
        (org_id, username)
    ).fetchone()
    if not old_row:
        conn.close()
        return False
    old_role = old_row[0]
    cursor.execute(
        "UPDATE organization_members SET role = ? WHERE organization_id = ? AND username = ? COLLATE NOCASE",
        (new_role, org_id, username)
    )
    affected = cursor.rowcount
    if affected > 0 and new_role == 'admin' and old_role != 'admin' and apply_admin_defaults:
        cursor.execute("""
            INSERT INTO org_member_settings (
                organization_id, username, department, is_active,
                can_view_kb, can_edit_kb, can_delete_kb, can_view_financial,
                can_manage_sales, can_manage_leave, can_view_leave_calendar, can_manage_attendance, can_issue_salary_cert,
                can_use_ai, can_claim_expense,
                can_broadcast_line, can_manage_peak
            ) VALUES (?, ?, 'General', 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1)
            ON CONFLICT(organization_id, username) DO UPDATE SET
                can_view_kb = 1,
                can_edit_kb = 1,
                can_delete_kb = 1,
                can_view_financial = 1,
                can_manage_sales = 1,
                can_manage_leave = 1,
                can_view_leave_calendar = 1,
                can_manage_attendance = 1,
                can_issue_salary_cert = 1,
                can_broadcast_line = 1,
                can_manage_peak = 1,
                updated_at = CURRENT_TIMESTAMP
        """, (org_id, username))
    elif affected > 0 and new_role == 'member' and old_role == 'admin':
        # Demoting admin -> member resets all admin feature permissions to 0
        cursor.execute("""
            UPDATE org_member_settings SET
                can_view_kb = 0,
                can_edit_kb = 0,
                can_delete_kb = 0,
                can_view_financial = 0,
                can_manage_sales = 0,
                can_manage_leave = 0,
                can_view_leave_calendar = 0,
                can_manage_attendance = 0,
                can_issue_salary_cert = 0,
                can_broadcast_line = 0,
                can_manage_peak = 0,
                updated_at = CURRENT_TIMESTAMP
            WHERE organization_id = ? AND username = ? COLLATE NOCASE
        """, (org_id, username))
    conn.commit()
    conn.close()
    return affected > 0


def get_team_lead_scope(org_id: int, username: str) -> dict:
    """Return team-lead supervision scope within org_id:
    - direct reports: organization_members.manager_username == username (case-insensitive)
    - department head reports: members whose effective department matches any department
      in organization_departments where head_username == username (case-insensitive).
    Returns {"is_team_lead": bool, "subordinates": set[str], "headed_departments": list[str]}.
    """
    if not org_id or not username:
        return {"is_team_lead": False, "subordinates": set(), "headed_departments": []}
    me_lower = username.strip().lower()
    if not me_lower:
        return {"is_team_lead": False, "subordinates": set(), "headed_departments": []}
    conn = _get_conn()
    cur = conn.cursor()
    subordinates = set()
    headed_depts = []
    try:
        # 1. Direct reports via manager_username
        rows = cur.execute(
            "SELECT username FROM organization_members "
            "WHERE organization_id = ? AND LOWER(TRIM(COALESCE(manager_username, ''))) = ?",
            (org_id, me_lower),
        ).fetchall()
        for r in rows:
            u = (r[0] or "").strip().lower()
            if u and u != me_lower:
                subordinates.add(u)

        # 2. Department head reports via organization_departments.head_username
        try:
            drows = cur.execute(
                "SELECT name FROM organization_departments "
                "WHERE organization_id = ? AND LOWER(TRIM(COALESCE(head_username, ''))) = ?",
                (org_id, me_lower),
            ).fetchall()
            headed_depts = [(r[0] or "").strip() for r in drows if (r[0] or "").strip()]
        except sqlite3.OperationalError:
            headed_depts = []

        if headed_depts:
            dept_set = {d.lower() for d in headed_depts}
            mrows = cur.execute("""
                SELECT om.username,
                       COALESCE(NULLIF(TRIM(oms.department), ''), NULLIF(TRIM(up.department), ''), '') AS eff_dept
                FROM organization_members om
                LEFT JOIN org_member_settings oms
                    ON oms.organization_id = om.organization_id AND oms.username = om.username COLLATE NOCASE
                LEFT JOIN user_profiles up
                    ON up.username = om.username COLLATE NOCASE
                WHERE om.organization_id = ?
            """, (org_id,)).fetchall()
            for r in mrows:
                u = (r[0] or "").strip().lower()
                d = (r[1] or "").strip().lower()
                if u and u != me_lower and d in dept_set:
                    subordinates.add(u)
    finally:
        conn.close()
    return {
        "is_team_lead": bool(subordinates or headed_depts),
        "subordinates": subordinates,
        "headed_departments": headed_depts,
    }


def update_org_member_manager(org_id: int, username: str, manager_username: str) -> bool:
    """Update reports-to manager for a member in an organization."""
    if username.lower() == (manager_username or "").lower():
        return False
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE organization_members SET manager_username = ? WHERE organization_id = ? AND username = ? COLLATE NOCASE",
        (manager_username if manager_username else None, org_id, username)
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def get_org_profile(org_id: int) -> dict | None:
    """Get business profile for a specific organization."""
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(organization_profiles)")
        cols = [r[1] for r in cursor.fetchall()]
        if cols:
            if "logo_url" not in cols:
                conn.execute("ALTER TABLE organization_profiles ADD COLUMN logo_url TEXT")
            if "signature_url" not in cols:
                conn.execute("ALTER TABLE organization_profiles ADD COLUMN signature_url TEXT")
            conn.commit()
    except Exception as e:
        print(f"Migration error for organization_profiles: {e}")
        
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM organization_profiles WHERE org_id = ?", (org_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


get_organization_profile = get_org_profile


def update_org_profile(org_id: int, data: dict) -> bool:
    """Insert or update business profile for a specific organization."""
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT 1 FROM organization_profiles WHERE org_id = ?", (org_id,))
        exists = cursor.fetchone()
        
        fields = [
            "business_type", "vat_status", "branch_type", "business_name_th",
            "business_name_en", "tax_id", "address_line1", "address_line2",
            "district", "province", "zipcode", "phone", "logo_url", "signature_url"
        ]
        
        if not exists:
            query = f"INSERT INTO organization_profiles (org_id, {', '.join(fields)}) VALUES (?, {', '.join(['?'] * len(fields))})"
            values = [org_id] + [data.get(f, "") for f in fields]
            cursor.execute(query, values)
        else:
            set_clause = ", ".join([f"{f} = ?" for f in fields])
            query = f"UPDATE organization_profiles SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE org_id = ?"
            values = [data.get(f, "") for f in fields] + [org_id]
            cursor.execute(query, values)
            
        conn.commit()
        return True
    except Exception as e:
        print(f"Error updating org profile: {e}")
        return False
    finally:
        conn.close()



def count_org_admins(org_id: int) -> int:
    """Count how many admins are in an organization."""
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT COUNT(*) FROM organization_members WHERE organization_id = ? AND role = 'admin'",
        (org_id,)
    )
    count = cursor.fetchone()[0]
    conn.close()
    return count


# --- Organization Departments Management ---

def get_org_departments(org_id: int) -> list:
    """Returns list of departments for an organization, with member counts and member previews."""
    conn = _get_conn()
    cur = conn.cursor()
    try:
        # Check if table exists
        cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='organization_departments'")
        if not cur.fetchone():
            return []

        cur.execute("""
            SELECT id, organization_id, name, description, color, icon, created_at,
                   COALESCE(head_username, '')
            FROM organization_departments
            WHERE organization_id = ?
            ORDER BY name COLLATE NOCASE ASC
        """, (org_id,))
        dept_rows = cur.fetchall()

        # Prefer org_member_settings.department / position when available (single source of truth per org)
        cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='org_member_settings'")
        has_oms = cur.fetchone() is not None
        oms_join = (
            "LEFT JOIN org_member_settings oms ON oms.organization_id = om.organization_id AND oms.username = om.username COLLATE NOCASE"
            if has_oms else ""
        )
        dept_expr = (
            "CASE "
            "WHEN TRIM(COALESCE(oms.department, '')) != '' AND LOWER(TRIM(oms.department)) != 'general' "
            "THEN TRIM(oms.department) "
            "WHEN TRIM(COALESCE(up.department, '')) != '' AND LOWER(TRIM(up.department)) != 'general' "
            "THEN TRIM(up.department) "
            "ELSE COALESCE(NULLIF(TRIM(oms.department), ''), NULLIF(TRIM(up.department), '')) "
            "END"
            if has_oms else "NULLIF(TRIM(up.department), '')"
        )
        pos_expr = (
            "COALESCE(NULLIF(TRIM(oms.position), ''), NULLIF(TRIM(up.position), ''), '')"
            if has_oms else "COALESCE(up.position, '')"
        )

        # If no departments defined yet in table, discover from existing members
        if not dept_rows:
            cur.execute(f"""
                SELECT DISTINCT {dept_expr} AS dept
                FROM organization_members om
                LEFT JOIN user_profiles up ON om.username = up.username COLLATE NOCASE
                {oms_join}
                WHERE om.organization_id = ? AND {dept_expr} IS NOT NULL
            """, (org_id,))
            found_depts = [r[0].strip() for r in cur.fetchall() if r[0] and r[0].strip()]
            
            # Default palette
            palette = ["#8b5cf6", "#0284c7", "#f43f5e", "#10b981", "#f59e0b", "#06b6d4", "#6366f1", "#ec4899"]
            for idx, dname in enumerate(found_depts):
                color = palette[idx % len(palette)]
                try:
                    cur.execute("""
                        INSERT OR IGNORE INTO organization_departments (organization_id, name, color)
                        VALUES (?, ?, ?)
                    """, (org_id, dname, color))
                except Exception:
                    pass
            conn.commit()

            # Re-fetch
            cur.execute("""
                SELECT id, organization_id, name, description, color, icon, created_at,
                       COALESCE(head_username, '')
                FROM organization_departments
                WHERE organization_id = ?
                ORDER BY name COLLATE NOCASE ASC
            """, (org_id,))
            dept_rows = cur.fetchall()

        # Fetch all members of this org with org-scoped department/position fallback to profile
        cur.execute(f"""
            SELECT om.username, COALESCE(up.display_name, om.username) as display_name,
                   up.avatar_url, COALESCE({dept_expr}, '') as department, {pos_expr} as position, om.role
            FROM organization_members om
            LEFT JOIN user_profiles up ON om.username = up.username COLLATE NOCASE
            {oms_join}
            WHERE om.organization_id = ?
        """, (org_id,))
        member_rows = cur.fetchall()

        user_display_map = {m[0]: (m[1] or m[0]) for m in member_rows}

        # Group members by department (case-insensitive)
        dept_members_map = {}
        unassigned_members = []
        for m in member_rows:
            m_data = {
                "username": m[0],
                "display_name": m[1] or m[0],
                "avatar_url": m[2] or "",
                "department": m[3] or "",
                "position": m[4] or "",
                "role": m[5] or "member"
            }
            d_clean = (m[3] or "").strip().lower()
            if d_clean:
                dept_members_map.setdefault(d_clean, []).append(m_data)
            else:
                unassigned_members.append(m_data)

        result = []
        for r in dept_rows:
            dept_id, oid, name, desc, color, icon, created_at, head_user = r
            m_list = dept_members_map.get(name.strip().lower(), [])
            head_dname = user_display_map.get(head_user, head_user) if head_user else ""
            result.append({
                "id": dept_id,
                "organization_id": oid,
                "name": name,
                "department_name": name,
                "description": desc or "",
                "color": color or "#3b82f6",
                "icon": icon or "building",
                "head_username": head_user or "",
                "head_display_name": head_dname,
                "created_at": created_at,
                "member_count": len(m_list),
                "members": m_list
            })

        return result
    finally:
        conn.close()



def create_org_department(org_id: int, name: str, description: str = "", color: str = "#3b82f6", icon: str = "building", head_username: str = "") -> tuple:
    name = (name or "").strip()
    if not name:
        return None, "กรุณาระบุชื่อแผนก"
    conn = _get_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM organization_departments WHERE organization_id = ? AND name = ? COLLATE NOCASE", (org_id, name))
        if cur.fetchone():
            return None, f"แผนก '{name}' มีอยู่แล้วในองค์กร"
        
        cur.execute("""
            INSERT INTO organization_departments (organization_id, name, description, color, icon, head_username)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (org_id, name, (description or "").strip(), color or "#3b82f6", icon or "building", (head_username or "").strip()))
        dept_id = cur.lastrowid
        conn.commit()
        return dept_id, None
    except Exception as e:
        conn.rollback()
        return None, str(e)
    finally:
        conn.close()



def update_org_department(dept_id: int, org_id: int, name: str, description: str = None, color: str = None, icon: str = None, head_username: str = None) -> tuple:
    name = (name or "").strip()
    if not name:
        return False, "กรุณาระบุชื่อแผนก"
    conn = _get_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT name FROM organization_departments WHERE id = ? AND organization_id = ?", (dept_id, org_id))
        row = cur.fetchone()
        if not row:
            return False, "ไม่พบแผนกที่ระบุ"
        old_name = row[0]

        # Check duplicate if name changed
        if name.lower() != old_name.lower():
            cur.execute("SELECT id FROM organization_departments WHERE organization_id = ? AND name = ? COLLATE NOCASE AND id != ?", (org_id, name, dept_id))
            if cur.fetchone():
                return False, f"แผนกชื่อ '{name}' มีอยู่แล้วในองค์กร"

        cur.execute("""
            UPDATE organization_departments
            SET name = ?,
                description = COALESCE(?, description),
                color = COALESCE(?, color),
                icon = COALESCE(?, icon),
                head_username = COALESCE(?, head_username)
            WHERE id = ? AND organization_id = ?
        """, (name, description, color, icon, head_username, dept_id, org_id))

        # If name changed, update user_profiles of members in this org
        if name.lower() != old_name.lower():
            cur.execute("""
                UPDATE user_profiles
                SET department = ?
                WHERE username IN (
                    SELECT username FROM organization_members WHERE organization_id = ?
                ) AND department = ? COLLATE NOCASE
            """, (name, org_id, old_name))

        conn.commit()
        return True, None
    except Exception as e:
        conn.rollback()
        return False, str(e)
    finally:
        conn.close()



def delete_org_department(dept_id: int, org_id: int, fallback_dept: str = "") -> tuple:
    conn = _get_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT name FROM organization_departments WHERE id = ? AND organization_id = ?", (dept_id, org_id))
        row = cur.fetchone()
        if not row:
            return False, "ไม่พบแผนกที่ระบุ"
        old_name = row[0]

        # Migrate members with this department in this org
        cur.execute("""
            UPDATE user_profiles
            SET department = ?
            WHERE username IN (
                SELECT username FROM organization_members WHERE organization_id = ?
            ) AND department = ? COLLATE NOCASE
        """, (fallback_dept, org_id, old_name))

        cur.execute("DELETE FROM organization_departments WHERE id = ? AND organization_id = ?", (dept_id, org_id))
        conn.commit()
        return True, None
    except Exception as e:
        conn.rollback()
        return False, str(e)
    finally:
        conn.close()



# --- Whitelist Feature ---

def get_whitelist_emails(org_id: int) -> list:
    conn = _get_conn()
    cursor = conn.cursor()
    from datetime import datetime
    now_utc = datetime.utcnow()
    try:
        cursor.execute(
            "SELECT email, added_by, created_at, role, permissions_json FROM organization_allowed_emails WHERE organization_id = ? ORDER BY created_at DESC",
            (org_id,),
        )
        rows = cursor.fetchall()
        emails = []
        for r in rows:
            created_at = r[2]
            is_expired = False
            if created_at:
                try:
                    dt = datetime.fromisoformat(str(created_at).replace('Z', ''))
                    if (now_utc - dt).total_seconds() > 7 * 86400:
                        is_expired = True
                except Exception:
                    pass
            perms_val = None
            if r[4]:
                try:
                    perms_val = json.loads(r[4])
                except Exception:
                    perms_val = None
            emails.append({
                "email": r[0],
                "added_by": r[1],
                "created_at": r[2],
                "role": r[3] or "member",
                "permissions": perms_val,
                "is_expired": is_expired,
            })
    except Exception:
        cursor.execute("SELECT email, added_by, created_at, role FROM organization_allowed_emails WHERE organization_id = ? ORDER BY created_at DESC", (org_id,))
        rows = cursor.fetchall()
        emails = []
        for r in rows:
            created_at = r[2]
            is_expired = False
            if created_at:
                try:
                    dt = datetime.fromisoformat(str(created_at).replace('Z', ''))
                    if (now_utc - dt).total_seconds() > 7 * 86400:
                        is_expired = True
                except Exception:
                    pass
            emails.append({"email": r[0], "added_by": r[1], "created_at": r[2], "role": (r[3] if len(r) > 3 else None) or "member", "permissions": None, "is_expired": is_expired})
    conn.close()
    return emails

def add_whitelist_email(org_id: int, email: str, added_by: str, role: str = "member", permissions: dict | None = None) -> bool:
    clean_perms = sanitize_invite_permissions(permissions)
    perms_json = json.dumps(clean_perms, ensure_ascii=False) if clean_perms is not None else None
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        try:
            cursor.execute(
                "INSERT INTO organization_allowed_emails (organization_id, email, added_by, role, permissions_json) VALUES (?, ?, ?, ?, ?)",
                (org_id, email, added_by, role, perms_json),
            )
        except sqlite3.OperationalError:
            try:
                cursor.execute("INSERT INTO organization_allowed_emails (organization_id, email, added_by, role) VALUES (?, ?, ?, ?)", (org_id, email, added_by, role))
            except sqlite3.OperationalError:
                cursor.execute("INSERT INTO organization_allowed_emails (organization_id, email, added_by) VALUES (?, ?, ?)", (org_id, email, added_by))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False # Already exists
    conn.close()
    return success

def remove_whitelist_email(org_id: int, email: str) -> bool:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM organization_allowed_emails WHERE organization_id = ? AND email = ?", (org_id, email))
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0

def get_email_whitelisted_organizations(email: str, max_age_days: int = 7) -> list:
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT organization_id, added_by, created_at, role, permissions_json
            FROM organization_allowed_emails 
            WHERE email = ? COLLATE NOCASE 
              AND (created_at IS NOT NULL AND datetime(created_at, '+' || ? || ' days') >= datetime('now'))
        """, (email, max_age_days))
        rows = cursor.fetchall()
        orgs = []
        for r in rows:
            perms = None
            if r[4]:
                try:
                    perms = sanitize_invite_permissions(json.loads(r[4]))
                except Exception:
                    perms = None
            orgs.append({"organization_id": r[0], "added_by": r[1], "created_at": r[2], "role": r[3] or "member", "permissions": perms})
    except Exception:
        try:
            cursor.execute("""
                SELECT organization_id, added_by, created_at, role 
                FROM organization_allowed_emails 
                WHERE email = ? COLLATE NOCASE 
                  AND (created_at IS NOT NULL AND datetime(created_at, '+' || ? || ' days') >= datetime('now'))
            """, (email, max_age_days))
            rows = cursor.fetchall()
            orgs = [{"organization_id": r[0], "added_by": r[1], "created_at": r[2], "role": r[3] or "member", "permissions": None} for r in rows]
        except Exception:
            cursor.execute("""
                SELECT organization_id, added_by, created_at 
                FROM organization_allowed_emails 
                WHERE email = ? COLLATE NOCASE
                  AND (created_at IS NOT NULL AND datetime(created_at, '+' || ? || ' days') >= datetime('now'))
            """, (email, max_age_days))
            rows = cursor.fetchall()
            orgs = [{"organization_id": r[0], "added_by": r[1], "created_at": r[2], "role": "member", "permissions": None} for r in rows]
    conn.close()
    return orgs

def is_email_allowed(org_id: int, email: str, max_age_days: int = 7) -> bool:
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT 1 FROM organization_allowed_emails 
        WHERE organization_id = ? AND email = ? COLLATE NOCASE
          AND (created_at IS NOT NULL AND datetime(created_at, '+' || ? || ' days') >= datetime('now'))
    """, (org_id, email, max_age_days))
    row = cursor.fetchone()
    conn.close()
    return row is not None

def is_whitelist_enabled(org_id: int) -> bool:
    conn = _get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT whitelist_enabled FROM organizations WHERE id = ?", (org_id,))
        row = cursor.fetchone()
        conn.close()
        return bool(row[0]) if row and row[0] else False
    except sqlite3.OperationalError:
        # Fallback if column doesn't exist yet
        conn.close()
        return False

def set_whitelist_status(org_id: int, enabled: bool):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("UPDATE organizations SET whitelist_enabled = ? WHERE id = ?", (1 if enabled else 0, org_id))
    conn.commit()
    conn.close()




def superadmin_delete_org(org_id: int) -> bool:
    """Super admin: delete an org and all its associated data."""
    conn = _get_conn()
    try:
        # ลบข้อมูลทั้งหมดที่เชื่อมกับ org นี้ก่อน แล้วค่อยลบ org
        tables_with_org_id = [
            ("messages", "organization_id"),
            ("schedules", "organization_id"),
            ("posts", "organization_id"),
            ("chat_rooms", "organization_id"),
            ("wiki_pages", "organization_id"),
            ("wiki_pages", "org_id"),
            ("org_google_tokens", "org_id"),
            ("organization_allowed_emails", "organization_id"),
            ("org_member_settings", "organization_id"),
            ("organization_members", "organization_id"),
            ("organization_profiles", "org_id"),
            ("organization_departments", "organization_id"),
            ("org_content_categories", "organization_id"),
            ("org_line_configs", "org_id"),
            ("org_invite_tokens", "organization_id"),
            ("org_announcements", "organization_id"),
            ("org_attendance_settings", "org_id"),
            ("org_flex_settings", "org_id"),
            ("org_security_policies", "org_id"),
            ("kb_categories", "organization_id"),
            ("private_messages", "organization_id"),
            ("expense_claims", "org_id"),
            ("quotations", "org_id"),
            ("crm_customers", "org_id"),
            ("crm_deals", "org_id"),
            ("crm_activities", "org_id"),
            ("meeting_notes", "org_id"),
            ("drive_logs", "org_id"),
            ("offline_upload_queue", "org_id"),
            ("time_attendance", "org_id"),
            ("user_leave_quotas", "org_id"),
            ("salary_certificates", "org_id"),
            ("line_broadcast_history", "org_id"),
            ("line_group_mappings", "org_id"),
            ("line_rich_menus", "org_id"),
            ("approval_requests", "org_id"),
            ("kanban_columns", "org_id"),
            ("kanban_cards", "org_id"),
            ("kanban_permissions", "org_id"),
            ("custom_expense_categories", "org_id"),
            ("ai_category_rules", "org_id"),
            ("audit_logs", "org_id"),
            ("events", "organization_id"),
            ("notifications", "org_id"),
            ("usage_tracking", "org_id"),
            ("leave_requests", "org_id"),
            ("ai_personas", "organization_id"),
        ]
        for table, col in tables_with_org_id:
            try:
                # Security: check table and column names (though hardcoded above)
                if not re.match(r'^[a-zA-Z0-9_]+$', table) or not re.match(r'^[a-zA-Z0-9_]+$', col):
                    continue
                conn.execute(f"DELETE FROM {table} WHERE {col}=?", (org_id,))
            except sqlite3.OperationalError:
                pass  # ตารางอาจไม่มีอยู่ใน schema เก่า (เช่น wiki_pages)
            except Exception as e:
                logger.error(f"[superadmin_delete_org] Error deleting from {table}: {e}")
        
        conn.execute("DELETE FROM organizations WHERE id=?", (org_id,))
        conn.commit()
        return True
    except Exception as e:
        logger.error(f"[superadmin_delete_org] fatal error: {e}")
        conn.rollback()
        return False
    finally:
        conn.close()





def save_group_mapping(group_id, owner_username, group_name, default_folder_id=None, default_folder_name=None):
    """Save or update a LINE Group mapping for a corporate owner."""
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO line_group_mappings (group_id, owner_username, group_name, default_folder_id, default_folder_name)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(group_id) DO UPDATE SET
                owner_username = excluded.owner_username,
                group_name = excluded.group_name,
                default_folder_id = excluded.default_folder_id,
                default_folder_name = excluded.default_folder_name
        """, (group_id, owner_username, group_name, default_folder_id, default_folder_name))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"❌ Error saving group mapping: {e}")
        return False


def get_group_mapping(group_id):
    """Retrieve details for a specific group mapping."""
    try:
        conn = _get_conn()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM line_group_mappings WHERE group_id = ?", (group_id,))
        row = cursor.fetchone()
        conn.close()
        if row:
            return dict(row)
        return None
    except Exception as e:
        print(f"❌ Error getting group mapping: {e}")
        return None


def get_group_owner(group_id):
    """Retrieve the owner username associated with a LINE group ID."""
    mapping = get_group_mapping(group_id)
    if mapping:
        return mapping.get("owner_username")
    return None


def delete_group_mapping(group_id):
    """Delete a group mapping by group_id."""
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM line_group_mappings WHERE group_id = ?", (group_id,))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"❌ Error deleting group mapping: {e}")
        return False


def list_group_mappings(owner_username):
    """List all group mappings owned by a specific user."""
    try:
        conn = _get_conn()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM line_group_mappings WHERE owner_username = ? ORDER BY created_at DESC", (owner_username,))
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"❌ Error listing group mappings: {e}")
        return []


def update_group_mapping_settings(group_id, group_name=None, default_folder_id=None, default_folder_name=None, bot_enabled=None):
    """Update settings for a specific LINE group mapping."""
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        updates = []
        params = []
        if group_name is not None:
            updates.append("group_name = ?")
            params.append(group_name)
        if default_folder_id is not None:
            updates.append("default_folder_id = ?")
            params.append(default_folder_id)
        if default_folder_name is not None:
            updates.append("default_folder_name = ?")
            params.append(default_folder_name)
        if bot_enabled is not None:
            updates.append("bot_enabled = ?")
            params.append(1 if bot_enabled else 0)
            
        if not updates:
            conn.close()
            return True
            
        params.append(group_id)
        cursor.execute(f"UPDATE line_group_mappings SET {', '.join(updates)} WHERE group_id = ?", params)
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"❌ Error updating group mapping settings: {e}")
        return False


# ─── Password Reset ───────────────────────────────────────────────────────────



def get_org_by_id(org_id: int) -> dict | None:
    """Return org row or None if not found."""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT id, name, slug, plan FROM organizations WHERE id=?", (org_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


get_organization_profile = get_org_profile


def is_org_member_active(org_id: int, username: str) -> bool:
    """Fast check: is username still a member of org_id?"""
    conn = _get_conn()
    row = conn.execute(
        "SELECT 1 FROM organization_members WHERE organization_id=? AND username=? COLLATE NOCASE",
        (org_id, username),
    ).fetchone()
    conn.close()
    return row is not None


# ─── LINE Broadcast History ──────────────────────────────────────────────────



def create_org_announcement(org_id, title, content, priority, created_by):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO org_announcements (organization_id, title, content, priority, created_by)
        VALUES (?, ?, ?, ?, ?)
    """, (org_id, title, content, priority, created_by))
    ann_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return ann_id

def get_org_announcements(org_id):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT a.id, a.title, a.content, a.priority, a.created_by, a.created_at, p.display_name
        FROM org_announcements a LEFT JOIN user_profiles p ON p.username = a.created_by COLLATE NOCASE
        WHERE a.organization_id = ?
        ORDER BY a.id DESC LIMIT 50
    """, (org_id,))
    rows = cursor.fetchall()
    conn.close()
    return [{"id": r[0], "title": r[1], "content": r[2], "priority": r[3], "created_by": r[4], "created_at": r[5], "created_by_name": r[6] or r[4]} for r in rows]

def delete_org_announcement(ann_id, org_id):
    conn = _get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM org_announcements WHERE id = ? AND organization_id = ?", (ann_id, org_id))
    conn.commit()
    conn.close()
    return True





# ═════════════════════════════════════════════════════════════════════
# Org LINE Flex Card Customization
# ═════════════════════════════════════════════════════════════════════

DEFAULT_ORG_FLEX_SETTINGS = {
    "primary_color": "#2563EB",
    "header_bg": "#DDE3EC",
    "header_text_color": "#2F3C52",
    "header_icon": "",
    "header_title": "ประกาศองค์กร",
    "header_sub": "ประกาศใหม่",
    "badge_text": "ทั่วไป",
    "badge_bg": "#F2F4F7",
    "badge_color": "#2F3C52",
    "button_style": "primary",
    "button_color": "#2563EB",
    "portal_button_text": "เปิดดูใน OrgChat",
    "feed_primary_color": "#7452D6",
    "feed_header_bg": "#E5DCFF",
    "feed_header_icon": "",
    "feed_header_title": "ฟีดทีม",
    "feed_header_sub": "โพสต์ใหม่",
    "card_style": "modern",
    "show_avatar": 1,
    "custom_json_template": ""
}

def get_org_flex_settings(org_id: int) -> dict:
    """Retrieve custom LINE Flex Card settings for the specified organization.
    Returns standard enterprise defaults if not customized."""
    if not org_id:
        return DEFAULT_ORG_FLEX_SETTINGS.copy()
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT org_id, primary_color, header_bg, header_text_color, header_icon,
                   header_title, header_sub, badge_text, badge_bg, badge_color,
                   button_style, button_color, portal_button_text, feed_primary_color,
                   feed_header_bg, feed_header_icon, feed_header_title, feed_header_sub,
                   card_style, show_avatar, custom_json_template
            FROM org_flex_settings
            WHERE org_id = ?
        """, (org_id,))
        row = cursor.fetchone()
        conn.close()
        
        cfg = DEFAULT_ORG_FLEX_SETTINGS.copy()
        cfg["org_id"] = int(org_id)
        if row:
            cfg.update({
                "org_id": row[0],
                "primary_color": row[1] or cfg["primary_color"],
                "header_bg": row[2] or cfg["header_bg"],
                "header_text_color": row[3] or cfg["header_text_color"],
                "header_icon": row[4] or cfg["header_icon"],
                "header_title": row[5] or cfg["header_title"],
                "header_sub": row[6] or cfg["header_sub"],
                "badge_text": row[7] or cfg["badge_text"],
                "badge_bg": row[8] or cfg["badge_bg"],
                "badge_color": row[9] or cfg["badge_color"],
                "button_style": row[10] or cfg["button_style"],
                "button_color": row[11] or cfg["button_color"],
                "portal_button_text": row[12] or cfg["portal_button_text"],
                "feed_primary_color": row[13] or cfg["feed_primary_color"],
                "feed_header_bg": row[14] or cfg["feed_header_bg"],
                "feed_header_icon": row[15] or cfg["feed_header_icon"],
                "feed_header_title": row[16] or cfg["feed_header_title"],
                "feed_header_sub": row[17] or cfg["feed_header_sub"],
                "card_style": row[18] or cfg["card_style"],
                "show_avatar": int(row[19] if row[19] is not None else 1),
                "custom_json_template": row[20] or ""
            })
        return cfg
    except Exception as e:
        logger.error(f"Error fetching org_flex_settings for org {org_id}: {e}")
        return DEFAULT_ORG_FLEX_SETTINGS.copy()

def save_org_flex_settings(org_id: int, settings: dict) -> bool:
    """Save or update custom LINE Flex Card settings for an organization."""
    if not org_id:
        return False
    try:
        conn = _get_conn()
        cursor = conn.cursor()
        
        # Ensure table exists
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS org_flex_settings (
                org_id INTEGER PRIMARY KEY,
                primary_color TEXT DEFAULT '#2563EB',
                header_bg TEXT DEFAULT '#1B2838',
                header_text_color TEXT DEFAULT '#FFFFFF',
                header_icon TEXT DEFAULT '📢',
                header_title TEXT DEFAULT 'ประกาศใหม่',
                header_sub TEXT DEFAULT 'NEW ANNOUNCEMENT',
                badge_text TEXT DEFAULT 'GENERAL',
                badge_bg TEXT DEFAULT '#EFF6FF',
                badge_color TEXT DEFAULT '#2563EB',
                button_style TEXT DEFAULT 'primary',
                button_color TEXT DEFAULT '#2563EB',
                portal_button_text TEXT DEFAULT '💬 ดูในระบบ OrgChat',
                feed_primary_color TEXT DEFAULT '#7C3AED',
                feed_header_bg TEXT DEFAULT '#7C3AED',
                feed_header_icon TEXT DEFAULT '✨',
                feed_header_title TEXT DEFAULT 'โพสต์ใหม่ใน Feed',
                feed_header_sub TEXT DEFAULT 'NEW FEED POST',
                card_style TEXT DEFAULT 'modern',
                show_avatar INTEGER DEFAULT 1,
                custom_json_template TEXT,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            INSERT INTO org_flex_settings (
                org_id, primary_color, header_bg, header_text_color, header_icon,
                header_title, header_sub, badge_text, badge_bg, badge_color,
                button_style, button_color, portal_button_text, feed_primary_color,
                feed_header_bg, feed_header_icon, feed_header_title, feed_header_sub,
                card_style, show_avatar, custom_json_template, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(org_id) DO UPDATE SET
                primary_color = excluded.primary_color,
                header_bg = excluded.header_bg,
                header_text_color = excluded.header_text_color,
                header_icon = excluded.header_icon,
                header_title = excluded.header_title,
                header_sub = excluded.header_sub,
                badge_text = excluded.badge_text,
                badge_bg = excluded.badge_bg,
                badge_color = excluded.badge_color,
                button_style = excluded.button_style,
                button_color = excluded.button_color,
                portal_button_text = excluded.portal_button_text,
                feed_primary_color = excluded.feed_primary_color,
                feed_header_bg = excluded.feed_header_bg,
                feed_header_icon = excluded.feed_header_icon,
                feed_header_title = excluded.feed_header_title,
                feed_header_sub = excluded.feed_header_sub,
                card_style = excluded.card_style,
                show_avatar = excluded.show_avatar,
                custom_json_template = excluded.custom_json_template,
                updated_at = CURRENT_TIMESTAMP
        """, (
            org_id,
            settings.get("primary_color", "#2563EB"),
            settings.get("header_bg", "#DDE3EC"),
            settings.get("header_text_color", "#2F3C52"),
            settings.get("header_icon", ""),
            settings.get("header_title", "ประกาศองค์กร"),
            settings.get("header_sub", "ประกาศใหม่"),
            settings.get("badge_text", "ทั่วไป"),
            settings.get("badge_bg", "#F2F4F7"),
            settings.get("badge_color", "#2F3C52"),
            settings.get("button_style", "primary"),
            settings.get("button_color", "#2563EB"),
            settings.get("portal_button_text", "เปิดดูใน OrgChat"),
            settings.get("feed_primary_color", "#7452D6"),
            settings.get("feed_header_bg", "#E5DCFF"),
            settings.get("feed_header_icon", ""),
            settings.get("feed_header_title", "ฟีดทีม"),
            settings.get("feed_header_sub", "โพสต์ใหม่"),
            settings.get("card_style", "modern"),
            int(settings.get("show_avatar", 1)),
            settings.get("custom_json_template", "")
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.error(f"Error saving org_flex_settings for org {org_id}: {e}")
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass

def reset_org_flex_settings(org_id: int) -> bool:
    """Reset organization's LINE Flex Card settings to standard defaults."""
    if not org_id:
        return False
    try:
        conn = _get_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM org_flex_settings WHERE org_id = ?", (org_id,))
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"Error resetting org_flex_settings for org {org_id}: {e}")
        return False
