# -*- coding: utf-8 -*-
"""
webai/tests/test_ocr_auto_filing.py — Unit tests for Auto-OCR classification,
Option (B) uncertainty hold, default Google Drive folder provisioning,
folder picker filtering, doc_uid tracking, and atomic Drive+Sheets re-filing.
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

WEBAI_DIR = Path(__file__).parent.parent.absolute()
if str(WEBAI_DIR) not in sys.path:
    sys.path.insert(0, str(WEBAI_DIR))

from tests.test_helpers import BaseTestCase
import ai_providers
import database
import google_drive_service
from oauth2_service import GoogleOAuth2Service, DEFAULT_DRIVE_SUBFOLDERS
from routes import line_flex, line_webhook


class TestClassificationGuardrails(unittest.TestCase):
    """Tests for closed enum validation, QR override, Thai legal headers, custom rules, and Option B gating."""

    def test_hallucinated_category_clamped_to_other_and_triggers_option_b(self):
        raw = {
            "category": "ค่าน้ำมันรถบริษัท",  # Not in closed enum!
            "confidence": 0.92,
            "classification_reason": "AI invented a Thai category",
            "extracted_data": {"net_amount": 500},
        }
        out = ai_providers.verify_and_normalize_classification(raw)
        self.assertEqual(out["category"], "Other")
        self.assertTrue(out["needs_manual_folder"])
        self.assertLess(out["confidence"], ai_providers.AUTO_FILE_CONFIDENCE_THRESHOLD)

    def test_valid_emvco_qr_overrides_ambiguous_ai_category_to_slip(self):
        raw = {
            "category": "Other",
            "confidence": 0.30,
            "extracted_data": {"net_amount": 1250},
        }
        qr = {"is_valid_emvco": True, "transaction_id": "20261224ABC123"}
        out = ai_providers.verify_and_normalize_classification(raw, qr_decoded=qr)
        self.assertEqual(out["category"], "Slip")
        self.assertGreaterEqual(out["confidence"], 0.90)
        self.assertFalse(out["needs_manual_folder"])

    def test_slip_without_any_evidence_is_downgraded_to_option_b(self):
        raw = {
            "category": "Slip",
            "confidence": 0.85,
            "extracted_data": {},  # No QR, no ref, no bank, no amount
        }
        out = ai_providers.verify_and_normalize_classification(raw)
        self.assertLess(out["confidence"], ai_providers.AUTO_FILE_CONFIDENCE_THRESHOLD)
        self.assertTrue(out["needs_manual_folder"])

    def test_thai_legal_header_forces_wht_when_ai_guesses_receipt(self):
        raw = {
            "category": "Receipt",
            "confidence": 0.65,
            "summary": "หนังสือรับรองการหักภาษี ณ ที่จ่าย ภ.ง.ด.53",
            "extracted_data": {"net_amount": 3000},
        }
        out = ai_providers.verify_and_normalize_classification(raw)
        self.assertEqual(out["category"], "WHT")
        self.assertGreaterEqual(out["confidence"], 0.85)
        self.assertFalse(out["needs_manual_folder"])

    def test_thai_legal_header_forces_quotation_over_receipt(self):
        raw = {
            "category": "Receipt",
            "confidence": 0.60,
            "summary": "ใบเสนอราคา / Quotation ค่าบริการรายปี",
            "extracted_data": {"net_amount": 15000},
        }
        out = ai_providers.verify_and_normalize_classification(raw)
        self.assertEqual(out["category"], "Quotation")
        self.assertFalse(out["needs_manual_folder"])

    def test_low_confidence_triggers_option_b_manual_hold(self):
        raw = {
            "category": "Receipt",
            "confidence": 0.42,
            "summary": "ภาพเบลอ อ่านไม่ชัด",
            "extracted_data": {"net_amount": 100},
        }
        out = ai_providers.verify_and_normalize_classification(raw)
        self.assertEqual(out["category"], "Receipt")
        self.assertTrue(out["needs_manual_folder"])

    def test_org_custom_rule_overrides_category_and_sets_folder_override(self):
        # Canonical category target (Petty Cash -> Petty_Cash)
        raw = {
            "category": "Other",
            "confidence": 0.40,
            "summary": "ค่าซื้ออุปกรณ์จาก ร้านสมชายการไฟฟ้า",
            "extracted_data": {"receiver": "ร้านสมชายการไฟฟ้า", "net_amount": 850},
        }
        rules = [{"keyword": "สมชายการไฟฟ้า", "category_name": "Petty Cash", "rule_type": "contains"}]
        out = ai_providers.verify_and_normalize_classification(raw, custom_rules=rules)
        self.assertEqual(out["category"], "Petty_Cash")
        self.assertFalse(out["needs_manual_folder"])

        # Custom org-specific folder name target -> sets custom_folder_override
        raw2 = {
            "category": "Other",
            "confidence": 0.35,
            "summary": "ค่าเดินทาง Grab ไปพบลูกค้า",
            "extracted_data": {"receiver": "Grab", "net_amount": 220},
        }
        rules2 = [{"keyword": "grab", "category_name": "ค่าเดินทาง", "rule_type": "contains"}]
        out2 = ai_providers.verify_and_normalize_classification(raw2, custom_rules=rules2)
        self.assertEqual(out2["custom_folder_override"], "ค่าเดินทาง")
        self.assertFalse(out2["needs_manual_folder"])


class TestDefaultFoldersAndPicker(unittest.TestCase):
    """Tests for _init_default_drive_folders idempotency and strict folder filtering in LINE Flex picker."""

    def test_init_default_drive_folders_skips_existing_and_aliases(self):
        svc = GoogleOAuth2Service()
        created_names = []

        class _FakeExec:
            def __init__(self, payload):
                self._payload = payload

            def execute(self):
                return self._payload

        class _FakeFiles:
            def list(self, **kwargs):
                return _FakeExec({
                    "files": [
                        {"id": "f_slip", "name": "สลิปโอนเงิน"},
                        {"id": "f_stmt", "name": "statement"},  # alias for สเตตเมนต์
                    ]
                })

            def create(self, body=None, fields=None, **kwargs):
                name = body["name"]
                created_names.append(name)
                return _FakeExec({"id": f"new_{len(created_names)}", "name": name})

        fake_drive = mock.MagicMock()
        fake_drive.files.return_value = _FakeFiles()

        mapping = svc._init_default_drive_folders(fake_drive, "root_123")
        # Existing 'สลิปโอนเงิน' and alias 'statement' must NOT be recreated
        self.assertEqual(mapping["สลิปโอนเงิน"], "f_slip")
        self.assertEqual(mapping["สเตตเมนต์"], "f_stmt")
        self.assertNotIn("สลิปโอนเงิน", created_names)
        self.assertNotIn("สเตตเมนต์", created_names)
        self.assertEqual(len(created_names), len(DEFAULT_DRIVE_SUBFOLDERS) - 2)

    def test_folder_flex_picker_filters_out_spreadsheets_and_org_dirs(self):
        fake_items = [
            {"id": "sheet_1", "name": "OrgChat AI — บัญชี Heartwarming", "mimeType": "application/vnd.google-apps.spreadsheet"},
            {"id": "org_dir", "name": "org_10489_data", "mimeType": "application/vnd.google-apps.folder"},
            {"id": "f_1", "name": "สลิปโอนเงิน", "mimeType": "application/vnd.google-apps.folder"},
            {"id": "f_2", "name": "ใบเสร็จ_ใบกำกับ", "mimeType": "application/vnd.google-apps.folder"},
        ]
        with mock.patch("google_drive_service.google_manager.list_subfolders", return_value=fake_items):
            flex = line_flex.get_folder_flex_message(
                user_id="U12345",
                uploader_id="U12345",
                pending_id="pending_abcdef1234",
                header_title="AI ไม่แน่ใจหมวดหมู่",
                header_subtitle="เลือกโฟลเดอร์ก่อนอัปโหลด",
            )
        self.assertEqual(flex["type"], "flex")
        buttons = []
        for row in flex["contents"]["body"]["contents"]:
            for cell in row.get("contents", []):
                if isinstance(cell, dict) and cell.get("action"):
                    buttons.append(cell)
        labels = [b["action"]["label"] for b in buttons]
        self.assertEqual(labels, ["สลิปโอนเงิน", "ใบเสร็จ_ใบกำกับ"])
        # Verify LINE 300-byte postback data limit
        for b in buttons:
            self.assertLessEqual(len(b["action"]["data"].encode("utf-8")), 300)


class TestDriveAndDbRefiling(BaseTestCase):
    """Tests for drive_logs doc_uid/sha256 tracking, Drive file ID extraction, and Row-Shift-safe Sheets move."""

    def test_drive_logs_uid_sha256_and_update_filing(self):
        sha = "a" * 64
        database.add_drive_log(
            filename="inv_001.jpg",
            category="ใบเสร็จ_ใบกำกับ",
            amount=1500.0,
            doc_date="24/12/2026",
            summary="ค่าบริการ AWS",
            file_link="https://drive.google.com/file/d/FILE_ABC_123/view",
            user_id="U_TEST",
            org_id=1,
            doc_uid="doc_1234567890",
            drive_file_id="FILE_ABC_123",
            folder_id="fld_receipt",
            folder_name="ใบเสร็จ_ใบกำกับ",
            sheet_name="ใบเสร็จ/ใบกำกับภาษี",
            file_sha256=sha,
            ai_confidence=0.88,
            ai_reason="Tax invoice header detected",
        )

        rec = database.get_drive_log_by_uid("doc_1234567890", org_id=1)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["drive_file_id"], "FILE_ABC_123")
        self.assertEqual(rec["folder_id"], "fld_receipt")
        self.assertAlmostEqual(rec["ai_confidence"], 0.88, places=2)

        dup = database.find_drive_log_by_sha256(1, sha)
        self.assertIsNotNone(dup)
        self.assertEqual(dup["doc_uid"], "doc_1234567890")

        updated = database.update_drive_log_filing(
            "doc_1234567890",
            category="ใบหัก ณ ที่จ่าย",
            folder_id="fld_wht",
            folder_name="ใบหัก ณ ที่จ่าย",
            sheet_name="ใบหัก ณ ที่จ่าย",
            org_id=1,
        )
        self.assertTrue(updated)
        rec2 = database.get_drive_log_by_uid("doc_1234567890", org_id=1)
        self.assertEqual(rec2["folder_id"], "fld_wht")
        self.assertEqual(rec2["sheet_name"], "ใบหัก ณ ที่จ่าย")

    def test_extract_drive_file_id_formats(self):
        fn = google_drive_service.GoogleWorkspaceManager.extract_drive_file_id
        self.assertEqual(fn("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=drivesdk"), "1AbCdEfGhIjKlMnOp")
        self.assertEqual(fn("https://drive.google.com/open?id=1ZyXwVuTsRqPoNmLk"), "1ZyXwVuTsRqPoNmLk")
        self.assertIsNone(fn("https://openchat.sbs/uploads/local.jpg"))
        self.assertIsNone(fn(""))

    def test_move_file_to_folder_calls_add_and_remove_parents(self):
        mgr = google_drive_service.GoogleWorkspaceManager()
        fake_drive = mock.MagicMock()
        fake_drive.files().get().execute.return_value = {"parents": ["old_folder_1"]}
        fake_drive.files().update().execute.return_value = {"id": "file_999", "parents": ["new_folder_2"]}

        with mock.patch.object(type(mgr), "drive_service", new_callable=mock.PropertyMock, return_value=fake_drive), \
                mock.patch.object(mgr, "_get_or_create_folder", return_value="new_folder_date_leaf"):
            ok, err = mgr.move_file_to_folder("file_999", "new_folder_2")
        self.assertTrue(ok)
        self.assertIsNone(err)
        fake_drive.files().update.assert_called_with(
            fileId="file_999",
            addParents="new_folder_date_leaf",
            removeParents="old_folder_1",
            fields="id, parents",
            supportsAllDrives=True,
        )

    def test_move_row_between_sheets_uses_file_link_against_row_shift(self):
        mgr = google_drive_service.GoogleWorkspaceManager()
        fake_sheets = mock.MagicMock()
        # Simulate that row 2 was previously deleted so our target is now at row 3 (not row 4)
        fake_sheets.spreadsheets().values().get().execute.return_value = {
            "values": [
                ["วันที่", "รายการ", "ลิงก์ไฟล์"],
                ["01/12/2026", "รายการอื่น", "https://drive.google.com/file/d/OTHER_ID/view"],
                ["24/12/2026", "รายการเป้าหมาย", "https://drive.google.com/file/d/TARGET_ID/view"],
            ]
        }
        fake_sheets.spreadsheets().get().execute.return_value = {
            "sheets": [
                {"properties": {"title": "ใบเสร็จ/ใบกำกับภาษี", "sheetId": 10}},
                {"properties": {"title": "ใบหัก ณ ที่จ่าย", "sheetId": 20}},
            ]
        }
        fake_sheets.spreadsheets().values().append().execute.return_value = {}
        fake_sheets.spreadsheets().batchUpdate().execute.return_value = {}

        with mock.patch.object(type(mgr), "sheets_service", new_callable=mock.PropertyMock, return_value=fake_sheets), \
                mock.patch.object(type(mgr), "spreadsheet_id", new_callable=mock.PropertyMock, return_value="sheet_xyz"), \
                mock.patch.object(mgr, "auto_reconcile_internal", return_value=None):
            ok, err = mgr.move_row_between_sheets(
                "ใบเสร็จ/ใบกำกับภาษี",
                row_index=99,  # Stale/shifted row index on purpose!
                to_sheet="ใบหัก ณ ที่จ่าย",
                match_file_link="https://drive.google.com/file/d/TARGET_ID/view",
            )
        self.assertTrue(ok, f"Expected ok=True, got err={err}")
        # Ensure batchUpdate deleted index 2..3 (row 3, 0-based startIndex=2), NOT row 99
        del_reqs = [
            req["deleteDimension"]["range"]
            for call in fake_sheets.spreadsheets().batchUpdate.call_args_list
            for req in call.kwargs.get("body", {}).get("requests", [])
            if "deleteDimension" in req
        ]
        self.assertEqual(len(del_reqs), 1)
        del_range = del_reqs[0]
        self.assertEqual(del_range["sheetId"], 10)
        self.assertEqual(del_range["startIndex"], 2)
        self.assertEqual(del_range["endIndex"], 3)

    def test_extract_rule_keyword_from_doc(self):
        kw = line_webhook._extract_rule_keyword_from_doc({
            "summary": "ค่าบริการ AWS Cloud ประเทศไทย",
            "filename": "line_upload_12345.jpg",
        })
        self.assertEqual(kw, "บริการ AWS Cloud")
        kw_none = line_webhook._extract_rule_keyword_from_doc({
            "summary": "Auto-upload: line_upload_999.jpg",
            "filename": "line_upload_999.jpg",
        })
        self.assertIsNone(kw_none)

    def test_option_b_low_confidence_holds_file_without_uploading_to_drive(self):
        """End-to-end check: Auto mode with low-confidence doc holds file in Redis and NEVER calls upload_file."""
        low_conf_analysis = {
            "category": "Other",
            "confidence": 0.30,
            "classification_reason": "ภาพเบลอ ไม่ชัดเจน",
            "needs_manual_folder": True,
            "summary": "เอกสารไม่ชัดเจน",
            "extracted_data": {},
        }
        files = [{
            "content": b"fake-jpeg-bytes-option-b-test",
            "mimetype": "image/jpeg",
            "name": "blurry.jpg",
            "type": "image",
            "msg_id": "m1",
            "sender_id": "U_TEST",
        }]
        saved_pending = {}

        def _fake_set_pending(key, items):
            saved_pending[key] = items

        with mock.patch.object(line_webhook.billing, "check_usage_allowed", return_value=(True, 0, -1)), \
                mock.patch.object(line_webhook.billing, "check_and_increment") as mock_bill_inc, \
                mock.patch.object(line_webhook, "_scan_slip_qr", return_value=(None, False, "-")), \
                mock.patch.object(line_webhook.ai_providers, "analyze_media_contents", return_value=low_conf_analysis), \
                mock.patch.object(line_webhook.google_manager, "upload_file") as mock_upload, \
                mock.patch.object(line_webhook.google_manager, "log_expense") as mock_log_exp, \
                mock.patch.object(line_webhook.RedisManager, "set_pending_files", side_effect=_fake_set_pending), \
                mock.patch.object(line_webhook, "get_folder_flex_message", return_value={"type": "flex", "altText": "pick", "contents": {}}), \
                mock.patch.object(line_webhook.requests, "post", return_value=mock.MagicMock(status_code=200, text="ok")):
            line_webhook._process_pending_uploads_inner(
                "pending_test", "U_TEST", "__AUTO__", "อัตโนมัติ (AI)", "reply_tok_1", files, 1
            )

        # Must NOT upload to Drive, log to Sheets, or consume billing quota!
        mock_upload.assert_not_called()
        mock_log_exp.assert_not_called()
        mock_bill_inc.assert_not_called()
        # Must hold the file in Redis pending with pre_analysis attached!
        self.assertEqual(len(saved_pending), 1)
        held_items = next(iter(saved_pending.values()))
        self.assertEqual(len(held_items), 1)
        self.assertEqual(held_items[0]["name"], "blurry.jpg")
        self.assertEqual(held_items[0]["pre_analysis"]["category"], "Other")


if __name__ == "__main__":
    unittest.main()
