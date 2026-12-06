"""Shared security and safety policy for Android cleanup auditing and execution."""

from __future__ import annotations

import posixpath
import re
from typing import Any, Callable

CORE_PROTECTED_PACKAGES = frozenset({
    "android",
    "com.android.systemui",
    "com.android.settings",
    "com.android.phone",
    "com.android.server.telecom",
    "com.android.shell",
    "com.android.packageinstaller",
    "com.google.android.packageinstaller",
    "com.android.permissioncontroller",
    "com.google.android.permissioncontroller",
    "com.android.webview",
    "com.google.android.webview",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.android.vending",
    "com.miui.home",
    "com.miui.securitycenter",
    "com.xiaomi.finddevice",
    "com.miui.powerkeeper",
    "com.sec.android.app.launcher",
    "com.oppo.launcher",
    "com.oplus.athena",
    "com.coloros.athena",
    "com.bbk.launcher2",
    "com.vivo.pem",
    "com.google.android.apps.nexuslauncher",
    "com.android.inputmethod.latin",
    "com.samsung.android.honeyboard",
})

CORE_PROTECTED_PREFIXES = (
    "com.android.providers.",
    "com.android.internal.",
)

PROTECTED_TOP_DIRS = frozenset({
    "android",
    "dcim",
    "download",
    "downloads",
    "pictures",
    "movies",
    "music",
    "documents",
    "ringtones",
    "notifications",
    "alarms",
    "podcasts",
})

ALLOWED_UAD_REMOVAL = frozenset({"Recommended", "Advanced", "Expert", "Unsafe", "Unlisted"})
REMOVED_MVP_PLAN_KEYS = frozenset({"settings_tweaks", "appops_restrict"})
_PACKAGE_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z0-9_]+)+$")
_WIN_FORBIDDEN_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def validate_package_name(package: str) -> bool:
    """Verify Android package identifier format before passing to pm."""
    return bool(isinstance(package, str) and _PACKAGE_RE.match(package))


def is_protected_package(package: str, runtime_protected: set[str] | None = None) -> bool:
    """Return True if disabling or removing this package risks breaking core OS, UI, or security."""
    if package in CORE_PROTECTED_PACKAGES:
        return True
    if runtime_protected and package in runtime_protected:
        return True
    return any(package.startswith(prefix) for prefix in CORE_PROTECTED_PREFIXES)


def safe_device_path(path: str) -> bool:
    """Validate canonical POSIX file path inside user storage, blocking root, traversal, and bare directories."""
    if not isinstance(path, str) or not path:
        return False
    if any(ch in path for ch in ("\x00", "\r", "\n")):
        return False
    if path.endswith("/") or path.endswith("\\"):
        return False

    raw_parts = path.replace("\\", "/").split("/")
    if ".." in raw_parts:
        return False

    norm = posixpath.normpath(path)
    prefixes = ("/sdcard/", "/storage/emulated/0/")
    matched_prefix = next((p for p in prefixes if norm.startswith(p)), None)
    if not matched_prefix:
        return False

    rel = norm[len(matched_prefix):].strip("/")
    if not rel:
        return False

    rel_parts = [part for part in rel.split("/") if part and part != "."]
    if not rel_parts:
        return False

    if len(rel_parts) == 1 and rel_parts[0].lower() in PROTECTED_TOP_DIRS:
        return False
    if len(rel_parts) == 2 and rel_parts[0].lower() == "android" and rel_parts[1].lower() in {"data", "obb", "media"}:
        return False
    return True


def sanitize_windows_filename(name: str) -> str:
    """Replace Windows-forbidden filename characters and trailing dots/spaces."""
    cleaned = _WIN_FORBIDDEN_RE.sub("_", name).rstrip(". ")
    return cleaned or "unnamed_file"


def build_device_fingerprint(props: dict[str, str]) -> str | None:
    """Build deterministic device fingerprint from ro.serialno and ro.product.model."""
    serialno = props.get("ro.serialno", "").strip()
    model = props.get("ro.product.model", "").strip()
    if not serialno or not model:
        return None
    return f"{serialno}::{model}"


def parse_home_launcher(stdout: str) -> set[str]:
    """Extract default HOME launcher package names from `pm resolve-activity` or `cmd shortcut` output."""
    pkgs: set[str] = set()
    for match in re.finditer(r"packageName=([a-zA-Z0-9_.]+)", stdout):
        if validate_package_name(match.group(1)):
            pkgs.add(match.group(1))
    for match in re.finditer(r"([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+)/[a-zA-Z0-9_.$]+", stdout):
        if validate_package_name(match.group(1)):
            pkgs.add(match.group(1))
    return pkgs


def parse_ime_list(stdout: str) -> set[str]:
    """Extract keyboard IME package names from `ime list -s` output."""
    pkgs: set[str] = set()
    for line in stdout.splitlines():
        pkg = line.strip().split("/")[0]
        if validate_package_name(pkg):
            pkgs.add(pkg)
    return pkgs


def parse_webview_provider(stdout: str) -> set[str]:
    """Extract active WebView provider package name from `dumpsys webviewupdate` output."""
    pkgs: set[str] = set()
    for match in re.finditer(r"Current WebView package[^\n]*?\(\s*([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+)", stdout):
        if validate_package_name(match.group(1)):
            pkgs.add(match.group(1))
    for match in re.finditer(r"Current WebView package:\s*([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+)", stdout):
        if validate_package_name(match.group(1)):
            pkgs.add(match.group(1))
    return pkgs


def parse_device_admins(stdout: str) -> set[str]:
    """Extract active Device Admin package names from `dumpsys device_policy` output."""
    pkgs: set[str] = set()
    for match in re.finditer(r"ComponentInfo\{([a-zA-Z0-9_.]+)/", stdout):
        if validate_package_name(match.group(1)):
            pkgs.add(match.group(1))
    return pkgs


