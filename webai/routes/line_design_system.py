# -*- coding: utf-8 -*-
"""
routes/line_design_system.py — Unified OrgChat `clean-ui` Design System for LINE Flex Messages.

Mirrors the exact color tokens, folder bands, typography hierarchy, and surface
rules defined in `static/css/page.css` and `static/css/shell.css`.
Strictly enforces a Zero-Emoji UI Policy on card headers, status pills, buttons,
org labels, and footers.
"""
import copy
import re
from typing import Any

# ─────────────────────────────────────────────────────────────
# Base Surface & Text Tokens (1:1 with webai/static/css/page.css)
# ─────────────────────────────────────────────────────────────
SURFACE = "#FFFFFF"
FILL = "#F2F4F7"
LINE = "#DFE2E8"
TEXT = "#1B1F27"
MUTED = "#586071"
SUBTLE = "#868F9F"
ACCENT = "#2563EB"
LINK = "#1D5AD8"

# 5-Category Folder Bands (matches .g-main / .g-work / .g-money / .g-know / .g-admin)
THEMES: dict[str, dict[str, str]] = {
    "main": {"band": "#DCE8FF", "ink": "#173F95", "pic": "#2563EB", "soft": "#EEF4FF"},
    "work": {"band": "#CFEEE4", "ink": "#0B5A45", "pic": "#0F8A68", "soft": "#ECFDF5"},
    "money": {"band": "#FFE5B8", "ink": "#7A4300", "pic": "#D98A12", "soft": "#FFFBEB"},
    "know": {"band": "#E5DCFF", "ink": "#4B2AA0", "pic": "#7452D6", "soft": "#F5F2FF"},
    "admin": {"band": "#DDE3EC", "ink": "#2F3C52", "pic": "#5B6B85", "soft": "#F2F4F7"},
}

# Semantic Status Tokens
STATUS_TONES: dict[str, dict[str, str]] = {
    "ok": {"bg": "#ECFDF5", "text": "#047857", "dot": "#047857"},
    "warn": {"bg": "#FFFBEB", "text": "#B45309", "dot": "#B45309"},
    "error": {"bg": "#FDECEC", "text": "#C62828", "dot": "#C62828"},
    "info": {"bg": "#E8EFFD", "text": "#1D5AD8", "dot": "#2563EB"},
    "neutral": {"bg": "#F2F4F7", "text": "#586071", "dot": "#868F9F"},
}

# Comprehensive Unicode emoji matcher (symbols, pictographs, dingbats, variation selectors)
_EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FA6F"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u27BF"
    "\u231A-\u231B"
    "\u23E9-\u23FA"
    "\u25AA-\u25FE"
    "\u2B05-\u2B55"
    "\uFE0F"
    "\u200D"
    "]+",
    flags=re.UNICODE,
)


def ds_strip_emojis(text: Any) -> str:
    """Remove emojis and collapse extra whitespace for clean corporate typography."""
    if text is None:
        return ""
    cleaned = _EMOJI_RE.sub("", str(text))
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def ds_theme(name: str | None) -> dict[str, str]:
    """Return theme palette dict by name (defaults to 'main')."""
    if not name:
        return THEMES["main"]
    return THEMES.get(str(name).strip().lower(), THEMES["main"])


def ds_infer_theme_from_text(title: str = "", subtitle: str = "", color: str = "") -> str:
    """Infer the closest OrgChat folder-band theme from legacy title/color arguments."""
    hay = f"{title} {subtitle}".lower()
    if any(k in hay for k in ("ลา", "leave", "ประชุม", "นัดหมาย", "meeting", "schedule", "ปฏิทิน", "kanban", "งาน", "ลงเวลา", "attendance")):
        return "work"
    if any(k in hay for k in ("เบิก", "เงิน", "สลิป", "ใบเสร็จ", "ภาษี", "บิล", "expense", "receipt", "slip", "ค่าใช้จ่าย", "งบ")):
        return "money"
    if any(k in hay for k in ("โพสต์", "ฟีด", "feed", "โฟลเดอร์", "ไฟล์", "คลัง", "drive", "wiki")):
        return "know"
    if any(k in hay for k in ("ปลอดภัย", "security", "ip", "ประกาศ", "announcement", "admin", "แอดมิน", "briefing", "สรุปภาพรวม", "ระบบ")):
        return "admin"
    c = (color or "").lower()
    if c in ("#10b981", "#047857", "#0f8a68", "#059669"):
        return "work"
    if c in ("#e67e22", "#d98a12", "#f59e0b", "#b45309", "#d97706"):
        return "money"
    if c in ("#7c3aed", "#7452d6", "#6366f1"):
        return "know"
    if c in ("#0f172a", "#1b2838", "#334155", "#475569", "#5b6b85"):
        return "admin"
    return "main"


