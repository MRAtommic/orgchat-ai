# -*- coding: utf-8 -*-
"""
webai/tests/test_line_design_system.py — Verify OrgChat clean-ui design system
for LINE Flex cards: Zero-Emoji rule, folder-band palette, LINE schema hygiene,
and clean multi-org badge injection.
"""
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

WEBAI_DIR = Path(__file__).parent.parent.absolute()
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

os.environ.setdefault("FLASK_SECRET_KEY", "x" * 24)

from tests.test_helpers import BaseTestCase
from routes import line_flex, line_design_system as ds
import line_approvals

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\u2600-\u27BF"
    "\u231A-\u231B"
    "]+"
)


def _collect_strings(node, path=""):
    """Yield (path, text) for all user-facing text & action labels in a Flex JSON."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("text", "label", "altText") and isinstance(v, str):
                yield (f"{path}.{k}", v)
            else:
                yield from _collect_strings(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _collect_strings(item, f"{path}[{i}]")


def _assert_no_emojis(testcase, card, name):
    found = [(p, txt) for p, txt in _collect_strings(card) if EMOJI_RE.search(txt)]
    testcase.assertEqual(found, [], f"Emoji leaked in {name}: {found}")


def _assert_no_forbidden_keys(testcase, node, name):
    if isinstance(node, dict):
        if "weight" in node:
            testcase.assertEqual(node["weight"], "bold", f"Invalid weight in {name}: {node['weight']}")
        testcase.assertNotIn("borderWidth", node, f"borderWidth not allowed in {name}")
        testcase.assertNotIn("letterSpacing", node, f"letterSpacing not allowed in {name}")
        for k, v in node.items():
            if k == "text":
                testcase.assertTrue(isinstance(v, str) and v.strip() != "", f"Empty text in {name}")
            _assert_no_forbidden_keys(testcase, v, name)
    elif isinstance(node, list):
        for x in node:
            _assert_no_forbidden_keys(testcase, x, name)


class TestLineDesignSystem(BaseTestCase):
    def _all_cards(self):
        return {
            "magic_link": line_flex.create_magic_link_flex_bubble("https://openchat.sbs/link", code="1234-5678"),
            "leave_approval": line_flex.create_leave_approval_flex_bubble(
                12, "สมชาย ใจดี", "Vacation", "2026-12-30", "2026-12-31", "พักผ่อนปลายปี", department="บัญชี", position="เจ้าหน้าที่"
            ),
            "expense_approval": line_approvals.build_approval_flex(
                {"id": 45, "title": "ค่าเดินทาง", "amount": 500}, "สมหญิง รักดี", dept="การตลาด", org_name="Heartwarming Co., Ltd."
            ),
            "morning_briefing": line_flex.create_morning_briefing_flex_bubble(
                "Heartwarming Co., Ltd.",
                "24/12/2026",
                [{"start_time": "10:00", "title": "ประชุมสรุปงบ"}],
                [{"display_name": "มานี", "type": "ลาพักร้อน"}],
                {"count": 4, "total_amount": 12500.0},
                pending_leaves_count=2,
            ),
            "onboarding": line_flex.create_onboarding_guide_flex_bubble(
                "https://openchat.sbs", link_magic_url="https://openchat.sbs/link", code="9988-7766"
            ),
            "links": line_flex.create_links_flex_bubble("https://docs.google.com/spreadsheets/d/x", "https://drive.google.com"),
            "generic_notif": line_flex.create_line_flex_bubble(
                "🏖️ อัปเดตผลการขออนุมัติการลา",
                "การแจ้งเตือน",
                {"ผลการพิจารณา": "อนุมัติแล้ว ✅", "ผู้อนุมัติ": "pamsiriyut", "ช่วงวันลา": "30-31 ธ.ค. 2569"},
                org_label="Heartwarming Co., Ltd.",
            ),
            "meeting_reminder": line_flex.create_meeting_reminder_flex_bubble(
                {"title": "ประชุมทีมขาย", "start_date": "24/12/2026", "start_time": "14:00", "category": "Meeting", "display_name": "สมชาย"},
                minutes_before=30,
            ),
            "duplicate_warning": line_flex.create_duplicate_warning_flex_bubble(
                "สลิปโอนเงิน", 5, "REF20261224", 19.0, "https://docs.google.com/spreadsheets/d/x"
            ),
        }

    def test_zero_emojis_across_all_redesigned_cards(self):
        for name, card in self._all_cards().items():
            _assert_no_emojis(self, card, name)
            _assert_no_forbidden_keys(self, card, name)

    def test_org_badge_injection_is_plain_text_and_idempotent(self):
        base = line_flex.create_meeting_reminder_flex_bubble(
            {"title": "ประชุมด่วน", "start_date": "24/12/2026", "start_time": "15:00"},
            minutes_before=15,
        )
        tagged = ds.ds_inject_org_label(base, "🏢 Heartwarming Co., Ltd.")
        tagged_twice = ds.ds_inject_org_label(tagged, "Heartwarming Co., Ltd.")
        _assert_no_emojis(self, tagged, "tagged")
        first_txt = tagged["header"]["contents"][0]["contents"][0]["text"]
        self.assertIn("Heartwarming Co., Ltd.", first_txt)
        # Idempotent: calling twice does not duplicate the org name
        first_txt_2 = tagged_twice["header"]["contents"][0]["contents"][0]["text"]
        self.assertEqual(first_txt_2.count("Heartwarming Co., Ltd."), 1)

    def test_folder_picker_uses_know_theme_and_zero_emojis(self):
        fake_items = [
            {"id": "f1", "name": "สลิปโอนเงิน", "mimeType": "application/vnd.google-apps.folder"},
            {"id": "f2", "name": "ใบเสร็จ_ใบกำกับ", "mimeType": "application/vnd.google-apps.folder"},
        ]
        with mock.patch("google_drive_service.google_manager.list_subfolders", return_value=fake_items):
            flex = line_flex.get_folder_flex_message(user_id="U123", pending_id="pending_1")
        self.assertEqual(flex["contents"]["header"]["backgroundColor"], "#E5DCFF")
        _assert_no_emojis(self, flex, "folder_picker")


if __name__ == "__main__":
    unittest.main()
