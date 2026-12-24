# -*- coding: utf-8 -*-
"""
line_rich_menu.py — Rich Menu ปรับตามบทบาท (พนักงาน / หัวหน้า / แอดมิน)

  setup_menus(org_id, token)        สร้างเมนู 3 แบบบน LINE OA + อัปโหลดรูป + ตั้งเมนูพนักงานเป็นค่าเริ่มต้น
  apply_role_menu(line_id, role...) ผูกเมนูตามบทบาทให้ผู้ใช้รายคน
  ensure_user_menu(...)             เรียกตอนผู้ใช้ทักเข้ามา — ผูกเมนูให้ถูกบทบาทเมื่อบทบาทเปลี่ยน

ตัวเรียก HTTP รับเป็นพารามิเตอร์ (http=requests) เพื่อทดสอบโดยไม่ยิง LINE จริง
"""
import io
import logging
import os
import threading
import time

from db import org_features

logger = logging.getLogger("OrgChatAI.RichMenu")

WIDTH, HEIGHT = 2500, 1686
CELL_W, CELL_H = (833, 833, 834), 843

# (ข้อความบนปุ่ม, คำอธิบายสั้น, ชนิดไอคอน, สีเน้น, action)  action = ("message", text) | ("uri", path)
MENUS = {
    "employee": [
        ("ค้นหาเอกสาร", "ถามคลังความรู้ AI", "search", "#38bdf8", ("message", "ค้นหา ")),
        ("ขอลางาน", "ส่งใบลาออนไลน์", "calendar", "#f472b6", ("message", "ลางาน")),
        ("เบิกจ่าย", "ส่งสลิปและใบเสร็จ", "wallet", "#34d399", ("message", "เบิก")),
        ("ประวัติการลา", "เช็กวันลาคงเหลือ", "list", "#fbbf24", ("message", "ประวัติการลา")),
        ("เปิดเว็บ", "เข้าหน้าแดชบอร์ด", "globe", "#818cf8", ("uri", "/")),
        ("ผูกบัญชี", "เชื่อมต่อ LINE กับเว็บ", "user", "#a78bfa", ("message", "ผูกบัญชี")),
    ],
    "manager": [
        ("รออนุมัติ", "พิจารณาคำขอทีม", "check", "#34d399", ("message", "รออนุมัติ")),
        ("ค้นหาเอกสาร", "ถามคลังความรู้ AI", "search", "#38bdf8", ("message", "ค้นหา ")),
        ("สรุปรายจ่าย", "ยอดใช้จ่ายวันนี้", "trend", "#fbbf24", ("message", "สรุปรายจ่ายวันนี้")),
        ("ขอลางาน", "ส่งใบลาออนไลน์", "calendar", "#f472b6", ("message", "ลางาน")),
        ("เบิกจ่าย", "ส่งสลิปและใบเสร็จ", "wallet", "#818cf8", ("message", "เบิก")),
        ("เปิดเว็บ", "เข้าหน้าแดชบอร์ด", "globe", "#a78bfa", ("uri", "/")),
    ],
    "admin": [
        ("แดชบอร์ด", "ภาพรวมและรายงาน", "chart", "#818cf8", ("uri", "/dashboard")),
        ("รออนุมัติ", "พิจารณาคำขอทั้งหมด", "check", "#34d399", ("message", "รออนุมัติ")),
        ("สรุปรายจ่าย", "ยอดใช้จ่ายวันนี้", "trend", "#fbbf24", ("message", "สรุปรายจ่ายวันนี้")),
        ("ลิงก์ชีต/ไดรฟ์", "เปิดไฟล์บัญชีองค์กร", "link", "#38bdf8", ("message", "ขอลิงก์")),
        ("ค้นหาเอกสาร", "ถามคลังความรู้ AI", "search", "#f472b6", ("message", "ค้นหา ")),
        ("จัดการองค์กร", "สมาชิกและตั้งค่าระบบ", "building", "#a78bfa", ("uri", "/")),
    ],
}
MENU_TITLE = {"employee": "เมนูพนักงาน", "manager": "เมนูหัวหน้า", "admin": "เมนูผู้ดูแล"}


