"""Read-only Android storage, app usage, junk, heavy video, and UAD-ng debloat auditor."""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from adb_client import (
    create_session_dir,
    find_adb,
    get_cache_dir,
    get_device_profile,
    run_adb,
    run_adb_lines_strict,
    select_device,
)
from safety_policy import (
    collect_dynamic_protected_packages,
    is_protected_package,
    validate_uad_schema,
)

UAD_LISTS_URL = (
    "https://raw.githubusercontent.com/Universal-Debloater-Alliance/"
    "universal-android-debloater-next-generation/main/resources/assets/uad_lists.json"
)
VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm"})
HEAVY_VIDEO_MIN_BYTES = 20 * 1024 * 1024


def load_uad_database(refresh: bool = False, skip_fetch: bool = False) -> dict[str, Any]:
    """Load and schema-validate UAD-ng package classifications; fail-safe to empty on error."""
    cache_dir = get_cache_dir()
    cache_file = cache_dir / "uad_lists.json"

    if cache_file.is_file() and not refresh:
        try:
            raw_cached = json.loads(cache_file.read_text(encoding="utf-8"))
            validated = validate_uad_schema(raw_cached)
            if validated is not None:
                return {"ok": True, "source": "cache", "packages": validated, "error": None}
        except (OSError, json.JSONDecodeError):
            pass

    if skip_fetch:
        return {"ok": False, "source": "none", "packages": {}, "error": "UAD cache unavailable/invalid and fetch skipped"}

    try:
        with urllib.request.urlopen(UAD_LISTS_URL, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
        parsed = json.loads(raw)
        validated = validate_uad_schema(parsed)
        if validated is None:
            return {"ok": False, "source": "network", "packages": {}, "error": "Unexpected or invalid UAD JSON schema"}
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(raw, encoding="utf-8")
        return {"ok": True, "source": "network", "packages": validated, "error": None}
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        if cache_file.is_file():
            try:
                raw_cached = json.loads(cache_file.read_text(encoding="utf-8"))
                validated = validate_uad_schema(raw_cached)
                if validated is not None:
                    return {"ok": True, "source": "stale_cache", "packages": validated, "error": str(exc)}
            except (OSError, json.JSONDecodeError):
                pass
        return {"ok": False, "source": "none", "packages": {}, "error": str(exc)}


def parse_df_k(stdout: str) -> list[dict[str, Any]]:
    """Parse `df -k` output including wrapped filesystem lines into KB metrics."""
    rows: list[dict[str, Any]] = []
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    merged: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("Filesystem"):
            i += 1
            continue
        parts = line.split()
        if len(parts) == 1 and i + 1 < len(lines):
            merged.append(f"{line} {lines[i + 1]}")
            i += 2
            continue
        merged.append(line)
        i += 1

    for line in merged:
        parts = line.split()
        if len(parts) < 6:
            continue
        try:
            total_kb = int(parts[1])
            used_kb = int(parts[2])
            avail_kb = int(parts[3])
        except ValueError:
            continue
        rows.append({
            "filesystem": parts[0],
            "total_kb": total_kb,
            "used_kb": used_kb,
            "avail_kb": avail_kb,
            "use_pct": parts[4],
            "mount": " ".join(parts[5:]),
        })
    return rows


def parse_du_k(stdout: str) -> list[dict[str, Any]]:
    """Parse `du -sk` lines sorted descending by size_kb."""
    entries: list[dict[str, Any]] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = re.match(r"^(\d+)\s+(.+)$", line)
        if not match:
            continue
        entries.append({"size_kb": int(match.group(1)), "path": match.group(2)})
    entries.sort(key=lambda item: item["size_kb"], reverse=True)
    return entries


def parse_pm_packages(stdout: str) -> dict[str, str]:
    """Parse `pm list packages -f` lines into {package_name: apk_path}."""
    packages: dict[str, str] = {}
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line.startswith("package:"):
            continue
        body = line[len("package:"):]
        if "=" in body:
            apk_path, pkg = body.rsplit("=", 1)
            packages[pkg.strip()] = apk_path.strip()
        else:
            packages[body.strip()] = ""
    return packages


def parse_diskstats_app_sizes(stdout: str) -> dict[str, dict[str, int]]:
    """Extract per-package app, data, and cache sizes from `dumpsys diskstats` when available."""
    def _extract_list(label: str) -> list[str]:
        m = re.search(rf"^{re.escape(label)}:\s*\[([^\]]*)\]", stdout, re.MULTILINE)
        if not m:
            return []
        return [item.strip().strip('"').strip("'") for item in m.group(1).split(",") if item.strip()]

    names = _extract_list("Package Names")
    app_sizes = _extract_list("App Sizes")
    data_sizes = _extract_list("App Data Sizes")
    cache_sizes = _extract_list("Cache Sizes")
    if not names or len(names) != len(app_sizes):
        return {}

    result: dict[str, dict[str, int]] = {}
    for idx, pkg in enumerate(names):
        try:
            app_b = int(app_sizes[idx])
            data_b = int(data_sizes[idx]) if idx < len(data_sizes) else 0
            cache_b = int(cache_sizes[idx]) if idx < len(cache_sizes) else 0
        except ValueError:
            continue
        result[pkg] = {
            "app_bytes": app_b,
            "data_bytes": data_b,
            "cache_bytes": cache_b,
            "total_bytes": app_b + data_b + cache_b,
        }
    return result


def parse_usagestats_last_used(stdout: str) -> dict[str, str]:
    """Extract latest observed `lastTimeUsed` timestamp from compact or standard `dumpsys usagestats` output."""
    usage: dict[str, str] = {}
    std_pattern = re.compile(r'package=([a-zA-Z0-9_.]+)\s+[^\n]*?lastTimeUsed="([^"]+)"')
    for match in std_pattern.finditer(stdout):
        pkg, ts = match.group(1), match.group(2)
        if pkg not in usage or ts > usage[pkg]:
            usage[pkg] = ts

    checkin_pattern = re.compile(r"^pkg,([a-zA-Z0-9_.]+),(\d+)", re.MULTILINE)
    for match in checkin_pattern.finditer(stdout):
        pkg, ts = match.group(1), match.group(2)
        if pkg not in usage or ts > usage[pkg]:
            usage[pkg] = ts
    return usage


def scan_storage_candidates(file_lines: list[str], empty_dir_lines: list[str]) -> dict[str, Any]:
    """Categorize `.tmp`/`.log`, zero-byte files, `.apk` files, heavy videos, and empty folders."""
    zero_byte: list[dict[str, Any]] = []
    temp_logs: list[dict[str, Any]] = []
    apks: list[dict[str, Any]] = []
    heavy_videos: list[dict[str, Any]] = []

    for raw in file_lines:
        line = raw.strip()
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        try:
            size_bytes = int(parts[0])
            mtime = int(parts[1])
        except ValueError:
            continue
        path = parts[2]
        lower = path.lower()
        basename = posixpath.basename(lower)
        ext = posixpath.splitext(lower)[1]
        item = {"path": path, "size_bytes": size_bytes, "mtime": mtime}

        if size_bytes == 0:
            if basename != ".nomedia":
                zero_byte.append(item)
        elif lower.endswith((".tmp", ".temp", ".log", ".bak")):
            temp_logs.append(item)
        elif ext == ".apk":
            apks.append(item)
        elif ext in VIDEO_EXTENSIONS and size_bytes >= HEAVY_VIDEO_MIN_BYTES:
            heavy_videos.append(item)

    heavy_videos.sort(key=lambda x: x["size_bytes"], reverse=True)
    empty_dirs = [line.strip() for line in empty_dir_lines if line.strip() and not line.strip().endswith("/Android")]
    return {
        "zero_byte_files": zero_byte[:200],
        "temp_and_log_files": temp_logs[:200],
        "apk_files": apks[:100],
        "heavy_videos": heavy_videos[:100],
        "empty_dirs": empty_dirs[:100],
    }


def _has_real_usage(last_time_used: str | None) -> bool:
    """Return True when last_time_used is a real timestamp rather than empty or epoch placeholder."""
    if not last_time_used:
        return False
    val = last_time_used.strip()
    return bool(val and val != "0" and not val.startswith("1970-"))


def classify_packages(
    enabled_pkgs: dict[str, str],
    third_party_pkgs: set[str],
    disabled_pkgs: set[str],
    uad_db: dict[str, dict[str, Any]],
    usage_map: dict[str, str],
    disk_map: dict[str, dict[str, int]],
    protected_runtime: set[str] | None = None,
) -> dict[str, Any]:
    """Classify enabled packages into unused system UAD debloat, review candidates, user apps, and protected items."""
    recommended_debloat: list[dict[str, Any]] = []
    recommended_debloat_review: list[dict[str, Any]] = []
    other_uad_count = 0
    user_apps: list[dict[str, Any]] = []
    skipped_protected: list[str] = []

    for pkg in sorted(enabled_pkgs):
        if is_protected_package(pkg, protected_runtime):
            skipped_protected.append(pkg)
            continue

        disk = disk_map.get(pkg, {})
        last_used = usage_map.get(pkg)
        is_third_party = pkg in third_party_pkgs
        if is_third_party:
            user_apps.append({
                "package": pkg,
                "last_time_used": last_used,
                "total_bytes": disk.get("total_bytes", 0),
                "cache_bytes": disk.get("cache_bytes", 0),
            })

        uad_entry = uad_db.get(pkg)
        if not uad_entry:
            continue
        removal = uad_entry.get("removal", "Unknown")
        if removal == "Recommended":
            has_usage = _has_real_usage(last_used)
            entry_out: dict[str, Any] = {
                "package": pkg,
                "list": uad_entry.get("list", ""),
                "removal": removal,
                "description": uad_entry.get("description", ""),
                "is_third_party": is_third_party,
                "last_time_used": last_used,
            }
            if is_third_party or has_usage:
                reasons: list[str] = []
                if is_third_party:
                    reasons.append("third_party_app")
                if has_usage:
                    reasons.append("has_recent_usage")
                entry_out["review_reason"] = ", ".join(reasons)
                recommended_debloat_review.append(entry_out)
            else:
                recommended_debloat.append(entry_out)
        else:
            other_uad_count += 1

    user_apps.sort(key=lambda app: app["total_bytes"], reverse=True)
    return {
        "recommended_debloat": recommended_debloat,
        "recommended_debloat_review": recommended_debloat_review,
        "other_uad_count": other_uad_count,
        "user_apps_by_size": user_apps[:80],
        "already_disabled_count": len(disabled_pkgs),
        "protected_skipped_count": len(skipped_protected),
    }


def run_audit(
    serial: str | None = None,
    session_dir: Path | None = None,
    refresh_uad: bool = False,
    skip_uad_fetch: bool = False,
    adb_path: str | None = None,
) -> dict[str, Any]:
    """Execute read-only ADB audit across storage, packages, usage, and UAD database."""
    resolved_adb = find_adb(adb_path)
    sel = select_device(serial=serial, adb_path=resolved_adb)
    if not sel["ok"] or not sel["device"]:
        return {"ok": False, "report_path": None, "error": sel["error"]}

    dev_serial = sel["device"]["serial"]
    assert dev_serial is not None
    profile_res = get_device_profile(dev_serial, adb_path=resolved_adb)
    if not profile_res["ok"] or not profile_res["profile"]:
        return {"ok": False, "report_path": None, "error": profile_res["error"]}

    out_dir = session_dir or create_session_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    df_res = run_adb(["shell", "df", "-k", "/data", "/storage/emulated"], serial=dev_serial, adb_path=resolved_adb)
    top_dirs_cmd = (
        'for d in /storage/emulated/0/*; do '
        '[ "$d" = "/storage/emulated/0/Android" ] && continue; '
        '[ -e "$d" ] && du -sk "$d" 2>/dev/null; '
        'done; '
        '[ -d /storage/emulated/0/Android/media ] && du -sk /storage/emulated/0/Android/media 2>/dev/null; '
        'true'
    )
    du_res, du_lines, du_enc_warn = run_adb_lines_strict(
        ["shell", top_dirs_cmd],
        serial=dev_serial,
        timeout=25,
        adb_path=resolved_adb,
    )
    chat_dirs_cmd = (
        'for d in /storage/emulated/0/Zalo /storage/emulated/0/Pictures/Zalo '
        '/storage/emulated/0/Telegram /storage/emulated/0/Android/media/com.whatsapp; do '
        '[ -d "$d" ] && du -sk "$d" 2>/dev/null; '
        'done; true'
    )
    chat_du_res, chat_du_lines, chat_enc_warn = run_adb_lines_strict(
        ["shell", chat_dirs_cmd],
        serial=dev_serial,
        timeout=20,
        adb_path=resolved_adb,
    )
    video_ext_expr = " -o ".join(f"-iname '*{ext}'" for ext in sorted(VIDEO_EXTENSIONS))
    find_files_cmd = (
        "find /storage/emulated/0 -maxdepth 4 -path /storage/emulated/0/Android -prune -o -type f "
        "\\( "
        "\\( -size 0 ! -name '.nomedia' \\) "
        "-o -iname '*.tmp' -o -iname '*.temp' -o -iname '*.log' -o -iname '*.bak' -o -iname '*.apk' "
        f"-o \\( \\( {video_ext_expr} \\) -size +{HEAVY_VIDEO_MIN_BYTES - 1}c \\) "
        "\\) -exec stat -c '%s\t%Y\t%n' {} + 2>/dev/null; true"
    )
    find_files_res, file_lines, file_enc_warn = run_adb_lines_strict(
        ["shell", find_files_cmd],
        serial=dev_serial,
        timeout=40,
        adb_path=resolved_adb,
    )
    empty_dirs_res, empty_dir_lines, empty_enc_warn = run_adb_lines_strict(
        [
            "shell",
            "find /storage/emulated/0 -maxdepth 4 -path /storage/emulated/0/Android -prune -o -type d -empty -print 2>/dev/null; true",
        ],
        serial=dev_serial,
        timeout=25,
        adb_path=resolved_adb,
    )

    enabled_res = run_adb(["shell", "pm", "list", "packages", "-e", "-f"], serial=dev_serial, adb_path=resolved_adb)
    third_res = run_adb(["shell", "pm", "list", "packages", "-3"], serial=dev_serial, adb_path=resolved_adb)
    disabled_res = run_adb(["shell", "pm", "list", "packages", "-d"], serial=dev_serial, adb_path=resolved_adb)
    diskstats_res = run_adb(["shell", "dumpsys", "diskstats"], serial=dev_serial, timeout=25, adb_path=resolved_adb)
    usage_res = run_adb(["shell", "dumpsys", "usagestats"], serial=dev_serial, timeout=25, adb_path=resolved_adb)

    enabled_pkgs = parse_pm_packages(enabled_res.stdout) if enabled_res.ok else {}
    third_party_pkgs = set(parse_pm_packages(third_res.stdout).keys()) if third_res.ok else set()
    disabled_pkgs = set(parse_pm_packages(disabled_res.stdout).keys()) if disabled_res.ok else set()
    disk_map = parse_diskstats_app_sizes(diskstats_res.stdout) if diskstats_res.ok else {}
    usage_map = parse_usagestats_last_used(usage_res.stdout) if usage_res.ok else {}
    runtime_protected = collect_dynamic_protected_packages(dev_serial, run_adb, adb_path=resolved_adb)
    uad_res = load_uad_database(refresh=refresh_uad, skip_fetch=skip_uad_fetch)

    encoding_warnings = du_enc_warn + chat_enc_warn + file_enc_warn + empty_enc_warn
    report = {
        "session_dir": str(out_dir),
        "device_fingerprint": profile_res["profile"]["device_fingerprint"],
        "device": profile_res["profile"],
        "uad_database": {"ok": uad_res["ok"], "source": uad_res["source"], "error": uad_res["error"]},
        "storage": {
            "partitions_df_k": parse_df_k(df_res.stdout) if df_res.ok else [],
            "sdcard_top_dirs": parse_du_k("\n".join(du_lines)),
            "chat_media_dirs": parse_du_k("\n".join(chat_du_lines)),
        },
        "storage_candidates": scan_storage_candidates(file_lines, empty_dir_lines),
        "packages": classify_packages(
            enabled_pkgs=enabled_pkgs,
            third_party_pkgs=third_party_pkgs,
            disabled_pkgs=disabled_pkgs,
            uad_db=uad_res["packages"],
            usage_map=usage_map,
            disk_map=disk_map,
            protected_runtime=runtime_protected,
        ),
        "dynamic_protected_packages": sorted(runtime_protected),
        "encoding_warnings": encoding_warnings,
    }

    report_path = out_dir / "audit_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "report_path": str(report_path), "session_dir": str(out_dir), "error": None}


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Android device audit for cleanup planning.")
    parser.add_argument("--serial", help="Target ADB device serial.")
    parser.add_argument("--adb-path", help="Explicit path to adb executable.")
    parser.add_argument("--session-dir", help="Explicit output directory for session artifacts.")
    parser.add_argument("--refresh-uad", action="store_true", help="Refresh cached UAD-ng package JSON.")
    parser.add_argument("--skip-uad-fetch", action="store_true", help="Use local UAD cache only.")
    args = parser.parse_args()

    sdir = Path(args.session_dir) if args.session_dir else None
    result = run_audit(
        serial=args.serial,
        session_dir=sdir,
        refresh_uad=args.refresh_uad,
        skip_uad_fetch=args.skip_uad_fetch,
        adb_path=args.adb_path,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
