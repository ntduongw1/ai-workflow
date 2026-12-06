"""Tests for shared safety_policy: dynamic core packages, OEM deny-list, path guard, UAD schema, and plan validation."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import safety_policy


class SafetyPolicyTest(unittest.TestCase):
    def test_parses_dynamic_core_packages_from_device_outputs(self) -> None:
        home_out = "priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n  ActivityInfo: packageName=com.teslacoilsw.launcher\n"
        ime_out = "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME\ncom.unikey.vn/.UniKeyService\n"
        webview_out = "Current WebView package (name, version): (com.google.android.webview, 130.0.6723.58)\n"
        admin_out = "  Active admin ComponentInfo{com.company.mdm/com.company.mdm.AdminReceiver}:\n"

        self.assertEqual(safety_policy.parse_home_launcher(home_out), {"com.teslacoilsw.launcher"})
        brief_out = "priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\ncom.loitran.minimalt9launcher.free/com.loitran.minimalt9launcher.MainActivity\n"
        shortcut_out = "Launcher: ComponentInfo{com.loitran.minimalt9launcher.free/com.loitran.minimalt9launcher.MainActivity}\nSuccess\n"
        self.assertEqual(safety_policy.parse_home_launcher(brief_out), {"com.loitran.minimalt9launcher.free"})
        self.assertEqual(safety_policy.parse_home_launcher(shortcut_out), {"com.loitran.minimalt9launcher.free"})
        self.assertEqual(safety_policy.parse_ime_list(ime_out), {"com.google.android.inputmethod.latin", "com.unikey.vn"})
        self.assertEqual(safety_policy.parse_webview_provider(webview_out), {"com.google.android.webview"})
        self.assertEqual(safety_policy.parse_device_admins(admin_out), {"com.company.mdm"})

    def test_collect_dynamic_protected_packages_uses_updated_launcher_and_webview_commands(self) -> None:
        recorded_cmds: list[list[str]] = []

        class _Res:
            def __init__(self, stdout: str) -> None:
                self.ok = True
                self.stdout = stdout

        def fake_run_adb(args, serial=None, timeout=15, adb_path=None):
            recorded_cmds.append(args)
            if args[:3] == ["shell", "pm", "resolve-activity"]:
                return _Res("com.loitran.minimalt9launcher.free/com.loitran.minimalt9launcher.MainActivity\n")
            if args[:3] == ["shell", "cmd", "shortcut"]:
                return _Res("Launcher: ComponentInfo{com.loitran.minimalt9launcher.free/com.loitran.minimalt9launcher.MainActivity}\n")
            if args[:3] == ["shell", "dumpsys", "webviewupdate"]:
                return _Res("Current WebView package (name, version): (com.google.android.webview, 157.0.8103.50)\n")
            return _Res("")

        protected = safety_policy.collect_dynamic_protected_packages("2d229fcc", fake_run_adb)
        self.assertIn(
            ["shell", "pm", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.HOME"],
            recorded_cmds,
        )
        self.assertIn(["shell", "cmd", "shortcut", "get-default-launcher"], recorded_cmds)
        self.assertIn(["shell", "dumpsys", "webviewupdate"], recorded_cmds)
        self.assertNotIn(["shell", "cmd", "webviewupdate"], recorded_cmds)
        self.assertEqual(protected, {"com.loitran.minimalt9launcher.free", "com.google.android.webview"})

    def test_blocks_oem_denylist_and_dynamic_protected_packages(self) -> None:
        for pkg in ("com.miui.powerkeeper", "com.oplus.athena", "com.miui.securitycenter", "com.android.systemui"):
            self.assertTrue(safety_policy.is_protected_package(pkg))
        self.assertTrue(safety_policy.is_protected_package("com.teslacoilsw.launcher", {"com.teslacoilsw.launcher"}))
        self.assertFalse(safety_policy.is_protected_package("com.miui.msa.global", {"com.teslacoilsw.launcher"}))

    def test_path_guard_blocks_outside_sdcard_traversal_and_directory_targets(self) -> None:
        self.assertFalse(safety_policy.safe_device_path("/sdcard/../system/build.prop"))
        self.assertFalse(safety_policy.safe_device_path("/sdcard/DCIM"))
        self.assertFalse(safety_policy.safe_device_path("/sdcard/Download/"))
        self.assertFalse(safety_policy.safe_device_path("/sdcard/Android/data"))
        self.assertFalse(safety_policy.safe_device_path("/system/priv-app/foo.apk"))
        self.assertTrue(safety_policy.safe_device_path("/sdcard/Download/Hóa đơn; $(id) 'test'.jpg"))
        self.assertTrue(safety_policy.safe_device_path("/storage/emulated/0/Screenshots/file:1?.png"))

    def test_validate_uad_schema_rejects_corrupt_or_wrong_structures(self) -> None:
        self.assertIsNone(safety_policy.validate_uad_schema([]))
        self.assertIsNone(safety_policy.validate_uad_schema({}))
        self.assertIsNone(safety_policy.validate_uad_schema({"com.a.b": {"removal": "BadTier", "description": "x"}}))
        self.assertIsNotNone(safety_policy.validate_uad_schema({"com.a.b": {"removal": "Recommended", "description": "ok"}}))

    def test_validate_approved_plan_enforces_fingerprint_toctou_fields_and_mvp_cuts(self) -> None:
        bad_plan = {
            "device_fingerprint": "OTHER::Pixel",
            "settings_tweaks": [{"namespace": "global", "key": "window_animation_scale", "value": "0.5"}],
            "appops_restrict": [{"package": "com.x.y", "op": "RUN_ANY_IN_BACKGROUND", "mode": "ignore"}],
            "delete_files": [{"path": "/sdcard/Download/", "size_bytes": -1, "mtime": "bad"}],
            "disable_packages": ["com.miui.powerkeeper"],
            "clear_app_data": ["com.zing.zalo"],
            "explicit_clear_data_confirmed": [],
        }
        res = safety_policy.validate_approved_plan(bad_plan, live_fingerprint="ABC::Redmi", runtime_protected={"com.x.y"})
        self.assertFalse(res["ok"])
        self.assertGreaterEqual(len(res["errors"]), 6)

    def test_collect_dynamic_protected_packages_with_errors_reports_failed_queries(self) -> None:
        class _Res:
            def __init__(self, ok: bool, stdout: str = "", error: str | None = None) -> None:
                self.ok = ok
                self.stdout = stdout
                self.error = error

        def fake_one_launcher_ok_ime_fail(args, serial=None, timeout=15, adb_path=None):
            if args[:3] == ["shell", "pm", "resolve-activity"]:
                return _Res(False, error="pm failed")
            if args[:3] == ["shell", "cmd", "shortcut"]:
                return _Res(True, stdout="Launcher: ComponentInfo{com.ok.launcher/.Main}\n")
            if args[:2] == ["shell", "ime"]:
                return _Res(False, error="ime failed")
            return _Res(True, stdout="")

        protected, errors = safety_policy.collect_dynamic_protected_packages_with_errors("S1", fake_one_launcher_ok_ime_fail)
        self.assertEqual(protected, {"com.ok.launcher"})
        self.assertEqual(len(errors), 1)
        self.assertIn("ime: ime failed", errors[0])

        def fake_both_launchers_fail(args, serial=None, timeout=15, adb_path=None):
            if args[:3] == ["shell", "pm", "resolve-activity"] or args[:3] == ["shell", "cmd", "shortcut"]:
                return _Res(False, error="launcher err")
            return _Res(True, stdout="")

        _, both_errors = safety_policy.collect_dynamic_protected_packages_with_errors("S1", fake_both_launchers_fail)
        self.assertEqual(len(both_errors), 1)
        self.assertTrue(both_errors[0].startswith("launcher:"))


if __name__ == "__main__":
    unittest.main()
