import sqlite3
import json
from pathlib import Path

DB_PATH = Path("chat_history.db")

def _get_conn():
    import database
    return database._get_conn()

# --- Notifications Helper Functions ---

def add_notification(username, n_type, title, message, link=None, org_id=None):
    """
    types: 'mention', 'like', 'comment', 'system'
    """
    try:
        conn = _get_conn()
        try:
            cursor = conn.cursor()
            resolved_org = int(org_id) if org_id is not None else 1
            cursor.execute(
                'INSERT INTO notifications (username, type, title, message, link, org_id) VALUES (?, ?, ?, ?, ?, ?)',
                (username, n_type, title, message, link, resolved_org)
            )
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception as e:
        print(f"Error adding notification: {e}")
        return False

def get_notifications(username, unread_only=False, limit=50, org_id=None):
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        params = [username]
        query = 'SELECT id, type, title, message, link, is_read, timestamp, COALESCE(org_id, 1) FROM notifications WHERE username = ? COLLATE NOCASE'
        if org_id is not None:
            query += ' AND COALESCE(org_id, 1) = ?'
            params.append(int(org_id))
        if unread_only:
            query += ' AND is_read = 0'
        query += ' ORDER BY timestamp DESC LIMIT ?'
        params.append(limit)
        
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
    finally:
        conn.close()
    
    notifs = []
    for r in rows:
        notifs.append({
            "id": r[0],
            "type": r[1],
            "title": r[2],
            "message": r[3],
            "link": r[4],
            "is_read": r[5],
            "timestamp": r[6],
            "org_id": r[7],
        })
    return notifs

def mark_notification_read(notif_id, username, org_id=None):
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        if org_id is not None:
            cursor.execute('UPDATE notifications SET is_read = 1 WHERE id = ? AND username = ? COLLATE NOCASE AND COALESCE(org_id, 1) = ?', (notif_id, username, int(org_id)))
        else:
            cursor.execute('UPDATE notifications SET is_read = 1 WHERE id = ? AND username = ? COLLATE NOCASE', (notif_id, username))
        conn.commit()
    finally:
        conn.close()

def mark_all_notifications_read(username, org_id=None):
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        if org_id is not None:
            cursor.execute('UPDATE notifications SET is_read = 1 WHERE username = ? COLLATE NOCASE AND COALESCE(org_id, 1) = ?', (username, int(org_id)))
        else:
            cursor.execute('UPDATE notifications SET is_read = 1 WHERE username = ? COLLATE NOCASE', (username,))
        conn.commit()
    finally:
        conn.close()

def delete_notification(notif_id, username, org_id=None):
    """Delete a single notification, ensuring it belongs to the user."""
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        if org_id is not None:
            cursor.execute('DELETE FROM notifications WHERE id = ? AND username = ? COLLATE NOCASE AND COALESCE(org_id, 1) = ?', (notif_id, username, int(org_id)))
        else:
            cursor.execute('DELETE FROM notifications WHERE id = ? AND username = ? COLLATE NOCASE', (notif_id, username))
        conn.commit()
    finally:
        conn.close()

def delete_all_notifications(username, org_id=None):
    """Delete all notifications for a user (scoped to org_id if provided)."""
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        if org_id is not None:
            cursor.execute('DELETE FROM notifications WHERE username = ? COLLATE NOCASE AND COALESCE(org_id, 1) = ?', (username, int(org_id)))
        else:
            cursor.execute('DELETE FROM notifications WHERE username = ? COLLATE NOCASE', (username,))
        conn.commit()
    finally:
        conn.close()

def admin_clear_all_notifications(org_id=None):
    """Admin only: Permanently delete notifications (scoped to org_id if provided)."""
    conn = _get_conn()
    try:
        cursor = conn.cursor()
        if org_id is not None:
            cursor.execute('DELETE FROM notifications WHERE COALESCE(org_id, 1) = ?', (int(org_id),))
        else:
            cursor.execute('DELETE FROM notifications')
        count = cursor.rowcount
        conn.commit()
        return count
    finally:
        conn.close()

def notify_users(usernames, n_type, title, message, link=None, org_id=None):
    """
    Broadcast a notification to a list of users efficiently in one transaction.
    """
    try:
        conn = _get_conn()
        try:
            cursor = conn.cursor()
            resolved_org = int(org_id) if org_id is not None else 1
            for user in usernames:
                cursor.execute(
                    'INSERT INTO notifications (username, type, title, message, link, org_id) VALUES (?, ?, ?, ?, ?, ?)',
                    (user, n_type, title, message, link, resolved_org)
                )
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception as e:
        print(f"Error in batch notification: {e}")
        return False

def notify_all_except(sender_username, n_type, title, message, link=None, org_id=None):
    """Broadcast a notification to everyone except the sender."""
    if org_id is not None:
        return notify_org_members_except(org_id, sender_username, n_type, title, message, link=link)
    import database
    all_users = database.get_all_usernames()
    target_users = [u for u in all_users if u.lower() != sender_username.lower()]
    return notify_users(target_users, n_type, title, message, link, org_id=1)

def notify_org_members_except(org_id, sender_username, n_type, title, message, link=None):
    """Broadcast a notification to all members of an organization except the sender."""
    if not org_id:
        # Never fall back to global cross-org broadcast when org_id is missing
        return False
    import database
    members = database.get_org_members(org_id)
    org_users = [m["username"] for m in members]
    target_users = [u for u in org_users if u.lower() != sender_username.lower()]
    return notify_users(target_users, n_type, title, message, link, org_id=org_id)
