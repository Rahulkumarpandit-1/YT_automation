"""Phase 2: Unified Analytics Intelligence & Matched-Age Cohort Tracking (`24h / 72h / 7d`).

Combines:
- Real YouTube Data API v3 / Analytics API v2 metrics (`views`, `AVD`, `APV`, `likes`, `comments`, `shares`, `subs_gained`)
- Real YouTube Studio CSV metrics (`viewed_vs_swiped_away_rate`, `engaged_views`, `impressions`, `ctr`)
  strictly tagged `source = 'actual_studio'` (never fabricated or substituted with proxies!)

Adds an additive `video_metric_snapshots` table (zero destructive migrations!) so videos
are ALWAYS compared fairly at the same age checkpoint (`24h`, `72h`, `7d`).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CHECKPOINTS = ("24h", "72h", "7d", "latest")


def ensure_analytics_intelligence_schema(db_path: Path | str) -> None:
    """Create additive `video_metric_snapshots` table if missing."""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS video_metric_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                youtube_video_id TEXT NOT NULL,
                title TEXT,
                checkpoint_label TEXT NOT NULL,
                age_hours REAL,
                duration_sec REAL,
                views INTEGER,
                engaged_views INTEGER,
                avg_view_duration_sec REAL,
                avg_view_pct REAL,
                viewed_vs_swiped_away_rate REAL,
                likes INTEGER,
                comments INTEGER,
                shares INTEGER,
                subscribers_gained INTEGER,
                impressions INTEGER,
                ctr REAL,
                retention_curve_json TEXT,
                data_source TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                UNIQUE(youtube_video_id, checkpoint_label, data_source)
            )"""
        )
        conn.commit()
    finally:
        conn.close()


def classify_checkpoint(age_hours: float | None) -> str:
    """Map video age in hours to a fair matched-age cohort bucket."""
    if age_hours is None:
        return "latest"
    if 18.0 <= age_hours <= 36.0:
        return "24h"
    if 54.0 <= age_hours <= 96.0:
        return "72h"
    if 144.0 <= age_hours <= 216.0:
        return "7d"
    return "latest"


def compute_normalized_metrics(row: dict[str, Any]) -> dict[str, Any]:
    """Compute fair per-1K rates WITHOUT inventing missing Studio values."""
    views = row.get("views")
    denom = float(views) if (views is not None and views > 0) else None
    engaged = row.get("engaged_views")

    def _per_1k(val: Any) -> float | None:
        if val is None or denom is None:
            return None
        return round(float(val) / denom * 1000.0, 2)

    def _pct(val: Any) -> float | None:
        if val is None or denom is None:
            return None
        return round(float(val) / denom * 100.0, 3)

    return {
        "like_rate_pct": _pct(row.get("likes")),
        "likes_per_1k": _per_1k(row.get("likes")),
        "comments_per_1k": _per_1k(row.get("comments")),
        "shares_per_1k": _per_1k(row.get("shares")),
        "subs_per_1k": _per_1k(row.get("subscribers_gained")),
        "engaged_view_ratio": round(float(engaged) / denom, 3) if (engaged is not None and denom is not None) else None,
    }


