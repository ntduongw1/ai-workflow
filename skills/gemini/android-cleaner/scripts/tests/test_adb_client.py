"""Tests for ADB client: frozen AdbResult, find_adb priority, strict UTF-8 decoding, and POSIX/Windows quoting."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import adb_client
import safety_policy


class AdbClientTest(unittest.TestCase):
    def test_adb_result_is_frozen_dataclass(self) -> None:
        res = adb_client.AdbResult(ok=True, returncode=0, stdout="ok", stderr="")
        with self.assertRaises(FrozenInstanceError):
            res.ok = False  # type: ignore[misc]

    def test_find_adb_respects_priority_explicit_then_android_home_then_which(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            explicit = root / "explicit_adb.exe"
            explicit.write_text("x", encoding="utf-8")
            sdk_dir = root / "sdk"
            (sdk_dir / "platform-tools").mkdir(parents=True)
            sdk_adb = sdk_dir / "platform-tools" / "adb.exe"
            sdk_adb.write_text("y", encoding="utf-8")

            self.assertEqual(adb_client.find_adb(str(explicit)), str(explicit))
            with mock.patch.dict(os.environ, {"ANDROID_HOME": str(sdk_dir)}, clear=False):
                with mock.patch("shutil.which", return_value="C:/which/adb.exe"):
                    self.assertEqual(adb_client.find_adb(), str(sdk_adb))

    def test_shell_quote_and_windows_filename_sanitization_handle_malicious_names(self) -> None:
        nasty = "/sdcard/Download/a'b \"c\" $(rm -rf) ; -rf tiếng việt.jpg"
        quoted = adb_client.shell_quote(nasty)
        self.assertTrue(quoted.startswith("'") and quoted.endswith("'"))
        self.assertNotEqual(quoted, nasty)

        win_bad = 'bill:2026?11*test<1>.png'
        sanitized = safety_policy.sanitize_windows_filename(win_bad)
        for ch in (":", "?", "*", "<", ">"):
            self.assertNotIn(ch, sanitized)

    def test_decode_utf8_lines_strict_skips_invalid_bytes_without_replacement_char(self) -> None:
        raw = b"/sdcard/Download/valid_\xc3\xa1nh.jpg\n/sdcard/Download/bad_\xff\xfe.jpg\n"
        lines, warnings = adb_client.decode_utf8_lines_strict(raw)
        self.assertEqual(lines, ["/sdcard/Download/valid_ánh.jpg"])
        self.assertEqual(len(warnings), 1)
        self.assertNotIn("\ufffd", "".join(lines))

    def test_select_device_reports_unauthorized_actionably(self) -> None:
        mock_res = adb_client.AdbResult(ok=True, returncode=0, stdout="List of devices attached\nABC123\tunauthorized\n", stderr="")
        with mock.patch.object(adb_client, "run_adb", return_value=mock_res):
            sel = adb_client.select_device(adb_path="adb.exe")
        self.assertFalse(sel["ok"])
        self.assertIn("Allow USB debugging", sel["error"])


if __name__ == "__main__":
    unittest.main()
