"""Tests for opt-in triage, flat Windows staging, unsupported/corrupt/0-byte skips, and connected-component dHash."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import adb_client
import media_triage


class MediaTriageTest(unittest.TestCase):
    def test_requires_explicit_dirs_opt_in_for_device_mode(self) -> None:
        res = media_triage.run_media_triage(dirs=None, local_dir=None)
        self.assertFalse(res["ok"])
        self.assertIn("opt-in", res["error"])

    def test_skips_heic_zero_byte_and_corrupt_files_and_builds_portrait_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src"
            session_dir = root / "session"
            src_dir.mkdir()

            for name in ("ảnh_trùng_1.png", "ảnh_trùng_2.png"):
                img = Image.new("RGB", (360, 800), (240, 240, 240))
                draw = ImageDraw.Draw(img)
                draw.rectangle([20, 40, 200, 600], fill=(10, 60, 180))
                img.save(src_dir / name)

            (src_dir / "photo.heic").write_bytes(b"fake_heic_header")
            (src_dir / "empty.jpg").write_bytes(b"")
            (src_dir / "corrupt.png").write_bytes(b"not_a_real_png")

            res = media_triage.run_media_triage(session_dir=session_dir, local_dir=src_dir)
            self.assertTrue(res["ok"])
            self.assertEqual(res["summary"]["total_images"], 2)
            self.assertEqual(res["summary"]["duplicate_candidates"], 2)
            self.assertEqual(res["summary"]["skipped_warnings"], 3)
            self.assertEqual(len(res["sheet_files"]), 1)

            with Image.open(res["sheet_files"][0]) as sheet:
                self.assertEqual(sheet.size, (4 * 360, 2 * 640))

            manifest = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
            for item in manifest["items"]:
                self.assertNotIn("blur_score", item)
                self.assertNotIn("is_blur_candidate", item)

    def test_connected_components_group_transitive_duplicates(self) -> None:
        records = [
            {"id": "M001", "dhash": 0b0000000000000000},
            {"id": "M002", "dhash": 0b0000000000011111},  # dist 5 from M001
            {"id": "M003", "dhash": 0b0000000011111111},  # dist 3 from M002, dist 8 from M001
            {"id": "M004", "dhash": 0b1111111111111111},
        ]
        grouped = media_triage.group_duplicates(records, max_distance=5)
        self.assertEqual(grouped[0]["dup_group"], "D01")
        self.assertEqual(grouped[1]["dup_group"], "D01")
        self.assertEqual(grouped[2]["dup_group"], "D01")
        self.assertIsNone(grouped[3]["dup_group"])

    def test_device_pull_uses_flat_windows_safe_staging_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp) / "session"
            nasty_device_path = "/sdcard/Download/hóa đơn:2026?* 'test'.jpg"

            def fake_run_adb_lines_strict(args, serial=None, timeout=30, adb_path=None):
                return (
                    adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr=""),
                    [f"2048\t1700000000\t{nasty_device_path}"],
                    [],
                )

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                if args[:2] == ["devices", "-l"]:
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="List of devices attached\nDEV1\tdevice\n", stderr="")
                if args[0] == "pull":
                    dest = Path(args[2])
                    Image.new("RGB", (100, 200), (20, 40, 60)).save(dest)
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")
                return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(media_triage, "run_adb_lines_strict", side_effect=fake_run_adb_lines_strict), \
                 mock.patch.object(media_triage, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb):
                res = media_triage.run_media_triage(session_dir=session_dir, dirs=["Download"], adb_path="adb.exe")

            self.assertTrue(res["ok"])
            manifest = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
            self.assertEqual(manifest["items"][0]["device_path"], nasty_device_path)
            self.assertTrue(manifest["items"][0]["local_path"].endswith("M001.jpg"))

    def test_missing_or_unreadable_target_dir_records_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp) / "session"

            def fake_run_adb_lines_strict(args, serial=None, timeout=30, adb_path=None):
                if "MissingSentinel" in args[1]:
                    return (
                        adb_client.AdbResult(ok=True, returncode=0, stdout="__DIR_MISSING__", stderr=""),
                        ["__DIR_MISSING__"],
                        [],
                    )
                return (
                    adb_client.AdbResult(ok=False, returncode=1, stdout="", stderr="No such file or directory"),
                    [],
                    [],
                )

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                if args[:2] == ["devices", "-l"]:
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="List of devices attached\nDEV1\tdevice\n", stderr="")
                return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(media_triage, "run_adb_lines_strict", side_effect=fake_run_adb_lines_strict), \
                 mock.patch.object(media_triage, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb):
                res = media_triage.run_media_triage(
                    session_dir=session_dir,
                    dirs=["MissingSentinel", "MissingExit"],
                    adb_path="adb.exe",
                )

            self.assertTrue(res["ok"])
            self.assertEqual(
                res["warnings"],
                [
                    {"device_path": "/sdcard/MissingSentinel/", "reason": "dir_not_found_or_unreadable"},
                    {"device_path": "/sdcard/MissingExit/", "reason": "dir_not_found_or_unreadable"},
                ],
            )


if __name__ == "__main__":
    unittest.main()
