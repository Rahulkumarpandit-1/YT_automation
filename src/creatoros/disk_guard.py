"""Safe disk-space guardrail & intermediate cleanup scanner for CreatorOS.

Dry-run by default! NEVER deletes final MP4s, thumbnails, scripts, timings, or QA reports.
Only flags strictly regenerable intermediate build artifacts (`audio_mix_raw.wav`,
`narration_warm48.wav`, `verify_tmp/`, `forensic_events/`, etc.).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

SAFE_INTERMEDIATE_FILES = frozenset({
    "audio_mix_raw.wav",
    "narration_warm48.wav",
})
SAFE_INTERMEDIATE_DIRS = frozenset({
    "verify_tmp",
})
PROTECTED_FILES = frozenset({
    "final_video.mp4",
    "thumbnail.png",
    "thumbnail.jpg",
    "script.json",
    "timings.json",
    "qa_report.json",
    "job_meta.json",
    "multi_agent_audit.json",
})


def inspect_disk_space(paths: tuple[str, ...] = ("C:\\", "D:\\")) -> dict[str, dict[str, float]]:
    """Return total/used/free GB for each available drive path."""
    out: dict[str, dict[str, float]] = {}
    for p in paths:
        if not Path(p).exists():
            continue
        usage = shutil.disk_usage(p)
        out[p] = {
            "total_gb": round(usage.total / (1024 ** 3), 2),
            "used_gb": round(usage.used / (1024 ** 3), 2),
            "free_gb": round(usage.free / (1024 ** 3), 2),
        }
    return out


def find_safe_intermediates(output_root: Path | str) -> list[dict[str, Any]]:
    """Scan episode dirs under `output_root` for strictly regenerable temp artifacts."""
    root = Path(output_root)
    if not root.exists():
        return []
    found: list[dict[str, Any]] = []
    for ep in sorted(p for p in root.iterdir() if p.is_dir()):
        for item in ep.iterdir():
            if item.name in PROTECTED_FILES:
                continue
            if item.is_file() and item.name in SAFE_INTERMEDIATE_FILES:
                found.append({"path": str(item), "kind": "file", "bytes": item.stat().st_size})
            elif item.is_dir() and item.name in SAFE_INTERMEDIATE_DIRS:
                sz = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
                found.append({"path": str(item), "kind": "dir", "bytes": sz})
    return found


def prune_safe_intermediates(output_root: Path | str, *, apply: bool = False) -> dict[str, Any]:
    """Dry-run report unless `apply=True`. Never removes protected deliverables."""
    items = find_safe_intermediates(output_root)
    total_bytes = sum(x["bytes"] for x in items)
    removed = 0
    if apply:
        for x in items:
            p = Path(x["path"])
            if p.name in PROTECTED_FILES:
                continue
            if x["kind"] == "file" and p.is_file():
                p.unlink()
                removed += 1
            elif x["kind"] == "dir" and p.is_dir():
                shutil.rmtree(p)
                removed += 1
    return {
        "apply": apply,
        "candidates": len(items),
        "removed": removed,
        "reclaimable_mb": round(total_bytes / (1024 ** 2), 2),
        "items": items,
    }
