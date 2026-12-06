"""Boundary helpers for locating ADB, running strict UTF-8 commands, and identifying devices."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from safety_policy import build_device_fingerprint


@dataclass(frozen=True)
class AdbResult:
    """Immutable result container for an ADB subprocess invocation."""

    ok: bool
    returncode: int
    stdout: str
    stderr: str
    error: str | None = None


def get_data_root() -> Path:
    """Resolve data root dynamically at call time so test and user overrides stay isolated."""
    override = os.environ.get("ANDROID_CLEANER_HOME")
    if override:
        return Path(override)
    return Path.home() / ".android-cleaner"


def get_cache_dir() -> Path:
    """Return cache directory path without creating it unnecessarily."""
    return get_data_root() / "cache"


def create_session_dir(session_id: str | None = None) -> Path:
    """Create and return a dedicated session directory under the data root."""
    name = session_id or dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_dir = get_data_root() / "sessions" / name
    session_dir.mkdir(parents=True, exist_ok=True)
    return session_dir


def find_adb(adb_path: str | None = None) -> str | None:
    """Locate adb executable in strict priority: explicit -> ANDROID_HOME/SDK_ROOT -> PATH -> default SDK."""
    explicit = adb_path or os.environ.get("ADB_PATH")
    if explicit and Path(explicit).is_file():
        return explicit

    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk = os.environ.get(var)
        if not sdk:
            continue
        for exe_name in ("adb.exe", "adb"):
            candidate = Path(sdk) / "platform-tools" / exe_name
            if candidate.is_file():
                return str(candidate)

    which_adb = shutil.which("adb")
    if which_adb:
        return which_adb

    defaults: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        defaults.append(Path(local_app_data) / "Android" / "Sdk" / "platform-tools" / "adb.exe")
    defaults.append(Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe")
    defaults.append(Path("C:/platform-tools/adb.exe"))

    for candidate in defaults:
        if candidate.is_file():
            return str(candidate)
    return None


def shell_quote(value: str) -> str:
    """Quote a POSIX argument safely for adb shell execution."""
    return shlex.quote(value)


def decode_utf8_lines_strict(raw: bytes) -> tuple[list[str], list[str]]:
    """Decode raw stdout bytes line-by-line with strict UTF-8; skip and log malformed lines."""
    valid_lines: list[str] = []
    warnings: list[str] = []
    for idx, raw_line in enumerate(raw.splitlines(), start=1):
        try:
            valid_lines.append(raw_line.decode("utf-8", errors="strict").rstrip("\r"))
        except UnicodeDecodeError as exc:
            warnings.append(f"Skipped line {idx} due to invalid UTF-8 bytes: {exc}")
    return valid_lines, warnings


def run_adb(
    args: list[str],
    serial: str | None = None,
    timeout: int = 30,
    adb_path: str | None = None,
) -> AdbResult:
    """Run an adb command without shell interpolation and return an immutable AdbResult."""
    binary = find_adb(adb_path)
    if not binary:
        return AdbResult(ok=False, returncode=-1, stdout="", stderr="", error="adb executable not found")

    cmd = [binary]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=False,
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return AdbResult(ok=False, returncode=-1, stdout="", stderr="", error=f"adb timed out after {timeout}s")
    except OSError as exc:
        return AdbResult(ok=False, returncode=-1, stdout="", stderr="", error=str(exc))

    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    ok = proc.returncode == 0
    err = None if ok else (stderr.strip() or stdout.strip() or f"exit code {proc.returncode}")
    return AdbResult(ok=ok, returncode=proc.returncode, stdout=stdout, stderr=stderr, error=err)


def run_adb_lines_strict(
    args: list[str],
    serial: str | None = None,
    timeout: int = 30,
    adb_path: str | None = None,
) -> tuple[AdbResult, list[str], list[str]]:
    """Run an adb command and decode stdout lines with strict UTF-8 for safe path handling."""
    binary = find_adb(adb_path)
    if not binary:
        res = AdbResult(ok=False, returncode=-1, stdout="", stderr="", error="adb executable not found")
        return res, [], []

    cmd = [binary]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=False,
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        res = AdbResult(ok=False, returncode=-1, stdout="", stderr="", error=f"adb timed out after {timeout}s")
        return res, [], []
    except OSError as exc:
        res = AdbResult(ok=False, returncode=-1, stdout="", stderr="", error=str(exc))
        return res, [], []

    valid_lines, enc_warnings = decode_utf8_lines_strict(proc.stdout)
    stderr = proc.stderr.decode("utf-8", errors="replace")
    ok = proc.returncode == 0
    err = None if ok else (stderr.strip() or f"exit code {proc.returncode}")
    res = AdbResult(ok=ok, returncode=proc.returncode, stdout="\n".join(valid_lines), stderr=stderr, error=err)
    return res, valid_lines, enc_warnings


def parse_devices_output(stdout: str) -> list[dict[str, str | None]]:
    """Parse `adb devices -l` stdout into normalized device records."""
    devices: list[dict[str, str | None]] = []
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        tokens = line.split()
        if len(tokens) < 2:
            continue
        serial, state = tokens[0], tokens[1]
        meta: dict[str, str] = {}
        for token in tokens[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                meta[k] = v
        devices.append({
            "serial": serial,
            "state": state,
            "model": meta.get("model"),
            "product": meta.get("product"),
            "device": meta.get("device"),
            "transport_id": meta.get("transport_id"),
        })
    return devices


def list_devices(adb_path: str | None = None) -> dict[str, Any]:
    """Return attached ADB devices."""
    res = run_adb(["devices", "-l"], adb_path=adb_path)
    if not res.ok:
        return {"ok": False, "devices": [], "error": res.error}
    return {"ok": True, "devices": parse_devices_output(res.stdout), "error": None}


def select_device(serial: str | None = None, adb_path: str | None = None) -> dict[str, Any]:
    """Resolve one online device or return an actionable error describing unauthorized/ambiguous states."""
    listed = list_devices(adb_path=adb_path)
    if not listed["ok"]:
        return {"ok": False, "device": None, "error": listed["error"]}

    devices = listed["devices"]
    if not devices:
        return {"ok": False, "device": None, "error": "No ADB devices connected. Enable USB or Wireless Debugging."}

    if serial:
        match = next((d for d in devices if d["serial"] == serial), None)
        if not match:
            return {"ok": False, "device": None, "error": f"Device serial '{serial}' not found."}
        if match["state"] != "device":
            return {"ok": False, "device": match, "error": f"Device '{serial}' state is '{match['state']}'."}
        return {"ok": True, "device": match, "error": None}

    online = [d for d in devices if d["state"] == "device"]
    if len(online) == 1:
        return {"ok": True, "device": online[0], "error": None}
    if len(online) > 1:
        serials = ", ".join(d["serial"] or "" for d in online)
        return {"ok": False, "device": None, "error": f"Multiple online devices ({serials}); specify --serial."}

    unauth = [d for d in devices if d["state"] == "unauthorized"]
    if unauth:
        return {
            "ok": False,
            "device": unauth[0],
            "error": "Device is unauthorized. Unlock phone and accept 'Allow USB debugging?'.",
        }
    states = ", ".join(f"{d['serial']}:{d['state']}" for d in devices)
    return {"ok": False, "device": None, "error": f"No online device ready ({states})."}


def parse_getprop_output(stdout: str) -> dict[str, str]:
    """Parse `adb shell getprop` output lines into key/value strings."""
    props: dict[str, str] = {}
    pattern = re.compile(r"^\[([^\]]+)\]: \[(.*)\]$")
    for line in stdout.splitlines():
        m = pattern.match(line.strip())
        if m:
            props[m.group(1)] = m.group(2)
    return props


def detect_oem_family(props: dict[str, str]) -> str:
    """Classify device OEM/ROM family from normalized system properties."""
    manufacturer = props.get("ro.product.manufacturer", "").lower()
    brand = props.get("ro.product.brand", "").lower()
    combined = f"{manufacturer} {brand}"

    if props.get("ro.miui.ui.version.name") or any(x in combined for x in ("xiaomi", "redmi", "poco")):
        return "xiaomi"
    if "samsung" in combined or props.get("ro.build.PDA"):
        return "samsung"
    if props.get("ro.build.version.opporom") or any(x in combined for x in ("oppo", "realme", "oneplus")):
        return "oppo_family"
    if props.get("ro.vivo.os.version") or any(x in combined for x in ("vivo", "iqoo")):
        return "vivo"
    if "google" in combined or "pixel" in props.get("ro.product.model", "").lower():
        return "pixel_aosp"
    return "other"


def get_device_profile(serial: str, adb_path: str | None = None) -> dict[str, Any]:
    """Fetch and normalize manufacturer, model, serialno, device_fingerprint, Android release, and OEM family."""
    res = run_adb(["shell", "getprop"], serial=serial, timeout=20, adb_path=adb_path)
    if not res.ok:
        return {"ok": False, "profile": None, "error": res.error}

    props = parse_getprop_output(res.stdout)
    sdk_raw = props.get("ro.build.version.sdk", "0")
    sdk_int = int(sdk_raw) if sdk_raw.isdigit() else 0
    profile = {
        "serial": serial,
        "serialno": props.get("ro.serialno", ""),
        "device_fingerprint": build_device_fingerprint(props),
        "manufacturer": props.get("ro.product.manufacturer", "unknown"),
        "brand": props.get("ro.product.brand", "unknown"),
        "model": props.get("ro.product.model", "unknown"),
        "android_release": props.get("ro.build.version.release", "unknown"),
        "sdk_int": sdk_int,
        "rom_display": props.get("ro.build.display.id", ""),
        "miui_version": props.get("ro.miui.ui.version.name", ""),
        "oem_family": detect_oem_family(props),
    }
    return {"ok": True, "profile": profile, "error": None}


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ADB availability and connected Android devices.")
    parser.add_argument("--check", action="store_true", help="Print JSON preflight status.")
    parser.add_argument("--serial", help="Target ADB device serial.")
    parser.add_argument("--adb-path", help="Explicit path to adb executable.")
    args = parser.parse_args()

    adb = find_adb(args.adb_path)
    payload: dict[str, Any] = {"adb_path": adb, "devices": [], "selected": None, "profile": None}
    if not adb:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    listed = list_devices(adb_path=adb)
    payload["devices"] = listed["devices"]
    selected = select_device(serial=args.serial, adb_path=adb)
    payload["selected"] = selected
    if selected["ok"] and selected["device"]:
        payload["profile"] = get_device_profile(selected["device"]["serial"], adb_path=adb)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if selected["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
