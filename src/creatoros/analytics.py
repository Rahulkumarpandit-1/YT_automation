"""Phase 4: YouTube Analytics API v2 + Reporting API reach sync & closed-loop learning."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore, PublishStore
from creatoros.intel import parse_iso8601_duration
from creatoros.models import (
    AlignedBeat,
    PatternRule,
    RetentionPoint,
    VideoPerformanceRecord,
    VideoScript,
)
from creatoros.youtube_publisher import load_youtube_credentials


def find_weakest_beat(
    curve: list[RetentionPoint],
    aligned_beats: list[AlignedBeat],
) -> str | None:
    """Identify which storyboard beat shows the sharpest viewer drop-off."""
    if len(curve) < 2 or not aligned_beats:
        return None
    total_dur = max(0.1, aligned_beats[-1].end_sec)
    # Measure steepest step-drop in audienceWatchRatio (excluding very end >= 0.92)
    worst_drop = 0.0
    worst_ratio = None
    for prev, curr in zip(curve, curve[1:]):
        if curr.elapsed_ratio >= 0.92:
            continue
        drop = prev.audience_watch_ratio - curr.audience_watch_ratio
        if drop > worst_drop:
            worst_drop = drop
            worst_ratio = curr.elapsed_ratio
    if worst_ratio is None:
        return None
    drop_sec = worst_ratio * total_dur
    for ab in aligned_beats:
        if ab.start_sec <= drop_sec <= ab.end_sec:
            return ab.beat_id
    return aligned_beats[-1].beat_id


def parse_reach_csv(csv_text: str) -> dict[str, tuple[int, float]]:
    """Aggregate `video_thumbnail_impressions` and CTR per `video_id` from channel_reach_basic_a1 CSV."""
    reader = csv.DictReader(io.StringIO(csv_text))
    totals: dict[str, list[float]] = {}
    for row in reader:
        vid = (row.get("video_id") or "").strip()
        if not vid:
            continue
        imp_raw = row.get("video_thumbnail_impressions")
        ctr_raw = row.get("video_thumbnail_impressions_ctr")
        if imp_raw is None:
            continue
        try:
            imp = float(imp_raw)
            ctr = float(ctr_raw) if ctr_raw not in (None, "") else 0.0
        except ValueError:
            continue
        bucket = totals.setdefault(vid, [0.0, 0.0])
        bucket[0] += imp
        bucket[1] += imp * ctr

    out: dict[str, tuple[int, float]] = {}
    for vid, (sum_imp, weighted_clicks) in totals.items():
        if sum_imp > 0:
            out[vid] = (int(round(sum_imp)), round(weighted_clicks / sum_imp, 4))
    return out


class YouTubeAnalyticsSync:
    """Syncs YouTube Data v3 stats + Analytics v2 retention/trends + Reporting API reach."""

    SNAPSHOT_KEY = "yt_analytics_snapshot"

    def __init__(
        self,
        settings: Settings,
        *,
        analytics_service: Any | None = None,
        reporting_service: Any | None = None,
        youtube_service: Any | None = None,
    ) -> None:
        self.settings = settings
        self.job_store = JobStore(settings.db_path)
        self.publish_store = PublishStore(settings.db_path)
        self.intel_store = IntelStore(settings.db_path)
        self._analytics = analytics_service
        self._reporting = reporting_service
        self._youtube = youtube_service
        self._creds = None
        self._foreign_video_ids: set[str] = set()

    def _ensure_clients(self) -> tuple[Any, Any, Any | None]:
        if self._analytics is not None and self._reporting is not None:
            return self._analytics, self._reporting, self._youtube
        from googleapiclient.discovery import build

        if self._creds is None:
            self._creds = load_youtube_credentials(self.settings, interactive=False)
        if self._analytics is None:
            self._analytics = build("youtubeAnalytics", "v2", credentials=self._creds)
        if self._reporting is None:
            self._reporting = build("youtubereporting", "v1", credentials=self._creds)
        if self._youtube is None:
            try:
                self._youtube = build("youtube", "v3", credentials=self._creds)
            except Exception:
                self._youtube = None
        return self._analytics, self._reporting, self._youtube

    def clear_cached_snapshot(self) -> None:
        """Erase persisted channel analytics snapshot when disconnecting or switching channels."""
        self.job_store.set_preference(self.SNAPSHOT_KEY, "")

    def get_cached_snapshot(self) -> dict[str, Any]:
        """Return latest synced full YouTube Analytics snapshot persisted in SQLite."""
        raw = self.job_store.get_preference(self.SNAPSHOT_KEY, "")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _extract_console_url(exc: Exception) -> str | None:
        m = re.search(r"https://console\.developers\.google\.com/[^\s\"'<>]+", str(exc))
        return m.group(0).rstrip(".,;:") if m else None

    def _fetch_data_api_videos(
        self,
        youtube: Any | None,
        published_map: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Pull live channel stats + up to 25 recent channel & studio videos using YouTube Data API v3."""
        self._foreign_video_ids = set()
        if youtube is None:
            return {}, []
        channel_summary: dict[str, Any] = {}
        vid_ids: list[str] = list(published_map.keys())
        playlist_ids: set[str] = set()
        uploads_pl = ""
        try:
            ch_resp = youtube.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
            ch_items = ch_resp.get("items") or []
            if ch_items:
                ch = ch_items[0]
                snip = ch.get("snippet", {})
                stats = ch.get("statistics", {})
                rel = (ch.get("contentDetails") or {}).get("relatedPlaylists") or {}
                uploads_pl = str(rel.get("uploads") or "")
                channel_summary = {
                    "channel_id": ch.get("id", ""),
                    "title": snip.get("title", ""),
                    "subscriber_count": int(stats.get("subscriberCount", 0) or 0),
                    "total_views": int(stats.get("viewCount", 0) or 0),
                    "total_videos": int(stats.get("videoCount", 0) or 0),
                }
        except Exception:
            pass

        if uploads_pl:
            try:
                pl_resp = youtube.playlistItems().list(
                    part="contentDetails",
                    playlistId=uploads_pl,
                    maxResults=25,
                ).execute()
                for item in pl_resp.get("items") or []:
                    vid = ((item.get("contentDetails") or {}).get("videoId") or "").strip()
                    if vid:
                        playlist_ids.add(vid)
                        if vid not in vid_ids:
                            vid_ids.append(vid)
            except Exception:
                pass

        current_cid = str(channel_summary.get("channel_id") or "")
        videos_out: list[dict[str, Any]] = []
        if vid_ids:
            try:
                for start in range(0, len(vid_ids), 25):
                    batch = vid_ids[start : start + 25]
                    v_resp = youtube.videos().list(
                        part="snippet,statistics,contentDetails,status",
                        id=",".join(batch),
                    ).execute()
                    returned_in_batch: set[str] = set()
                    for item in v_resp.get("items") or []:
                        vid = str(item.get("id") or "")
                        returned_in_batch.add(vid)
                        snip = item.get("snippet") or {}
                        item_cid = str(snip.get("channelId") or "")
                        if current_cid and item_cid and item_cid != current_cid:
                            self._foreign_video_ids.add(vid)
                            continue
                        stats = item.get("statistics") or {}
                        cd = item.get("contentDetails") or {}
                        st = item.get("status") or {}
                        thumbs = snip.get("thumbnails") or {}
                        thumb = (thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
                        pub_rec = published_map.get(vid)
                        videos_out.append(
                            {
                                "youtube_video_id": vid,
                                "title": snip.get("title", pub_rec.title if pub_rec else vid),
                                "published_at": snip.get("publishedAt", ""),
                                "privacy_status": st.get("privacyStatus", pub_rec.privacy_status.value if pub_rec else "public"),
                                "duration_sec": parse_iso8601_duration(str(cd.get("duration") or "")) if cd.get("duration") else None,
                                "views": int(stats.get("viewCount", 0) or 0),
                                "likes": int(stats.get("likeCount", 0) or 0),
                                "comments": int(stats.get("commentCount", 0) or 0),
                                "thumbnail_url": thumb,
                                "is_studio_upload": pub_rec is not None,
                                "job_id": pub_rec.job_id if pub_rec else None,
                            }
                        )
                    if current_cid:
                        for q_vid in batch:
                            if q_vid not in returned_in_batch and q_vid not in playlist_ids:
                                self._foreign_video_ids.add(q_vid)
            except Exception:
                pass
        return channel_summary, videos_out

    def sync_all(self) -> list[VideoPerformanceRecord]:
        """Pull stats & retention for Studio uploads (plus full channel snapshot)."""
        snapshot = self.sync_full()
        return snapshot["records"]

    def sync_full(self) -> dict[str, Any]:
        """Pull complete Data API v3 + Analytics API v2 + Reporting API analytics cleanly."""
        published = self.publish_store.list_published_videos(limit=50)
        published_map = {p.youtube_video_id: p for p in published}
        analytics, reporting, youtube = self._ensure_clients()
        end_date = datetime.now(timezone.utc).date().isoformat()
        start_90 = (datetime.now(timezone.utc).date() - timedelta(days=90)).isoformat()
        start_28 = (datetime.now(timezone.utc).date() - timedelta(days=28)).isoformat()

        channel_summary, channel_videos = self._fetch_data_api_videos(youtube, published_map)
        data_by_vid = {v["youtube_video_id"]: v for v in channel_videos}
        reach_map = self._fetch_reach_metrics(reporting)

        analytics_enabled = True
        analytics_error: str | None = None
        enable_url: str | None = None
        daily_trend: list[dict[str, Any]] = []
        traffic_sources: list[dict[str, Any]] = []
        overview_90d: dict[str, Any] = {}
        per_vid_analytics: dict[str, dict[str, Any]] = {}

        # 1. Channel-wide Analytics v2 (90d summary, 28d trend, traffic sources)
        try:
            ov = (
                analytics.reports()
                .query(
                    ids="channel==MINE",
                    startDate=start_90,
                    endDate=end_date,
                    metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,likes,comments,shares",
                )
                .execute()
            )
            if ov.get("rows"):
                r = ov["rows"][0]
                overview_90d = {
                    "views": int(r[0] or 0) if len(r) > 0 else 0,
                    "watch_time_minutes": round(float(r[1] or 0.0), 1) if len(r) > 1 else 0.0,
                    "average_view_duration_sec": round(float(r[2] or 0.0), 1) if len(r) > 2 else 0.0,
                    "average_view_percentage": round(float(r[3] or 0.0), 1) if len(r) > 3 else 0.0,
                    "subscribers_gained": int(r[4] or 0) if len(r) > 4 else 0,
                    "likes": int(r[5] or 0) if len(r) > 5 else 0,
                    "comments": int(r[6] or 0) if len(r) > 6 else 0,
                    "shares": int(r[7] or 0) if len(r) > 7 else 0,
                }
        except Exception as exc:
            msg = str(exc)
            if "403" in msg or "has not been used" in msg or "disabled" in msg.lower():
                analytics_enabled = False
                analytics_error = "YouTube Analytics API v2 is not enabled in this Google Cloud project yet."
                enable_url = self._extract_console_url(exc)

        if analytics_enabled:
            try:
                tr = (
                    analytics.reports()
                    .query(
                        ids="channel==MINE",
                        startDate=start_28,
                        endDate=end_date,
                        dimensions="day",
                        metrics="views,estimatedMinutesWatched,subscribersGained",
                        sort="day",
                    )
                    .execute()
                )
                daily_trend = [
                    {
                        "day": str(row[0]),
                        "views": int(row[1] or 0),
                        "watch_time_minutes": round(float(row[2] or 0.0), 1),
                        "subscribers_gained": int(row[3] or 0) if len(row) > 3 else 0,
                    }
                    for row in (tr.get("rows") or [])
                    if len(row) >= 3
                ]
            except Exception:
                pass

            try:
                ts = (
                    analytics.reports()
                    .query(
                        ids="channel==MINE",
                        startDate=start_90,
                        endDate=end_date,
                        dimensions="insightTrafficSourceType",
                        metrics="views,estimatedMinutesWatched",
                        sort="-views",
                    )
                    .execute()
                )
                traffic_sources = [
                    {
                        "source": str(row[0]),
                        "views": int(row[1] or 0),
                        "watch_time_minutes": round(float(row[2] or 0.0), 1),
                    }
                    for row in (ts.get("rows") or [])[:8]
                    if len(row) >= 3
                ]
            except Exception:
                pass

        # 2. Per-video metrics (combine Studio published videos + live channel videos up to 25)
        all_target_ids: list[str] = list(
            dict.fromkeys(
                [p.youtube_video_id for p in published if p.youtube_video_id not in self._foreign_video_ids]
                + [v["youtube_video_id"] for v in channel_videos]
            )
        )[:25]
        results: list[VideoPerformanceRecord] = []

        for vid in all_target_ids:
            pub = published_map.get(vid)
            d_row = data_by_vid.get(vid, {})
            views = int(d_row.get("views", 0) or 0)
            likes = int(d_row.get("likes", 0) or 0)
            comments = int(d_row.get("comments", 0) or 0)
            shares = 0
            watch_min, avd, avp, subs = 0.0, 0.0, 0.0, 0
            curve: list[RetentionPoint] = []

            if analytics_enabled:
                try:
                    resp = (
                        analytics.reports()
                        .query(
                            ids="channel==MINE",
                            startDate=start_90,
                            endDate=end_date,
                            metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained",
                            filters=f"video=={vid}",
                        )
                        .execute()
                    )
                    rows = resp.get("rows") or []
                    if rows:
                        r = rows[0]
                        views = max(views, int(r[0] or 0))
                        watch_min = float(r[1] or 0.0)
                        avd = float(r[2] or 0.0)
                        avp = float(r[3] or 0.0)
                        subs = int(r[4] or 0)
                except Exception as exc:
                    if "403" in str(exc) or "has not been used" in str(exc):
                        analytics_enabled = False
                        analytics_error = "YouTube Analytics API v2 is not enabled in this Google Cloud project yet."
                        enable_url = enable_url or self._extract_console_url(exc)

            if analytics_enabled:
                try:
                    ret_resp = (
                        analytics.reports()
                        .query(
                            ids="channel==MINE",
                            startDate=start_90,
                            endDate=end_date,
                            dimensions="elapsedVideoTimeRatio",
                            metrics="audienceWatchRatio,relativeRetentionPerformance",
                            filters=f"video=={vid}",
                        )
                        .execute()
                    )
                    curve = [
                        RetentionPoint(
                            elapsed_ratio=float(row[0]),
                            audience_watch_ratio=float(row[1]),
                            relative_retention_performance=float(row[2]) if len(row) > 2 and row[2] is not None else None,
                        )
                        for row in (ret_resp.get("rows") or [])
                    ]
                except Exception:
                    curve = []

            weakest_beat = None
            job = self.job_store.get_job(pub.job_id) if pub else None
            if job and curve:
                ab_path = Path(job.work_dir) / "aligned_beats.json"
                if ab_path.exists():
                    beats = [AlignedBeat.model_validate(item) for item in json.loads(ab_path.read_text(encoding="utf-8"))]
                    weakest_beat = find_weakest_beat(curve, beats)

            imp, ctr = reach_map.get(vid, (None, None))
            # Genuine YouTube Studio 'Stayed to watch' is not returned by this Analytics API query.
            # Keep viewed_vs_swiped_away_rate strictly NULL unless actual Studio data is supplied;
            # store early-retention/AVP approximations separately with explicit provenance.
            viewed_rate: float | None = None
            proxy_rate: float | None = None
            rate_source: str = "unavailable"
            if curve:
                early_pts = [pt.audience_watch_ratio for pt in curve if pt.elapsed_ratio >= 0.05]
                if early_pts:
                    proxy_rate = round(max(0.0, min(100.0, early_pts[0] * 100.0)), 1)
                    rate_source = "proxy_retention_5pct"
            elif avp > 0:
                proxy_rate = round(max(0.0, min(100.0, avp)), 1)
                rate_source = "proxy_avp"

            per_vid_analytics[vid] = {
                "views": views,
                "likes": likes,
                "comments": comments,
                "shares": shares,
                "watch_time_minutes": round(watch_min, 1),
                "average_view_duration_sec": round(avd, 1),
                "average_view_percentage": round(avp, 1),
                "subscribers_gained": subs,
                "impressions": imp,
                "impressions_ctr": ctr,
                "viewed_vs_swiped_away_rate": viewed_rate,
                "viewed_vs_swiped_away_proxy": proxy_rate,
                "viewed_vs_swiped_away_source": rate_source,
                "weakest_beat_id": weakest_beat,
                "retention_curve": [pt.model_dump() for pt in curve],
            }

            if pub is not None:
                perf = VideoPerformanceRecord(
                    youtube_video_id=vid,
                    job_id=pub.job_id,
                    views=views,
                    likes=likes,
                    comments=comments,
                    shares=shares,
                    watch_time_minutes=watch_min,
                    average_view_duration_sec=avd,
                    average_view_percentage=avp,
                    subscribers_gained=subs,
                    impressions=imp,
                    impressions_ctr=ctr,
                    viewed_vs_swiped_away_rate=viewed_rate,
                    viewed_vs_swiped_away_proxy=proxy_rate,
                    viewed_vs_swiped_away_source=rate_source,
                    weakest_beat_id=weakest_beat,
                    retention_curve=curve,
                )
                results.append(self.publish_store.upsert_performance(perf))
                self.job_store.update_hook_swipe_rate(
                    pub.job_id,
                    viewed_rate,
                    proxy_rate=proxy_rate,
                    source=rate_source,
                )

        # Merge enriched stats back into channel_videos list
        merged_videos: list[dict[str, Any]] = []
        seen_vids: set[str] = set()
        for v in channel_videos:
            vid = v["youtube_video_id"]
            seen_vids.add(vid)
            extra = per_vid_analytics.get(vid, {})
            merged_videos.append({**v, **extra})
        for pub in published:
            if pub.youtube_video_id not in seen_vids and pub.youtube_video_id not in self._foreign_video_ids:
                extra = per_vid_analytics.get(pub.youtube_video_id, {})
                merged_videos.append(
                    {
                        "youtube_video_id": pub.youtube_video_id,
                        "title": pub.title,
                        "published_at": pub.uploaded_at.isoformat(),
                        "privacy_status": pub.privacy_status.value,
                        "is_studio_upload": True,
                        "job_id": pub.job_id,
                        **extra,
                    }
                )

        if not overview_90d and merged_videos:
            overview_90d = {
                "views": sum(int(v.get("views", 0) or 0) for v in merged_videos),
                "watch_time_minutes": round(sum(float(v.get("watch_time_minutes", 0) or 0) for v in merged_videos), 1),
                "average_view_percentage": round(
                    sum(float(v.get("average_view_percentage", 0) or 0) for v in merged_videos if v.get("average_view_percentage"))
                    / max(1, sum(1 for v in merged_videos if v.get("average_view_percentage"))),
                    1,
                ),
                "subscribers_gained": sum(int(v.get("subscribers_gained", 0) or 0) for v in merged_videos),
                "likes": sum(int(v.get("likes", 0) or 0) for v in merged_videos),
                "comments": sum(int(v.get("comments", 0) or 0) for v in merged_videos),
                "shares": 0,
            }

        snapshot = {
            "synced_at": datetime.now(timezone.utc).isoformat(),
            "analytics_api_enabled": analytics_enabled,
            "analytics_error": analytics_error,
            "enable_analytics_url": enable_url,
            "channel_summary": channel_summary,
            "overview_90d": overview_90d,
            "daily_trend": daily_trend,
            "traffic_sources": traffic_sources,
            "videos": merged_videos,
        }
        self.job_store.set_preference(self.SNAPSHOT_KEY, json.dumps(snapshot))
        self.compute_performance_learnings()
        return {"records": results, "snapshot": snapshot}

    def _fetch_reach_metrics(self, reporting: Any) -> dict[str, tuple[int, float]]:
        """Ensure channel_reach_basic_a1 job exists and parse the latest CSV report if available."""
        try:
            jobs_resp = reporting.jobs().list().execute()
            jobs = jobs_resp.get("jobs", [])
            reach_job = next((j for j in jobs if j.get("reportTypeId") == "channel_reach_basic_a1"), None)
            if reach_job is None:
                reach_job = (
                    reporting.jobs()
                    .create(body={"reportTypeId": "channel_reach_basic_a1", "name": "CreatorOS Reach Sync"})
                    .execute()
                )
                return {}

            reports_resp = reporting.jobs().reports().list(jobId=reach_job["id"]).execute()
            reports = sorted(reports_resp.get("reports", []), key=lambda r: r.get("createTime", ""), reverse=True)
            if not reports:
                return {}

            dl_url = reports[0].get("downloadUrl")
            if not dl_url:
                return {}
            raw = reporting.media().download(resourceName=reports[0]["id"]).execute()
            csv_text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            return parse_reach_csv(csv_text)
        except Exception:
            return {}

    def compute_performance_learnings(self) -> list[PatternRule]:
        """Distill concrete pacing/hook rules from CreatorOS's own published video metrics."""
        perfs = self.publish_store.list_performance(limit=50)
        eligible = [p for p in perfs if p.views >= 10]
        if len(eligible) < 2:
            return []

        avg_ret = sum(p.average_view_percentage for p in eligible) / len(eligible)
        weak_scene_counts: dict[str, int] = {}
        weak_beat_counts: dict[str, int] = {}
        winning_notes: list[str] = []
        avoid_notes: list[str] = []
        sorted_perf = sorted(
            eligible,
            key=lambda p: p.views * max(0.35, p.average_view_percentage / 50.0),
            reverse=True,
        )
        hindi_wins = 0
        eng_wins = 0

        for p in sorted_perf:
            if p.weakest_beat_id:
                weak_beat_counts[p.weakest_beat_id] = weak_beat_counts.get(p.weakest_beat_id, 0) + 1
            job = self.job_store.get_job(p.job_id)
            script: VideoScript | None = None
            if job:
                sp = Path(job.work_dir) / "script.json"
                if sp.exists():
                    try:
                        script = VideoScript.model_validate_json(sp.read_text(encoding="utf-8"))
                    except Exception:
                        script = None
            if script and p.weakest_beat_id:
                beat = next((b for b in script.beats if b.beat_id == p.weakest_beat_id), None)
                if beat:
                    weak_scene_counts[beat.scene_type.value] = weak_scene_counts.get(beat.scene_type.value, 0) + 1
            is_winner = p.views >= 250 or (p.views >= 50 and p.average_view_percentage >= avg_ret)
            is_loser = (not is_winner) and (p.views < 80 or p.average_view_percentage < 38.0)
            if job and is_winner and len(winning_notes) < 3:
                winning_notes.append(f"'{job.topic[:42]}' ({p.views}v, {p.average_view_percentage:.0f}% ret)")
                if script and any("\u0900" <= ch <= "\u097f" for ch in (script.beats[0].narration if script.beats else "")):
                    hindi_wins += 1
                elif script:
                    eng_wins += 1
            elif job and is_loser and len(avoid_notes) < 3:
                avoid_notes.append(f"'{job.topic[:36]}' ({p.views}v)")

        if len(avoid_notes) < 3:
            for lp in sorted([x for x in perfs if x.views < 10], key=lambda x: x.views):
                ljob = self.job_store.get_job(lp.job_id)
                if ljob:
                    note = f"'{ljob.topic[:36]}' ({lp.views}v)"
                    if note not in avoid_notes:
                        avoid_notes.append(note)
                if len(avoid_notes) >= 3:
                    break

        rules: list[PatternRule] = [
            PatternRule(
                pattern_id="self_retention_baseline",
                niche="Own Channel Analytics",
                pattern_type="pacing",
                title=f"Channel Avg Retention: {avg_ret:.1f}%",
                guidance=(
                    "Keep opening beat under 14 words with immediate stakes; "
                    f"current average retention across {len(eligible)} videos is {avg_ret:.1f}%."
                ),
                confidence=0.9,
            )
        ]
        if winning_notes:
            lang_edge = "Hinglish/Hindi outperforms English" if hindi_wins > eng_wins else "Match top-performing story pacing"
            rules.append(
                PatternRule(
                    pattern_id="self_won_patterns",
                    niche="Own Channel Memory",
                    pattern_type="hook",
                    title="Won Rules: Top Retaining Story Formats",
                    guidance=f"WON: {lang_edge}. Replicate high-retention twists from {'; '.join(winning_notes)}.",
                    confidence=0.95,
                )
            )
        if avoid_notes or weak_beat_counts:
            top_weak_bid = max(weak_beat_counts.items(), key=lambda kv: kv[1])[0] if weak_beat_counts else "beat_1"
            rules.append(
                PatternRule(
                    pattern_id="self_avoid_rules",
                    niche="Own Channel Memory",
                    pattern_type="avoid",
                    title="Avoid Rules: Drop-off & Low-View Patterns",
                    guidance=(
                        f"AVOID: Slow setup causing drops at {top_weak_bid}; avoid flat office defaults or slow topics like "
                        + (", ".join(avoid_notes) if avoid_notes else "generic narration without concrete props")
                    ),
                    confidence=0.93,
                )
            )
        if weak_scene_counts:
            top_weak = max(weak_scene_counts.items(), key=lambda kv: kv[1])[0]
            rules.append(
                PatternRule(
                    pattern_id="self_dropoff_guard",
                    niche="Own Channel Analytics",
                    pattern_type="visual",
                    title=f"Tighten '{top_weak}' Beat Pacing",
                    guidance=f"Viewer drop-offs clustered most on '{top_weak}' beats; keep those shots shorter and visually dynamic.",
                    confidence=0.85,
                )
            )
        self.intel_store.save_patterns(rules)
        return rules


def record_actual_studio_stayed_rate(
    settings: Settings,
    identifier: str,
    stayed_to_watch_pct: float,
) -> dict[str, Any]:
    """Store genuine YouTube Studio 'Stayed to watch %' (0..100) tagged strictly as `actual_studio`.

    Never overwrites views, AVD, APV, or retention curves.
    """
    import sqlite3

    pct = float(stayed_to_watch_pct)
    if not (0.0 <= pct <= 100.0):
        raise ValueError(f"stayed_to_watch_pct must be within [0, 100], got {pct}")
    ident = str(identifier or "").strip()
    if not ident:
        raise ValueError("identifier (job_id or youtube_video_id) is required")

    rate = round(pct / 100.0, 4)
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(str(settings.db_path))
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.execute(
            """UPDATE video_performance
               SET viewed_vs_swiped_away_rate = ?, viewed_vs_swiped_away_source = 'actual_studio', synced_at = ?
               WHERE job_id = ? OR youtube_video_id = ?""",
            (rate, now_iso, ident, ident),
        )
        vp_rows = cur.rowcount
        # Resolve job_id if caller passed youtube_video_id
        resolved_job_id = ident
        row = conn.execute(
            "SELECT job_id FROM video_performance WHERE job_id = ? OR youtube_video_id = ? LIMIT 1",
            (ident, ident),
        ).fetchone()
        if row and row["job_id"]:
            resolved_job_id = str(row["job_id"])
        cur2 = conn.execute(
            """UPDATE hook_telemetry
               SET viewed_vs_swiped_away_rate = ?, viewed_vs_swiped_away_source = 'actual_studio', updated_at = ?
               WHERE job_id = ?""",
            (rate, now_iso, resolved_job_id),
        )
        conn.commit()
        return {
            "identifier": ident,
            "job_id": resolved_job_id,
            "stayed_to_watch_rate": rate,
            "source": "actual_studio",
            "video_performance_updated": vp_rows,
            "hook_telemetry_updated": cur2.rowcount,
        }
    finally:
        conn.close()


def import_studio_swiped_csv(settings: Settings, csv_text: str) -> dict[str, Any]:
    """Import genuine YouTube Studio export CSV containing 'Stayed to watch (%)' / 'Viewed (vs. swiped away) %'."""
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    updated: list[dict[str, Any]] = []
    skipped: list[str] = []
    for row in reader:
        norm = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        ident = (
            norm.get("content")
            or norm.get("video id")
            or norm.get("youtube_video_id")
            or norm.get("job_id")
            or ""
        )
        raw_pct = (
            norm.get("stayed to watch (%)")
            or norm.get("viewed (vs. swiped away) (%)")
            or norm.get("stayed_to_watch_pct")
            or ""
        )
        if not ident or not raw_pct or ident.lower() == "total":
            continue
        try:
            pct = float(raw_pct.replace("%", "").replace(",", "").strip())
            if 0.0 <= pct <= 1.0 and "%" not in raw_pct:
                pct *= 100.0
            res = record_actual_studio_stayed_rate(settings, ident, pct)
            if res["video_performance_updated"] or res["hook_telemetry_updated"]:
                updated.append(res)
            else:
                skipped.append(ident)
        except Exception:
            skipped.append(ident)
    return {"updated_count": len(updated), "updated": updated, "skipped": skipped}
