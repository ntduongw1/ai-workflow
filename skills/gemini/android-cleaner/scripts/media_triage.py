"""Opt-in media puller with Windows-safe flat staging, connected-component dHash, and portrait contact sheets."""

from __future__ import annotations

import argparse
import json
import posixpath
from collections import deque
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

from adb_client import create_session_dir, find_adb, run_adb, run_adb_lines_strict, select_device, shell_quote
from safety_policy import safe_device_path

PILLOW_SUPPORTED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
UNSUPPORTED_IMAGE_EXTENSIONS = frozenset({".heic", ".heif", ".dng", ".raw", ".cr2", ".arw"})
VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm"})
HEAVY_VIDEO_MIN_BYTES = 20 * 1024 * 1024


def compute_dhash(image: Image.Image, hash_size: int = 8) -> int:
    """Compute a 64-bit difference hash invariant to scaling and minor brightness shifts."""
    gray = ImageOps.exif_transpose(image).convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data())
    bits = 0
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return bits


def hamming_distance(a: int, b: int) -> int:
    """Return bit population difference between two integer hashes."""
    return (a ^ b).bit_count()


def group_duplicates(records: list[dict[str, Any]], max_distance: int = 5) -> list[dict[str, Any]]:
    """Group near-identical dHash items using connected-component BFS."""
    for rec in records:
        rec.setdefault("dup_group", None)
    n = len(records)
    visited = [False] * n
    group_counter = 0

    for start in range(n):
        if visited[start] or records[start].get("dhash") is None:
            continue
        component: list[int] = []
        queue: deque[int] = deque([start])
        visited[start] = True
        while queue:
            cur = queue.popleft()
            component.append(cur)
            for nxt in range(n):
                if visited[nxt] or records[nxt].get("dhash") is None:
                    continue
                if hamming_distance(records[cur]["dhash"], records[nxt]["dhash"]) <= max_distance:
                    visited[nxt] = True
                    queue.append(nxt)
        if len(component) > 1:
            group_counter += 1
            gid = f"D{group_counter:02d}"
            for idx in component:
                records[idx]["dup_group"] = gid
    return records