def record_snapshot(
    db_path: Path | str,
    *,
    youtube_video_id: str,
    checkpoint_label: str,
    data_source: str,
    title: str | None = None,
    age_hours: float | None = None,
    duration_sec: float | None = None,
    views: int | None = None,
    engaged_views: int | None = None,
    avg_view_duration_sec: float | None = None,
    avg_view_pct: float | None = None,
    viewed_vs_swiped_away_rate: float | None = None,
    likes: int | None = None,
    comments: int | None = None,
    shares: int | None = None,
    subscribers_gained: int | None = None,
    impressions: int | None = None,
    ctr: float | None = None,
    retention_curve: list[Any] | None = None,
    captured_at: str | None = None,
) -> None:
    """Upsert a provenance-tagged metric snapshot without overwriting Studio-only data with NULL."""
    if data_source not in ("api_v3", "analytics_v2", "actual_studio", "api_combined"):
        raise ValueError(f"Unsupported data_source provenance: {data_source}")
    ensure_analytics_intelligence_schema(db_path)
    ts = captured_at or datetime.now(timezone.utc).isoformat()
    rc_json = json.dumps(retention_curve) if retention_curve is not None else None

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """INSERT INTO video_metric_snapshots (
                youtube_video_id, title, checkpoint_label, age_hours, duration_sec,
                views, engaged_views, avg_view_duration_sec, avg_view_pct,
                viewed_vs_swiped_away_rate, likes, comments, shares,
                subscribers_gained, impressions, ctr, retention_curve_json,
                data_source, captured_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(youtube_video_id, checkpoint_label, data_source) DO UPDATE SET
                title = COALESCE(excluded.title, video_metric_snapshots.title),
                age_hours = COALESCE(excluded.age_hours, video_metric_snapshots.age_hours),
                duration_sec = COALESCE(excluded.duration_sec, video_metric_snapshots.duration_sec),
                views = COALESCE(excluded.views, video_metric_snapshots.views),
                engaged_views = COALESCE(excluded.engaged_views, video_metric_snapshots.engaged_views),
                avg_view_duration_sec = COALESCE(excluded.avg_view_duration_sec, video_metric_snapshots.avg_view_duration_sec),
                avg_view_pct = COALESCE(excluded.avg_view_pct, video_metric_snapshots.avg_view_pct),
                viewed_vs_swiped_away_rate = COALESCE(excluded.viewed_vs_swiped_away_rate, video_metric_snapshots.viewed_vs_swiped_away_rate),
                likes = COALESCE(excluded.likes, video_metric_snapshots.likes),
                comments = COALESCE(excluded.comments, video_metric_snapshots.comments),
                shares = COALESCE(excluded.shares, video_metric_snapshots.shares),
                subscribers_gained = COALESCE(excluded.subscribers_gained, video_metric_snapshots.subscribers_gained),
                impressions = COALESCE(excluded.impressions, video_metric_snapshots.impressions),
                ctr = COALESCE(excluded.ctr, video_metric_snapshots.ctr),
                retention_curve_json = COALESCE(excluded.retention_curve_json, video_metric_snapshots.retention_curve_json),
                captured_at = excluded.captured_at""",
            (
                youtube_video_id, title, checkpoint_label, age_hours, duration_sec,
                views, engaged_views, avg_view_duration_sec, avg_view_pct,
                viewed_vs_swiped_away_rate, likes, comments, shares,
                subscribers_gained, impressions, ctr, rc_json,
                data_source, ts,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def compare_at_matched_age(db_path: Path | str, checkpoint_label: str) -> list[dict[str, Any]]:
    """Return merged API + Studio records strictly within the same age checkpoint."""
    ensure_analytics_intelligence_schema(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """SELECT * FROM video_metric_snapshots
               WHERE checkpoint_label = ?
               ORDER BY youtube_video_id, CASE data_source WHEN 'actual_studio' THEN 2 ELSE 1 END""",
            (checkpoint_label,),
        ).fetchall()
    finally:
        conn.close()

    merged: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = dict(r)
        vid = d["youtube_video_id"]
        entry = merged.setdefault(vid, {"youtube_video_id": vid, "checkpoint_label": checkpoint_label, "sources": []})
        if d["data_source"] not in entry["sources"]:
            entry["sources"].append(d["data_source"])
        for col in (
            "title", "age_hours", "duration_sec", "views", "engaged_views",
            "avg_view_duration_sec", "avg_view_pct", "viewed_vs_swiped_away_rate",
            "likes", "comments", "shares", "subscribers_gained", "impressions", "ctr",
        ):
            val = d.get(col)
            # Studio overrides API only when non-null
            if val is not None and (col not in entry or entry[col] is None or d["data_source"] == "actual_studio"):
                entry[col] = val

    out: list[dict[str, Any]] = []
    for entry in merged.values():
        entry["normalized"] = compute_normalized_metrics(entry)
        entry["diagnosis"] = diagnose_video_metrics(entry)
        out.append(entry)
    out.sort(key=lambda x: int(x.get("views") or 0), reverse=True)
    return out


def diagnose_video_metrics(entry: dict[str, Any]) -> dict[str, Any]:
    """Produce honest, uncertainty-aware diagnostics across Opening / Watch / Share / Convert."""
    norm = entry.get("normalized") or compute_normalized_metrics(entry)
    missing_studio: list[str] = []
    for field in ("viewed_vs_swiped_away_rate", "engaged_views", "shares"):
        if entry.get(field) is None:
            missing_studio.append(field)

    notes: list[str] = []
    stayed = entry.get("viewed_vs_swiped_away_rate")
    apv = entry.get("avg_view_pct")
    if stayed is not None:
        if stayed >= 0.78:
            notes.append(f"strong_opening ({stayed*100:.1f}% stayed)")
        elif stayed < 0.65:
            notes.append(f"weak_opening ({stayed*100:.1f}% stayed — sharpen 0-2s visual hook)")
    if apv is not None:
        if apv >= 85.0:
            notes.append(f"strong_watch_retention ({apv:.1f}% APV)")
        elif apv < 60.0:
            notes.append(f"mid_video_dropoff ({apv:.1f}% APV — check 3-12s escalation)")
    if norm["likes_per_1k"] is not None and norm["likes_per_1k"] < 5.0 and (entry.get("views") or 0) >= 1000:
        notes.append(f"low_like_density ({norm['likes_per_1k']}/1K views)")
    if norm["shares_per_1k"] is not None and norm["shares_per_1k"] >= 4.0:
        notes.append(f"high_shareability ({norm['shares_per_1k']}/1K views)")
    if norm["subs_per_1k"] is not None and norm["subs_per_1k"] >= 1.5:
        notes.append(f"strong_sub_conversion ({norm['subs_per_1k']}/1K views)")

    return {
        "data_completeness": "complete" if not missing_studio else "partial_api_only",
        "missing_studio_fields": missing_studio,
        "signals": notes,
    }
