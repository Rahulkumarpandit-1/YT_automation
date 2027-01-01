"""Honest YouTube Studio CSV importer.

Imports Studio-only metrics (e.g. `Stayed to watch %`, `Impressions`, `CTR`) into
`video_performance` / `hook_telemetry` strictly tagged `viewed_vs_swiped_away_source = 'actual_studio'`.
Never fabricates missing values and never downgrades existing `actual_studio` rows to NULL/proxy!
"""

from __future__ import annotations

import csv
import io
import sqlite3
from pathlib import Path
from typing import Any


def _parse_pct(raw: str | None) -> float | None:
    if raw is None:
        return None
    s = raw.strip().replace("%", "").replace(",", "")
    if not s or s in ("--", "N/A", "null"):
        return None
    val = float(s)
    # Normalize 0..100 percentages to 0..1 ratio only when > 1.0
    if val > 1.0:
        val = val / 100.0
    if val < 0.0 or val > 1.0:
        return None
    return round(val, 4)


def _parse_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    s = raw.strip().replace(",", "")
    if not s or s in ("--", "N/A", "null"):
        return None
    return int(round(float(s)))


def _col(row: dict[str, str], *candidates: str) -> str | None:
    lower_map = {k.strip().lower(): v for k, v in row.items() if k is not None}
    for cand in candidates:
        cl = cand.lower()
        if cl in lower_map:
            return lower_map[cl]
    # Substring fallback
    for k, v in lower_map.items():
        for cand in candidates:
            if cand.lower() in k:
                return v
    return None


def import_studio_csv(csv_path: Path | str, db_path: Path | str) -> dict[str, Any]:
    """Import real YouTube Studio exported rows into `creatoros.db` with `actual_studio` provenance."""
    p = Path(csv_path)
    text = p.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))

    conn = sqlite3.connect(str(db_path))
    updated = 0
    skipped = 0
    rows_seen = 0
    try:
        vp_cols = {r[1] for r in conn.execute("PRAGMA table_info(video_performance)").fetchall()}
        ht_cols = {r[1] for r in conn.execute("PRAGMA table_info(hook_telemetry)").fetchall()}

        for row in reader:
            rows_seen += 1
            vid = (_col(row, "Content", "Video ID", "youtube_video_id") or "").strip()
            if not vid or vid.lower() == "total":
                skipped += 1
                continue

            stayed = _parse_pct(_col(row, "Viewed (vs. swiped away)", "Stayed to watch", "viewed_vs_swiped_away_rate"))
            impr = _parse_int(_col(row, "Impressions", "video_thumbnail_impressions"))
            ctr = _parse_pct(_col(row, "Impressions click-through rate", "CTR"))

            if stayed is None and impr is None and ctr is None:
                skipped += 1
                continue

            did_update = False
            if "viewed_vs_swiped_away_rate" in vp_cols and stayed is not None:
                cur = conn.execute(
                    """UPDATE video_performance
                       SET viewed_vs_swiped_away_rate = ?,
                           viewed_vs_swiped_away_source = 'actual_studio'
                       WHERE youtube_video_id = ?""",
                    (stayed, vid),
                )
                if cur.rowcount > 0:
                    did_update = True
            if "impressions" in vp_cols and impr is not None:
                conn.execute("UPDATE video_performance SET impressions = ? WHERE youtube_video_id = ?", (impr, vid))
            if "ctr" in vp_cols and ctr is not None:
                conn.execute("UPDATE video_performance SET ctr = ? WHERE youtube_video_id = ?", (ctr, vid))
            if "viewed_vs_swiped_away_rate" in ht_cols and stayed is not None:
                cur = conn.execute(
                    """UPDATE hook_telemetry
                       SET viewed_vs_swiped_away_rate = ?,
                           viewed_vs_swiped_away_source = 'actual_studio'
                       WHERE youtube_video_id = ?""",
                    (stayed, vid),
                )
                if cur.rowcount > 0:
                    did_update = True

            if did_update:
                updated += 1
            else:
                skipped += 1
        conn.commit()
    finally:
        conn.close()

    return {"rows_seen": rows_seen, "updated": updated, "skipped": skipped, "provenance": "actual_studio"}