def _areas(role: str, base_url: str) -> list:
    areas = []
    for i, (_label, _sub, _icon, _color, (kind, val)) in enumerate(MENUS[role]):
        col, row = i % 3, i // 3
        x = sum(CELL_W[:col])
        action = ({"type": "message", "text": val} if kind == "message"
                  else {"type": "uri", "uri": base_url.rstrip("/") + val})
        areas.append({"bounds": {"x": x, "y": row * CELL_H, "width": CELL_W[col], "height": CELL_H}, "action": action})
    return areas


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], ratio: float) -> tuple[int, int, int]:
    return tuple(int(c1[i] * (1 - ratio) + c2[i] * ratio) for i in range(3))


def _draw_vector_icon(d, kind: str, cx: int, cy: int, size: int, stroke_rgb: tuple[int, int, int], w: int):
    """วาดไอคอนเส้นเวกเตอร์แบบเรียบคมชัดสไตล์ Lucide (วาดที่ความละเอียด 2x แล้วย่อลงให้ขอบเนียนกริบ)"""
    r = size // 2
    if kind == "chart":
        bw = max(w + 2, int(size * 0.17))
        gap = int(size * 0.11)
        x0 = cx - int(bw * 1.5 + gap)
        heights = [int(size * 0.45), int(size * 0.84), int(size * 0.62)]
        y_bot = cy + r - int(size * 0.08)
        for idx, bh in enumerate(heights):
            bx = x0 + idx * (bw + gap)
            d.rounded_rectangle([bx, y_bot - bh, bx + bw, y_bot], radius=bw // 3, outline=stroke_rgb, width=w)
    elif kind == "check":
        pad = int(r * 0.86)
        d.rounded_rectangle([cx - pad, cy - pad, cx + pad, cy + pad], radius=int(size * 0.24), outline=stroke_rgb, width=w)
        pts = [(cx - int(r * 0.42), cy + int(r * 0.02)), (cx - int(r * 0.1), cy + int(r * 0.34)), (cx + int(r * 0.45), cy - int(r * 0.32))]
        d.line(pts, fill=stroke_rgb, width=w + 2, joint="curve")
    elif kind == "trend":
        pad = int(r * 0.86)
        d.line([(cx - pad, cy - pad), (cx - pad, cy + pad), (cx + pad, cy + pad)], fill=stroke_rgb, width=w, joint="curve")
        pts = [(cx - int(r * 0.48), cy + int(r * 0.32)), (cx - int(r * 0.08), cy - int(r * 0.06)),
               (cx + int(r * 0.16), cy + int(r * 0.14)), (cx + int(r * 0.66), cy - int(r * 0.42))]
        d.line(pts, fill=stroke_rgb, width=w + 2, joint="curve")
        ax, ay = pts[-1]
        ah = int(r * 0.34)
        d.line([(ax - ah, ay), (ax, ay), (ax, ay + ah)], fill=stroke_rgb, width=w + 2, joint="curve")
    elif kind == "link":
        import math
        # สองห่วงแคปซูลเอียง 45 องศาเกี่ยวกัน
        lw = int(size * 0.34)
        ll = int(size * 0.54)
        for ox, oy in ((-int(size * 0.14), int(size * 0.14)), (int(size * 0.14), -int(size * 0.14))):
            px, py = cx + ox, cy + oy
            ang = math.radians(-45)
            ca, sa = math.cos(ang), math.sin(ang)
            pts = []
            for deg in range(0, 361, 15):
                t = math.radians(deg)
                # squircle-ish capsule
                ux = (ll * 0.5) * (1 if math.cos(t) >= 0 else -1) * (abs(math.cos(t)) ** 0.55)
                uy = (lw * 0.5) * (1 if math.sin(t) >= 0 else -1) * (abs(math.sin(t)) ** 0.55)
                pts.append((px + ux * ca - uy * sa, py + ux * sa + uy * ca))
            d.line(pts, fill=stroke_rgb, width=w, joint="curve")
    elif kind == "search":
        cr = int(r * 0.62)
        gcx, gcy = cx - int(r * 0.14), cy - int(r * 0.14)
        d.ellipse([gcx - cr, gcy - cr, gcx + cr, gcy + cr], outline=stroke_rgb, width=w)
        hx1 = gcx + int(cr * 0.72)
        hy1 = gcy + int(cr * 0.72)
        hx2 = cx + int(r * 0.82)
        hy2 = cy + int(r * 0.82)
        d.line([(hx1, hy1), (hx2, hy2)], fill=stroke_rgb, width=w + 2)
    elif kind == "building":
        bw = int(size * 0.58)
        bh = int(size * 0.82)
        x1, y1, x2, y2 = cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2
        d.rounded_rectangle([x1, y1, x2, y2], radius=int(size * 0.1), outline=stroke_rgb, width=w)
        d.line([(x1 - int(size * 0.12), y2), (x2 + int(size * 0.12), y2)], fill=stroke_rgb, width=w)
        # ช่องหน้าต่าง 2x2 + ประตู
        win_w = max(w, int(bw * 0.18))
        for ry in (y1 + int(bh * 0.24), y1 + int(bh * 0.48)):
            for rx in (cx - int(bw * 0.2), cx + int(bw * 0.2)):
                d.line([(rx - win_w // 2, ry), (rx + win_w // 2, ry)], fill=stroke_rgb, width=w)
        dw = int(bw * 0.28)
        dh = int(bh * 0.24)
        d.rectangle([cx - dw // 2, y2 - dh, cx + dw // 2, y2], outline=stroke_rgb, width=w)
    elif kind == "calendar":
        pad = int(r * 0.84)
        top = cy - int(r * 0.72)
        d.rounded_rectangle([cx - pad, top, cx + pad, cy + pad], radius=int(size * 0.16), outline=stroke_rgb, width=w)
        d.line([(cx - pad, top + int(size * 0.28)), (cx + pad, top + int(size * 0.28))], fill=stroke_rgb, width=w)
        for hx in (cx - int(r * 0.42), cx + int(r * 0.42)):
            d.line([(hx, top - int(size * 0.12)), (hx, top + int(size * 0.1))], fill=stroke_rgb, width=w)
        d.line([(cx - int(r * 0.36), cy + int(r * 0.18)), (cx + int(r * 0.36), cy + int(r * 0.18))], fill=stroke_rgb, width=w)
    elif kind == "wallet":
        pw, ph = int(size * 0.86), int(size * 0.66)
        x1, y1, x2, y2 = cx - pw // 2, cy - ph // 2, cx + pw // 2, cy + ph // 2
        d.rounded_rectangle([x1, y1, x2, y2], radius=int(size * 0.16), outline=stroke_rgb, width=w)
        cw, ch = int(pw * 0.34), int(ph * 0.38)
        d.rounded_rectangle([x2 - cw, cy - ch // 2, x2 + w, cy + ch // 2], radius=ch // 2, outline=stroke_rgb, width=w)
        d.ellipse([x2 - int(cw * 0.62) - w, cy - w, x2 - int(cw * 0.62) + w, cy + w], fill=stroke_rgb)
    elif kind == "list":
        pw, ph = int(size * 0.66), int(size * 0.84)
        x1, y1, x2, y2 = cx - pw // 2, cy - ph // 2, cx + pw // 2, cy + ph // 2
        d.rounded_rectangle([x1, y1, x2, y2], radius=int(size * 0.14), outline=stroke_rgb, width=w)
        for idx in range(3):
            ly = cy - int(ph * 0.18) + idx * int(ph * 0.22)
            d.line([(x1 + int(pw * 0.22), ly), (x2 - int(pw * 0.22), ly)], fill=stroke_rgb, width=w)
    elif kind == "globe":
        gr = int(r * 0.84)
        d.ellipse([cx - gr, cy - gr, cx + gr, cy + gr], outline=stroke_rgb, width=w)
        d.ellipse([cx - int(gr * 0.44), cy - gr, cx + int(gr * 0.44), cy + gr], outline=stroke_rgb, width=w)
        d.line([(cx - gr, cy), (cx + gr, cy)], fill=stroke_rgb, width=w)
    elif kind == "user":
        hr = int(r * 0.34)
        hcy = cy - int(r * 0.34)
        d.ellipse([cx - hr, hcy - hr, cx + hr, hcy + hr], outline=stroke_rgb, width=w)
        sr = int(r * 0.72)
        d.arc([cx - sr, cy + int(r * 0.08), cx + sr, cy + int(r * 1.18)], start=195, end=345, fill=stroke_rgb, width=w)


def render_image(role: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    S = 2  # วาด 2x แล้วย่อ LANCZOS ให้เส้นและตัวอักษรคมเนียนระดับ Retina
    W, H = WIDTH * S, HEIGHT * S
    bg_rgb = _hex_rgb("#131720")
    card_rgb = _hex_rgb("#1B212C")
    border_rgb = _hex_rgb("#283040")

    img = Image.new("RGB", (W, H), bg_rgb)
    d = ImageDraw.Draw(img)

    def font(size, bold=False):
        names = (["leelawdb.ttf", "tahomabd.ttf", "THSarabunNew-Bold.ttf"] if bold else ["LeelawUI.ttf", "leelawad.ttf", "tahoma.ttf", "THSarabunNew.ttf"]) + ["DejaVuSans.ttf"]
        local_fonts = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "fonts") + os.sep
        for base in ("C:\\Windows\\Fonts\\", local_fonts, "/usr/share/fonts/truetype/dejavu/", ""):
            for n in names:
                try:
                    return ImageFont.truetype(base + n, size)
                except Exception:
                    continue
        return ImageFont.load_default()

    f_title = font(68 * S, bold=True)
    f_sub = font(42 * S, bold=False)

    # เส้นคั่นด้านบนบางๆ
    d.rectangle([(0, 0), (W, 4 * S)], fill=border_rgb)

    pad_x, pad_y = 26 * S, 26 * S
    for i, (label, sub, icon_kind, accent_hex, _a) in enumerate(MENUS[role]):
        col, row = i % 3, i // 3
        x0 = sum(CELL_W[:col]) * S + pad_x
        y0 = row * CELL_H * S + pad_y
        x1 = (sum(CELL_W[:col]) + CELL_W[col]) * S - pad_x
        y1 = (row + 1) * CELL_H * S - pad_y

        # การ์ดพื้นผิวเรียบหรูขอบมน
        d.rounded_rectangle([x0, y0, x1, y1], radius=44 * S, fill=card_rgb, outline=border_rgb, width=2 * S)

        cx = (x0 + x1) // 2
        cy = (y0 + y1) // 2

        accent_rgb = _hex_rgb(accent_hex)
        badge_bg = _mix_rgb(card_rgb, accent_rgb, 0.14)
        badge_border = _mix_rgb(card_rgb, accent_rgb, 0.34)
        icon_fg = _mix_rgb((248, 250, 252), accent_rgb, 0.45)

        # กรอบไอคอนสี่เหลี่ยมมุมมน (Squircle) สไตล์ Apple / Linear
        bs = 112 * S
        icy = cy - 115 * S
        d.rounded_rectangle([cx - bs, icy - bs, cx + bs, icy + bs], radius=56 * S, fill=badge_bg, outline=badge_border, width=2 * S)
        _draw_vector_icon(d, icon_kind, cx, icy, 108 * S, icon_fg, 9 * S)

        # ชื่อเมนู + คำอธิบายย่อยด้านล่าง
        d.text((cx, cy + 88 * S), label, font=f_title, fill=(248, 250, 252), anchor="mm")
        d.text((cx, cy + 168 * S), sub, font=f_sub, fill=(148, 163, 184), anchor="mm")

    out_img = img.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out_img.save(buf, "PNG")
    return buf.getvalue()


def _hdr(token, ctype="application/json"):
    return {"Authorization": f"Bearer {token}", "Content-Type": ctype}


def setup_menus(org_id: int, token: str, base_url: str = None, http=None) -> dict:
    """สร้างเมนูครบ 3 บทบาท  คืน {"ok", "menus": {role: id}, "errors": [...]}"""
    if http is None:
        import requests as http
    base_url = (base_url or os.environ.get("BASE_URL") or "https://openchat.sbs").rstrip("/")
    old = org_features.get_menu_ids(org_id)
    result, errors = {}, []
    for role in org_features.MENU_ROLES:
        body = {"size": {"width": WIDTH, "height": HEIGHT}, "selected": role == "employee",
                "name": f"OrgChat-{role}-org{org_id}", "chatBarText": MENU_TITLE[role], "areas": _areas(role, base_url)}
        r = http.post("https://api.line.me/v2/bot/richmenu", headers=_hdr(token), json=body, timeout=15)
        if r.status_code != 200:
            errors.append(f"{role}: สร้างเมนูไม่สำเร็จ ({r.status_code})")
            continue
        mid = r.json().get("richMenuId")
        up = http.post(f"https://api-data.line.me/v2/bot/richmenu/{mid}/content", headers=_hdr(token, "image/png"),
                       data=render_image(role), timeout=30)
        if up.status_code != 200:
            errors.append(f"{role}: อัปโหลดรูปไม่สำเร็จ ({up.status_code})")
            try:
                http.delete(f"https://api.line.me/v2/bot/richmenu/{mid}", headers=_hdr(token), timeout=10)
            except Exception:
                pass
            continue
        org_features.save_menu_id(org_id, role, mid)
        result[role] = mid
        if old.get(role):  # เก็บกวาดเมนูเดิมของระบบนี้ (ไม่แตะเมนูอื่นของ OA)
            try:
                http.delete(f"https://api.line.me/v2/bot/richmenu/{old[role]}", headers=_hdr(token), timeout=10)
            except Exception:
                pass
    if result.get("employee"):
        d = http.post(f"https://api.line.me/v2/bot/user/all/richmenu/{result['employee']}", headers=_hdr(token), timeout=15)
        if d.status_code != 200:
            errors.append(f"ตั้งเมนูเริ่มต้นไม่สำเร็จ ({d.status_code})")
    _ROLE_CACHE.clear()
    # ผูกเมนูใหม่ให้สมาชิกทุกคนในองค์กรที่เชื่อม LINE ไว้แล้วทันที (ไม่ต้องรอให้ทักข้อความเข้ามาใหม่)
    relinked = 0
    try:
        import database
        conn = database._get_conn()
        try:
            rows = conn.execute(
                "SELECT om.username, up.line_user_id FROM organization_members om "
                "JOIN user_profiles up ON om.username = up.username COLLATE NOCASE "
                "WHERE om.organization_id = ? AND up.line_user_id IS NOT NULL AND length(up.line_user_id) > 0",
                (int(org_id),)
            ).fetchall()
        finally:
            conn.close()
        for uname, lid in rows:
            role = org_features.role_for_menu(uname, org_id)
            if apply_role_menu(lid, role, org_id, token, http=http):
                relinked += 1
                _ROLE_CACHE[lid] = (role, result.get(role), time.time())
    except Exception as e:
        logger.warning(f"[rich-menu] relink members failed: {e}")
    return {"ok": len(result) == len(org_features.MENU_ROLES) and not errors, "menus": result, "errors": errors, "relinked": relinked}


def apply_role_menu(line_user_id: str, role: str, org_id: int, token: str, http=None) -> bool:
    if role not in org_features.MENU_ROLES:
        role = "employee"
    mid = org_features.get_menu_ids(org_id).get(role)
    if not (mid and token and line_user_id):
        return False
    if http is None:
        import requests as http
    try:
        r = http.post(f"https://api.line.me/v2/bot/user/{line_user_id}/richmenu/{mid}", headers=_hdr(token), timeout=10)
        return r.status_code == 200
    except Exception as e:
        logger.warning(f"[rich-menu] link failed: {e}")
        return False


_ROLE_CACHE: dict = {}
_ROLE_TTL = 600


def ensure_user_menu(line_user_id: str, username: str, org_id, token: str, http=None, background=True) -> None:
    """ผูกเมนูตามบทบาทเมื่อบทบาทหรือ menu_id เปลี่ยน (cache ในหน่วยความจำ 10 นาที ไม่ยิง LINE ทุกข้อความ)"""
    if not (line_user_id and username and org_id and token):
        return
    role = org_features.role_for_menu(username, org_id)
    mid = org_features.get_menu_ids(org_id).get(role)
    hit = _ROLE_CACHE.get(line_user_id)
    if hit and len(hit) == 3 and hit[0] == role and hit[1] == mid and time.time() - hit[2] < _ROLE_TTL:
        return

    def _do():
        if apply_role_menu(line_user_id, role, org_id, token, http=http):
            _ROLE_CACHE[line_user_id] = (role, mid, time.time())

    if background:
        threading.Thread(target=_do, daemon=True).start()
    else:
        _do()