def ds_clean(obj: Any) -> Any:
    """Sanitize a LINE Flex JSON object so no empty text nodes or invalid keys slip through."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "weight" and v != "bold":
                continue
            if k in ("letterSpacing", "borderWidth"):
                continue
            if k == "text" and isinstance(v, str) and not v.strip():
                out[k] = "-"
            elif v is not None:
                out[k] = ds_clean(v)
        return out
    if isinstance(obj, list):
        return [ds_clean(x) for x in obj if x is not None]
    return obj


def ds_status_pill(label: str, tone: str = "neutral") -> dict[str, Any]:
    """Compact status pill with a 6x6px colored dot (matches web clean-ui badges)."""
    t = STATUS_TONES.get(tone, STATUS_TONES["neutral"])
    clean_lbl = ds_strip_emojis(label) or "-"
    return {
        "type": "box",
        "layout": "horizontal",
        "backgroundColor": t["bg"],
        "cornerRadius": "99px",
        "paddingTop": "3px",
        "paddingBottom": "3px",
        "paddingStart": "8px",
        "paddingEnd": "8px",
        "alignItems": "center",
        "flex": 0,
        "contents": [
            {
                "type": "box",
                "layout": "vertical",
                "width": "6px",
                "height": "6px",
                "cornerRadius": "99px",
                "backgroundColor": t["dot"],
                "contents": [],
            },
            {
                "type": "text",
                "text": clean_lbl,
                "size": "xxs",
                "weight": "bold",
                "color": t["text"],
                "margin": "xs",
                "flex": 0,
            },
        ],
    }


def ds_kv_row(label: str, value: Any, value_color: str = TEXT, bold: bool = True, label_flex: int = 3, value_flex: int = 5) -> dict[str, Any]:
    """Standardized label/value row used across every card."""
    val_str = str(value).strip() if value is not None else "-"
    if not val_str:
        val_str = "-"
    return {
        "type": "box",
        "layout": "baseline",
        "spacing": "sm",
        "contents": [
            {"type": "text", "text": ds_strip_emojis(label) or "-", "size": "xs", "color": MUTED, "flex": label_flex, "wrap": True},
            {"type": "text", "text": val_str, "size": "xs", "color": value_color, "weight": "bold" if bold else "regular", "flex": value_flex, "wrap": True, "align": "end"},
        ],
    }


def ds_kv_list(rows: list[tuple[str, Any]], label_flex: int = 3, value_flex: int = 5, spacing: str = "sm") -> dict[str, Any]:
    """Vertical list of standardized label/value rows."""
    contents = []
    for item in rows:
        if not item:
            continue
        k, v = item[0], item[1]
        if v is None or str(v).strip() == "":
            continue
        color = item[2] if len(item) > 2 and item[2] else TEXT
        contents.append(ds_kv_row(k, v, value_color=color, label_flex=label_flex, value_flex=value_flex))
    return {
        "type": "box",
        "layout": "vertical",
        "spacing": spacing,
        "contents": contents or [{"type": "text", "text": "-", "size": "xs", "color": SUBTLE}],
    }


def ds_callout(text: str, tone: str = "warn", title: str | None = None) -> dict[str, Any]:
    """Left-accent callout box (3px colored bar + soft surface) replacing warning emojis."""
    t = STATUS_TONES.get(tone, STATUS_TONES["neutral"])
    inner: list[dict[str, Any]] = []
    if title:
        inner.append({"type": "text", "text": ds_strip_emojis(title), "size": "xs", "weight": "bold", "color": t["text"], "wrap": True})
    if text:
        inner.append({"type": "text", "text": ds_strip_emojis(text), "size": "xs", "color": TEXT, "wrap": True, "margin": "xs" if title else "none"})
    return {
        "type": "box",
        "layout": "horizontal",
        "backgroundColor": t["bg"],
        "cornerRadius": "8px",
        "contents": [
            {"type": "box", "layout": "vertical", "width": "3px", "backgroundColor": t["dot"], "contents": []},
            {"type": "box", "layout": "vertical", "paddingAll": "10px", "flex": 1, "contents": inner},
        ],
    }


def ds_section_title(title: str, count_text: str | None = None, margin: str = "none") -> dict[str, Any]:
    """Clean section heading with optional right-aligned count/meta text."""
    contents: list[dict[str, Any]] = [
        {"type": "text", "text": ds_strip_emojis(title), "size": "xs", "weight": "bold", "color": MUTED, "flex": 1, "wrap": True}
    ]
    if count_text:
        contents.append({"type": "text", "text": ds_strip_emojis(count_text), "size": "xxs", "color": SUBTLE, "flex": 0, "align": "end"})
    return {"type": "box", "layout": "horizontal", "margin": margin, "alignItems": "center", "contents": contents}


def ds_button(label: str, action: dict[str, Any], variant: str = "secondary", color: str | None = None, flex: int | None = None) -> dict[str, Any]:
    """Unified button box supporting primary, secondary, approve, and soft-danger variants."""
    clean_lbl = ds_strip_emojis(label)[:20] or "เปิดดู"
    clean_action = dict(action)
    clean_action["label"] = clean_lbl
    if "displayText" in clean_action and isinstance(clean_action["displayText"], str):
        clean_action["displayText"] = ds_strip_emojis(clean_action["displayText"])[:300]

    if variant == "primary":
        bg = color or ACCENT
        fg = "#FFFFFF"
    elif variant == "approve":
        bg = color or "#047857"
        fg = "#FFFFFF"
    elif variant == "danger_soft":
        bg = "#FDECEC"
        fg = "#C62828"
    else:
        bg = FILL
        fg = TEXT

    btn: dict[str, Any] = {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": bg,
        "cornerRadius": "8px",
        "paddingTop": "10px",
        "paddingBottom": "10px",
        "paddingStart": "12px",
        "paddingEnd": "12px",
        "justifyContent": "center",
        "alignItems": "center",
        "action": clean_action,
        "contents": [
            {"type": "text", "text": clean_lbl, "size": "sm", "weight": "bold", "color": fg, "align": "center", "wrap": False}
        ],
    }
    if flex is not None:
        btn["flex"] = flex
    return btn


def ds_action_row(buttons: list[dict[str, Any]], spacing: str = "sm") -> dict[str, Any]:
    """Horizontal row of equal-flex buttons."""
    items = []
    for b in buttons:
        bc = dict(b)
        bc.setdefault("flex", 1)
        items.append(bc)
    return {"type": "box", "layout": "horizontal", "spacing": spacing, "contents": items}


def ds_stat_tiles(stats: list[tuple[str, str, str]]) -> dict[str, Any]:
    """Row of minimal summary KPI tiles: (label, value, accent_color)."""
    tiles = []
    for label, value, color in stats:
        tiles.append({
            "type": "box",
            "layout": "vertical",
            "backgroundColor": FILL,
            "cornerRadius": "8px",
            "paddingAll": "10px",
            "flex": 1,
            "contents": [
                {"type": "text", "text": ds_strip_emojis(value) or "0", "size": "lg", "weight": "bold", "color": color or TEXT, "align": "center"},
                {"type": "text", "text": ds_strip_emojis(label), "size": "xxs", "color": MUTED, "align": "center", "margin": "xs", "wrap": True},
            ],
        })
    return {"type": "box", "layout": "horizontal", "spacing": "sm", "contents": tiles}


def ds_bubble(
    theme: str,
    category_label: str,
    title: str,
    subtitle: str | None = None,
    status_pill: tuple[str, str] | None = None,
    org_label: str | None = None,
    body_blocks: list[dict[str, Any]] | None = None,
    footer_actions: list[dict[str, Any]] | None = None,
    footer_note: str | None = None,
    size: str = "mega",
    title_size: str = "lg",
) -> dict[str, Any]:
    """Build a complete OrgChat `clean-ui` LINE Flex Bubble."""
    th = ds_theme(theme)
    kicker_text = ds_strip_emojis(category_label) or "OrgChat"
    if org_label:
        clean_org = ds_strip_emojis(org_label)
        if clean_org:
            kicker_text = f"{clean_org} · {kicker_text}"

    top_row: list[dict[str, Any]] = [
        {"type": "text", "text": kicker_text, "size": "xxs", "weight": "bold", "color": th["ink"], "flex": 1, "wrap": True}
    ]
    if status_pill:
        pill_label, pill_tone = status_pill
        top_row.append(ds_status_pill(pill_label, pill_tone))

    header_contents: list[dict[str, Any]] = [
        {"type": "box", "layout": "horizontal", "alignItems": "center", "spacing": "sm", "contents": top_row},
        {"type": "text", "text": ds_strip_emojis(title) or "-", "size": title_size, "weight": "bold", "color": th["ink"], "margin": "sm", "wrap": True},
    ]
    if subtitle:
        clean_sub = ds_strip_emojis(subtitle)
        if clean_sub:
            header_contents.append({"type": "text", "text": clean_sub, "size": "xs", "color": MUTED, "margin": "xs", "wrap": True})

    footer_contents: list[dict[str, Any]] = []
    if footer_actions:
        footer_contents.extend(footer_actions)
    note_txt = ds_strip_emojis(footer_note) if footer_note else ("OrgChat" if not org_label else f"OrgChat · {ds_strip_emojis(org_label)}")
    footer_contents.append({
        "type": "text",
        "text": note_txt,
        "size": "xxs",
        "color": SUBTLE,
        "align": "center",
        "margin": "md" if footer_actions else "none",
    })

    bubble: dict[str, Any] = {
        "type": "bubble",
        "size": size,
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": th["band"],
            "paddingAll": "18px",
            "contents": header_contents,
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": SURFACE,
            "paddingAll": "18px",
            "spacing": "md",
            "contents": list(body_blocks or [{"type": "text", "text": "-", "size": "xs", "color": MUTED}]),
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": SURFACE,
            "paddingTop": "12px",
            "paddingBottom": "12px",
            "paddingStart": "18px",
            "paddingEnd": "18px",
            "spacing": "sm",
            "contents": footer_contents,
        },
    }
    return ds_clean(bubble)


def ds_inject_org_label(flex_contents: dict[str, Any], org_label: str) -> dict[str, Any]:
    """Attach a plain text org label (zero emojis) ONLY for multi-org recipients."""
    clean_org = ds_strip_emojis(org_label)
    if not clean_org or not isinstance(flex_contents, dict):
        return flex_contents
    out = copy.deepcopy(flex_contents)

    def _apply(b: dict[str, Any]):
        if not isinstance(b, dict) or b.get("type") != "bubble":
            return
        header = b.get("header")
        if isinstance(header, dict) and isinstance(header.get("contents"), list) and header["contents"]:
            first = header["contents"][0]
            # If built with ds_bubble, prepend org name cleanly to the kicker text
            if isinstance(first, dict) and first.get("type") == "box" and first.get("layout") == "horizontal":
                inner_first = (first.get("contents") or [None])[0]
                if isinstance(inner_first, dict) and inner_first.get("type") == "text":
                    cur = ds_strip_emojis(inner_first.get("text", ""))
                    if clean_org not in cur:
                        inner_first["text"] = f"{clean_org} · {cur}" if cur else clean_org
                    return
            # Avoid duplicating if already injected
            if isinstance(first, dict) and first.get("type") == "text" and clean_org in str(first.get("text", "")):
                return
            header["contents"].insert(0, {
                "type": "text",
                "text": clean_org,
                "size": "xxs",
                "weight": "bold",
                "color": MUTED,
                "wrap": True,
                "margin": "none",
            })
            return
        body = b.get("body")
        if isinstance(body, dict) and isinstance(body.get("contents"), list):
            body["contents"].insert(0, {
                "type": "text",
                "text": clean_org,
                "size": "xxs",
                "weight": "bold",
                "color": MUTED,
                "wrap": True,
                "margin": "none",
            })

    if out.get("type") == "carousel" and isinstance(out.get("contents"), list):
        for item in out["contents"]:
            _apply(item)
    else:
        _apply(out)
    return out
