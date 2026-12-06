"""Safe, rollback-first executor for user-approved Android cleanup plans with TOCTOU checks and append-only logging."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import posixpath
import re
import shutil
from pathlib import Path
from typing import Any

from adb_client import (
    find_adb,
    get_device_profile,
    run_adb,
    select_device,
    shell_quote,
)
from android_audit import parse_df_k
from safety_policy import (
    collect_dynamic_protected_packages_with_errors,
    sanitize_windows_filename,
    validate_approved_plan,
)

DEFAULT_TRIM_CACHE_BYTES = 500_000_000


def _ps_quote(value: str) -> str:
    """Single-quote a string for PowerShell script literals."""
    return "'" + value.replace("'", "''") + "'"


def _append_log(log_path: Path, event: dict[str, Any]) -> None:
    """Append one JSONL audit event and flush immediately for crash/disconnect traceability."""
    record = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(), **event}
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()


def generate_rollback_script(
    model: str,
    packages: list[str],
    out_dir: Path,
    timestamp: str | None = None,
) -> Path:
    """Write an idempotent PowerShell rollback script without hardcoding Wi-Fi IP:port serials."""
    safe_model = re.sub(r"[^a-zA-Z0-9_-]+", "_", model or "android").strip("_") or "android"
    ts = timestamp or dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    script_path = out_dir / f"rollback_{safe_model}_{ts}.ps1"
    filename = script_path.name

    lines = [
        f"# Idempotent rollback script for {model}",
        f"# Run with: powershell -ExecutionPolicy Bypass -File .\\{filename} [-Serial <device_serial>]",
        "param([string]$Serial = '')",
        "$ErrorActionPreference = 'Continue'",
        "$Adb = (Get-Command adb -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)",
        'if (-not $Adb) { $Adb = Join-Path $env:LOCALAPPDATA "Android\\Sdk\\platform-tools\\adb.exe" }',
        'if (-not (Test-Path $Adb)) { throw "adb.exe not found. Set PATH or install Android platform-tools." }',
        "if (-not $Serial) {",
        "  $online = @(& $Adb devices | Select-String -Pattern '^(\\S+)\\s+device$' | ForEach-Object { $_.Matches[0].Groups[1].Value })",
        "  if ($online.Count -ne 1) { throw \"Expected exactly 1 online ADB device (found $($online.Count)). Pass -Serial explicitly.\" }",
        "  $Serial = $online[0]",
        "}",
        "$adbArgs = @('-s', $Serial)",
        "",
    ]

    for pkg in packages:
        lines.append(f"& $Adb @adbArgs shell cmd package install-existing {_ps_quote(pkg)}")
        lines.append(f"& $Adb @adbArgs shell pm enable {_ps_quote(pkg)}")

    script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return script_path


def _verify_file_toctou(
    serial: str,
    dev_path: str,
    expected_size: int,
    expected_mtime: int,
    adb_path: str | None,
) -> tuple[bool, str]:
    """Verify device file is still a regular file with matching size and mtime immediately prior to deletion."""
    cmd = f"stat -c '%F|%s|%Y' -- {shell_quote(dev_path)}"
    res = run_adb(["shell", cmd], serial=serial, timeout=15, adb_path=adb_path)
    if not res.ok:
        return False, f"stat_failed:{res.error}"

    line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
    parts = line.split("|")
    if len(parts) != 3:
        return False, f"unexpected_stat_output:{line!r}"
    file_type, size_str, mtime_str = parts
    if file_type.strip().lower() not in {"regular file", "regular empty file"}:
        return False, f"not_regular_file:{file_type}"
    try:
        actual_size = int(size_str)
        actual_mtime = int(mtime_str)
    except ValueError:
        return False, f"non_numeric_stat:{line!r}"

    if actual_size != expected_size or actual_mtime != expected_mtime:
        return False, f"toctou_mismatch:expected=({expected_size},{expected_mtime}),actual=({actual_size},{actual_mtime})"
    return True, "ok"


def apply_plan(
    plan_path: Path,
    serial: str | None = None,
    execute: bool = False,
    backup_deleted: bool = False,
    cleanup_staging: bool = False,
    adb_path_override: str | None = None,
) -> dict[str, Any]:
    """Validate approved plan against live device fingerprint & safety policy, then dry-run or execute."""
    if not plan_path.is_file():
        return {"ok": False, "error": f"Plan file not found: {plan_path}"}

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    adb_path = find_adb(adb_path_override)
    sel = select_device(serial=serial, adb_path=adb_path)
    if not sel["ok"] or not sel["device"]:
        return {"ok": False, "error": sel["error"]}

    dev_serial = sel["device"]["serial"]
    assert dev_serial is not None
    profile_res = get_device_profile(dev_serial, adb_path=adb_path)
    if not profile_res["ok"] or not profile_res["profile"]:
        return {"ok": False, "error": profile_res["error"]}

    profile = profile_res["profile"]
    live_fingerprint = profile.get("device_fingerprint")
    model = profile.get("model") or "android"
    runtime_protected, dynamic_errors = collect_dynamic_protected_packages_with_errors(dev_serial, run_adb, adb_path=adb_path)
    if (plan.get("disable_packages") or plan.get("clear_app_data")) and dynamic_errors:
        return {
            "ok": False,
            "error": "Dynamic package protection queries failed; refusing package mutations.",
            "errors": dynamic_errors,
        }

    validation = validate_approved_plan(plan, live_fingerprint=live_fingerprint, runtime_protected=runtime_protected)
    if not validation["ok"]:
        return {"ok": False, "errors": validation["errors"], "error": "Plan validation failed."}

    session_dir = plan_path.parent
    pre_df_res = run_adb(["shell", "df", "-k", "/data", "/storage/emulated"], serial=dev_serial, adb_path=adb_path)
    pre_df = parse_df_k(pre_df_res.stdout) if pre_df_res.ok else []

    pkg_list = list(plan.get("disable_packages", []))
    delete_entries = list(plan.get("delete_files", []))

    if not execute:
        return {
            "ok": True,
            "mode": "dry_run",
            "serial": dev_serial,
            "device_fingerprint": live_fingerprint,
            "model": model,
            "planned_counts": {
                "trim_cache": bool(plan.get("trim_cache", False)),
                "delete_files": len(delete_entries),
                "disable_packages": len(pkg_list),
                "clear_app_data": len(plan.get("clear_app_data", [])),
            },
            "error": None,
        }

    log_path = session_dir / "execution_log.jsonl"
    rollback_path = generate_rollback_script(model=model, packages=pkg_list, out_dir=session_dir)
    _append_log(log_path, {"step": "rollback_generated", "ok": True, "path": str(rollback_path)})

    results: dict[str, Any] = {"trim_cache": None, "deleted": [], "packages": [], "clear_app_data": [], "mediastore_refresh": None}
    aborted_error: str | None = None

    if plan.get("trim_cache"):
        trim_bytes = plan.get("trim_cache_bytes") or DEFAULT_TRIM_CACHE_BYTES
        trim_res = run_adb(["shell", "pm", "trim-caches", str(trim_bytes)], serial=dev_serial, adb_path=adb_path)
        trim_record = {"ok": trim_res.ok, "returncode": trim_res.returncode, "bytes": trim_bytes, "error": trim_res.error}
        results["trim_cache"] = trim_record
        _append_log(log_path, {"step": "trim_cache", **trim_record})

    backup_dir = session_dir / "deleted_backup"
    deleted_any = False
    for idx, entry in enumerate(delete_entries, start=1):
        dev_path = entry["path"]
        toctou_ok, toctou_reason = _verify_file_toctou(
            dev_serial,
            dev_path,
            entry["size_bytes"],
            entry["mtime"],
            adb_path,
        )
        if not toctou_ok:
            rec = {"path": dev_path, "ok": False, "status": "skipped_toctou_mismatch", "error": toctou_reason}
            results["deleted"].append(rec)
            _append_log(log_path, {"step": "delete_file", **rec})
            if "timed out" in toctou_reason or "device" in toctou_reason:
                aborted_error = toctou_reason
                break
            continue

        if backup_deleted:
            backup_dir.mkdir(parents=True, exist_ok=True)
            safe_base = sanitize_windows_filename(posixpath.basename(dev_path))
            pull_target = backup_dir / f"{idx:04d}_{safe_base}"
            pull_timeout = max(60, min(600, 30 + (entry["size_bytes"] // (2 * 1024 * 1024))))
            pull_res = run_adb(
                ["pull", dev_path, str(pull_target)],
                serial=dev_serial,
                timeout=pull_timeout,
                adb_path=adb_path,
            )
            if not pull_res.ok:
                rec = {"path": dev_path, "ok": False, "status": "backup_failed", "error": pull_res.error}
                results["deleted"].append(rec)
                _append_log(log_path, {"step": "delete_file", **rec})
                if pull_res.error and "timed out" in pull_res.error:
                    aborted_error = pull_res.error
                    break
                continue

        rm_cmd = f"rm -f -- {shell_quote(dev_path)}"
        rm_res = run_adb(["shell", rm_cmd], serial=dev_serial, adb_path=adb_path)
        rec = {"path": dev_path, "ok": rm_res.ok, "status": "deleted" if rm_res.ok else "rm_failed", "error": rm_res.error}
        results["deleted"].append(rec)
        _append_log(log_path, {"step": "delete_file", **rec})
        if rm_res.ok:
            deleted_any = True
        elif rm_res.error and ("timed out" in rm_res.error or "not found" in rm_res.error):
            aborted_error = rm_res.error
            break

    if deleted_any and not aborted_error:
        ms_res = run_adb(
            [
                "shell",
                "content",
                "call",
                "--uri",
                "content://media/external/file",
                "--method",
                "scan_volume",
                "--arg",
                "external_primary",
            ],
            serial=dev_serial,
            adb_path=adb_path,
        )
        ms_rec = {"ok": ms_res.ok, "error": ms_res.error}
        results["mediastore_refresh"] = ms_rec
        _append_log(log_path, {"step": "mediastore_refresh", **ms_rec})

    allow_uninstall_fallback = bool(plan.get("allow_uninstall_fallback", False))
    if not aborted_error:
        for pkg in pkg_list:
            res = run_adb(["shell", "pm", "disable-user", "--user", "0", pkg], serial=dev_serial, adb_path=adb_path)
            mode = "disable"
            if not res.ok and allow_uninstall_fallback:
                res = run_adb(["shell", "pm", "uninstall", "-k", "--user", "0", pkg], serial=dev_serial, adb_path=adb_path)
                mode = "uninstall_user0"
            rec = {"package": pkg, "mode": mode, "ok": res.ok, "error": res.error}
            results["packages"].append(rec)
            _append_log(log_path, {"step": "disable_package", **rec})
            if not res.ok and res.error and "timed out" in res.error:
                aborted_error = res.error
                break

    if not aborted_error:
        for pkg in plan.get("clear_app_data", []):
            res = run_adb(["shell", "pm", "clear", pkg], serial=dev_serial, adb_path=adb_path)
            rec = {"package": pkg, "ok": res.ok, "error": res.error}
            results["clear_app_data"].append(rec)
            _append_log(log_path, {"step": "clear_app_data", **rec})

    post_df_res = run_adb(["shell", "df", "-k", "/data", "/storage/emulated"], serial=dev_serial, adb_path=adb_path)
    post_df = parse_df_k(post_df_res.stdout) if post_df_res.ok else []

    cleanup_errors: list[str] = []
    if cleanup_staging and not aborted_error:
        for folder_name in ("staging", "contact_sheets"):
            target = session_dir / folder_name
            if target.is_dir():
                try:
                    shutil.rmtree(target)
                    _append_log(log_path, {"step": "cleanup_staging", "folder": folder_name, "ok": True, "error": None})
                except OSError as exc:
                    err_msg = f"{folder_name}: {exc}"
                    cleanup_errors.append(err_msg)
                    _append_log(log_path, {"step": "cleanup_staging", "folder": folder_name, "ok": False, "error": err_msg})

    failed_count = (
        (1 if results["trim_cache"] is not None and not results["trim_cache"]["ok"] else 0)
        + sum(1 for r in results["deleted"] if not r["ok"] and r.get("status") != "skipped_toctou_mismatch")
        + sum(1 for r in results["packages"] if not r["ok"])
        + sum(1 for r in results["clear_app_data"] if not r["ok"])
        + len(cleanup_errors)
    )

    summary = {
        "ok": aborted_error is None and failed_count == 0,
        "mode": "execute",
        "serial": dev_serial,
        "device_fingerprint": live_fingerprint,
        "model": model,
        "rollback_script": str(rollback_path),
        "execution_log": str(log_path),
        "storage_before_df_k": pre_df,
        "storage_after_df_k": post_df,
        "results": results,
        "failed_count": failed_count,
        "cleanup_errors": cleanup_errors,
        "error": aborted_error,
    }
    summary_path = session_dir / "execution_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["summary_path"] = str(summary_path)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Dry-run or execute an approved Android cleanup plan.")
    parser.add_argument("--plan", required=True, help="Path to approved_plan.json.")
    parser.add_argument("--serial", help="Target ADB device serial.")
    parser.add_argument("--adb-path", help="Explicit path to adb executable.")
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--dry-run", action="store_true", help="Validate and summarize without mutating device.")
    mode_group.add_argument("--execute", action="store_true", help="Generate rollback script and apply approved plan.")
    parser.add_argument("--backup-deleted", action="store_true", help="Pull files to PC backup dir before deleting.")
    parser.add_argument("--cleanup-staging", action="store_true", help="Remove staging/ and contact_sheets/ after apply.")
    args = parser.parse_args()

    res = apply_plan(
        plan_path=Path(args.plan),
        serial=args.serial,
        execute=args.execute,
        backup_deleted=args.backup_deleted,
        cleanup_staging=args.cleanup_staging,
        adb_path_override=args.adb_path,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
