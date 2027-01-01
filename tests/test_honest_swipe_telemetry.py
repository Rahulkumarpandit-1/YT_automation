"""Tests for Fix 1: Honest Analytics Telemetry (swipe-rate provenance)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

from creatoros.analytics import YouTubeAnalyticsSync
from creatoros.config import Settings
from creatoros.db import JobStore, PublishStore
from creatoros.models import (
    HookTelemetryRecord,
    PublishedVideoRecord,
    PublishStatus,
    VideoPerformanceRecord,
)


def _setup_stores(tmp_path: Path) -> tuple[JobStore, PublishStore, Path]:
    db_path = tmp_path / "creatoros.db"
    job_store = JobStore(db_path)
    pub_store = PublishStore(db_path)
    return job_store, pub_store, db_path


def test_actual_studio_rate_is_preserved_against_proxy_sync(tmp_path: Path) -> None:
    job_store, pub_store, _ = _setup_stores(tmp_path)

    # Genuine Studio value stored on performance and hook_telemetry (including 100.0!)
    pub_store.upsert_performance(
        VideoPerformanceRecord(
            youtube_video_id="vid-studio-100",
            job_id="job-100",
            views=500,
            viewed_vs_swiped_away_rate=100.0,
            viewed_vs_swiped_away_source="actual_studio",
        )
    )
    job_store.upsert_hook_telemetry(
        HookTelemetryRecord(
            job_id="job-100",
            topic="Genuine 100% Studio test",
            viewed_vs_swiped_away_rate=100.0,
            viewed_vs_swiped_away_source="actual_studio",
        )
    )

    # A subsequent proxy-only sync must NOT erase or relabel the genuine Studio value
    pub_store.upsert_performance(
        VideoPerformanceRecord(
            youtube_video_id="vid-studio-100",
            job_id="job-100",
            views=650,
            viewed_vs_swiped_away_rate=None,
            viewed_vs_swiped_away_proxy=54.3,
            viewed_vs_swiped_away_source="proxy_retention_5pct",
        )
    )
    job_store.update_hook_swipe_rate(
        "job-100",
        None,
        proxy_rate=54.3,
        source="proxy_retention_5pct",
    )

    perfs = pub_store.list_performance()
    assert len(perfs) == 1
    assert perfs[0].views == 650
    assert perfs[0].viewed_vs_swiped_away_rate == 100.0
    assert perfs[0].viewed_vs_swiped_away_proxy == 54.3
    assert perfs[0].viewed_vs_swiped_away_source == "actual_studio"

    hooks = job_store.list_hook_telemetry()
    assert len(hooks) == 1
    assert hooks[0].viewed_vs_swiped_away_rate == 100.0
    assert hooks[0].viewed_vs_swiped_away_proxy == 54.3
    assert hooks[0].viewed_vs_swiped_away_source == "actual_studio"


def test_update_hook_swipe_rate_backward_compat(tmp_path: Path) -> None:
    job_store, _, _ = _setup_stores(tmp_path)
    job_store.upsert_hook_telemetry(
        HookTelemetryRecord(job_id="job-legacy", topic="Legacy caller test")
    )
    # Existing two-arg signature must continue to work as actual Studio data
    job_store.update_hook_swipe_rate("job-legacy", 68.4)
    rec = job_store.list_hook_telemetry()[0]
    assert rec.viewed_vs_swiped_away_rate == 68.4
    assert rec.viewed_vs_swiped_away_source == "actual_studio"


def test_unavailable_rate_stays_none(tmp_path: Path) -> None:
    job_store, pub_store, _ = _setup_stores(tmp_path)
    pub_store.upsert_performance(
        VideoPerformanceRecord(youtube_video_id="vid-empty", job_id="job-empty", views=10)
    )
    job_store.upsert_hook_telemetry(
        HookTelemetryRecord(job_id="job-empty", topic="No telemetry yet")
    )
    p = pub_store.list_performance()[0]
    h = job_store.list_hook_telemetry()[0]
    assert p.viewed_vs_swiped_away_rate is None
    assert p.viewed_vs_swiped_away_proxy is None
    assert p.viewed_vs_swiped_away_source == "unavailable"
    assert h.viewed_vs_swiped_away_rate is None
    assert h.viewed_vs_swiped_away_proxy is None
    assert h.viewed_vs_swiped_away_source == "unavailable"


def test_analytics_sync_never_masquerades_proxy_as_studio(tmp_path: Path) -> None:
    job_store, pub_store, db_path = _setup_stores(tmp_path)
    # Register 3 published videos: curve (>1.0 replay), AVP-only, and neither
    for vid, job_id in [
        ("vid-curve", "job-curve"),
        ("vid-avp", "job-avp"),
        ("vid-none", "job-none"),
    ]:
        pub_store.save_published_video(
            PublishedVideoRecord(
                youtube_video_id=vid,
                job_id=job_id,
                title=f"Title {vid}",
                privacy_status=PublishStatus.PUBLIC,
            )
        )
        job_store.upsert_hook_telemetry(HookTelemetryRecord(job_id=job_id, topic=vid))

    fake_analytics = MagicMock()

    def _query_side_effect(**kwargs):
        filt = kwargs.get("filters") or ""
        dims = kwargs.get("dimensions") or ""
        if dims == "elapsedVideoTimeRatio":
            if filt == "video==vid-curve":
                return MagicMock(execute=lambda: {"rows": [[0.01, 1.25, 0.5], [0.05, 1.18, 0.5]]})
            return MagicMock(execute=lambda: {"rows": []})
        if filt == "video==vid-curve":
            return MagicMock(execute=lambda: {"rows": [[1000, 10.0, 22.0, 75.0, 5]]})
        if filt == "video==vid-avp":
            return MagicMock(execute=lambda: {"rows": [[200, 3.0, 12.0, 42.3, 1]]})
        if filt == "video==vid-none":
            return MagicMock(execute=lambda: {"rows": [[0, 0.0, 0.0, 0.0, 0]]})
        return MagicMock(execute=lambda: {"rows": []})

    fake_analytics.reports.return_value.query.side_effect = _query_side_effect

    fake_reporting = MagicMock()
    fake_reporting.jobs.return_value.list.return_value.execute.return_value = {"jobs": []}

    settings = Settings(db_path=db_path)
    svc = YouTubeAnalyticsSync(
        settings,
        analytics_service=fake_analytics,
        reporting_service=fake_reporting,
        youtube_service=None,
    )
    res = svc.sync_full()
    synced = res["records"]
    merged = res["snapshot"]["videos"]

    assert len(synced) == 3
    by_vid = {p.youtube_video_id: p for p in pub_store.list_performance()}
    assert by_vid["vid-curve"].viewed_vs_swiped_away_rate is None
    assert by_vid["vid-curve"].viewed_vs_swiped_away_proxy == 100.0
    assert by_vid["vid-curve"].viewed_vs_swiped_away_source == "proxy_retention_5pct"

    assert by_vid["vid-avp"].viewed_vs_swiped_away_rate is None
    assert by_vid["vid-avp"].viewed_vs_swiped_away_proxy == 42.3
    assert by_vid["vid-avp"].viewed_vs_swiped_away_source == "proxy_avp"

    assert by_vid["vid-none"].viewed_vs_swiped_away_rate is None
    assert by_vid["vid-none"].viewed_vs_swiped_away_proxy is None
    assert by_vid["vid-none"].viewed_vs_swiped_away_source == "unavailable"

    hooks_by_job = {h.job_id: h for h in job_store.list_hook_telemetry()}
    assert hooks_by_job["job-curve"].viewed_vs_swiped_away_rate is None
    assert hooks_by_job["job-curve"].viewed_vs_swiped_away_proxy == 100.0
    assert hooks_by_job["job-curve"].viewed_vs_swiped_away_source == "proxy_retention_5pct"

    assert hooks_by_job["job-avp"].viewed_vs_swiped_away_rate is None
    assert hooks_by_job["job-avp"].viewed_vs_swiped_away_proxy == 42.3
    assert hooks_by_job["job-avp"].viewed_vs_swiped_away_source == "proxy_avp"

    assert hooks_by_job["job-none"].viewed_vs_swiped_away_rate is None
    assert hooks_by_job["job-none"].viewed_vs_swiped_away_proxy is None
    assert hooks_by_job["job-none"].viewed_vs_swiped_away_source == "unavailable"

    # Merged API payload also exposes honest fields
    merged_by_vid = {m["youtube_video_id"]: m for m in merged}
    assert merged_by_vid["vid-curve"]["viewed_vs_swiped_away_rate"] is None
    assert merged_by_vid["vid-curve"]["viewed_vs_swiped_away_proxy"] == 100.0
    assert merged_by_vid["vid-curve"]["viewed_vs_swiped_away_source"] == "proxy_retention_5pct"


def test_historical_schema_upgrade_without_losing_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE video_performance (
            youtube_video_id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            watch_time_minutes REAL NOT NULL DEFAULT 0.0,
            average_view_duration_sec REAL NOT NULL DEFAULT 0.0,
            average_view_percentage REAL NOT NULL DEFAULT 0.0,
            subscribers_gained INTEGER NOT NULL DEFAULT 0,
            impressions INTEGER,
            impressions_ctr REAL,
            weakest_beat_id TEXT,
            retention_curve_json TEXT NOT NULL DEFAULT '[]',
            synced_at TEXT NOT NULL,
            viewed_vs_swiped_away_rate REAL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE hook_telemetry (
            job_id TEXT PRIMARY KEY,
            topic TEXT NOT NULL DEFAULT '',
            genre TEXT NOT NULL DEFAULT 'auto',
            length_sec REAL NOT NULL DEFAULT 0.0,
            chosen_opener TEXT NOT NULL DEFAULT '',
            hook_candidates_json TEXT NOT NULL DEFAULT '[]',
            viewed_vs_swiped_away_rate REAL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO video_performance VALUES (
            'old-vid', 'old-job', 1234, 20.5, 18.0, 55.0, 3, NULL, NULL, NULL, ?, '2026-12-01T00:00:00+00:00', 100.0
        )
        """,
        (json.dumps([{"elapsed_ratio": 0.05, "audience_watch_ratio": 1.05}]),),
    )
    conn.commit()
    conn.close()

    # Initializing stores should migrate schema non-destructively
    JobStore(db_path)
    pub_store = PublishStore(db_path)
    rows = pub_store.list_performance()
    assert len(rows) == 1
    assert rows[0].views == 1234
    # Schema migration itself does NOT erase historical values based on == 100.0
    assert rows[0].viewed_vs_swiped_away_rate == 100.0
    assert rows[0].viewed_vs_swiped_away_proxy is None
    assert rows[0].viewed_vs_swiped_away_source == "unavailable"