def triage_local_images(
    image_entries: list[dict[str, Any]],
    sheets_dir: Path,
    cols: int = 4,
    rows: int = 2,
    tile_width: int = 360,
    tile_height: int = 640,
    initial_warnings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Analyze pulled images locally and render portrait-friendly contact sheets for AI Vision review."""
    sheets_dir.mkdir(parents=True, exist_ok=True)
    warnings: list[dict[str, Any]] = list(initial_warnings or [])
    analyzed: list[dict[str, Any]] = []

    for entry in image_entries:
        local_path = Path(entry["local_path"])
        media_id = entry["id"]
        ext = local_path.suffix.lower()
        size_bytes = entry.get("size_bytes", local_path.stat().st_size if local_path.is_file() else 0)

        if size_bytes <= 0:
            warnings.append({"id": media_id, "device_path": entry["device_path"], "reason": "zero_byte_file"})
            continue
        if ext in UNSUPPORTED_IMAGE_EXTENSIONS or ext not in PILLOW_SUPPORTED_EXTENSIONS:
            warnings.append({"id": media_id, "device_path": entry["device_path"], "reason": f"unsupported_format:{ext}"})
            continue

        record: dict[str, Any] = {
            "id": media_id,
            "device_path": entry["device_path"],
            "local_path": str(local_path),
            "size_bytes": size_bytes,
            "mtime": entry.get("mtime", 0),
            "dhash": None,
            "dup_group": None,
            "sheet_file": None,
        }
        try:
            with Image.open(local_path) as img:
                record["dhash"] = compute_dhash(img)
        except Exception as exc:
            warnings.append({"id": media_id, "device_path": entry["device_path"], "reason": f"corrupt_image:{exc}"})
            continue
        analyzed.append(record)

    group_duplicates(analyzed)

    per_sheet = cols * rows
    sheet_paths: list[str] = []
    for sheet_idx in range(0, len(analyzed), per_sheet):
        batch = analyzed[sheet_idx : sheet_idx + per_sheet]
        sheet_num = (sheet_idx // per_sheet) + 1
        sheet_file = sheets_dir / f"sheet_{sheet_num:02d}.jpg"
        canvas = Image.new("RGB", (cols * tile_width, rows * tile_height), (24, 24, 24))
        draw = ImageDraw.Draw(canvas)

        for pos, item in enumerate(batch):
            r, c = divmod(pos, cols)
            x0, y0 = c * tile_width, r * tile_height
            try:
                with Image.open(item["local_path"]) as src:
                    tile = ImageOps.exif_transpose(src).convert("RGB")
                    tile.thumbnail((tile_width - 8, tile_height - 32), Image.Resampling.LANCZOS)
                    ox = x0 + (tile_width - tile.width) // 2
                    oy = y0 + 26 + ((tile_height - 26 - tile.height) // 2)
                    canvas.paste(tile, (ox, oy))
            except Exception as exc:
                warnings.append({"id": item["id"], "device_path": item["device_path"], "reason": f"render_failed:{exc}"})

            tags = [f"#{item['id']}", f"{max(1, item['size_bytes'] // 1024)}KB"]
            if item["dup_group"]:
                tags.append(item["dup_group"])
            badge = " ".join(tags)
            draw.rectangle([x0 + 4, y0 + 4, x0 + 4 + min(tile_width - 8, len(badge) * 7 + 12), y0 + 24], fill=(0, 0, 0))
            draw.text((x0 + 9, y0 + 8), badge, fill=(255, 230, 80))
            item["sheet_file"] = str(sheet_file)

        canvas.save(sheet_file, format="JPEG", quality=85)
        sheet_paths.append(str(sheet_file))

    manifest_items = [
        {k: v for k, v in item.items() if k != "dhash"} | {"dhash": hex(item["dhash"]) if item["dhash"] is not None else None}
        for item in analyzed
    ]
    return {
        "items": manifest_items,
        "sheet_files": sheet_paths,
        "warnings": warnings,
        "summary": {
            "total_images": len(analyzed),
            "duplicate_candidates": sum(1 for x in analyzed if x["dup_group"]),
            "skipped_warnings": len(warnings),
        },
    }


def _collect_device_media(
    serial: str,
    target_dirs: list[str],
    max_files: int,
    max_mb: int,
    adb_path: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """List image candidates and heavy videos under user-opted /sdcard subdirectories using strict UTF-8."""
    images: list[dict[str, Any]] = []
    large_videos: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    max_bytes = max_mb * 1024 * 1024
    pulled_bytes = 0

    for rel_dir in target_dirs:
        clean_dir = rel_dir.strip().strip("/")
        if not clean_dir or ".." in clean_dir:
            warnings.append({"device_path": rel_dir, "reason": "invalid_target_dir"})
            continue
        dev_dir = f"/sdcard/{clean_dir}/"
        q_dir = shell_quote(dev_dir)
        cmd = (
            f"if [ ! -d {q_dir} ] || [ ! -r {q_dir} ]; then echo '__DIR_MISSING__'; "
            f"else find {q_dir} -maxdepth 3 -type f -exec stat -c '%s\t%Y\t%n' {{}} + 2>/dev/null; fi"
        )
        res, valid_lines, enc_warnings = run_adb_lines_strict(["shell", cmd], serial=serial, timeout=30, adb_path=adb_path)
        for ew in enc_warnings:
            warnings.append({"device_path": dev_dir, "reason": ew})
        if "__DIR_MISSING__" in valid_lines or (not res.ok and not valid_lines):
            warnings.append({"device_path": dev_dir, "reason": "dir_not_found_or_unreadable"})
            continue

        for line in valid_lines:
            parts = line.split("\t", 2)
            if len(parts) != 3:
                continue
            try:
                size_b = int(parts[0])
                mtime = int(parts[1])
            except ValueError:
                continue
            dev_path = parts[2]
            if not safe_device_path(dev_path):
                continue

            ext = posixpath.splitext(dev_path)[1].lower()
            if ext in UNSUPPORTED_IMAGE_EXTENSIONS:
                warnings.append({"device_path": dev_path, "reason": f"unsupported_format:{ext}"})
            elif ext in PILLOW_SUPPORTED_EXTENSIONS:
                if size_b <= 0:
                    warnings.append({"device_path": dev_path, "reason": "zero_byte_file"})
                elif len(images) < max_files and (pulled_bytes + size_b) <= max_bytes:
                    images.append({"device_path": dev_path, "size_bytes": size_b, "mtime": mtime})
                    pulled_bytes += size_b
            elif ext in VIDEO_EXTENSIONS and size_b >= HEAVY_VIDEO_MIN_BYTES:
                large_videos.append({"device_path": dev_path, "size_bytes": size_b, "mtime": mtime})

    large_videos.sort(key=lambda x: x["size_bytes"], reverse=True)
    return images, large_videos[:100], warnings


def run_media_triage(
    session_dir: Path | None = None,
    serial: str | None = None,
    dirs: list[str] | None = None,
    max_files: int = 80,
    max_mb: int = 120,
    tile_width: int = 360,
    tile_height: int = 640,
    local_dir: Path | None = None,
    adb_path: str | None = None,
) -> dict[str, Any]:
    """Pull explicitly opted-in media dirs into flat Windows-safe staging and build portrait contact sheets."""
    if local_dir is None and not dirs:
        return {
            "ok": False,
            "manifest_path": None,
            "error": "Explicit --dirs opt-in is required before pulling device media (e.g. --dirs Screenshots).",
        }

    out_dir = session_dir or create_session_dir()
    staging_dir = out_dir / "staging"
    sheets_dir = out_dir / "contact_sheets"
    staging_dir.mkdir(parents=True, exist_ok=True)

    large_videos: list[dict[str, Any]] = []
    initial_warnings: list[dict[str, Any]] = []
    pulled_entries: list[dict[str, Any]] = []

    if local_dir is not None:
        for idx, path in enumerate(sorted(local_dir.rglob("*")), start=1):
            if not path.is_file():
                continue
            stat_res = path.stat()
            pulled_entries.append({
                "id": f"M{idx:03d}",
                "device_path": f"/sdcard/LocalTest/{path.name}",
                "local_path": str(path),
                "size_bytes": stat_res.st_size,
                "mtime": int(stat_res.st_mtime),
            })
    else:
        resolved_adb = find_adb(adb_path)
        sel = select_device(serial=serial, adb_path=resolved_adb)
        if not sel["ok"] or not sel["device"]:
            return {"ok": False, "manifest_path": None, "error": sel["error"]}
        dev_serial = sel["device"]["serial"]
        assert dev_serial is not None

        candidates, large_videos, initial_warnings = _collect_device_media(
            dev_serial,
            dirs or [],
            max_files,
            max_mb,
            resolved_adb,
        )
        for idx, item in enumerate(candidates, start=1):
            media_id = f"M{idx:03d}"
            ext = posixpath.splitext(item["device_path"])[1].lower()
            if ext not in PILLOW_SUPPORTED_EXTENSIONS:
                ext = ".jpg"
            dest = staging_dir / f"{media_id}{ext}"
            pull_res = run_adb(["pull", item["device_path"], str(dest)], serial=dev_serial, timeout=30, adb_path=resolved_adb)
            if pull_res.ok and dest.is_file():
                pulled_entries.append({
                    "id": media_id,
                    "device_path": item["device_path"],
                    "local_path": str(dest),
                    "size_bytes": item["size_bytes"],
                    "mtime": item["mtime"],
                })
            else:
                initial_warnings.append({
                    "id": media_id,
                    "device_path": item["device_path"],
                    "reason": f"pull_failed:{pull_res.error}",
                })

    triage = triage_local_images(
        pulled_entries,
        sheets_dir=sheets_dir,
        tile_width=tile_width,
        tile_height=tile_height,
        initial_warnings=initial_warnings,
    )
    triage["large_videos"] = large_videos
    triage["session_dir"] = str(out_dir)

    manifest_path = out_dir / "triage_manifest.json"
    manifest_path.write_text(json.dumps(triage, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "manifest_path": str(manifest_path),
        "sheet_files": triage["sheet_files"],
        "summary": triage["summary"],
        "warnings": triage["warnings"],
        "error": None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Pull opted-in media candidates and build portrait AI Vision contact sheets.")
    parser.add_argument("--session-dir", help="Target session directory.")
    parser.add_argument("--serial", help="Target ADB device serial.")
    parser.add_argument("--adb-path", help="Explicit path to adb executable.")
    parser.add_argument("--dirs", help="Comma-separated opted-in /sdcard subdirectories (e.g. Screenshots,Download).")
    parser.add_argument("--max-files", type=int, default=80, help="Maximum images to pull.")
    parser.add_argument("--max-mb", type=int, default=120, help="Maximum total MB to pull.")
    args = parser.parse_args()

    dirs = [d.strip() for d in args.dirs.split(",") if d.strip()] if args.dirs else None
    sdir = Path(args.session_dir) if args.session_dir else None
    res = run_media_triage(
        session_dir=sdir,
        serial=args.serial,
        dirs=dirs,
        max_files=args.max_files,
        max_mb=args.max_mb,
        adb_path=args.adb_path,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
