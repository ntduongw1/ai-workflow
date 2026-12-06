"""Tests for Android audit parsers, fail-safe UAD loading, and dynamic protected exclusion."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import adb_client
import android_audit


class AuditParserTest(unittest.TestCase):
    def test_parses_wrapped_df_k_and_sorted_du_k(self) -> None:
        df_raw = (
            "Filesystem 1K-blocks Used Available Use% Mounted on\n"
            "/dev/block/dm-52\n"
            "               115000000 92000000 23000000  80% /data\n"
            "/dev/fuse      115000000 92000000 23000000  80% /storage/emulated\n"
        )
        rows = android_audit.parse_df_k(df_raw)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["mount"], "/data")
        self.assertEqual(rows[0]["avail_kb"], 23000000)

        du_raw = "1200\t/sdcard/Download\n540000\t/sdcard/DCIM\n"
        du_rows = android_audit.parse_du_k(du_raw)
        self.assertEqual(du_rows[0]["path"], "/sdcard/DCIM")

    def test_parses_compact_checkin_usagestats_and_storage_candidates(self) -> None:
        usage_raw = "pkg,com.zing.zalo,1733000000000,500\npkg,com.unused.app,1700000000000,1\n"
        usage = android_audit.parse_usagestats_last_used(usage_raw)
        self.assertEqual(usage["com.zing.zalo"], "1733000000000")

        file_lines = [
            "0\t1700000000\t/sdcard/Download/empty.txt",
            "0\t1700000001\t/storage/emulated/0/DCIM/.nomedia",
            "0\t1700000002\t/storage/emulated/0/Pictures/.NOMEDIA",
            "15000000\t1700000100\t/sdcard/Download/installer.apk",
            "35000000\t1700000200\t/sdcard/DCIM/Camera/clip.mp4",
        ]
        cands = android_audit.scan_storage_candidates(file_lines, [])
        self.assertEqual(len(cands["zero_byte_files"]), 1)
        self.assertEqual(cands["zero_byte_files"][0]["path"], "/sdcard/Download/empty.txt")
        self.assertEqual(cands["apk_files"][0]["path"], "/sdcard/Download/installer.apk")
        self.assertEqual(cands["heavy_videos"][0]["size_bytes"], 35000000)

    def test_uad_fails_safe_on_corrupt_cache_or_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache"
            cache_dir.mkdir()
            (cache_dir / "uad_lists.json").write_text("{corrupt json", encoding="utf-8")
            with mock.patch.dict(os.environ, {"ANDROID_CLEANER_HOME": tmp}):
                res = android_audit.load_uad_database(refresh=False, skip_fetch=True)
            self.assertFalse(res["ok"])
            self.assertEqual(res["packages"], {})

    def test_excludes_dynamic_and_oem_protected_packages_from_debloat(self) -> None:
        enabled = {
            "com.android.systemui": "/system/priv-app/SystemUI.apk",
            "com.miui.powerkeeper": "/system/priv-app/PowerKeeper.apk",
            "com.custom.keyboard": "/data/app/keyboard.apk",
            "com.miui.msa.global": "/system/app/MSA.apk",
        }
        uad_db = {
            "com.android.systemui": {"list": "Aosp", "removal": "Recommended", "description": "bad"},
            "com.miui.powerkeeper": {"list": "Oem", "removal": "Recommended", "description": "unsafe"},
            "com.custom.keyboard": {"list": "Oem", "removal": "Recommended", "description": "ime"},
            "com.miui.msa.global": {"list": "Oem", "removal": "Recommended", "description": "System ads"},
        }
        res = android_audit.classify_packages(
            enabled_pkgs=enabled,
            third_party_pkgs={"com.custom.keyboard"},
            disabled_pkgs=set(),
            uad_db=uad_db,
            usage_map={},
            disk_map={},
            protected_runtime={"com.custom.keyboard"},
        )
        self.assertEqual([item["package"] for item in res["recommended_debloat"]], ["com.miui.msa.global"])
        self.assertEqual(res["recommended_debloat_review"], [])
        self.assertEqual(res["protected_skipped_count"], 3)

    def test_splits_recommended_debloat_from_used_and_third_party_review(self) -> None:
        enabled = {
            "com.miui.unused.none": "/system/app/UnusedNone.apk",
            "com.miui.unused.empty": "/system/app/UnusedEmpty.apk",
            "com.miui.unused.zero": "/system/app/UnusedZero.apk",
            "com.miui.unused.epoch": "/system/app/UnusedEpoch.apk",
            "com.miui.used.sys": "/system/app/UsedSys.apk",
            "com.thirdparty.unused": "/data/app/ThirdUnused.apk",
            "com.thirdparty.used": "/data/app/ThirdUsed.apk",
        }
        uad_db = {
            pkg: {"list": "Oem", "removal": "Recommended", "description": pkg}
            for pkg in enabled
        }
        usage_map = {
            "com.miui.unused.empty": "",
            "com.miui.unused.zero": "0",
            "com.miui.unused.epoch": "1970-01-01 08:00:00",
            "com.miui.used.sys": "2026-12-02 20:03:10",
            "com.thirdparty.used": "2026-12-02 18:00:00",
        }
        res = android_audit.classify_packages(
            enabled_pkgs=enabled,
            third_party_pkgs={"com.thirdparty.unused", "com.thirdparty.used"},
            disabled_pkgs=set(),
            uad_db=uad_db,
            usage_map=usage_map,
            disk_map={},
            protected_runtime=set(),
        )
        debloat_pkgs = [item["package"] for item in res["recommended_debloat"]]
        self.assertEqual(
            debloat_pkgs,
            ["com.miui.unused.empty", "com.miui.unused.epoch", "com.miui.unused.none", "com.miui.unused.zero"],
        )
        review_by_pkg = {item["package"]: item for item in res["recommended_debloat_review"]}
        self.assertEqual(set(review_by_pkg), {"com.miui.used.sys", "com.thirdparty.unused", "com.thirdparty.used"})
        self.assertIn("recent_usage", review_by_pkg["com.miui.used.sys"]["review_reason"])
        self.assertIn("third_party", review_by_pkg["com.thirdparty.unused"]["review_reason"])
        self.assertIn("third_party", review_by_pkg["com.thirdparty.used"]["review_reason"])
        self.assertIn("recent_usage", review_by_pkg["com.thirdparty.used"]["review_reason"])

    def test_run_audit_parses_du_on_nonzero_exit_and_uses_filtered_find_and_standard_usagestats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp) / "session"
            line_cmds: list[str] = []
            adb_cmds: list[list[str]] = []

            def fake_run_adb_lines_strict(args, serial=None, timeout=30, adb_path=None):
                cmd = args[1]
                line_cmds.append(cmd)
                if "/storage/emulated/0/*" in cmd:
                    return (
                        adb_client.AdbResult(ok=False, returncode=1, stdout="", stderr="partial"),
                        ["1024\t/storage/emulated/0/Download", "2048\t/storage/emulated/0/Android/media"],
                        [],
                    )
                if "Pictures/Zalo" in cmd:
                    return (
                        adb_client.AdbResult(ok=False, returncode=1, stdout="", stderr="partial"),
                        ["512\t/storage/emulated/0/Pictures/Zalo"],
                        [],
                    )
                if "-type f" in cmd:
                    return (
                        adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr=""),
                        ["0\t1700000000\t/storage/emulated/0/Download/empty.txt"],
                        [],
                    )
                return (adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr=""), [], [])

            def fake_run_adb(args, serial=None, timeout=30, adb_path=None):
                adb_cmds.append(args)
                if args[:2] == ["devices", "-l"]:
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="List of devices attached\nDEV1\tdevice\n", stderr="")
                if args[:2] == ["shell", "getprop"]:
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="[ro.serialno]: [SN1]\n[ro.product.model]: [Redmi Note 12]\n", stderr="")
                if args[:2] == ["shell", "df"]:
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="/dev/fuse 1000 400 600 40% /storage/emulated\n", stderr="")
                if args == ["shell", "dumpsys", "usagestats"]:
                    return adb_client.AdbResult(
                        ok=True,
                        returncode=0,
                        stdout='package=com.example.app totalTimeUsed="01:00" lastTimeUsed="2026-12-02 19:00:00"\n',
                        stderr="",
                    )
                if args == ["shell", "pm", "list", "packages", "-e", "-f"]:
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="package:/data/app/ex.apk=com.example.app\n", stderr="")
                if args == ["shell", "pm", "list", "packages", "-3"]:
                    return adb_client.AdbResult(ok=True, returncode=0, stdout="package:com.example.app\n", stderr="")
                return adb_client.AdbResult(ok=True, returncode=0, stdout="", stderr="")

            with mock.patch.object(android_audit, "find_adb", return_value="adb.exe"), \
                 mock.patch.object(android_audit, "select_device", return_value={"ok": True, "device": {"serial": "DEV1"}, "error": None}), \
                 mock.patch.object(android_audit, "get_device_profile", return_value={"ok": True, "profile": {"device_fingerprint": "SN1::Redmi Note 12", "model": "Redmi Note 12"}, "error": None}), \
                 mock.patch.object(android_audit, "run_adb_lines_strict", side_effect=fake_run_adb_lines_strict), \
                 mock.patch.object(android_audit, "run_adb", side_effect=fake_run_adb), \
                 mock.patch.object(android_audit, "collect_dynamic_protected_packages", return_value=set()), \
                 mock.patch.object(android_audit, "load_uad_database", return_value={"ok": True, "source": "cache", "packages": {}, "error": None}):
                out = android_audit.run_audit(serial="DEV1", session_dir=session_dir, skip_uad_fetch=True)

            self.assertTrue(out["ok"])
            report = json.loads(Path(out["report_path"]).read_text(encoding="utf-8"))
            self.assertEqual(len(report["storage"]["sdcard_top_dirs"]), 2)
            self.assertEqual(report["storage"]["chat_media_dirs"][0]["path"], "/storage/emulated/0/Pictures/Zalo")
            self.assertEqual(report["packages"]["user_apps_by_size"][0]["last_time_used"], "2026-12-02 19:00:00")
            self.assertIn(["shell", "dumpsys", "usagestats"], adb_cmds)
            self.assertNotIn(["shell", "dumpsys", "usagestats", "--checkin"], adb_cmds)
            find_cmd = next(c for c in line_cmds if "-type f" in c)
            self.assertIn("/storage/emulated/0 -maxdepth 4 -path /storage/emulated/0/Android -prune", find_cmd)
            self.assertIn("! -name '.nomedia'", find_cmd)
            self.assertIn("-exec stat -c '%s\t%Y\t%n'", find_cmd)
            self.assertTrue(all(c.endswith("; true") for c in line_cmds[:2]))


if __name__ == "__main__":
    unittest.main()
