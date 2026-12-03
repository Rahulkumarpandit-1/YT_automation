"""Phase 4: Daily automation runner and optional background scheduler loop."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import threading
import uuid
from datetime import datetime, timedelta, timezone

from creatoros.analytics import YouTubeAnalyticsSync
from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore, PublishStore, SchedulerStore
from creatoros.intel import ChannelIntelligence
from creatoros.llm import suggest_original_topics
from creatoros.models import AspectRatio, JobStatus, PublishStatus, ScheduleRunRecord, TopicIdea, TopicStatus
from creatoros.pipeline import VideoFactoryPipeline
from creatoros.youtube_publisher import YouTubePublisher, oauth_status


def auto_fill_topic_queue(
    settings: Settings,
    *,
    count: int = 5,
    niche: str = "What-If Stories & Mind-Blowing Concepts",
    language: str = "en",
) -> list[TopicIdea]:
    """Generate fresh unique viral topic ideas and append them as PENDING to `topic_backlog`."""
    intel_store = IntelStore(settings.db_path)
    past_topics = {j.topic for j in JobStore(settings.db_path).list_jobs(limit=120)}
    past_topics.update(t.topic for t in intel_store.list_topics(limit=120))
    fresh = suggest_original_topics(
        settings,
        niche=niche,
        exclude_topics=past_topics,
        count=max(1, min(10, count)),
        language=language,
    )
    ideas = [
        TopicIdea(
            topic_id=hashlib.sha1(t.lower().encode()).hexdigest()[:12],
            topic=t,
            angle="Original viral animated story",
            hook_concept=f"A gripping animated story about {t}.",
            source_channel_title="CreatorOS AutoIdeator",
            score=0.92,
            status=TopicStatus.PENDING,
        )
        for t in fresh
    ]
    if ideas:
        intel_store.add_topic_ideas(ideas)
    return ideas


class DailyAutomationRunner:
    """Executes a full daily CreatorOS cycle: sync -> ideate -> batch produce -> QA upload -> analytics."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.intel_store = IntelStore(self.settings.db_path)
        self.sched_store = SchedulerStore(self.settings.db_path)
        self.pub_store = PublishStore(self.settings.db_path)

    def _upload_for_cfg(
        self,
        job_id: str,
        *,
        mode: str,
        schedule_delay_hours: int,
        batch_index: int,
    ) -> str | None:
        if mode == "none":
            return None
        if self.pub_store.get_by_job(job_id) is not None:
            return None
        if mode == "scheduled":
            # RFC3339 UTC timestamp for YouTube scheduled publish (requires private status)
            publish_dt = datetime.now(timezone.utc) + timedelta(hours=max(1, schedule_delay_hours) + batch_index * 6)
            publish_iso = publish_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            pub = YouTubePublisher(self.settings).upload_job(
                job_id,
                privacy_status=PublishStatus.PRIVATE,
                scheduled_publish_at=publish_iso,
            )
            return f"scheduled:{pub.youtube_video_id}@{publish_iso}"
        priv_map = {
            "private": PublishStatus.PRIVATE,
            "unlisted": PublishStatus.UNLISTED,
            "public": PublishStatus.PUBLIC,
        }
        privacy = priv_map.get(mode, PublishStatus.PRIVATE)
        pub = YouTubePublisher(self.settings).upload_job(job_id, privacy_status=privacy)
        return f"uploaded_{privacy.value}:{pub.youtube_video_id}"

    def run_once(
        self,
        *,
        auto_upload_private: bool | None = None,
        aspect_ratio: AspectRatio | None = None,
        progress_cb: Callable[[int, str], None] | None = None,
    ) -> ScheduleRunRecord:
        cfg = self.sched_store.get_settings()
        if auto_upload_private is True:
            eff_upload_mode = "private" if cfg.upload_mode == "none" else cfg.upload_mode
        elif auto_upload_private is False:
            eff_upload_mode = "none"
        else:
            eff_upload_mode = cfg.upload_mode or ("private" if cfg.auto_upload_private else "none")
        target_ratio = aspect_ratio or cfg.aspect_ratio
        batch_target = max(1, min(5, getattr(cfg, "videos_per_run", 1)))

        def _emit(pct: int, msg: str) -> None:
            if progress_cb:
                progress_cb(pct, msg)

        run_id = f"daily-{uuid.uuid4().hex[:8]}"
        run = ScheduleRunRecord(run_id=run_id)
        self.sched_store.create_run(run)

        notes: list[str] = []
        try:
            _emit(8, "Step 1/4: Syncing benchmark channels & extracting patterns...")
            channels = self.intel_store.list_channels()
            intel = ChannelIntelligence(self.settings)
            for ch in channels:
                try:
                    _, vids = intel.sync_channel(ch.channel_id, max_videos=10)
                    notes.append(f"synced:{ch.title}({len(vids)})")
                except Exception as exc:
                    notes.append(f"sync_err:{ch.title}({exc})")

            if channels:
                try:
                    _, ideas = intel.generate_insights(niche=cfg.niche)
                    notes.append(f"ideas:+{len(ideas)}")
                except Exception as exc:
                    notes.append(f"insights_err:{exc}")

            # 2. Ensure at least `batch_target` PENDING topics exist
            _emit(20, f"Step 2/4: Preparing {batch_target} topic(s) in queue...")
            pending = self.intel_store.list_topics(status=TopicStatus.PENDING, limit=batch_target)
            if len(pending) < batch_target:
                added = auto_fill_topic_queue(
                    self.settings,
                    count=max(batch_target - len(pending), 3),
                    niche=cfg.niche,
                    language=cfg.language.value,
                )
                if added:
                    notes.append(f"auto_topics:+{len(added)}")
                    pending = self.intel_store.list_topics(status=TopicStatus.PENDING, limit=batch_target)

            produced_jobs: list[str] = []
            if pending:
                pipeline = VideoFactoryPipeline(self.settings)
                for idx, top_topic in enumerate(pending[:batch_target]):
                    base_pct = 25 + int(50 * idx / max(1, min(batch_target, len(pending))))
                    _emit(base_pct, f"Step 3/4: Producing video {idx + 1}/{min(batch_target, len(pending))}: {top_topic.topic[:55]}...")
                    job, _, qa = pipeline.run(
                        top_topic.topic,
                        aspect_ratio=target_ratio,
                        visual_style=cfg.visual_style,
                        story_mode=cfg.story_mode,
                        language=cfg.language,
                        voice=cfg.voice or self.sched_store.get_default_voice("Puck"),
                        progress_cb=lambda _st, spct, sdetail, i=idx, tot=min(batch_target, len(pending)): _emit(
                            25 + int(50 * (i + spct / 100.0) / max(1, tot)),
                            f"Video {i + 1}/{tot}: {sdetail}",
                        ),
                    )
                    if qa.passed:
                        produced_jobs.append(job.job_id)
                        self.intel_store.mark_topic_status(
                            top_topic.topic_id, TopicStatus.PRODUCED, job_id=job.job_id
                        )
                        notes.append(f"rendered:{job.job_id}(QA_PASSED)")
                    else:
                        notes.append(f"rendered:{job.job_id}(QA_FAILED)")
            else:
                notes.append("no_pending_topics")

            # 3. Upload newly produced QA_PASSED videos (and optionally un-uploaded library ready videos)
            oauth = oauth_status(self.settings)
            upload_candidates = list(produced_jobs)
            if cfg.auto_upload_existing_ready:
                for ready_job in [j for j in JobStore(self.settings.db_path).list_jobs(limit=50) if j.status == JobStatus.QA_PASSED][:10]:
                    if ready_job.job_id not in upload_candidates and self.pub_store.get_by_job(ready_job.job_id) is None:
                        upload_candidates.append(ready_job.job_id)

            if eff_upload_mode != "none" and upload_candidates:
                if oauth["token_present"]:
                    _emit(82, f"Step 4/4: Uploading {len(upload_candidates)} video(s) to YouTube ({eff_upload_mode})...")
                    for u_idx, jid in enumerate(upload_candidates):
                        try:
                            tag = self._upload_for_cfg(
                                jid,
                                mode=eff_upload_mode,
                                schedule_delay_hours=cfg.schedule_delay_hours,
                                batch_index=u_idx,
                            )
                            if tag:
                                notes.append(tag)
                        except Exception as exc:
                            notes.append(f"upload_err:{jid}({exc})")
                else:
                    notes.append("upload_skipped:no_oauth_token")

            if oauth["token_present"] and self.pub_store.list_published_videos(limit=1):
                _emit(94, "Step 4/4: Syncing YouTube Analytics & CTR curves...")
                try:
                    synced = YouTubeAnalyticsSync(self.settings).sync_all()
                    notes.append(f"analytics_synced:{len(synced)}")
                except Exception as exc:
                    notes.append(f"analytics_err:{exc}")

            summary = " | ".join(notes)
            _emit(100, "Daily automation cycle complete!")
            self.sched_store.finish_run(run_id, status="SUCCEEDED", summary=summary)
        except Exception as exc:
            self.sched_store.finish_run(
                run_id,
                status="FAILED",
                summary=" | ".join(notes),
                error_message=str(exc),
            )
            raise

        finished = next(r for r in self.sched_store.list_runs(limit=10) if r.run_id == run_id)
        return finished


class BackgroundSchedulerThread:
    """Lightweight daemon thread ticking every 30s to trigger scheduled daily automation runs."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="creatoros-daily-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(30.0):
            try:
                store = SchedulerStore(self.settings.db_path)
                cfg = store.get_settings()
                if not cfg.enabled:
                    continue
                now = datetime.now(timezone.utc)
                target_min = getattr(cfg, "daily_minute_utc", 0)
                if now.hour < cfg.daily_hour_utc or (now.hour == cfg.daily_hour_utc and now.minute < target_min):
                    continue
                recent = store.list_runs(limit=1)
                if recent and recent[0].started_at.date() == now.date():
                    continue
                DailyAutomationRunner(self.settings).run_once()
            except Exception:
                continue
