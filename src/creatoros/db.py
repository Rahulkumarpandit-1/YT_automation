"""SQLite state-machine persistence for CreatorOS video jobs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from creatoros.models import (
    AspectRatio,
    AutomationCycle,
    ChannelRecord,
    ChannelVideoRecord,
    HookCandidate,
    HookTelemetryRecord,
    JobRecord,
    JobStatus,
    PatternRule,
    PublishedVideoRecord,
    PublishQueueItem,
    PublishStatus,
    RetentionPoint,
    ScheduleRunRecord,
    SchedulerSettings,
    TopicIdea,
    TopicStatus,
    VideoPerformanceRecord,
)


class JobStore:
    """Thread-safe lightweight SQLite store tracking idempotent pipeline jobs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    aspect_ratio TEXT NOT NULL,
                    status TEXT NOT NULL,
                    work_dir TEXT NOT NULL,
                    output_video_path TEXT,
                    error_message TEXT,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS channels (
                    channel_id TEXT PRIMARY KEY,
                    handle_or_url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    uploads_playlist_id TEXT NOT NULL DEFAULT '',
                    subscriber_count INTEGER,
                    median_views REAL,
                    last_synced_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS channel_videos (
                    video_id TEXT PRIMARY KEY,
                    channel_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL,
                    duration_sec INTEGER,
                    view_count INTEGER,
                    like_count INTEGER,
                    comment_count INTEGER,
                    outlier_score REAL,
                    hook_snippet TEXT NOT NULL DEFAULT '',
                    thumbnail_url TEXT NOT NULL DEFAULT '',
                    fetched_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS playbook_patterns (
                    pattern_id TEXT PRIMARY KEY,
                    niche TEXT NOT NULL,
                    pattern_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    guidance TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 0.75,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS topic_backlog (
                    topic_id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    angle TEXT NOT NULL,
                    hook_concept TEXT NOT NULL,
                    source_channel_title TEXT NOT NULL DEFAULT '',
                    score REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL,
                    job_id TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS published_videos (
                    youtube_video_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    privacy_status TEXT NOT NULL,
                    thumbnail_applied INTEGER NOT NULL DEFAULT 0,
                    scheduled_publish_at TEXT,
                    uploaded_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS video_performance (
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
                    synced_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scheduler_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    enabled INTEGER NOT NULL DEFAULT 0,
                    daily_hour_utc INTEGER NOT NULL DEFAULT 6,
                    auto_upload_private INTEGER NOT NULL DEFAULT 0,
                    aspect_ratio TEXT NOT NULL DEFAULT '9:16',
                    niche TEXT NOT NULL,
                    config_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            cols = {r[1] for r in conn.execute("PRAGMA table_info(scheduler_config)").fetchall()}
            if "config_json" not in cols:
                conn.execute("ALTER TABLE scheduler_config ADD COLUMN config_json TEXT NOT NULL DEFAULT '{}'")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schedule_runs (
                    run_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    error_message TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_preferences (
                    pref_key TEXT PRIMARY KEY,
                    pref_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scheduler_cycles (
                    cycle_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    daily_hour_utc INTEGER NOT NULL DEFAULT 6,
                    daily_minute_utc INTEGER NOT NULL DEFAULT 0,
                    last_run_date TEXT,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS publish_queue (
                    job_id TEXT PRIMARY KEY,
                    position INTEGER NOT NULL DEFAULT 0,
                    desired_publish_at TEXT,
                    privacy_status TEXT NOT NULL DEFAULT 'scheduled',
                    added_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hook_telemetry (
                    job_id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL DEFAULT '',
                    genre TEXT NOT NULL DEFAULT 'auto',
                    length_sec REAL NOT NULL DEFAULT 0.0,
                    chosen_opener TEXT NOT NULL DEFAULT '',
                    hook_candidates_json TEXT NOT NULL DEFAULT '[]',
                    viewed_vs_swiped_away_rate REAL,
                    viewed_vs_swiped_away_proxy REAL,
                    viewed_vs_swiped_away_source TEXT NOT NULL DEFAULT 'unavailable',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            for alter_sql in (
                "ALTER TABLE video_performance ADD COLUMN viewed_vs_swiped_away_rate REAL",
                "ALTER TABLE video_performance ADD COLUMN viewed_vs_swiped_away_proxy REAL",
                "ALTER TABLE video_performance ADD COLUMN viewed_vs_swiped_away_source TEXT NOT NULL DEFAULT 'unavailable'",
                "ALTER TABLE hook_telemetry ADD COLUMN viewed_vs_swiped_away_proxy REAL",
                "ALTER TABLE hook_telemetry ADD COLUMN viewed_vs_swiped_away_source TEXT NOT NULL DEFAULT 'unavailable'",
            ):
                try:
                    conn.execute(alter_sql)
                except sqlite3.OperationalError:
                    pass

    def get_preference(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT pref_value FROM app_preferences WHERE pref_key = ?", (key,)).fetchone()
        return str(row["pref_value"]) if row else default

    def set_preference(self, key: str, value: str) -> str:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_preferences (pref_key, pref_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(pref_key) DO UPDATE SET
                    pref_value = excluded.pref_value,
                    updated_at = excluded.updated_at
                """,
                (key, value, now),
            )
        return value

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            job_id=row["job_id"],
            topic=row["topic"],
            aspect_ratio=AspectRatio(row["aspect_ratio"]),
            status=JobStatus(row["status"]),
            work_dir=row["work_dir"],
            output_video_path=row["output_video_path"],
            error_message=row["error_message"],
            retry_count=row["retry_count"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def create_job(
        self,
        job_id: str,
        topic: str,
        work_dir: Path,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    ) -> JobRecord:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, topic, aspect_ratio, status, work_dir,
                    output_video_path, error_message, retry_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, NULL, NULL, 0, ?, ?)
                """,
                (job_id, topic, aspect_ratio.value, JobStatus.TOPIC_CREATED.value, str(work_dir), now, now),
            )
        rec = self.get_job(job_id)
        assert rec is not None
        return rec

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_record(row) if row else None

    def list_jobs(self, limit: int = 25) -> list[JobRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def delete_job(self, job_id: str) -> JobRecord | None:
        """Delete a job row from SQLite, returning the removed record if it existed."""
        rec = self.get_job(job_id)
        if rec is None:
            return None
        with self._connect() as conn:
            conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
        return rec

    def update_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        output_video_path: str | None = None,
        error_message: str | None = None,
        increment_retry: bool = False,
    ) -> JobRecord:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    output_video_path = COALESCE(?, output_video_path),
                    error_message = ?,
                    retry_count = retry_count + ?,
                    updated_at = ?
                WHERE job_id = ?
                """,
                (
                    status.value,
                    output_video_path,
                    error_message,
                    1 if increment_retry else 0,
                    now,
                    job_id,
                ),
            )
        rec = self.get_job(job_id)
        if rec is None:
            raise KeyError(f"Unknown job_id: {job_id}")
        return rec

    def upsert_hook_telemetry(self, rec: HookTelemetryRecord) -> HookTelemetryRecord:
        now = datetime.now(timezone.utc).isoformat()
        cands_json = json.dumps([c.model_dump(mode="json") for c in rec.hook_candidates], ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO hook_telemetry (
                    job_id, topic, genre, length_sec, chosen_opener,
                    hook_candidates_json, viewed_vs_swiped_away_rate,
                    viewed_vs_swiped_away_proxy, viewed_vs_swiped_away_source,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    topic = excluded.topic,
                    genre = excluded.genre,
                    length_sec = excluded.length_sec,
                    chosen_opener = excluded.chosen_opener,
                    hook_candidates_json = excluded.hook_candidates_json,
                    viewed_vs_swiped_away_rate = COALESCE(
                        excluded.viewed_vs_swiped_away_rate,
                        hook_telemetry.viewed_vs_swiped_away_rate
                    ),
                    viewed_vs_swiped_away_proxy = COALESCE(
                        excluded.viewed_vs_swiped_away_proxy,
                        hook_telemetry.viewed_vs_swiped_away_proxy
                    ),
                    viewed_vs_swiped_away_source = CASE
                        WHEN excluded.viewed_vs_swiped_away_rate IS NOT NULL THEN excluded.viewed_vs_swiped_away_source
                        WHEN hook_telemetry.viewed_vs_swiped_away_rate IS NOT NULL
                             OR hook_telemetry.viewed_vs_swiped_away_source = 'actual_studio'
                            THEN hook_telemetry.viewed_vs_swiped_away_source
                        WHEN excluded.viewed_vs_swiped_away_source != 'unavailable'
                            THEN excluded.viewed_vs_swiped_away_source
                        ELSE hook_telemetry.viewed_vs_swiped_away_source
                    END,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.job_id,
                    rec.topic,
                    rec.genre,
                    float(rec.length_sec),
                    rec.chosen_opener,
                    cands_json,
                    rec.viewed_vs_swiped_away_rate,
                    rec.viewed_vs_swiped_away_proxy,
                    rec.viewed_vs_swiped_away_source,
                    rec.created_at.isoformat(),
                    now,
                ),
            )
        return rec

    def update_hook_swipe_rate(
        self,
        job_id: str,
        viewed_vs_swiped_away_rate: float | None,
        *,
        proxy_rate: float | None = None,
        source: str | None = None,
    ) -> None:
        if viewed_vs_swiped_away_rate is None and proxy_rate is None and source is None:
            return
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            if viewed_vs_swiped_away_rate is not None:
                eff_source = source or "actual_studio"
                conn.execute(
                    """
                    UPDATE hook_telemetry
                    SET viewed_vs_swiped_away_rate = ?,
                        viewed_vs_swiped_away_proxy = COALESCE(?, viewed_vs_swiped_away_proxy),
                        viewed_vs_swiped_away_source = ?,
                        updated_at = ?
                    WHERE job_id = ?
                    """,
                    (
                        float(viewed_vs_swiped_away_rate),
                        float(proxy_rate) if proxy_rate is not None else None,
                        eff_source,
                        now,
                        job_id,
                    ),
                )
            else:
                eff_source = source or "unavailable"
                conn.execute(
                    """
                    UPDATE hook_telemetry
                    SET viewed_vs_swiped_away_proxy = COALESCE(?, viewed_vs_swiped_away_proxy),
                        viewed_vs_swiped_away_source = CASE
                            WHEN viewed_vs_swiped_away_rate IS NOT NULL
                                 OR viewed_vs_swiped_away_source = 'actual_studio'
                                THEN viewed_vs_swiped_away_source
                            ELSE ?
                        END,
                        updated_at = ?
                    WHERE job_id = ?
                    """,
                    (
                        float(proxy_rate) if proxy_rate is not None else None,
                        eff_source,
                        now,
                        job_id,
                    ),
                )

    def list_hook_telemetry(self, limit: int = 50) -> list[HookTelemetryRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM hook_telemetry ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out: list[HookTelemetryRecord] = []
        for r in rows:
            keys = r.keys()
            cands = [
                HookCandidate.model_validate(item)
                for item in json.loads(r["hook_candidates_json"] or "[]")
                if isinstance(item, dict)
            ]
            out.append(
                HookTelemetryRecord(
                    job_id=r["job_id"],
                    topic=r["topic"],
                    genre=r["genre"],
                    length_sec=float(r["length_sec"] or 0.0),
                    chosen_opener=r["chosen_opener"],
                    hook_candidates=cands,
                    viewed_vs_swiped_away_rate=r["viewed_vs_swiped_away_rate"],
                    viewed_vs_swiped_away_proxy=r["viewed_vs_swiped_away_proxy"] if "viewed_vs_swiped_away_proxy" in keys else None,
                    viewed_vs_swiped_away_source=r["viewed_vs_swiped_away_source"] if "viewed_vs_swiped_away_source" in keys and r["viewed_vs_swiped_away_source"] else "unavailable",
                    created_at=datetime.fromisoformat(r["created_at"]),
                    updated_at=datetime.fromisoformat(r["updated_at"]),
                )
            )
        return out


class IntelStore:
    """SQLite persistence for benchmark channels, ToS-bounded video stats, patterns, and topics."""

    def __init__(self, db_path: Path) -> None:
        self._job_store = JobStore(db_path)
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        return self._job_store._connect()

    def purge_expired_channel_videos(self, max_age_days: int = 30) -> int:
        """Delete cached YouTube video stats older than `max_age_days` (YouTube API ToS compliance)."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM channel_videos WHERE fetched_at < ?", (cutoff,))
            return cur.rowcount

    def upsert_channel(self, ch: ChannelRecord) -> ChannelRecord:
        synced = ch.last_synced_at.isoformat() if ch.last_synced_at else None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO channels (
                    channel_id, handle_or_url, title, uploads_playlist_id,
                    subscriber_count, median_views, last_synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    handle_or_url = excluded.handle_or_url,
                    title = excluded.title,
                    uploads_playlist_id = CASE
                        WHEN excluded.uploads_playlist_id != '' THEN excluded.uploads_playlist_id
                        ELSE channels.uploads_playlist_id
                    END,
                    subscriber_count = COALESCE(excluded.subscriber_count, channels.subscriber_count),
                    median_views = COALESCE(excluded.median_views, channels.median_views),
                    last_synced_at = COALESCE(excluded.last_synced_at, channels.last_synced_at)
                """,
                (
                    ch.channel_id,
                    ch.handle_or_url,
                    ch.title,
                    ch.uploads_playlist_id,
                    ch.subscriber_count,
                    ch.median_views,
                    synced,
                ),
            )
        return ch

    def list_channels(self) -> list[ChannelRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM channels ORDER BY title ASC").fetchall()
        return [
            ChannelRecord(
                channel_id=r["channel_id"],
                handle_or_url=r["handle_or_url"],
                title=r["title"],
                uploads_playlist_id=r["uploads_playlist_id"],
                subscriber_count=r["subscriber_count"],
                median_views=r["median_views"],
                last_synced_at=datetime.fromisoformat(r["last_synced_at"]) if r["last_synced_at"] else None,
            )
            for r in rows
        ]

    def upsert_channel_videos(self, videos: list[ChannelVideoRecord]) -> None:
        with self._connect() as conn:
            for v in videos:
                conn.execute(
                    """
                    INSERT INTO channel_videos (
                        video_id, channel_id, title, description, published_at,
                        duration_sec, view_count, like_count, comment_count,
                        outlier_score, hook_snippet, thumbnail_url, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(video_id) DO UPDATE SET
                        title = excluded.title,
                        description = excluded.description,
                        duration_sec = COALESCE(excluded.duration_sec, channel_videos.duration_sec),
                        view_count = COALESCE(excluded.view_count, channel_videos.view_count),
                        like_count = COALESCE(excluded.like_count, channel_videos.like_count),
                        comment_count = COALESCE(excluded.comment_count, channel_videos.comment_count),
                        outlier_score = COALESCE(excluded.outlier_score, channel_videos.outlier_score),
                        hook_snippet = CASE
                            WHEN excluded.hook_snippet != '' THEN excluded.hook_snippet
                            ELSE channel_videos.hook_snippet
                        END,
                        thumbnail_url = CASE
                            WHEN excluded.thumbnail_url != '' THEN excluded.thumbnail_url
                            ELSE channel_videos.thumbnail_url
                        END,
                        fetched_at = excluded.fetched_at
                    """,
                    (
                        v.video_id,
                        v.channel_id,
                        v.title,
                        v.description,
                        v.published_at.isoformat(),
                        v.duration_sec,
                        v.view_count,
                        v.like_count,
                        v.comment_count,
                        v.outlier_score,
                        v.hook_snippet,
                        v.thumbnail_url,
                        v.fetched_at.isoformat(),
                    ),
                )

    def recompute_channel_outliers(self, channel_id: str) -> float | None:
        """Compute median views for `channel_id` and update `outlier_score` on its videos."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT video_id, view_count FROM channel_videos WHERE channel_id = ? AND view_count IS NOT NULL",
                (channel_id,),
            ).fetchall()
            if not rows:
                return None
            counts = [int(r["view_count"]) for r in rows if int(r["view_count"]) >= 0]
            if not counts:
                return None
            med = float(median(counts))
            denom = max(med, 1.0)
            for r in rows:
                score = round(float(r["view_count"]) / denom, 2)
                conn.execute(
                    "UPDATE channel_videos SET outlier_score = ? WHERE video_id = ?",
                    (score, r["video_id"]),
                )
            conn.execute(
                "UPDATE channels SET median_views = ? WHERE channel_id = ?",
                (med, channel_id),
            )
            return med

    def list_channel_videos(self, channel_id: str | None = None, limit: int = 50) -> list[ChannelVideoRecord]:
        self.purge_expired_channel_videos(30)
        with self._connect() as conn:
            if channel_id:
                rows = conn.execute(
                    """
                    SELECT * FROM channel_videos
                    WHERE channel_id = ?
                    ORDER BY COALESCE(outlier_score, 0) DESC, published_at DESC
                    LIMIT ?
                    """,
                    (channel_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM channel_videos
                    ORDER BY COALESCE(outlier_score, 0) DESC, published_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [
            ChannelVideoRecord(
                video_id=r["video_id"],
                channel_id=r["channel_id"],
                title=r["title"],
                description=r["description"],
                published_at=datetime.fromisoformat(r["published_at"]),
                duration_sec=r["duration_sec"],
                view_count=r["view_count"],
                like_count=r["like_count"],
                comment_count=r["comment_count"],
                outlier_score=r["outlier_score"],
                hook_snippet=r["hook_snippet"],
                thumbnail_url=r["thumbnail_url"],
                fetched_at=datetime.fromisoformat(r["fetched_at"]),
            )
            for r in rows
        ]

    def save_patterns(self, rules: list[PatternRule]) -> None:
        with self._connect() as conn:
            for r in rules:
                conn.execute(
                    """
                    INSERT INTO playbook_patterns (
                        pattern_id, niche, pattern_type, title, guidance, confidence, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(pattern_id) DO UPDATE SET
                        title = excluded.title,
                        guidance = excluded.guidance,
                        confidence = excluded.confidence
                    """,
                    (
                        r.pattern_id,
                        r.niche,
                        r.pattern_type,
                        r.title,
                        r.guidance,
                        r.confidence,
                        r.created_at.isoformat(),
                    ),
                )

    def list_patterns(self, limit: int = 12) -> list[PatternRule]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM playbook_patterns ORDER BY confidence DESC, created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            PatternRule(
                pattern_id=r["pattern_id"],
                niche=r["niche"],
                pattern_type=r["pattern_type"],
                title=r["title"],
                guidance=r["guidance"],
                confidence=r["confidence"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    def add_topic_ideas(self, ideas: list[TopicIdea]) -> None:
        with self._connect() as conn:
            for t in ideas:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO topic_backlog (
                        topic_id, topic, angle, hook_concept, source_channel_title,
                        score, status, job_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        t.topic_id,
                        t.topic,
                        t.angle,
                        t.hook_concept,
                        t.source_channel_title,
                        t.score,
                        t.status.value,
                        t.job_id,
                        t.created_at.isoformat(),
                    ),
                )

    def list_topics(self, status: TopicStatus | None = None, limit: int = 30) -> list[TopicIdea]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM topic_backlog WHERE status = ? ORDER BY score DESC, created_at DESC LIMIT ?",
                    (status.value, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM topic_backlog ORDER BY score DESC, created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [
            TopicIdea(
                topic_id=r["topic_id"],
                topic=r["topic"],
                angle=r["angle"],
                hook_concept=r["hook_concept"],
                source_channel_title=r["source_channel_title"],
                score=r["score"],
                status=TopicStatus(r["status"]),
                job_id=r["job_id"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    def get_topic(self, topic_id: str) -> TopicIdea | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM topic_backlog WHERE topic_id = ?", (topic_id,)).fetchone()
        if not row:
            return None
        return TopicIdea(
            topic_id=row["topic_id"],
            topic=row["topic"],
            angle=row["angle"],
            hook_concept=row["hook_concept"],
            source_channel_title=row["source_channel_title"],
            score=row["score"],
            status=TopicStatus(row["status"]),
            job_id=row["job_id"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def update_topic(
        self,
        topic_id: str,
        *,
        topic: str | None = None,
        angle: str | None = None,
        status: TopicStatus | None = None,
    ) -> TopicIdea | None:
        existing = self.get_topic(topic_id)
        if not existing:
            return None
        new_topic = topic.strip() if topic is not None and topic.strip() else existing.topic
        new_angle = angle.strip() if angle is not None else existing.angle
        new_status = status.value if status is not None else existing.status.value
        with self._connect() as conn:
            conn.execute(
                "UPDATE topic_backlog SET topic = ?, angle = ?, status = ? WHERE topic_id = ?",
                (new_topic, new_angle, new_status, topic_id),
            )
        return self.get_topic(topic_id)

    def mark_topic_status(self, topic_id: str, status: TopicStatus, *, job_id: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE topic_backlog SET status = ?, job_id = COALESCE(?, job_id) WHERE topic_id = ?",
                (status.value, job_id, topic_id),
            )

    def delete_topic(self, topic_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM topic_backlog WHERE topic_id = ?", (topic_id,))
            return cur.rowcount > 0


class PublishStore:
    """SQLite persistence for uploaded YouTube videos and Analytics/Reporting metrics."""

    def __init__(self, db_path: Path) -> None:
        self._job_store = JobStore(db_path)
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        return self._job_store._connect()

    def save_published_video(self, rec: PublishedVideoRecord) -> PublishedVideoRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO published_videos (
                    youtube_video_id, job_id, title, privacy_status,
                    thumbnail_applied, scheduled_publish_at, uploaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(youtube_video_id) DO UPDATE SET
                    privacy_status = excluded.privacy_status,
                    thumbnail_applied = excluded.thumbnail_applied,
                    scheduled_publish_at = excluded.scheduled_publish_at
                """,
                (
                    rec.youtube_video_id,
                    rec.job_id,
                    rec.title,
                    rec.privacy_status.value,
                    1 if rec.thumbnail_applied else 0,
                    rec.scheduled_publish_at,
                    rec.uploaded_at.isoformat(),
                ),
            )
        return rec

    def get_by_job(self, job_id: str) -> PublishedVideoRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM published_videos WHERE job_id = ? ORDER BY uploaded_at DESC LIMIT 1",
                (job_id,),
            ).fetchone()
        return self._row_to_published(row) if row else None

    def list_published_videos(self, limit: int = 40) -> list[PublishedVideoRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM published_videos ORDER BY uploaded_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_published(r) for r in rows]

    @staticmethod
    def _row_to_published(r: sqlite3.Row) -> PublishedVideoRecord:
        return PublishedVideoRecord(
            youtube_video_id=r["youtube_video_id"],
            job_id=r["job_id"],
            title=r["title"],
            privacy_status=PublishStatus(r["privacy_status"]),
            thumbnail_applied=bool(r["thumbnail_applied"]),
            scheduled_publish_at=r["scheduled_publish_at"],
            uploaded_at=datetime.fromisoformat(r["uploaded_at"]),
        )

    def upsert_performance(self, perf: VideoPerformanceRecord) -> VideoPerformanceRecord:
        curve_json = json.dumps([pt.model_dump() for pt in perf.retention_curve])
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO video_performance (
                    youtube_video_id, job_id, views, watch_time_minutes,
                    average_view_duration_sec, average_view_percentage,
                    subscribers_gained, impressions, impressions_ctr,
                    viewed_vs_swiped_away_rate, viewed_vs_swiped_away_proxy,
                    viewed_vs_swiped_away_source, weakest_beat_id, retention_curve_json, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(youtube_video_id) DO UPDATE SET
                    views = excluded.views,
                    watch_time_minutes = excluded.watch_time_minutes,
                    average_view_duration_sec = excluded.average_view_duration_sec,
                    average_view_percentage = excluded.average_view_percentage,
                    subscribers_gained = excluded.subscribers_gained,
                    impressions = COALESCE(excluded.impressions, video_performance.impressions),
                    impressions_ctr = COALESCE(excluded.impressions_ctr, video_performance.impressions_ctr),
                    viewed_vs_swiped_away_rate = COALESCE(excluded.viewed_vs_swiped_away_rate, video_performance.viewed_vs_swiped_away_rate),
                    viewed_vs_swiped_away_proxy = COALESCE(excluded.viewed_vs_swiped_away_proxy, video_performance.viewed_vs_swiped_away_proxy),
                    viewed_vs_swiped_away_source = CASE
                        WHEN excluded.viewed_vs_swiped_away_rate IS NOT NULL THEN excluded.viewed_vs_swiped_away_source
                        WHEN video_performance.viewed_vs_swiped_away_rate IS NOT NULL
                             OR video_performance.viewed_vs_swiped_away_source = 'actual_studio'
                            THEN video_performance.viewed_vs_swiped_away_source
                        WHEN excluded.viewed_vs_swiped_away_source != 'unavailable'
                            THEN excluded.viewed_vs_swiped_away_source
                        ELSE video_performance.viewed_vs_swiped_away_source
                    END,
                    weakest_beat_id = COALESCE(excluded.weakest_beat_id, video_performance.weakest_beat_id),
                    retention_curve_json = excluded.retention_curve_json,
                    synced_at = excluded.synced_at
                """,
                (
                    perf.youtube_video_id,
                    perf.job_id,
                    perf.views,
                    perf.watch_time_minutes,
                    perf.average_view_duration_sec,
                    perf.average_view_percentage,
                    perf.subscribers_gained,
                    perf.impressions,
                    perf.impressions_ctr,
                    perf.viewed_vs_swiped_away_rate,
                    perf.viewed_vs_swiped_away_proxy,
                    perf.viewed_vs_swiped_away_source,
                    perf.weakest_beat_id,
                    curve_json,
                    perf.synced_at.isoformat(),
                ),
            )
        return perf

    def list_performance(self, limit: int = 40) -> list[VideoPerformanceRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM video_performance ORDER BY synced_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out: list[VideoPerformanceRecord] = []
        for r in rows:
            keys = r.keys()
            pts = [RetentionPoint.model_validate(item) for item in json.loads(r["retention_curve_json"] or "[]")]
            out.append(
                VideoPerformanceRecord(
                    youtube_video_id=r["youtube_video_id"],
                    job_id=r["job_id"],
                    views=r["views"],
                    watch_time_minutes=r["watch_time_minutes"],
                    average_view_duration_sec=r["average_view_duration_sec"],
                    average_view_percentage=r["average_view_percentage"],
                    subscribers_gained=r["subscribers_gained"],
                    impressions=r["impressions"],
                    impressions_ctr=r["impressions_ctr"],
                    viewed_vs_swiped_away_rate=r["viewed_vs_swiped_away_rate"] if "viewed_vs_swiped_away_rate" in keys else None,
                    viewed_vs_swiped_away_proxy=r["viewed_vs_swiped_away_proxy"] if "viewed_vs_swiped_away_proxy" in keys else None,
                    viewed_vs_swiped_away_source=r["viewed_vs_swiped_away_source"] if "viewed_vs_swiped_away_source" in keys and r["viewed_vs_swiped_away_source"] else "unavailable",
                    weakest_beat_id=r["weakest_beat_id"],
                    retention_curve=pts,
                    synced_at=datetime.fromisoformat(r["synced_at"]),
                )
            )
        return out

    def list_queue(self) -> list[PublishQueueItem]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT q.*, j.topic AS job_topic
                FROM publish_queue q
                LEFT JOIN jobs j ON j.job_id = q.job_id
                ORDER BY q.position ASC, q.added_at ASC
                """
            ).fetchall()
        return [
            PublishQueueItem(
                job_id=r["job_id"],
                title=str(r["job_topic"] or r["job_id"]),
                position=int(r["position"] or 0),
                desired_publish_at=r["desired_publish_at"],
                privacy_status=r["privacy_status"] or "scheduled",
                added_at=datetime.fromisoformat(r["added_at"]),
            )
            for r in rows
        ]

    def enqueue_publish(
        self,
        job_id: str,
        *,
        desired_publish_at: str | None = None,
        privacy_status: str = "scheduled",
    ) -> PublishQueueItem:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute("SELECT position FROM publish_queue WHERE job_id = ?", (job_id,)).fetchone()
            if existing:
                pos = int(existing["position"])
                conn.execute(
                    "UPDATE publish_queue SET desired_publish_at = ?, privacy_status = ? WHERE job_id = ?",
                    (desired_publish_at, privacy_status, job_id),
                )
            else:
                max_row = conn.execute("SELECT COALESCE(MAX(position), -1) FROM publish_queue").fetchone()
                pos = int(max_row[0]) + 1
                conn.execute(
                    """
                    INSERT INTO publish_queue (job_id, position, desired_publish_at, privacy_status, added_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (job_id, pos, desired_publish_at, privacy_status, now),
                )
        items = {it.job_id: it for it in self.list_queue()}
        return items[job_id]

    def remove_from_queue(self, job_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM publish_queue WHERE job_id = ?", (job_id,))
            deleted = cur.rowcount > 0
            if deleted:
                rows = conn.execute("SELECT job_id FROM publish_queue ORDER BY position ASC, added_at ASC").fetchall()
                for idx, row in enumerate(rows):
                    conn.execute("UPDATE publish_queue SET position = ? WHERE job_id = ?", (idx, row["job_id"]))
        return deleted

    def reorder_queue(self, job_id: str, direction: str) -> list[PublishQueueItem]:
        items = self.list_queue()
        idx = next((i for i, it in enumerate(items) if it.job_id == job_id), None)
        if idx is None:
            return items
        if direction == "up" and idx > 0:
            items[idx - 1], items[idx] = items[idx], items[idx - 1]
        elif direction == "down" and idx < len(items) - 1:
            items[idx + 1], items[idx] = items[idx], items[idx + 1]
        with self._connect() as conn:
            for pos, it in enumerate(items):
                conn.execute("UPDATE publish_queue SET position = ? WHERE job_id = ?", (pos, it.job_id))
        return self.list_queue()

    def is_queued(self, job_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM publish_queue WHERE job_id = ?", (job_id,)).fetchone()
        return row is not None

    def clear_queue(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM publish_queue")
        return int(cur.rowcount or 0)


class SchedulerStore:
    """SQLite persistence for daily automation config and execution history."""

    def __init__(self, db_path: Path) -> None:
        self._job_store = JobStore(db_path)
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        return self._job_store._connect()

    def get_settings(self) -> SchedulerSettings:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM scheduler_config WHERE id = 1").fetchone()
        if not row:
            return SchedulerSettings()
        extra: dict = {}
        try:
            raw_json = row["config_json"] if "config_json" in row.keys() else "{}"
            extra = json.loads(raw_json or "{}")
        except Exception:
            extra = {}
        base = {
            "enabled": bool(row["enabled"]),
            "daily_hour_utc": row["daily_hour_utc"],
            "auto_upload_private": bool(row["auto_upload_private"]),
            "aspect_ratio": row["aspect_ratio"],
            "niche": row["niche"],
        }
        base.update({k: v for k, v in extra.items() if v is not None})
        return SchedulerSettings.model_validate(base)

    def save_settings(self, cfg: SchedulerSettings) -> SchedulerSettings:
        if cfg.upload_mode != "none" and not cfg.auto_upload_private and cfg.upload_mode != "private":
            effective_upload_flag = True
        else:
            effective_upload_flag = bool(cfg.auto_upload_private)
        extra_json = cfg.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scheduler_config (
                    id, enabled, daily_hour_utc, auto_upload_private, aspect_ratio, niche, config_json
                ) VALUES (1, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    enabled = excluded.enabled,
                    daily_hour_utc = excluded.daily_hour_utc,
                    auto_upload_private = excluded.auto_upload_private,
                    aspect_ratio = excluded.aspect_ratio,
                    niche = excluded.niche,
                    config_json = excluded.config_json
                """,
                (
                    1 if cfg.enabled else 0,
                    cfg.daily_hour_utc,
                    1 if effective_upload_flag else 0,
                    cfg.aspect_ratio.value,
                    cfg.niche,
                    extra_json,
                ),
            )
        # Keep default cycle synchronized with single-schedule settings
        existing_def = self.get_cycle("default")
        last_d = existing_def.last_run_date if existing_def else None
        last_at = existing_def.last_run_at if existing_def else None
        def_name = existing_def.name if existing_def else "Main Daily Cycle"
        cyc = AutomationCycle(
            cycle_id="default",
            name=def_name,
            last_run_date=last_d,
            last_run_at=last_at,
            **cfg.model_dump(),
        )
        self.upsert_cycle(cyc, sync_legacy=False)
        return cfg

    def get_effective_settings(self) -> SchedulerSettings:
        """Return active enabled cycle's settings (or legacy settings fallback) for smart gaps & queue previews."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scheduler_cycles ORDER BY enabled DESC, (cycle_id != 'default'), updated_at DESC LIMIT 5"
            ).fetchall()
        if rows:
            cycles = [self._row_to_cycle(r) for r in rows]
            chosen = next((c for c in cycles if c.enabled), None) or cycles[0]
            return SchedulerSettings.model_validate(chosen.model_dump())
        return self.get_settings()

    @staticmethod
    def _row_to_cycle(row: sqlite3.Row) -> AutomationCycle:
        extra: dict = {}
        try:
            extra = json.loads(row["config_json"] or "{}")
        except Exception:
            extra = {}
        data = {
            **extra,
            "cycle_id": row["cycle_id"],
            "name": row["name"],
            "enabled": bool(row["enabled"]),
            "daily_hour_utc": row["daily_hour_utc"],
            "daily_minute_utc": row["daily_minute_utc"],
            "last_run_date": row["last_run_date"],
        }
        return AutomationCycle.model_validate(data)

    def list_cycles(self) -> list[AutomationCycle]:
        """List all saved automation cycles, auto-seeding 'default' once if not initialized."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scheduler_cycles ORDER BY (cycle_id != 'default'), daily_hour_utc ASC, daily_minute_utc ASC"
            ).fetchall()
        if not rows and self._job_store.get_preference("cycles_initialized", "") != "1":
            seed = self.get_settings()
            cyc = AutomationCycle(cycle_id="default", name="Main Daily Cycle", **seed.model_dump())
            self.upsert_cycle(cyc, sync_legacy=False)
            self._job_store.set_preference("cycles_initialized", "1")
            return [cyc]
        return [self._row_to_cycle(r) for r in rows]

    def get_cycle(self, cycle_id: str) -> AutomationCycle | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM scheduler_cycles WHERE cycle_id = ?", (cycle_id,)).fetchone()
        return self._row_to_cycle(row) if row else None

    def upsert_cycle(self, cycle: AutomationCycle, *, sync_legacy: bool = True) -> AutomationCycle:
        now = datetime.now(timezone.utc).isoformat()
        payload_json = cycle.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scheduler_cycles (
                    cycle_id, name, enabled, daily_hour_utc, daily_minute_utc, last_run_date, config_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cycle_id) DO UPDATE SET
                    name = excluded.name,
                    enabled = excluded.enabled,
                    daily_hour_utc = excluded.daily_hour_utc,
                    daily_minute_utc = excluded.daily_minute_utc,
                    last_run_date = COALESCE(excluded.last_run_date, scheduler_cycles.last_run_date),
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (
                    cycle.cycle_id,
                    cycle.name.strip() or "Daily Cycle",
                    1 if cycle.enabled else 0,
                    cycle.daily_hour_utc,
                    cycle.daily_minute_utc,
                    cycle.last_run_date,
                    payload_json,
                    now,
                ),
            )
        self._job_store.set_preference("cycles_initialized", "1")
        if sync_legacy and (cycle.cycle_id == "default" or cycle.enabled):
            legacy = SchedulerSettings.model_validate(cycle.model_dump())
            # Sync scheduler_config row directly without clobbering 'default' when editing a secondary cycle
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO scheduler_config (
                        id, enabled, daily_hour_utc, auto_upload_private, aspect_ratio, niche, config_json
                    ) VALUES (1, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        enabled = excluded.enabled,
                        daily_hour_utc = excluded.daily_hour_utc,
                        auto_upload_private = excluded.auto_upload_private,
                        aspect_ratio = excluded.aspect_ratio,
                        niche = excluded.niche,
                        config_json = excluded.config_json
                    """,
                    (
                        1 if legacy.enabled else 0,
                        legacy.daily_hour_utc,
                        1 if (legacy.auto_upload_private or legacy.upload_mode != "none") else 0,
                        legacy.aspect_ratio.value,
                        legacy.niche,
                        legacy.model_dump_json(),
                    ),
                )
        return self.get_cycle(cycle.cycle_id) or cycle

    def delete_cycle(self, cycle_id: str) -> bool:
        self._job_store.set_preference("cycles_initialized", "1")
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM scheduler_cycles WHERE cycle_id = ?", (cycle_id,))
            deleted = cur.rowcount > 0
        if deleted and cycle_id == "default":
            legacy = self.get_settings()
            legacy.enabled = False
            with self._connect() as conn:
                conn.execute("UPDATE scheduler_config SET enabled = 0 WHERE id = 1")
        return deleted

    def mark_cycle_ran(self, cycle_id: str, date_str: str, ran_at_iso: str | None = None) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        ts_iso = ran_at_iso or now_iso
        cur_cyc = self.get_cycle(cycle_id)
        if cur_cyc is not None:
            cur_cyc.last_run_date = date_str
            try:
                cur_cyc.last_run_at = datetime.fromisoformat(ts_iso.replace("Z", "+00:00"))
            except Exception:
                cur_cyc.last_run_at = datetime.now(timezone.utc)
            with self._connect() as conn:
                conn.execute(
                    "UPDATE scheduler_cycles SET last_run_date = ?, config_json = ?, updated_at = ? WHERE cycle_id = ?",
                    (date_str, cur_cyc.model_dump_json(), now_iso, cycle_id),
                )
        else:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE scheduler_cycles SET last_run_date = ?, updated_at = ? WHERE cycle_id = ?",
                    (date_str, now_iso, cycle_id),
                )

    def delete_run(self, run_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM schedule_runs WHERE run_id = ?", (run_id,))
        return cur.rowcount > 0

    def clear_runs(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM schedule_runs")
        return int(cur.rowcount or 0)

    def create_run(self, run: ScheduleRunRecord) -> ScheduleRunRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_runs (run_id, started_at, finished_at, status, summary, error_message)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.started_at.isoformat(),
                    run.finished_at.isoformat() if run.finished_at else None,
                    run.status,
                    run.summary,
                    run.error_message,
                ),
            )
        return run

    def finish_run(self, run_id: str, *, status: str, summary: str, error_message: str | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE schedule_runs
                SET finished_at = ?, status = ?, summary = ?, error_message = ?
                WHERE run_id = ?
                """,
                (now, status, summary, error_message, run_id),
            )

    def list_runs(self, limit: int = 20) -> list[ScheduleRunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM schedule_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            ScheduleRunRecord(
                run_id=r["run_id"],
                started_at=datetime.fromisoformat(r["started_at"]),
                finished_at=datetime.fromisoformat(r["finished_at"]) if r["finished_at"] else None,
                status=r["status"],
                summary=r["summary"],
                error_message=r["error_message"],
            )
            for r in rows
        ]

    def get_default_voice(self, fallback: str = "Puck") -> str:
        """Return persisted global default voice (or scheduler fallback)."""
        saved = self._job_store.get_preference("default_voice", "").strip()
        if saved:
            return saved
        sched = self.get_settings()
        return (sched.voice or fallback).strip() or fallback

    def set_default_voice(self, voice: str) -> str:
        """Persist user's chosen default voice globally and across automation."""
        clean = (voice or "Puck").strip()[:32] or "Puck"
        self._job_store.set_preference("default_voice", clean)
        cfg = self.get_settings()
        cfg.voice = clean
        self.save_settings(cfg)
        return clean


