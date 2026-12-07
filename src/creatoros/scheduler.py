"""Phase 4: Daily automation runner and optional background scheduler loop."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from creatoros.analytics import YouTubeAnalyticsSync
from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore, PublishStore, SchedulerStore
from creatoros.intel import ChannelIntelligence
from creatoros.llm import suggest_original_topics
from creatoros.models import (
    AspectRatio,
    AutomationCycle,
    JobStatus,
    ProductionReviewReport,
    PublishStatus,
    ScheduleRunRecord,
    TopicIdea,
    TopicStatus,
    VideoScript,
)
from creatoros.pipeline import VideoFactoryPipeline
from creatoros.qa import evaluate_production_readiness
from creatoros.youtube_publisher import YouTubePublisher, oauth_status

AUTOPILOT_TASK_NAME = "CreatorOS_Autopilot_Bg"


def auto_fill_topic_queue(
    settings: Settings,
    *,
    count: int = 5,
    niche: str = "What-If Stories & Mind-Blowing Concepts",
    language: str = "en",
) -> list[TopicIdea]:
    """Generate fresh unique viral topic ideas (Live Trend Scout + AI fallback) and append PENDING to `topic_backlog`."""
    intel_store = IntelStore(settings.db_path)
    pub_store = PublishStore(settings.db_path)
    past_topics = {j.topic for j in JobStore(settings.db_path).list_jobs(limit=120)}
    past_topics.update(t.topic for t in intel_store.list_topics(limit=120))
    past_topics.update(p.title for p in pub_store.list_published_videos(limit=100) if getattr(p, "title", ""))
    target_count = max(1, min(10, count))

    trend_ideas: list[TopicIdea] = []
    try:
        trend_ideas = ChannelIntelligence(settings).discover_live_trends(
            niche=niche,
            language=language,
            max_topics=target_count,
            exclude_topics=past_topics,
        )
        for ti in trend_ideas:
            past_topics.add(ti.topic)
    except Exception:
        trend_ideas = []

    remaining = max(0, target_count - len(trend_ideas))
    llm_ideas: list[TopicIdea] = []
    if remaining > 0:
        fresh = suggest_original_topics(
            settings,
            niche=niche,
            exclude_topics=past_topics,
            count=remaining,
            language=language,
        )
        llm_ideas = [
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
            if t not in past_topics
        ]
        if llm_ideas:
            intel_store.add_topic_ideas(llm_ideas)
    return (trend_ideas + llm_ideas)[:target_count]


def _parse_utc_dt(raw: str | datetime | None) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.astimezone(timezone.utc) if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    txt = str(raw).strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


_SLOT_LOCK = threading.Lock()
_PENDING_RESERVED_SLOTS: dict[str, list[tuple[datetime, float]]] = {}


def _get_reserved_slots(cfg: Settings, now_ts: float | None = None) -> list[datetime]:
    key = str(cfg.db_path.resolve())
    ts = now_ts if now_ts is not None else time.time()
    entries = _PENDING_RESERVED_SLOTS.get(key, [])
    live = [(dt, exp) for dt, exp in entries if exp > ts]
    _PENDING_RESERVED_SLOTS[key] = live
    return [dt for dt, _ in live]


def _parse_hhmm(raw: str | None) -> tuple[int, int] | None:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(raw or ""))
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return hh, mm
    return None


_AUTO_BEST_TIMES_UTC = ("13:00", "16:30", "07:30", "10:30", "19:00")


def reserve_smart_publish_slot(
    settings: Settings | None = None,
    *,
    min_delay_hours: int = 2,
    gap_hours: int = 6,
    requested_iso: str | None = None,
    preferred_time_utc: str | None = None,
    auto_best_time: bool = False,
    exact_clock: bool = False,
    now: datetime | None = None,
) -> tuple[datetime, str]:
    """Thread-safe atomic smart publish slot reservation preventing concurrent upload collisions."""
    cfg = settings or Settings()
    with _SLOT_LOCK:
        occ = collect_occupied_publish_times(cfg, now=now)
        occ.extend(_get_reserved_slots(cfg))
        slot_dt, reason = compute_smart_publish_slot(
            cfg,
            min_delay_hours=min_delay_hours,
            gap_hours=gap_hours,
            requested_iso=requested_iso,
            preferred_time_utc=preferred_time_utc,
            auto_best_time=auto_best_time,
            exact_clock=exact_clock,
            occupied=occ,
            now=now,
        )
        key = str(cfg.db_path.resolve())
        _PENDING_RESERVED_SLOTS.setdefault(key, []).append((slot_dt, time.time() + 300.0))
        return slot_dt, reason


def collect_occupied_publish_times(
    settings: Settings | None = None,
    *,
    include_queue: bool = True,
    now: datetime | None = None,
) -> list[datetime]:
    """Collect manual + automated upload & scheduled timestamps so new slots never collide."""
    cfg = settings or Settings()
    now_utc = now or datetime.now(timezone.utc)
    min_bound = now_utc - timedelta(hours=72)
    pub_store = PublishStore(cfg.db_path)
    out: list[datetime] = []

    for rec in pub_store.list_published_videos(limit=50):
        dt = _parse_utc_dt(rec.scheduled_publish_at) or _parse_utc_dt(rec.uploaded_at)
        if dt and dt >= min_bound:
            out.append(dt)

    snap = YouTubeAnalyticsSync(cfg).get_cached_snapshot()
    for v in (snap.get("videos") or []):
        dt = _parse_utc_dt(v.get("scheduled_publish_at")) or _parse_utc_dt(v.get("published_at"))
        if dt and dt >= min_bound:
            out.append(dt)

    if include_queue:
        for q in pub_store.list_queue():
            dt = _parse_utc_dt(q.desired_publish_at)
            if dt and dt >= now_utc:
                out.append(dt)

    return sorted(out)


def compute_smart_publish_slot(
    settings: Settings | None = None,
    *,
    min_delay_hours: int = 2,
    gap_hours: int = 6,
    requested_iso: str | None = None,
    preferred_time_utc: str | None = None,
    auto_best_time: bool = False,
    exact_clock: bool = False,
    occupied: list[datetime] | None = None,
    now: datetime | None = None,
) -> tuple[datetime, str]:
    """Return the next UTC publish time spaced at least `gap_hours` away from existing/manual uploads."""
    cfg = settings or Settings()
    now_utc = now or datetime.now(timezone.utc)
    gap = timedelta(hours=max(1, int(gap_hours or 6)))
    occ_list = sorted(occupied if occupied is not None else collect_occupied_publish_times(cfg, now=now_utc))

    pinned = _parse_utc_dt(requested_iso)
    if pinned and pinned > now_utc + timedelta(minutes=2):
        conflict = next((o for o in occ_list if abs((pinned - o).total_seconds()) < gap.total_seconds()), None)
        reason = (
            f"Custom slot ({conflict.isoformat().replace('+00:00', 'Z')} is within {gap_hours}h)"
            if conflict
            else "Custom user-selected publish time"
        )
        return pinned.replace(microsecond=0), reason

    base_earliest = (now_utc + timedelta(minutes=15) if exact_clock else now_utc + timedelta(hours=max(1, int(min_delay_hours or 2)))).replace(microsecond=0)
    pref_hm = _parse_hhmm(preferred_time_utc)
    if pref_hm is not None:
        hh, mm = pref_hm
        cand = base_earliest.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cand < base_earliest:
            cand = cand + timedelta(days=1)
        min_sep_sec = 1800 if exact_clock else gap.total_seconds()
        step = timedelta(days=1) if (exact_clock or gap >= timedelta(hours=14)) else gap
        shifted = False
        for _ in range(45):
            if any(abs((cand - o).total_seconds()) < min_sep_sec for o in occ_list):
                cand = (cand + step).replace(microsecond=0)
                shifted = True
            else:
                break
        reason = (
            f"Upload time {hh:02d}:{mm:02d} UTC (spaced cleanly from prior uploads)"
            if shifted
            else f"Preferred upload time {hh:02d}:{mm:02d} UTC"
        )
        return cand, reason

    if auto_best_time:
        min_best_start = (now_utc + timedelta(minutes=30)).replace(microsecond=0)
        best_candidates: list[datetime] = []
        for day_off in range(0, 7):
            for best_hhmm in _AUTO_BEST_TIMES_UTC:
                bhm = _parse_hhmm(best_hhmm)
                if not bhm:
                    continue
                c = (min_best_start + timedelta(days=day_off)).replace(hour=bhm[0], minute=bhm[1], second=0, microsecond=0)
                if c >= min_best_start and not any(abs((c - o).total_seconds()) < 3 * 3600 for o in occ_list):
                    best_candidates.append(c)
        if best_candidates:
            chosen = min(best_candidates)
            return chosen, f"Auto Best Time ({chosen.strftime('%H:%M UTC')})"

    cand = base_earliest
    shifted_from: datetime | None = None
    for o in occ_list:
        if abs((cand - o).total_seconds()) < gap.total_seconds():
            next_cand = (o + gap).replace(microsecond=0)
            if next_cand > cand:
                cand = next_cand
                shifted_from = o

    if shifted_from is not None:
        reason = f"Smart-spaced +{gap_hours}h after recent/scheduled upload ({shifted_from.strftime('%Y-%m-%d %H:%M UTC')})"
    else:
        reason = f"Next clear slot (+{min_delay_hours}h delay, {gap_hours}h gap)"
    return cand, reason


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
        gap_hours: int = 6,
        desired_publish_at: str | None = None,
        preferred_time_utc: str | None = None,
        auto_best_time: bool = False,
        exact_clock: bool = False,
        batch_occupied: list[datetime] | None = None,
    ) -> str | None:
        if mode == "none":
            return None
        if self.pub_store.get_by_job(job_id) is not None:
            self.pub_store.remove_from_queue(job_id)
            return None
        if mode == "scheduled":
            # Smart UTC slot avoiding collisions with manual uploads & earlier scheduled slots
            if batch_occupied is None:
                slot_dt, _ = reserve_smart_publish_slot(
                    self.settings,
                    min_delay_hours=max(1, schedule_delay_hours),
                    gap_hours=gap_hours,
                    requested_iso=desired_publish_at,
                    preferred_time_utc=preferred_time_utc,
                    auto_best_time=auto_best_time,
                    exact_clock=exact_clock,
                )
            else:
                slot_dt, _ = compute_smart_publish_slot(
                    self.settings,
                    min_delay_hours=max(1, schedule_delay_hours),
                    gap_hours=gap_hours,
                    requested_iso=desired_publish_at,
                    preferred_time_utc=preferred_time_utc,
                    auto_best_time=auto_best_time,
                    exact_clock=exact_clock,
                    occupied=batch_occupied,
                )
            publish_iso = slot_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            pub = YouTubePublisher(self.settings).upload_job(
                job_id,
                privacy_status=PublishStatus.PRIVATE,
                scheduled_publish_at=publish_iso,
            )
            if batch_occupied is not None:
                batch_occupied.append(slot_dt)
            self.pub_store.remove_from_queue(job_id)
            return f"scheduled:{pub.youtube_video_id}@{publish_iso}"
        priv_map = {
            "private": PublishStatus.PRIVATE,
            "unlisted": PublishStatus.UNLISTED,
            "public": PublishStatus.PUBLIC,
        }
        privacy = priv_map.get(mode, PublishStatus.PRIVATE)
        pub = YouTubePublisher(self.settings).upload_job(job_id, privacy_status=privacy)
        if batch_occupied is not None:
            batch_occupied.append(datetime.now(timezone.utc))
        self.pub_store.remove_from_queue(job_id)
        return f"uploaded_{privacy.value}:{pub.youtube_video_id}"

    def _passes_human_director_gate(
        self,
        job_id: str,
        *,
        min_score: int,
        niche: str,
        language: str,
    ) -> tuple[bool, int, str]:
        job = JobStore(self.settings.db_path).get_job(job_id)
        if not job:
            return False, 0, "job_missing"
        wd = Path(job.work_dir)
        # Channel Guard 1: Single-language lock (if job explicitly generated in another language, block auto-upload)
        meta_path = wd / "job_meta.json"
        if meta_path.exists():
            try:
                meta_lang = str(json.loads(meta_path.read_text(encoding="utf-8")).get("language") or "").strip().lower()
                cfg_lang = str(language or "").strip().lower()
                if meta_lang and cfg_lang and meta_lang[:2] != cfg_lang[:2]:
                    return False, 0, f"blocked_language_mismatch:{meta_lang}!={cfg_lang}"
            except Exception:
                pass
        # Channel Guard 2: Block fallback boilerplate scripts from hitting public YouTube channels
        sc_path = wd / "script.json"
        if sc_path.exists():
            try:
                sc_obj = VideoScript.model_validate_json(sc_path.read_text(encoding="utf-8"))
                if (sc_obj.llm_provider_used or "").strip() in {"creative_fallback", "grounded_template"}:
                    return False, 0, f"blocked_fallback:{sc_obj.llm_provider_used}"
            except Exception:
                pass
        # Channel Guard 3: Block duplicate topic re-uploads
        norm_topic = re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", (job.topic or "").lower()).strip()
        if norm_topic:
            for pv in self.pub_store.list_published_videos(limit=100):
                if getattr(pv, "job_id", "") == job_id:
                    continue
                pub_job = JobStore(self.settings.db_path).get_job(pv.job_id) if getattr(pv, "job_id", "") else None
                pub_norm = re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", ((pub_job.topic if pub_job else "") or getattr(pv, "title", "")).lower()).strip()
                if pub_norm and pub_norm == norm_topic:
                    return False, 0, f"blocked_duplicate_topic:{norm_topic[:32]}"

        rev_path = wd / "production_review.json"
        review: ProductionReviewReport | None = None
        if rev_path.exists():
            try:
                review = ProductionReviewReport.model_validate_json(rev_path.read_text(encoding="utf-8"))
            except Exception:
                review = None
        if review is None and sc_path.exists():
            try:
                sc = VideoScript.model_validate_json(sc_path.read_text(encoding="utf-8"))
                review = evaluate_production_readiness(
                    sc,
                    None,
                    wd / "visuals",
                    settings=self.settings,
                    niche=niche,
                    language=language,
                    min_publish_score=min_score,
                    use_vision=bool(self.settings.gemini_api_key and (wd / "visuals").exists()),
                )
                rev_path.write_text(review.model_dump_json(indent=2), encoding="utf-8")
            except Exception:
                return True, min_score, "fallback"
        if review is None:
            return True, min_score, "no_review_file"
        ok = bool(review.approved_for_publish and review.overall_score >= min_score)
        reason = review.verdict if ok else f"{review.verdict}:{review.overall_score}/{min_score}"
        return ok, int(review.overall_score), reason

    def run_once(
        self,
        *,
        cycle: AutomationCycle | None = None,
        cycle_id: str | None = None,
        auto_upload_private: bool | None = None,
        aspect_ratio: AspectRatio | None = None,
        enforce_critic_gate: bool = True,
        progress_cb: Callable[[int, str], None] | None = None,
    ) -> ScheduleRunRecord:
        active_cycle = cycle or (self.sched_store.get_cycle(cycle_id) if cycle_id else None)
        cfg = active_cycle or self.sched_store.get_settings()
        if auto_upload_private is True:
            eff_upload_mode = "private" if cfg.upload_mode == "none" else cfg.upload_mode
        elif auto_upload_private is False:
            eff_upload_mode = "none"
        else:
            eff_upload_mode = cfg.upload_mode or ("private" if cfg.auto_upload_private else "none")
        target_ratio = aspect_ratio or cfg.aspect_ratio
        batch_target = max(1, min(5, getattr(cfg, "videos_per_run", 1)))
        min_pub_score = int(getattr(cfg, "min_publish_score", 76) or 76)

        def _emit(pct: int, msg: str) -> None:
            if progress_cb:
                progress_cb(pct, msg)

        prefix = active_cycle.cycle_id[:10] if active_cycle else "daily"
        run_id = f"{prefix}-{uuid.uuid4().hex[:8]}"
        run = ScheduleRunRecord(run_id=run_id)
        self.sched_store.create_run(run)

        notes: list[str] = [f"cycle:{active_cycle.name if active_cycle else 'default'}"]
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
                        auto_polish_for_publish=enforce_critic_gate,
                        min_publish_score=min_pub_score,
                        progress_cb=lambda _st, spct, sdetail, i=idx, tot=min(batch_target, len(pending)): _emit(
                            25 + int(50 * (i + spct / 100.0) / max(1, tot)),
                            f"Video {i + 1}/{tot}: {sdetail}",
                        ),
                    )
                    if qa.passed:
                        self.intel_store.mark_topic_status(
                            top_topic.topic_id, TopicStatus.PRODUCED, job_id=job.job_id
                        )
                        if enforce_critic_gate:
                            ok_gate, g_score, g_reason = self._passes_human_director_gate(
                                job.job_id,
                                min_score=min_pub_score,
                                niche=cfg.niche,
                                language=cfg.language.value,
                            )
                            if ok_gate:
                                produced_jobs.append(job.job_id)
                                tag = f"APPROVED:{g_score}/100" if g_reason != "no_review_file" else "QA_PASSED"
                                notes.append(f"rendered:{job.job_id}({tag})")
                            else:
                                notes.append(f"held_by_critic:{job.job_id}({g_reason})")
                        else:
                            produced_jobs.append(job.job_id)
                            notes.append(f"rendered:{job.job_id}(QA_PASSED)")
                    else:
                        notes.append(f"rendered:{job.job_id}(QA_FAILED)")
            else:
                notes.append("no_pending_topics")

            # 3. Upload/schedule user-queued ready videos first, then newly produced videos, then optional ready backlog
            oauth = oauth_status(self.settings)
            gap_hours = int(getattr(cfg, "publish_gap_hours", 6) or 6)
            queued_items = {q.job_id: q for q in self.pub_store.list_queue()}
            upload_candidates: list[str] = []
            for qid in queued_items:
                q_job = JobStore(self.settings.db_path).get_job(qid)
                if q_job and q_job.status == JobStatus.QA_PASSED and self.pub_store.get_by_job(qid) is None:
                    if enforce_critic_gate:
                        ok_gate, _, g_reason = self._passes_human_director_gate(
                            qid,
                            min_score=min_pub_score,
                            niche=cfg.niche,
                            language=cfg.language.value,
                        )
                        if not ok_gate:
                            notes.append(f"held_queue:{qid}({g_reason})")
                            continue
                    upload_candidates.append(qid)
            for pid in produced_jobs:
                if pid not in upload_candidates:
                    upload_candidates.append(pid)
            if cfg.auto_upload_existing_ready:
                for ready_job in [j for j in JobStore(self.settings.db_path).list_jobs(limit=50) if j.status == JobStatus.QA_PASSED][:10]:
                    if ready_job.job_id not in upload_candidates and self.pub_store.get_by_job(ready_job.job_id) is None:
                        if enforce_critic_gate:
                            ok_gate, _, g_reason = self._passes_human_director_gate(
                                ready_job.job_id,
                                min_score=min_pub_score,
                                niche=cfg.niche,
                                language=cfg.language.value,
                            )
                            if not ok_gate:
                                notes.append(f"held_backlog:{ready_job.job_id}({g_reason})")
                                continue
                        upload_candidates.append(ready_job.job_id)

            if eff_upload_mode != "none" and upload_candidates:
                if oauth["token_present"]:
                    _emit(82, f"Step 4/4: Uploading {len(upload_candidates)} video(s) to YouTube ({eff_upload_mode})...")
                    batch_occupied = collect_occupied_publish_times(self.settings, include_queue=False)
                    raw_slots = list(getattr(cfg, "preferred_publish_times_utc", []) or [])
                    has_slot_config = len(raw_slots) > 0
                    slot_times = raw_slots if has_slot_config else (
                        [str(getattr(cfg, "preferred_publish_time_utc", "") or "")]
                        if getattr(cfg, "preferred_publish_time_utc", "")
                        else []
                    )
                    for u_idx, jid in enumerate(upload_candidates):
                        try:
                            q_item = queued_items.get(jid)
                            item_mode = q_item.privacy_status if q_item else eff_upload_mode
                            slot_pref = slot_times[u_idx] if u_idx < len(slot_times) else ""
                            tag = self._upload_for_cfg(
                                jid,
                                mode=item_mode,
                                schedule_delay_hours=cfg.schedule_delay_hours,
                                batch_index=u_idx,
                                gap_hours=gap_hours,
                                desired_publish_at=q_item.desired_publish_at if q_item else None,
                                preferred_time_utc=slot_pref,
                                auto_best_time=has_slot_config and not bool(slot_pref),
                                exact_clock=bool(slot_pref),
                                batch_occupied=batch_occupied,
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

            if active_cycle:
                self.sched_store.mark_cycle_ran(
                    active_cycle.cycle_id,
                    run.started_at.date().isoformat(),
                    ran_at_iso=run.started_at.isoformat(),
                )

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


def compute_next_cycle_run_utc(cyc: AutomationCycle, *, now: datetime | None = None) -> datetime:
    """Compute next UTC trigger timestamp for either 'interval' (every N hours) or 'daily' cycles."""
    now_utc = now or datetime.now(timezone.utc)
    if getattr(cyc, "cadence_mode", "daily") == "interval":
        hours = max(1, int(getattr(cyc, "cycle_interval_hours", 24) or 24))
        last_dt = getattr(cyc, "last_run_at", None)
        if last_dt is not None:
            last_utc = last_dt.astimezone(timezone.utc) if last_dt.tzinfo else last_dt.replace(tzinfo=timezone.utc)
            nxt = last_utc + timedelta(hours=hours)
            return nxt if nxt > now_utc else now_utc
        return now_utc + timedelta(hours=hours)
    candidate = now_utc.replace(hour=cyc.daily_hour_utc, minute=cyc.daily_minute_utc, second=0, microsecond=0)
    if candidate <= now_utc or cyc.last_run_date == now_utc.date().isoformat():
        candidate = candidate + timedelta(days=1)
    return candidate


def run_due_cycles(settings: Settings | None = None, *, now: datetime | None = None) -> list[ScheduleRunRecord]:
    """Execute all due, enabled automation cycles safely (supports 'interval' hours and 'daily' UTC clock)."""
    cfg = settings or Settings()
    store = SchedulerStore(cfg.db_path)
    now_utc = now or datetime.now(timezone.utc)
    today_str = now_utc.date().isoformat()
    recent = store.list_runs(limit=10)
    # Guard against concurrent overlapping headless ticks while a cycle is actively running
    for r in recent:
        if r.status == "RUNNING" and (now_utc - r.started_at).total_seconds() < 3600:
            return []

    results: list[ScheduleRunRecord] = []
    runner = DailyAutomationRunner(cfg)
    for cyc in store.list_cycles():
        if not cyc.enabled:
            continue
        if getattr(cyc, "cadence_mode", "daily") == "interval":
            interval_hrs = max(1, int(getattr(cyc, "cycle_interval_hours", 24) or 24))
            last_dt = getattr(cyc, "last_run_at", None)
            if last_dt is None:
                pref = f"{cyc.cycle_id[:10]}-"
                matched = next((r for r in recent if r.run_id.startswith(pref)), None)
                last_dt = matched.started_at if matched else None
            if last_dt is not None:
                last_utc = last_dt.astimezone(timezone.utc) if last_dt.tzinfo else last_dt.replace(tzinfo=timezone.utc)
                if (now_utc - last_utc).total_seconds() < interval_hrs * 3600:
                    continue
        else:
            if (now_utc.hour, now_utc.minute) < (cyc.daily_hour_utc, cyc.daily_minute_utc):
                continue
            if cyc.last_run_date == today_str:
                continue
        try:
            results.append(runner.run_once(cycle=cyc))
        except Exception:
            continue
    return results


def _vbs_launcher_path(settings: Settings) -> Path:
    return settings.cache_dir / "creatoros_autopilot_bg.vbs"


def get_background_service_status(settings: Settings | None = None) -> dict:
    """Inspect whether headless OS Task Scheduler autopilot is installed."""
    cfg = settings or Settings()
    supported = os.name == "nt"
    if not supported:
        return {
            "supported": False,
            "installed": False,
            "task_name": AUTOPILOT_TASK_NAME,
            "detail": "Run `creatoros autopilot-daemon` via systemd/cron on Linux/macOS.",
        }
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        ["schtasks.exe", "/Query", "/TN", AUTOPILOT_TASK_NAME, "/FO", "LIST"],
        capture_output=True,
        text=True,
        check=False,
        creationflags=flags,
    )
    installed = res.returncode == 0
    return {
        "supported": True,
        "installed": installed,
        "task_name": AUTOPILOT_TASK_NAME,
        "vbs_path": str(_vbs_launcher_path(cfg)),
        "detail": (
            "Active Windows background scheduler (checks due cycles every 5 minutes even when web UI is closed)"
            if installed
            else "Not installed yet — click Install Background Autopilot to run 24/7 even with browser closed."
        ),
    }


def install_windows_background_autopilot(settings: Settings | None = None) -> dict:
    """Install silent Windows Scheduled Task polling `creatoros autopilot-tick` every 5 minutes."""
    cfg = settings or Settings()
    if os.name != "nt":
        raise RuntimeError("Windows Scheduled Task installer only runs on Windows.")
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    vbs = _vbs_launcher_path(cfg)
    work = str(cfg.workspace_dir.resolve()).replace('"', '""')
    py_exe = str(Path(sys.executable).resolve()).replace('"', '""')
    vbs_content = (
        'Set shell = CreateObject("WScript.Shell")\n'
        f'shell.CurrentDirectory = "{work}"\n'
        f'shell.Run """{py_exe}"" -m creatoros.cli autopilot-tick", 0, False\n'
    )
    vbs.write_text(vbs_content, encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    tr_cmd = f'wscript.exe //B //Nologo "{vbs.resolve()}"'
    res = subprocess.run(
        [
            "schtasks.exe",
            "/Create",
            "/TN",
            AUTOPILOT_TASK_NAME,
            "/SC",
            "MINUTE",
            "/MO",
            "5",
            "/TR",
            tr_cmd,
            "/F",
        ],
        capture_output=True,
        text=True,
        check=False,
        creationflags=flags,
    )
    if res.returncode != 0:
        raise RuntimeError(f"schtasks failed: {res.stderr or res.stdout}")
    return get_background_service_status(cfg)


def uninstall_windows_background_autopilot(settings: Settings | None = None) -> dict:
    """Remove silent Windows Scheduled Task."""
    cfg = settings or Settings()
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["schtasks.exe", "/Delete", "/TN", AUTOPILOT_TASK_NAME, "/F"],
            capture_output=True,
            text=True,
            check=False,
            creationflags=flags,
        )
    _vbs_launcher_path(cfg).unlink(missing_ok=True)
    return get_background_service_status(cfg)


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
                run_due_cycles(self.settings)
            except Exception:
                continue