def collect_dynamic_protected_packages_with_errors(
    serial: str,
    run_adb_fn: Callable[..., Any],
    adb_path: str | None = None,
) -> tuple[set[str], list[str]]:
    """Query live device for active Launcher, IME keyboards, WebView provider, and Device Admins, reporting failed queries."""
    protected: set[str] = set()
    failed_queries: list[str] = []

    launcher_queries = (
        ["shell", "pm", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.HOME"],
        ["shell", "cmd", "shortcut", "get-default-launcher"],
    )
    launcher_ok = False
    launcher_errors: list[str] = []
    for args in launcher_queries:
        res = run_adb_fn(args, serial=serial, timeout=15, adb_path=adb_path)
        if getattr(res, "ok", False):
            launcher_ok = True
            protected.update(parse_home_launcher(res.stdout))
        else:
            launcher_errors.append(str(getattr(res, "error", None) or "adb query failed"))
    if not launcher_ok:
        failed_queries.append(f"launcher: {'; '.join(launcher_errors)}")

    required_queries = (
        ("ime", ["shell", "ime", "list", "-s"], parse_ime_list),
        ("webview", ["shell", "dumpsys", "webviewupdate"], parse_webview_provider),
        ("device_admins", ["shell", "dumpsys", "device_policy"], parse_device_admins),
    )
    for name, args, parser in required_queries:
        res = run_adb_fn(args, serial=serial, timeout=15, adb_path=adb_path)
        if getattr(res, "ok", False):
            protected.update(parser(res.stdout))
        else:
            err = getattr(res, "error", None) or "adb query failed"
            failed_queries.append(f"{name}: {err}")

    return protected, failed_queries


def collect_dynamic_protected_packages(
    serial: str,
    run_adb_fn: Callable[..., Any],
    adb_path: str | None = None,
) -> set[str]:
    """Query live device for active Launcher, IME keyboards, WebView provider, and Device Admins."""
    protected, _ = collect_dynamic_protected_packages_with_errors(serial, run_adb_fn, adb_path=adb_path)
    return protected


def validate_uad_schema(data: Any) -> dict[str, dict[str, Any]] | None:
    """Validate UAD-ng JSON structure; return None on any schema mismatch for fail-safe handling."""
    if not isinstance(data, dict) or not data:
        return None
    for pkg, entry in data.items():
        if not isinstance(pkg, str) or not isinstance(entry, dict):
            return None
        removal = entry.get("removal")
        description = entry.get("description")
        if removal not in ALLOWED_UAD_REMOVAL or not isinstance(description, str):
            return None
    return data


def validate_approved_plan(
    plan: dict[str, Any],
    live_fingerprint: str | None,
    runtime_protected: set[str] | None = None,
) -> dict[str, Any]:
    """Validate approved_plan.json schema, device_fingerprint, file metadata, and core package guards."""
    errors: list[str] = []
    if not isinstance(plan, dict):
        return {"ok": False, "errors": ["Plan root must be a JSON object."]}

    plan_fp = plan.get("device_fingerprint")
    if not live_fingerprint:
        errors.append("Live device_fingerprint could not be determined from ro.serialno and ro.product.model.")
    elif not plan_fp or plan_fp != live_fingerprint:
        errors.append(f"Plan device_fingerprint '{plan_fp}' does not match live device '{live_fingerprint}'.")

    for removed_key in sorted(REMOVED_MVP_PLAN_KEYS):
        if plan.get(removed_key):
            errors.append(f"Plan key '{removed_key}' is disabled in MVP.")

    delete_files = plan.get("delete_files", [])
    if not isinstance(delete_files, list):
        errors.append("delete_files must be a list of file objects.")
    else:
        for item in delete_files:
            if not isinstance(item, dict):
                errors.append(f"delete_files entry must be an object with path, size_bytes, mtime: {item!r}")
                continue
            path = item.get("path", "")
            size_bytes = item.get("size_bytes")
            mtime = item.get("mtime")
            if not safe_device_path(path):
                errors.append(f"Unsafe or forbidden device delete path: {path!r}")
            if not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes < 0:
                errors.append(f"Invalid size_bytes for {path!r}: {size_bytes!r}")
            if not isinstance(mtime, int) or isinstance(mtime, bool) or mtime < 0:
                errors.append(f"Invalid mtime for {path!r}: {mtime!r}")

    for pkg in plan.get("disable_packages", []):
        if not validate_package_name(pkg):
            errors.append(f"Invalid package name in disable_packages: {pkg!r}")
        elif is_protected_package(pkg, runtime_protected):
            errors.append(f"Refusing protected core package in disable_packages: {pkg}")

    clear_pkgs = plan.get("clear_app_data", [])
    confirmed_clear = set(plan.get("explicit_clear_data_confirmed", []))
    for pkg in clear_pkgs:
        if not validate_package_name(pkg):
            errors.append(f"Invalid package name in clear_app_data: {pkg!r}")
        elif is_protected_package(pkg, runtime_protected):
            errors.append(f"Refusing protected core package in clear_app_data: {pkg}")
        elif pkg not in confirmed_clear:
            errors.append(f"clear_app_data for '{pkg}' requires explicit listing in explicit_clear_data_confirmed.")

    trim_bytes = plan.get("trim_cache_bytes")
    if trim_bytes is not None:
        if not isinstance(trim_bytes, int) or isinstance(trim_bytes, bool) or not (1_000_000 <= trim_bytes <= 50_000_000_000):
            errors.append(f"trim_cache_bytes out of safe range (1MB..50GB): {trim_bytes!r}")

    return {"ok": len(errors) == 0, "errors": errors}
