"""Tests for fingerprint lock, TOCTOU checks, mid-run ADB failure logging, and idempotent rollback."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import adb_client
import android_apply
import safety_policy


class ApplySafetyTest(unittest.TestCase):
    def _base_device_replies(self, args: list[str], serial_str: str = "192.168.1.50:5555") -> adb_client.AdbResult | None:
        if args[:2] == ["devices", "-l"]:
            return adb_client.AdbResult(ok=True, returncode=0, stdout=f"List of devices attached\n{serial_str}\tdevice model:Redmi_Note\n", stderr="")
        if args[:2] == ["shell", "getprop"]:
            return adb_client.AdbResult(ok=True, returncode=0, stdout="[ro.serialno]: [SN999]\n[ro.product.model]: [Redmi Note]\n", stderr="")
        if args[:2] == ["shell", "df"]:
            return adb_client.AdbResult(ok=True, returncode=0, stdout="/dev/fuse 1000 400 600 40% /storage/emulated\n", stderr="")
        if args[:3] == ["shell", "pm", "resolve-activity"] or args[:2] == ["shell", "ime"] or args[:2] == ["shell", "cmd"] or args[:2] == ["shell", "dumpsys"]:
            return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")
        return None

    def test_refuses_execution_on_device_fingerprint_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "approved_plan.json"
            plan_path.write_text(json.dumps({"device_fingerprint": "SN_OTHER::Pixel 8"}), encoding="utf-8")

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                return self._base_device_replies(args) or adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_apply, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb), \
                 mock.patch.object(safety_policy, "collect_dynamic_protected_packages", return_value=set()):
                out = android_apply.apply_plan(plan_path, execute=True, adb_path_override="adb.exe")

            self.assertFalse(out["ok"])
            self.assertIn("device_fingerprint", out["errors"][0])

    def test_refuses_delete_on_toctou_size_or_mtime_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)
            plan_path = session / "approved_plan.json"
            plan_path.write_text(
                json.dumps({
                    "device_fingerprint": "SN999::Redmi Note",
                    "delete_files": [{"path": "/sdcard/Download/doc.pdf", "size_bytes": 100, "mtime": 1700000000}],
                }),
                encoding="utf-8",
            )

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                base = self._base_device_replies(args)
                if base:
                    return base
                if len(args) == 2 and args[0] == "shell" and args[1].startswith("stat -c"):
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="regular file|999|1700000000\n", stderr="")
                if args[0] == "shell" and "rm -f --" in " ".join(args):
                    raise AssertionError("rm should never run on TOCTOU mismatch")
                return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_apply, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb):
                out = android_apply.apply_plan(plan_path, execute=True, adb_path_override="adb.exe")

            self.assertTrue(out["ok"])
            self.assertEqual(out["results"]["deleted"][0]["status"], "skipped_toctou_mismatch")
            self.assertIn("toctou_mismatch:", out["results"]["deleted"][0]["error"])

    def test_mid_run_timeout_flushes_execution_log_jsonl_and_writes_idempotent_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)
            plan_path = session / "approved_plan.json"
            nasty_path = "/sdcard/Download/file:1?*; $(id).jpg"
            plan_path.write_text(
                json.dumps({
                    "device_fingerprint": "SN999::Redmi Note",
                    "trim_cache": True,
                    "trim_cache_bytes": 250000000,
                    "delete_files": [
                        {"path": nasty_path, "size_bytes": 512, "mtime": 1700000000},
                        {"path": "/sdcard/Download/second.jpg", "size_bytes": 512, "mtime": 1700000000},
                    ],
                    "disable_packages": ["com.miui.msa.global"],
                }),
                encoding="utf-8",
            )

            rollback_created_before_rm = False
            rm_calls: list[str] = []

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                nonlocal rollback_created_before_rm
                base = self._base_device_replies(args, serial_str="192.168.1.50:5555")
                if base:
                    return base
                if len(args) == 2 and args[0] == "shell" and args[1].startswith("stat -c"):
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="regular file|512|1700000000\n", stderr="")
                if args[0] == "pull":
                    Path(args[2]).write_bytes(b"backup")
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")
                if len(args) == 2 and args[0] == "shell" and args[1].startswith("rm -f -- "):
                    rollback_created_before_rm = bool(list(session.glob("rollback_*.ps1")))
                    rm_calls.append(args[1])
                    if len(rm_calls) == 1:
                        return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")
                    return adb_client.AdbResult(ok=False, returncode=-1, stdout="", stderr="", error="adb timed out after 30s")
                return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_apply, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb):
                out = android_apply.apply_plan(plan_path, execute=True, backup_deleted=True, adb_path_override="adb.exe")

            self.assertFalse(out["ok"])
            self.assertIn("timed out", out["error"])
            self.assertTrue(rollback_created_before_rm)

            rb_text = Path(out["rollback_script"]).read_text(encoding="utf-8")
            self.assertNotIn("192.168.1.50:5555", rb_text)
            self.assertIn("-ExecutionPolicy Bypass", rb_text)
            self.assertIn("param([string]$Serial = '')", rb_text)
            self.assertIn("cmd package install-existing 'com.miui.msa.global'", rb_text)
            self.assertIn("pm enable 'com.miui.msa.global'", rb_text)

            log_lines = [json.loads(line) for line in Path(out["execution_log"]).read_text(encoding="utf-8").splitlines()]
            self.assertEqual([entry["step"] for entry in log_lines], ["rollback_generated", "trim_cache", "delete_file", "delete_file"])
            self.assertEqual(log_lines[-1]["error"], "adb timed out after 30s")
            self.assertTrue(list((session / "deleted_backup").glob("0001_file_1*")))

    def test_toctou_accepts_regular_empty_file_and_backup_pull_uses_dynamic_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)
            plan_path = session / "approved_plan.json"
            big_size = 200 * 1024 * 1024
            huge_size = 2 * 1024 * 1024 * 1024
            plan_path.write_text(
                json.dumps({
                    "device_fingerprint": "SN999::Redmi Note",
                    "delete_files": [
                        {"path": "/sdcard/Download/empty.txt", "size_bytes": 0, "mtime": 1700000000},
                        {"path": "/sdcard/Movies/medium.mp4", "size_bytes": big_size, "mtime": 1700000001},
                        {"path": "/sdcard/Movies/huge.mp4", "size_bytes": huge_size, "mtime": 1700000002},
                    ],
                }),
                encoding="utf-8",
            )

            pull_timeouts: list[int] = []
            rm_calls: list[str] = []

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                base = self._base_device_replies(args)
                if base:
                    return base
                if len(args) == 2 and args[0] == "shell" and args[1].startswith("stat -c"):
                    if "empty.txt" in args[1]:
                        return adb_client.AdbResult(ok=True, returncode=0, stdout="regular empty file|0|1700000000\n", stderr="")
                    if "medium.mp4" in args[1]:
                        return adb_client.AdbResult(ok=True, returncode=0, stdout=f"regular file|{big_size}|1700000001\n", stderr="")
                    return adb_client.AdbResult(ok=True, returncode=0, stdout=f"regular file|{huge_size}|1700000002\n", stderr="")
                if args[0] == "pull":
                    pull_timeouts.append(timeout)
                    Path(args[2]).write_bytes(b"ok")
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")
                if len(args) == 2 and args[0] == "shell" and args[1].startswith("rm -f -- "):
                    rm_calls.append(args[1])
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")
                return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_apply, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb):
                out = android_apply.apply_plan(plan_path, execute=True, backup_deleted=True, adb_path_override="adb.exe")

            self.assertTrue(out["ok"])
            self.assertEqual([item["status"] for item in out["results"]["deleted"]], ["deleted", "deleted", "deleted"])
            self.assertEqual(pull_timeouts, [60, 130, 600])
            self.assertEqual(len(rm_calls), 3)

    def test_refuses_package_mutations_when_dynamic_protection_query_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "approved_plan.json"
            plan_path.write_text(
                json.dumps({
                    "device_fingerprint": "SN999::Redmi Note",
                    "disable_packages": ["com.miui.msa.global"],
                }),
                encoding="utf-8",
            )

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                if args[:2] == ["shell", "ime"]:
                    return adb_client.AdbResult(ok=False, returncode=1, stdout="", stderr="err", error="ime query failed")
                return self._base_device_replies(args) or adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_apply, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb):
                out = android_apply.apply_plan(plan_path, execute=True, adb_path_override="adb.exe")

            self.assertFalse(out["ok"])
            self.assertIn("Dynamic package protection queries failed", out["error"])
            self.assertTrue(any("ime: ime query failed" in e for e in out["errors"]))

    def test_summary_reports_ok_false_and_failed_count_on_non_abort_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "approved_plan.json"
            plan_path.write_text(
                json.dumps({
                    "device_fingerprint": "SN999::Redmi Note",
                    "disable_packages": ["com.miui.msa.global"],
                }),
                encoding="utf-8",
            )

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                base = self._base_device_replies(args)
                if base:
                    return base
                if args[:3] == ["shell", "pm", "disable-user"]:
                    return adb_client.AdbResult(ok=False, returncode=1, stdout="", stderr="SecurityException", error="SecurityException")
                return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_apply, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb):
                out = android_apply.apply_plan(plan_path, execute=True, adb_path_override="adb.exe")

            self.assertFalse(out["ok"])
            self.assertEqual(out["failed_count"], 1)
            self.assertIsNone(out["error"])

    def test_cleanup_staging_oserror_is_recorded_and_marks_summary_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)
            (session / "staging").mkdir()
            plan_path = session / "approved_plan.json"
            plan_path.write_text(json.dumps({"device_fingerprint": "SN999::Redmi Note"}), encoding="utf-8")

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                return self._base_device_replies(args) or adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_apply, "run_adb", side_effect=fake_run_adb), \
                 mock.patch("adb_client.run_adb", side_effect=fake_run_adb), \
                 mock.patch("android_apply.shutil.rmtree", side_effect=OSError("file locked")):
                out = android_apply.apply_plan(plan_path, execute=True, cleanup_staging=True, adb_path_override="adb.exe")

            self.assertFalse(out["ok"])
            self.assertEqual(out["failed_count"], 1)
            self.assertEqual(len(out["cleanup_errors"]), 1)
            self.assertIn("staging: file locked", out["cleanup_errors"][0])


if __name__ == "__main__":
    unittest.main()
