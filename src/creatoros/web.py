"""Phase 3 Web Studio: FastAPI dashboard, REST API, video previewer, and background job runner."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from creatoros.analytics import YouTubeAnalyticsSync
from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore, PublishStore, SchedulerStore
from creatoros.ffmpeg_utils import supports_nvenc
from creatoros.intel import ChannelIntelligence
from creatoros.llm import LLMRouter, classify_story_mode, rewrite_existing_script, suggest_original_topics
from creatoros.models import (
    AspectRatio,
    AutomationCycle,
    JobStatus,
    Language,
    PublishStatus,
    SchedulerSettings,
    StoryMode,
    TopicIdea,
    TopicStatus,
    VideoScript,
    VisualStyle,
)
from creatoros.pipeline import VideoFactoryPipeline
from creatoros.qa import evaluate_production_readiness, evaluate_script_and_animation
from creatoros.scheduler import (
    BackgroundSchedulerThread,
    DailyAutomationRunner,
    auto_fill_topic_queue,
    collect_occupied_publish_times,
    compute_next_cycle_run_utc,
    compute_smart_publish_slot,
    get_background_service_status,
    install_windows_background_autopilot,
    reserve_smart_publish_slot,
    uninstall_windows_background_autopilot,
)
from creatoros.tts import ExpressiveVoiceEngine
from creatoros.youtube_publisher import (
    YouTubePublisher,
    disconnect_youtube,
    get_connected_channel_info,
    load_youtube_credentials,
    oauth_status,
    save_client_secrets_json,
    start_web_oauth_flow,
)


class CreateJobRequest(BaseModel):
    topic: str = Field(default="auto", min_length=1, max_length=140)
    aspect_ratio: AspectRatio = AspectRatio.SHORTS
    visual_style: VisualStyle = VisualStyle.RICKS_V11
    story_mode: StoryMode = StoryMode.AUTO
    style_profile: str | None = Field(default=None, max_length=32)
    language: Language = Language.HINGLISH
    voice: str | None = Field(default=None, max_length=32)
    custom_script: str | None = Field(default=None, max_length=6000)
    preserve_exact_script: bool = True
    use_llm_director: bool = True
    topic_id: str | None = None
    client_token: str | None = Field(default=None, max_length=64)


class RewriteJobRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=2000)
    language: Language = Language.HINGLISH
    voice: str = Field(default="Puck", max_length=32)
    rerender: bool = True


class UpdateBeatPatch(BaseModel):
    beat_id: str
    narration: str | None = None
    caption: str | None = None
    speak_mode: str | None = None
    arch_theme: str | None = None
    setting: str | None = None
    weather: str | None = None
    camera: str | None = None
    action: str | None = None


class UpdateScriptRequest(BaseModel):
    beats: list[UpdateBeatPatch]
    language: Language = Language.HINGLISH
    voice: str = Field(default="Puck", max_length=32)
    rerender: bool = True


class ChangeJobVoiceRequest(BaseModel):
    voice: str = Field(min_length=1, max_length=32)
    language: Language | None = None
    rerender: bool = True


class SyncChannelRequest(BaseModel):
    channel: str = Field(min_length=2, max_length=200)
    max_videos: int = Field(default=12, ge=1, le=30)
    fetch_transcripts: bool = True


class AnalyzeIntelRequest(BaseModel):
    niche: str = Field(
        default="Extreme Engineering, Disasters & Hidden Turning Points",
        min_length=3,
        max_length=140,
    )


class AnalyzeNicheRequest(BaseModel):
    niche: str = Field(min_length=2, max_length=140)
    language: Language = Language.HINGLISH
    story_mode: StoryMode = StoryMode.AUTO


class DefaultVoiceRequest(BaseModel):
    voice: str = Field(min_length=1, max_length=32)


class AudienceCritiqueRequest(BaseModel):
    use_llm: bool = True
    auto_fix: bool = False
    rerender: bool = False
    language: Language = Language.HINGLISH


class UploadJobRequest(BaseModel):
    privacy_status: PublishStatus = PublishStatus.PRIVATE
    scheduled_publish_at: str | None = None
    use_smart_slot: bool = False


class QueuePublishRequest(BaseModel):
    desired_publish_at: str | None = None
    privacy_status: Literal["private", "unlisted", "public", "scheduled"] = "scheduled"


class MoveQueueRequest(BaseModel):
    direction: Literal["up", "down"]


class SaveClientSecretRequest(BaseModel):
    secret_json: str = Field(min_length=10, max_length=20000)


class QueueTopicRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=220)
    angle: str = Field(default="Original viral animated story", max_length=200)


class FillTopicsRequest(BaseModel):
    count: int = Field(default=5, ge=1, le=10)
    niche: str | None = None
    language: Language | None = None


class UpdateTopicRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=220)
    angle: str | None = Field(default=None, max_length=200)


class CreateCycleRequest(SchedulerSettings):
    cycle_id: str | None = Field(default=None, max_length=32)
    name: str = Field(default="Daily Shorts Cycle", min_length=1, max_length=60)


class ProductionReviewRequest(BaseModel):
    use_vision: bool = True
    auto_upgrade: bool = False
    rerender: bool = False
    min_publish_score: int = Field(default=76, ge=0, le=100)
    language: Language = Language.HINGLISH


def _slugify(text: str) -> str:
    import re

    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug[:40] or "video"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create configured CreatorOS FastAPI application."""
    cfg = settings or Settings()
    bg_scheduler = BackgroundSchedulerThread(cfg)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        bg_scheduler.start()
        try:
            yield
        finally:
            bg_scheduler.stop()

    app = FastAPI(title="CreatorOS Web Studio", version="0.4.0", lifespan=lifespan)
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="creatoros-worker")
    active_lock = threading.Lock()
    render_states: dict[str, dict] = {}
    queue_order: list[str] = []
    recent_client_tokens: dict[str, str] = {}
    last_auto_submit_ts = 0.0
    last_auto_job_id: str | None = None
    automation_state: dict[str, object] = {
        "running": False,
        "percent": 0,
        "detail": "",
        "error": None,
    }

    def _queue_snapshot() -> tuple[dict | None, list[dict], list[str]]:
        now = time.time()
        with active_lock:
            active_item: dict | None = None
            queued_items: list[dict] = []
            running_ids: list[str] = []
            waiting_idx = 0
            for jid in queue_order:
                st = render_states.get(jid)
                if not st:
                    continue
                running_ids.append(jid)
                copy_st = dict(st)
                if copy_st["state"] == "running":
                    copy_st["queue_position"] = 0
                    copy_st["elapsed_sec"] = round(now - (copy_st["started_at"] or copy_st["queued_at"]), 1)
                    active_item = copy_st
                else:
                    waiting_idx += 1
                    copy_st["queue_position"] = waiting_idx
                    copy_st["elapsed_sec"] = round(now - copy_st["queued_at"], 1)
                    queued_items.append(copy_st)
            return active_item, queued_items, running_ids

    def _job_render_info(job_id: str, db_status: JobStatus) -> dict | None:
        now = time.time()
        with active_lock:
            st = render_states.get(job_id)
            if st:
                pos = 0
                if st["state"] != "running":
                    pos = sum(1 for qid in queue_order[: queue_order.index(job_id) + 1] if render_states.get(qid, {}).get("state") != "running")
                return {
                    **st,
                    "queue_position": pos,
                    "elapsed_sec": round(now - (st["started_at"] or st["queued_at"]), 1),
                }
        if db_status in (JobStatus.RESEARCHED, JobStatus.SCRIPTED, JobStatus.ASSETS_READY, JobStatus.RENDERED):
            return {
                "job_id": job_id,
                "state": "paused",
                "stage": db_status.value.lower(),
                "percent": 0,
                "detail": "Paused mid-pipeline (click Resume to continue)",
                "queue_position": -1,
                "elapsed_sec": 0,
            }
        return None

    def _run_job_bg(
        job_id: str,
        topic: str,
        aspect: AspectRatio,
        visual_style: VisualStyle,
        story_mode: StoryMode,
        language: Language,
        voice: str,
        custom_script: str | None,
        preserve_exact_script: bool,
        use_llm_director: bool,
        topic_id: str | None,
        style_profile: str | None = None,
    ) -> None:
        with active_lock:
            if job_id in render_states:
                render_states[job_id]["state"] = "running"
                render_states[job_id]["started_at"] = time.time()
                render_states[job_id]["stage"] = "research"
                render_states[job_id]["percent"] = 5
                render_states[job_id]["detail"] = "Starting pipeline worker..."

        def _on_progress(stage: str, pct: int, detail: str) -> None:
            with active_lock:
                st = render_states.get(job_id)
                if st is not None:
                    st["stage"] = stage
                    st["percent"] = pct
                    st["detail"] = detail

        try:
            pipeline = VideoFactoryPipeline(cfg)
            job, _, qa = pipeline.run(
                topic,
                aspect_ratio=aspect,
                visual_style=visual_style,
                story_mode=story_mode,
                language=language,
                voice=voice,
                custom_script=custom_script,
                preserve_exact_script=preserve_exact_script,
                use_llm_director=use_llm_director,
                job_id=job_id,
                style_profile=style_profile,
                progress_cb=_on_progress,
            )
            if topic_id and qa.passed:
                IntelStore(cfg.db_path).mark_topic_status(topic_id, TopicStatus.PRODUCED, job_id=job.job_id)
        except Exception:
            pass
        finally:
            with active_lock:
                render_states.pop(job_id, None)
                if job_id in queue_order:
                    queue_order.remove(job_id)

    def _enqueue_job(
        *,
        job_id: str,
        topic: str,
        aspect: AspectRatio,
        visual_style: VisualStyle,
        story_mode: StoryMode,
        language: Language,
        voice: str,
        custom_script: str | None,
        preserve_exact_script: bool,
        use_llm_director: bool,
        topic_id: str | None,
        style_profile: str | None = None,
        signature: str = "",
    ) -> int:
        with active_lock:
            if job_id in render_states:
                return queue_order.index(job_id)
            render_states[job_id] = {
                "job_id": job_id,
                "topic": topic,
                "state": "queued",
                "stage": "queued",
                "percent": 2,
                "detail": "Waiting in render queue..." if queue_order else "Starting render worker...",
                "queued_at": time.time(),
                "started_at": None,
                "signature": signature,
            }
            queue_order.append(job_id)
            pos = len(queue_order)
        executor.submit(
            _run_job_bg,
            job_id,
            topic,
            aspect,
            visual_style,
            story_mode,
            language,
            voice,
            custom_script,
            preserve_exact_script,
            use_llm_director,
            topic_id,
            style_profile,
        )
        return pos

    @app.get("/", response_class=HTMLResponse)
    def dashboard() -> HTMLResponse:
        return HTMLResponse(content=STUDIO_HTML, headers={"Cache-Control": "no-store"})

    @app.get("/api/health")
    def health() -> dict:
        ff_ok = False
        nvenc_ok = False
        try:
            ff = cfg.resolve_ffmpeg()
            ff_ok = ff.exists()
            nvenc_ok = supports_nvenc(ff)
        except FileNotFoundError:
            pass
        router = LLMRouter(cfg)
        try:
            providers = router.available_providers()
        finally:
            router.close()
        active_item, queued_items, running_ids = _queue_snapshot()
        sched_cfg = SchedulerStore(cfg.db_path).get_settings()
        oauth = oauth_status(cfg)
        return {
            "ffmpeg": ff_ok,
            "nvenc": nvenc_ok,
            "llm_providers": providers,
            "youtube_api_configured": bool(cfg.youtube_api_key),
            "youtube_connected": bool(oauth.get("token_present")),
            "automation_enabled": bool(sched_cfg.enabled),
            "automation_running": bool(automation_state.get("running")),
            "pexels_configured": bool(cfg.pexels_api_key),
            "default_voice": SchedulerStore(cfg.db_path).get_default_voice("Puck"),
            "running_jobs": running_ids,
            "active_render": active_item,
            "render_queue": queued_items,
        }

    @app.get("/api/settings/voice")
    def get_default_voice_setting() -> dict:
        return {"default_voice": SchedulerStore(cfg.db_path).get_default_voice("Puck")}

    @app.post("/api/settings/voice")
    def set_default_voice_setting(req: DefaultVoiceRequest) -> dict:
        saved = SchedulerStore(cfg.db_path).set_default_voice(req.voice)
        return {"default_voice": saved}

    @app.get("/api/assets/library")
    def list_procedural_asset_library() -> dict:
        from creatoros.asset_library import AssetLibraryStore

        return AssetLibraryStore(cfg.cache_dir).list_all()

    @app.delete("/api/assets/library/{kind}/{name}")
    def delete_procedural_asset(kind: str, name: str) -> dict:
        from creatoros.asset_library import AssetLibraryStore

        ok = AssetLibraryStore(cfg.cache_dir).delete(kind, name)
        if not ok:
            raise HTTPException(status_code=404, detail="Saved asset not found")
        return {"deleted": True, "kind": kind, "name": name}

    @app.get("/api/jobs")
    def list_jobs() -> list[dict]:
        store = JobStore(cfg.db_path)
        out = []
        for j in store.list_jobs(limit=50):
            row = j.model_dump(mode="json")
            row["render_progress"] = _job_render_info(j.job_id, j.status)
            out.append(row)
        return out

    def _read_job_meta(work_dir: Path) -> dict:
        meta_path = work_dir / "job_meta.json"
        if not meta_path.exists():
            return {}
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @app.get("/api/jobs/{job_id}")
    def get_job_detail(job_id: str) -> dict:
        store = JobStore(cfg.db_path)
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        work_dir = Path(job.work_dir)
        script_data = None
        qa_data = None
        audience_data = None
        if (work_dir / "script.json").exists():
            script_data = json.loads((work_dir / "script.json").read_text(encoding="utf-8"))
        if (work_dir / "qa_report.json").exists():
            qa_data = json.loads((work_dir / "qa_report.json").read_text(encoding="utf-8"))
        if (work_dir / "audience_report.json").exists():
            try:
                audience_data = json.loads((work_dir / "audience_report.json").read_text(encoding="utf-8"))
            except Exception:
                audience_data = None
        if audience_data is None and script_data is not None:
            try:
                sc_obj = VideoScript.model_validate(script_data)
                audience_data = evaluate_script_and_animation(sc_obj, niche=job.topic, use_llm=False).model_dump(mode="json")
            except Exception:
                audience_data = None
        pub_rec = PublishStore(cfg.db_path).get_by_job(job.job_id)
        vis_data = None
        if (work_dir / "visual_critique.json").exists():
            try:
                vis_data = json.loads((work_dir / "visual_critique.json").read_text(encoding="utf-8"))
            except Exception:
                vis_data = None
        prod_data = None
        if (work_dir / "production_review.json").exists():
            try:
                prod_data = json.loads((work_dir / "production_review.json").read_text(encoding="utf-8"))
            except Exception:
                prod_data = None
        return {
            "job": job.model_dump(mode="json"),
            "render_progress": _job_render_info(job.job_id, job.status),
            "has_video": (work_dir / "final_video.mp4").exists(),
            "has_thumbnail": (work_dir / "thumbnail.png").exists(),
            "meta": _read_job_meta(work_dir),
            "script": script_data,
            "qa": qa_data,
            "audience_report": audience_data,
            "visual_critique": vis_data,
            "production_review": prod_data,
            "published": pub_rec.model_dump(mode="json") if pub_rec else None,
            "in_publish_queue": PublishStore(cfg.db_path).is_queued(job.job_id),
        }

    def _resolve_studio_style(raw_style: VisualStyle | str | None, aspect: AspectRatio) -> VisualStyle:
        try:
            vs = raw_style if isinstance(raw_style, VisualStyle) else VisualStyle(str(raw_style or VisualStyle.RICKS_V11.value))
        except ValueError:
            vs = VisualStyle.RICKS_V11
        if aspect == AspectRatio.SHORTS and vs in (VisualStyle.REMOTION_KIT, VisualStyle.CARTOON):
            return VisualStyle.RICKS_V11
        return vs

    @app.post("/api/jobs")
    def create_job(req: CreateJobRequest) -> dict:
        nonlocal last_auto_submit_ts, last_auto_job_id
        store = JobStore(cfg.db_path)
        has_custom = bool(req.custom_script and req.custom_script.strip())
        chosen_topic = req.topic.strip()
        effective_mode = req.story_mode

        # Idempotent / anti-double-click guard for rapid identical requests
        if req.client_token and req.client_token in recent_client_tokens:
            existing = store.get_job(recent_client_tokens[req.client_token])
            if existing:
                return {"job": existing.model_dump(mode="json"), "queued": False, "already_running": True}

        if chosen_topic.lower() in ("", "auto") and not has_custom:
            with active_lock:
                if (time.time() - last_auto_submit_ts) < 5.0 and last_auto_job_id and last_auto_job_id in render_states:
                    dup = store.get_job(last_auto_job_id)
                    if dup:
                        return {"job": dup.model_dump(mode="json"), "queued": False, "already_running": True}

        if has_custom:
            if req.preserve_exact_script:
                effective_mode = StoryMode.CUSTOM
            if chosen_topic.lower() in ("", "auto"):
                chosen_topic = req.custom_script.strip().splitlines()[0][:60]
        elif chosen_topic.lower() in ("", "auto"):
            past = {j.topic for j in store.list_jobs(limit=100)}
            pick_mode = req.story_mode.value
            chosen_topic = suggest_original_topics(
                cfg,
                exclude_topics=past,
                count=1,
                story_mode=pick_mode,
                language=req.language.value,
            )[0]
            if req.story_mode == StoryMode.AUTO:
                effective_mode = StoryMode(classify_story_mode(chosen_topic, "auto"))

        sig = f"{chosen_topic.strip().lower()}|{effective_mode.value}|{req.language.value}|{(req.custom_script or '').strip()}"
        with active_lock:
            for existing_id, st in render_states.items():
                if st.get("signature") == sig:
                    dup_job = store.get_job(existing_id)
                    if dup_job:
                        return {
                            "job": dup_job.model_dump(mode="json"),
                            "queued": False,
                            "already_running": True,
                            "message": "This exact video is already rendering/queued.",
                        }

        chosen_voice = (req.voice or "").strip() or SchedulerStore(cfg.db_path).get_default_voice("Puck")
        job_id = f"{_slugify(chosen_topic)}-{uuid.uuid4().hex[:6]}"
        work_dir = cfg.output_dir / job_id
        effective_req_style = _resolve_studio_style(req.visual_style, req.aspect_ratio)
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "job_meta.json").write_text(
            json.dumps(
                {
                    "story_mode": effective_mode.value,
                    "voice": chosen_voice,
                    "language": req.language.value,
                    "visual_style": effective_req_style.value,
                    "style_profile": (req.style_profile or "").strip() or None,
                }
            ),
            encoding="utf-8",
        )
        job = store.create_job(job_id, chosen_topic, work_dir, aspect_ratio=req.aspect_ratio)
        if req.topic_id:
            IntelStore(cfg.db_path).mark_topic_status(req.topic_id, TopicStatus.PRODUCED, job_id=job_id)

        pos = _enqueue_job(
            job_id=job_id,
            topic=chosen_topic,
            aspect=req.aspect_ratio,
            visual_style=effective_req_style,
            story_mode=effective_mode,
            language=req.language,
            voice=chosen_voice,
            custom_script=req.custom_script,
            preserve_exact_script=req.preserve_exact_script,
            use_llm_director=req.use_llm_director,
            topic_id=req.topic_id,
            style_profile=(req.style_profile or "").strip() or None,
            signature=sig,
        )
        with active_lock:
            if req.client_token:
                recent_client_tokens[req.client_token] = job_id
            if req.topic.strip().lower() in ("", "auto") and not has_custom:
                last_auto_submit_ts = time.time()
                last_auto_job_id = job_id
        return {"job": job.model_dump(mode="json"), "queued": True, "queue_position": pos}

    def _clear_render_cache(work_dir: Path, *, wipe_audio: bool = True) -> None:
        for rel in (
            "aligned_beats.json",
            "subtitles.ass",
            "final_video.mp4",
            "ricks_v11_raw.mp4",
            "ricks_v11_gates.json",
            "remotion_raw.mp4",
            "remotion_gates.json",
            "stitched_silent.mp4",
            "thumbnail.png",
            "qa_report.json",
            "visual_critique.json",
            "production_review.json",
        ):
            (work_dir / rel).unlink(missing_ok=True)
        vis_dir = work_dir / "visuals"
        if vis_dir.exists():
            for mp4 in vis_dir.glob("*.mp4"):
                mp4.unlink(missing_ok=True)
        if wipe_audio:
            (work_dir / "audio" / "narration.wav").unlink(missing_ok=True)

    @app.post("/api/jobs/{job_id}/rewrite")
    def rewrite_job(job_id: str, req: RewriteJobRequest) -> dict:
        with active_lock:
            if job_id in render_states:
                raise HTTPException(status_code=409, detail="This video is currently rendering. Please wait for it to finish.")
        store = JobStore(cfg.db_path)
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        work_dir = Path(job.work_dir)
        script_path = work_dir / "script.json"
        if not script_path.exists():
            raise HTTPException(status_code=400, detail="Job has no script.json yet")
        current = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        updated = rewrite_existing_script(current, req.instruction, cfg, language=req.language.value)
        script_path.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
        (work_dir / "audience_report.json").unlink(missing_ok=True)
        if req.rerender:
            saved_meta = _read_job_meta(work_dir)
            saved_style = _resolve_studio_style(saved_meta.get("visual_style"), job.aspect_ratio)
            _clear_render_cache(work_dir)
            _enqueue_job(
                job_id=job.job_id,
                topic=job.topic,
                aspect=job.aspect_ratio,
                visual_style=saved_style,
                story_mode=StoryMode.CUSTOM,
                language=req.language,
                voice=req.voice,
                custom_script=None,
                preserve_exact_script=True,
                use_llm_director=True,
                topic_id=None,
            )
        return {"script": updated.model_dump(mode="json"), "rerendering": req.rerender}

    @app.put("/api/jobs/{job_id}/script")
    def update_job_script(job_id: str, req: UpdateScriptRequest) -> dict:
        with active_lock:
            if req.rerender and job_id in render_states:
                raise HTTPException(status_code=409, detail="This video is currently rendering. Please wait for it to finish.")
        store = JobStore(cfg.db_path)
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        work_dir = Path(job.work_dir)
        script_path = work_dir / "script.json"
        if not script_path.exists():
            raise HTTPException(status_code=400, detail="Job has no script.json yet")
        script_obj = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        patch_map = {b.beat_id: b for b in req.beats}
        for beat in script_obj.beats:
            p = patch_map.get(beat.beat_id)
            if not p:
                continue
            if p.narration is not None and p.narration.strip():
                beat.narration = p.narration.strip()
            if p.caption is not None:
                beat.caption = p.caption.strip()
            if p.speak_mode in ("narrator", "dialogue"):
                beat.speak_mode = p.speak_mode  # type: ignore[assignment]
            if p.arch_theme is not None:
                beat.arch_theme = p.arch_theme
            if p.setting is not None:
                beat.setting = p.setting
            if p.weather is not None:
                beat.weather = p.weather
            if p.camera is not None:
                beat.camera = p.camera
            if p.action is not None:
                beat.action = p.action
        script_path.write_text(script_obj.model_dump_json(indent=2), encoding="utf-8")
        if req.rerender:
            saved_meta = _read_job_meta(work_dir)
            saved_style = _resolve_studio_style(saved_meta.get("visual_style"), job.aspect_ratio)
            _clear_render_cache(work_dir)
            _enqueue_job(
                job_id=job.job_id,
                topic=job.topic,
                aspect=job.aspect_ratio,
                visual_style=saved_style,
                story_mode=StoryMode.CUSTOM,
                language=req.language,
                voice=req.voice,
                custom_script=None,
                preserve_exact_script=True,
                use_llm_director=True,
                topic_id=None,
            )
        return {"script": script_obj.model_dump(mode="json"), "rerendering": req.rerender}

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str, fresh: bool = False) -> dict:
        store = JobStore(cfg.db_path)
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        with active_lock:
            if job_id in render_states:
                return {"job": job.model_dump(mode="json"), "queued": False, "already_running": True}
        work_dir = Path(job.work_dir)
        if fresh:
            _clear_render_cache(work_dir)
        saved_meta = _read_job_meta(work_dir)
        try:
            saved_mode = StoryMode(saved_meta.get("story_mode", StoryMode.AUTO.value))
        except ValueError:
            saved_mode = StoryMode.AUTO
        try:
            saved_lang = Language(saved_meta.get("language", Language.HINGLISH.value))
        except ValueError:
            saved_lang = Language.HINGLISH
        saved_style = _resolve_studio_style(saved_meta.get("visual_style"), job.aspect_ratio)
        pos = _enqueue_job(
            job_id=job.job_id,
            topic=job.topic,
            aspect=job.aspect_ratio,
            visual_style=saved_style,
            story_mode=saved_mode,
            language=saved_lang,
            voice=str(saved_meta.get("voice") or "Puck"),
            custom_script=None,
            preserve_exact_script=True,
            use_llm_director=True,
            topic_id=None,
        )
        return {"job": job.model_dump(mode="json"), "queued": True, "queue_position": pos}

    @app.post("/api/jobs/{job_id}/voice")
    def change_job_voice(job_id: str, req: ChangeJobVoiceRequest) -> dict:
        with active_lock:
            if job_id in render_states:
                raise HTTPException(status_code=409, detail="This video is currently rendering. Please wait for it to finish.")
        store = JobStore(cfg.db_path)
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        work_dir = Path(job.work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        saved_meta = _read_job_meta(work_dir)
        new_voice = req.voice.strip()
        saved_meta["voice"] = new_voice
        if req.language is not None:
            saved_meta["language"] = req.language.value
        saved_meta.pop("voice_engine", None)
        saved_meta.pop("voice_error", None)
        (work_dir / "job_meta.json").write_text(json.dumps(saved_meta, indent=2), encoding="utf-8")

        try:
            saved_mode = StoryMode(saved_meta.get("story_mode", StoryMode.AUTO.value))
        except ValueError:
            saved_mode = StoryMode.AUTO
        try:
            saved_lang = Language(saved_meta.get("language", Language.HINGLISH.value))
        except ValueError:
            saved_lang = Language.HINGLISH
        saved_style = _resolve_studio_style(saved_meta.get("visual_style"), job.aspect_ratio)

        pos = 0
        if req.rerender:
            _clear_render_cache(work_dir, wipe_audio=True)
            pos = _enqueue_job(
                job_id=job.job_id,
                topic=job.topic,
                aspect=job.aspect_ratio,
                visual_style=saved_style,
                story_mode=saved_mode,
                language=saved_lang,
                voice=new_voice,
                custom_script=None,
                preserve_exact_script=(work_dir / "script.json").exists(),
                use_llm_director=True,
                topic_id=None,
            )
        return {
            "job": job.model_dump(mode="json"),
            "voice": new_voice,
            "language": saved_lang.value,
            "rerendering": req.rerender,
            "queue_position": pos,
        }

    @app.post("/api/jobs/{job_id}/critique")
    def critique_job(job_id: str, req: AudienceCritiqueRequest) -> dict:
        store = JobStore(cfg.db_path)
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        work_dir = Path(job.work_dir)
        script_path = work_dir / "script.json"
        if not script_path.exists():
            raise HTTPException(status_code=400, detail="Wait for storyboard generation before running audience critique.")
        saved_meta = _read_job_meta(work_dir)
        lang_str = str(saved_meta.get("language") or req.language.value or "en")
        mode_str = str(saved_meta.get("story_mode") or "auto")
        script_obj = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        report = evaluate_script_and_animation(
            script_obj,
            settings=cfg,
            niche=job.topic,
            story_mode=mode_str,
            language=lang_str,
            use_llm=req.use_llm,
        )
        polished = False
        rerendering = False
        if req.auto_fix:
            fix_items = report.issues + report.suggested_fixes
            instruction = (
                "Upgrade this storyboard for maximum audience retention, scroll-stop Beat 1 hook (<=14 words), "
                "clear cause-and-effect beats, varied camera angles, expressive character actions/cues, and visible 3D story objects"
                + (f": {'; '.join(fix_items[:5])}" if fix_items else ".")
            )
            script_obj = rewrite_existing_script(script_obj, instruction, cfg, language=lang_str)
            script_path.write_text(script_obj.model_dump_json(indent=2), encoding="utf-8")
            report = evaluate_script_and_animation(
                script_obj,
                settings=cfg,
                niche=job.topic,
                story_mode=mode_str,
                language=lang_str,
                use_llm=False,
            )
            polished = True
            if req.rerender:
                with active_lock:
                    if job_id in render_states:
                        raise HTTPException(status_code=409, detail="This video is currently rendering.")
                try:
                    saved_lang = Language(lang_str)
                except ValueError:
                    saved_lang = Language.HINGLISH
                try:
                    saved_mode = StoryMode(mode_str)
                except ValueError:
                    saved_mode = StoryMode.AUTO
                saved_style = _resolve_studio_style(saved_meta.get("visual_style"), job.aspect_ratio)
                _clear_render_cache(work_dir, wipe_audio=True)
                _enqueue_job(
                    job_id=job.job_id,
                    topic=job.topic,
                    aspect=job.aspect_ratio,
                    visual_style=saved_style,
                    story_mode=saved_mode,
                    language=saved_lang,
                    voice=str(saved_meta.get("voice") or SchedulerStore(cfg.db_path).get_default_voice("Puck")),
                    custom_script=None,
                    preserve_exact_script=True,
                    use_llm_director=True,
                    topic_id=None,
                )
                rerendering = True
        (work_dir / "audience_report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
        vis_path = work_dir / "visual_critique.json"
        vis_report = None
        if vis_path.exists():
            try:
                vis_report = json.loads(vis_path.read_text(encoding="utf-8"))
            except Exception:
                vis_report = None
        return {
            "audience_report": report.model_dump(mode="json"),
            "visual_critique": vis_report,
            "script": script_obj.model_dump(mode="json"),
            "polished": polished,
            "rerendering": rerendering,
        }

    @app.post("/api/jobs/{job_id}/production-review")
    def production_review_job(job_id: str, req: ProductionReviewRequest) -> dict:
        store = JobStore(cfg.db_path)
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        work_dir = Path(job.work_dir)
        script_path = work_dir / "script.json"
        if not script_path.exists():
            raise HTTPException(status_code=400, detail="Generate video script/assets before running pre-publish inspection.")
        saved_meta = _read_job_meta(work_dir)
        lang_str = str(saved_meta.get("language") or req.language.value or "en")
        mode_str = str(saved_meta.get("story_mode") or "auto")
        script_obj = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        aligned_list = None
        if (work_dir / "aligned_beats.json").exists():
            try:
                from creatoros.models import AlignedBeat

                aligned_list = [AlignedBeat.model_validate(x) for x in json.loads((work_dir / "aligned_beats.json").read_text(encoding="utf-8"))]
            except Exception:
                aligned_list = None
        qa_obj = None
        if (work_dir / "qa_report.json").exists():
            try:
                from creatoros.models import QAReport

                qa_obj = QAReport.model_validate_json((work_dir / "qa_report.json").read_text(encoding="utf-8"))
            except Exception:
                qa_obj = None

        review = evaluate_production_readiness(
            script_obj,
            aligned_list,
            work_dir / "visuals",
            qa_report=qa_obj,
            settings=cfg,
            niche=job.topic,
            language=lang_str,
            min_publish_score=req.min_publish_score,
            use_vision=req.use_vision,
        )
        upgraded = False
        rerendering = False
        if req.auto_upgrade and not review.approved_for_publish:
            bad_notes = [n["note"] for n in review.beat_notes if n.get("status") == "IMPROVE"]
            directive = (
                "Upgrade this Short to full production publish quality (punchy scroll-stop hook, tight 20-30s pacing, "
                "seamless loop ending, proper narrator vs character dialogue switching, story-grounded acting & varied cameras): "
                + "; ".join((review.blockers + bad_notes)[:5])
            )
            script_obj = rewrite_existing_script(script_obj, directive, cfg, language=lang_str)
            script_path.write_text(script_obj.model_dump_json(indent=2), encoding="utf-8")
            upgraded = True
            review = evaluate_production_readiness(
                script_obj,
                None,
                work_dir / "visuals",
                settings=cfg,
                niche=job.topic,
                language=lang_str,
                min_publish_score=req.min_publish_score,
                use_vision=False,
                improvements_applied=[f"Director auto-upgraded blockers: {'; '.join(review.blockers[:2])}"],
            )
            if req.rerender:
                with active_lock:
                    if job_id in render_states:
                        raise HTTPException(status_code=409, detail="This video is currently rendering.")
                try:
                    saved_lang = Language(lang_str)
                except ValueError:
                    saved_lang = Language.HINGLISH
                try:
                    saved_mode = StoryMode(mode_str)
                except ValueError:
                    saved_mode = StoryMode.AUTO
                saved_style = _resolve_studio_style(saved_meta.get("visual_style"), job.aspect_ratio)
                _clear_render_cache(work_dir, wipe_audio=True)
                _enqueue_job(
                    job_id=job.job_id,
                    topic=job.topic,
                    aspect=job.aspect_ratio,
                    visual_style=saved_style,
                    story_mode=saved_mode,
                    language=saved_lang,
                    voice=str(saved_meta.get("voice") or SchedulerStore(cfg.db_path).get_default_voice("Puck")),
                    custom_script=None,
                    preserve_exact_script=True,
                    use_llm_director=True,
                    topic_id=None,
                )
                rerendering = True

        (work_dir / "production_review.json").write_text(review.model_dump_json(indent=2), encoding="utf-8")
        return {
            "production_review": review.model_dump(mode="json"),
            "upgraded": upgraded,
            "rerendering": rerendering,
        }

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str) -> dict:
        with active_lock:
            if job_id in render_states:
                raise HTTPException(status_code=409, detail="Cannot delete a job while it is actively rendering")
        store = JobStore(cfg.db_path)
        removed = store.delete_job(job_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Job not found")
        work_dir = Path(removed.work_dir).resolve()
        out_root = cfg.output_dir.resolve()
        if out_root in work_dir.parents and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        return {"deleted": job_id}

    @app.get("/api/jobs/{job_id}/video")
    def get_job_video(job_id: str) -> FileResponse:
        job = JobStore(cfg.db_path).get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        video = Path(job.work_dir) / "final_video.mp4"
        if not video.is_file():
            raise HTTPException(status_code=404, detail="Rendered video not found")
        return FileResponse(path=str(video), media_type="video/mp4", filename=f"{job_id}.mp4")

    @app.get("/api/jobs/{job_id}/thumbnail")
    def get_job_thumbnail(job_id: str) -> FileResponse:
        job = JobStore(cfg.db_path).get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        thumb = Path(job.work_dir) / "thumbnail.png"
        if not thumb.is_file():
            raise HTTPException(status_code=404, detail="Thumbnail not found")
        return FileResponse(path=str(thumb), media_type="image/png", filename=f"{job_id}_thumb.png")

    @app.get("/api/voices/preview")
    def preview_voice(voice: str = "Puck", language: str = "hinglish", story_mode: str = "auto") -> FileResponse:
        try:
            wav_path, engine_used = ExpressiveVoiceEngine(cfg).synthesize_voice_preview(
                voice=voice,
                language=language,
                story_mode=story_mode,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Voice preview failed: {exc}") from exc
        return FileResponse(
            path=str(wav_path),
            media_type="audio/wav",
            filename=wav_path.name,
            headers={"X-Voice-Engine": engine_used, "Cache-Control": "no-store"},
        )

    @app.get("/api/intel")
    def get_intel() -> dict:
        store = IntelStore(cfg.db_path)
        return {
            "channels": [c.model_dump(mode="json") for c in store.list_channels()],
            "videos": [v.model_dump(mode="json") for v in store.list_channel_videos(limit=30)],
            "patterns": [p.model_dump(mode="json") for p in store.list_patterns(limit=12)],
            "topics": [t.model_dump(mode="json") for t in store.list_topics(limit=30)],
        }

    @app.post("/api/intel/sync")
    def sync_channel(req: SyncChannelRequest) -> dict:
        intel = ChannelIntelligence(cfg)
        try:
            ch, vids = intel.sync_channel(
                req.channel,
                max_videos=req.max_videos,
                fetch_transcripts=req.fetch_transcripts,
            )
            return {"channel": ch.model_dump(mode="json"), "videos_synced": len(vids)}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/intel/analyze")
    def analyze_intel(req: AnalyzeIntelRequest) -> dict:
        intel = ChannelIntelligence(cfg)
        try:
            patterns, ideas = intel.generate_insights(niche=req.niche)
            return {
                "patterns": [p.model_dump(mode="json") for p in patterns],
                "topic_ideas": [t.model_dump(mode="json") for t in ideas],
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/intel/analyze-niche")
    def analyze_niche(req: AnalyzeNicheRequest) -> dict:
        intel = ChannelIntelligence(cfg)
        try:
            report = intel.analyze_niche(
                req.niche,
                language=req.language.value,
                story_mode_hint=req.story_mode.value,
            )
            return report.model_dump(mode="json")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/publish")
    def get_publish_and_analytics() -> dict:
        store = PublishStore(cfg.db_path)
        intel = IntelStore(cfg.db_path)
        syncer = YouTubeAnalyticsSync(cfg)
        oauth = oauth_status(cfg)
        channel = get_connected_channel_info(cfg) if oauth.get("token_present") else None
        snapshot = syncer.get_cached_snapshot()
        cur_cid = (channel or {}).get("channel_id")
        snap_cid = (snapshot.get("channel_summary") or {}).get("channel_id") if snapshot else None
        if cur_cid and snap_cid and snap_cid != cur_cid:
            syncer.clear_cached_snapshot()
            try:
                snapshot = syncer.sync_full().get("snapshot") or {}
            except Exception:
                snapshot = {}

        published_rows = store.list_published_videos(limit=30)
        perf_rows = store.list_performance(limit=30)
        if cur_cid and snapshot and (snapshot.get("channel_summary") or {}).get("channel_id") == cur_cid:
            chan_vids = {v.get("youtube_video_id") for v in (snapshot.get("videos") or [])}
            published_rows = [p for p in published_rows if p.youtube_video_id in chan_vids]
            perf_rows = [m for m in perf_rows if m.youtube_video_id in chan_vids]

        return {
            "oauth": oauth,
            "channel": channel,
            "published": [p.model_dump(mode="json") for p in published_rows],
            "performance": [m.model_dump(mode="json") for m in perf_rows],
            "analytics": snapshot,
            "patterns_count": len(intel.list_patterns()),
        }

    @app.post("/api/youtube/client-secret")
    def save_yt_client_secret(req: SaveClientSecretRequest) -> dict:
        try:
            dest = save_client_secrets_json(cfg, req.secret_json)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"saved": True, "path": str(dest), "oauth": oauth_status(cfg)}

    @app.post("/api/youtube/auth")
    def authorize_youtube() -> dict:
        try:
            res = start_web_oauth_flow(cfg, open_browser=False)
            channel = get_connected_channel_info(cfg) if res.get("authorized") else None
            return {
                "authorized": bool(res.get("authorized")),
                "auth_url": res.get("auth_url"),
                "oauth": oauth_status(cfg),
                "channel": channel,
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/youtube/disconnect")
    def disconnect_yt() -> dict:
        disconnected = disconnect_youtube(cfg)
        YouTubeAnalyticsSync(cfg).clear_cached_snapshot()
        return {"disconnected": disconnected, "oauth": oauth_status(cfg)}

    @app.post("/api/jobs/{job_id}/upload")
    def upload_job(job_id: str, req: UploadJobRequest) -> dict:
        try:
            sched_cfg = SchedulerStore(cfg.db_path).get_effective_settings()
            pub_at = req.scheduled_publish_at
            slot_reason: str | None = None
            privacy = req.privacy_status
            if req.use_smart_slot or (pub_at == "auto"):
                privacy = PublishStatus.PRIVATE
                slot_dt, slot_reason = reserve_smart_publish_slot(
                    cfg,
                    min_delay_hours=sched_cfg.schedule_delay_hours,
                    gap_hours=sched_cfg.publish_gap_hours,
                    requested_iso=None if pub_at in (None, "", "auto") else pub_at,
                    preferred_time_utc=getattr(sched_cfg, "preferred_publish_time_utc", ""),
                )
                pub_at = slot_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            rec = YouTubePublisher(cfg).upload_job(
                job_id,
                privacy_status=privacy,
                scheduled_publish_at=pub_at,
            )
            PublishStore(cfg.db_path).remove_from_queue(job_id)
            return {"published": rec.model_dump(mode="json"), "slot_reason": slot_reason}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/publish/next-slot")
    def get_next_smart_slot(requested_iso: str | None = None) -> dict:
        sched_cfg = SchedulerStore(cfg.db_path).get_effective_settings()
        occ = collect_occupied_publish_times(cfg)
        slot_dt, reason = compute_smart_publish_slot(
            cfg,
            min_delay_hours=sched_cfg.schedule_delay_hours,
            gap_hours=sched_cfg.publish_gap_hours,
            requested_iso=requested_iso,
            preferred_time_utc=getattr(sched_cfg, "preferred_publish_time_utc", ""),
            occupied=occ,
        )
        return {
            "next_publish_at": slot_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "slot_reason": reason,
            "gap_hours": sched_cfg.publish_gap_hours,
            "preferred_publish_time_utc": getattr(sched_cfg, "preferred_publish_time_utc", ""),
            "occupied_count": len(occ),
        }

    def _build_publish_queue_payload() -> dict:
        pub_store = PublishStore(cfg.db_path)
        sched_cfg = SchedulerStore(cfg.db_path).get_effective_settings()
        q_items = pub_store.list_queue()
        sim_occ = collect_occupied_publish_times(cfg, include_queue=False)
        projected: list[dict] = []
        queued_ids: set[str] = set()
        for it in q_items:
            queued_ids.add(it.job_id)
            slot_dt, reason = compute_smart_publish_slot(
                cfg,
                min_delay_hours=sched_cfg.schedule_delay_hours,
                gap_hours=sched_cfg.publish_gap_hours,
                requested_iso=it.desired_publish_at,
                preferred_time_utc=getattr(sched_cfg, "preferred_publish_time_utc", ""),
                occupied=sim_occ,
            )
            sim_occ.append(slot_dt)
            sim_occ.sort()
            row = it.model_dump(mode="json")
            row["projected_publish_at"] = slot_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            row["slot_reason"] = reason
            projected.append(row)

        ready_jobs = [j for j in JobStore(cfg.db_path).list_jobs(limit=60) if j.status == JobStatus.QA_PASSED]
        ready_videos = [
            {
                "job_id": j.job_id,
                "title": j.topic,
                "aspect_ratio": j.aspect_ratio.value,
                "created_at": j.created_at.isoformat(),
                "in_queue": j.job_id in queued_ids,
            }
            for j in ready_jobs
            if pub_store.get_by_job(j.job_id) is None
        ]
        return {
            "queue": projected,
            "ready_videos": ready_videos,
            "gap_hours": sched_cfg.publish_gap_hours,
        }

    @app.get("/api/publish/queue")
    def get_publish_queue() -> dict:
        return _build_publish_queue_payload()

    @app.post("/api/jobs/{job_id}/queue-schedule")
    def queue_job_for_publish(job_id: str, req: QueuePublishRequest) -> dict:
        job = JobStore(cfg.db_path).get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if job.status != JobStatus.QA_PASSED:
            raise HTTPException(status_code=400, detail=f"Job status is {job.status.value}; QA_PASSED required to schedule.")
        if PublishStore(cfg.db_path).get_by_job(job_id) is not None:
            raise HTTPException(status_code=400, detail="This video was already uploaded to YouTube.")
        PublishStore(cfg.db_path).enqueue_publish(
            job_id,
            desired_publish_at=req.desired_publish_at,
            privacy_status=req.privacy_status,
        )
        return _build_publish_queue_payload()

    @app.post("/api/publish/queue/{job_id}/move")
    def move_publish_queue(job_id: str, req: MoveQueueRequest) -> dict:
        PublishStore(cfg.db_path).reorder_queue(job_id, req.direction)
        return _build_publish_queue_payload()

    @app.delete("/api/publish/queue/{job_id}")
    def remove_publish_queue(job_id: str) -> dict:
        removed = PublishStore(cfg.db_path).remove_from_queue(job_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Queue item not found")
        return _build_publish_queue_payload()

    @app.delete("/api/publish/queue")
    def clear_publish_queue_all() -> dict:
        cleared = PublishStore(cfg.db_path).clear_queue()
        payload = _build_publish_queue_payload()
        payload["cleared"] = cleared
        return payload

    @app.post("/api/jobs/{job_id}/upgrade-description")
    def upgrade_job_youtube_description(job_id: str) -> dict:
        try:
            new_desc = YouTubePublisher(cfg).update_video_metadata(job_id)
            return {"updated": True, "description": new_desc}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/analytics/sync")
    def sync_analytics() -> dict:
        try:
            full = YouTubeAnalyticsSync(cfg).sync_full()
            rows = full["records"]
            snap = full["snapshot"]
            return {
                "synced": len(rows) or len(snap.get("videos") or []),
                "performance": [r.model_dump(mode="json") for r in rows],
                "analytics": snap,
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/automation")
    def get_automation() -> dict:
        store = SchedulerStore(cfg.db_path)
        intel = IntelStore(cfg.db_path)
        pub_store = PublishStore(cfg.db_path)
        s = store.get_effective_settings()
        cycles = store.list_cycles()
        now = datetime.now(timezone.utc)
        enabled_cycles = [c for c in cycles if c.enabled]
        if enabled_cycles:
            candidate = min(compute_next_cycle_run_utc(c, now=now) for c in enabled_cycles)
        elif cycles:
            candidate = compute_next_cycle_run_utc(cycles[0], now=now)
        else:
            candidate = now.replace(hour=s.daily_hour_utc, minute=s.daily_minute_utc, second=0, microsecond=0)
            if candidate <= now:
                candidate = candidate + timedelta(days=1)
        ready_jobs = [j for j in JobStore(cfg.db_path).list_jobs(limit=50) if j.status == JobStatus.QA_PASSED]
        unuploaded = [j for j in ready_jobs if pub_store.get_by_job(j.job_id) is None]
        with active_lock:
            live = dict(automation_state)
        q_payload = _build_publish_queue_payload()
        return {
            "settings": s.model_dump(mode="json"),
            "cycles": [c.model_dump(mode="json") for c in cycles],
            "background_service": get_background_service_status(cfg),
            "runs": [r.model_dump(mode="json") for r in store.list_runs(limit=20)],
            "pending_topics": [t.model_dump(mode="json") for t in intel.list_topics(status=TopicStatus.PENDING, limit=25)],
            "ready_to_upload_count": len(unuploaded),
            "publish_queue": q_payload["queue"],
            "ready_videos": q_payload["ready_videos"],
            "live_state": live,
            "next_run_utc": candidate.isoformat(),
        }

    @app.put("/api/automation")
    def update_automation(req: SchedulerSettings) -> dict:
        saved = SchedulerStore(cfg.db_path).save_settings(req)
        return {"settings": saved.model_dump(mode="json")}

    @app.get("/api/automation/cycles")
    def list_automation_cycles() -> dict:
        cycles = SchedulerStore(cfg.db_path).list_cycles()
        return {"cycles": [c.model_dump(mode="json") for c in cycles]}

    @app.post("/api/automation/cycles")
    def create_automation_cycle(req: CreateCycleRequest) -> dict:
        cid = (req.cycle_id or "").strip() or f"cyc-{uuid.uuid4().hex[:6]}"
        data = req.model_dump()
        data["cycle_id"] = cid
        cyc = AutomationCycle.model_validate(data)
        saved = SchedulerStore(cfg.db_path).upsert_cycle(cyc)
        return {"cycle": saved.model_dump(mode="json")}

    @app.put("/api/automation/cycles/{cycle_id}")
    def update_automation_cycle(cycle_id: str, req: CreateCycleRequest) -> dict:
        store = SchedulerStore(cfg.db_path)
        existing = store.get_cycle(cycle_id)
        data = req.model_dump()
        data["cycle_id"] = cycle_id
        data["last_run_date"] = existing.last_run_date if existing else None
        data["last_run_at"] = existing.last_run_at if existing else None
        cyc = AutomationCycle.model_validate(data)
        saved = store.upsert_cycle(cyc)
        return {"cycle": saved.model_dump(mode="json")}

    @app.delete("/api/automation/cycles/{cycle_id}")
    def delete_automation_cycle(cycle_id: str) -> dict:
        removed = SchedulerStore(cfg.db_path).delete_cycle(cycle_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Cycle not found")
        return {"deleted": cycle_id}

    @app.post("/api/automation/cycles/{cycle_id}/run")
    def run_specific_cycle(cycle_id: str) -> dict:
        cyc = SchedulerStore(cfg.db_path).get_cycle(cycle_id)
        if not cyc:
            raise HTTPException(status_code=404, detail="Cycle not found")
        with active_lock:
            if automation_state.get("running"):
                return {"queued": False, "already_running": True}
            automation_state.update({"running": True, "percent": 5, "detail": f"Starting cycle '{cyc.name}'...", "error": None})

        def _bg_cyc() -> None:
            def _on_prog(pct: int, msg: str) -> None:
                with active_lock:
                    automation_state.update({"percent": pct, "detail": msg})

            try:
                DailyAutomationRunner(cfg).run_once(cycle=cyc, progress_cb=_on_prog)
                with active_lock:
                    automation_state.update({"running": False, "percent": 100, "detail": f"Cycle '{cyc.name}' completed!"})
            except Exception as exc:
                with active_lock:
                    automation_state.update({"running": False, "error": str(exc), "detail": f"Failed: {exc}"})

        executor.submit(_bg_cyc)
        return {"queued": True, "cycle_id": cycle_id}

    @app.get("/api/automation/background-service")
    def get_bg_service() -> dict:
        return get_background_service_status(cfg)

    @app.post("/api/automation/background-service/install")
    def install_bg_service() -> dict:
        try:
            return install_windows_background_autopilot(cfg)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/automation/background-service")
    def remove_bg_service() -> dict:
        return uninstall_windows_background_autopilot(cfg)

    @app.post("/api/automation/topics")
    def add_automation_topic(req: QueueTopicRequest) -> dict:
        topic_text = req.topic.strip()
        tid = hashlib.sha1(topic_text.lower().encode()).hexdigest()[:12]
        idea = TopicIdea(
            topic_id=tid,
            topic=topic_text,
            angle=req.angle.strip() or "Original viral animated story",
            hook_concept=f"Animated story: {topic_text}",
            source_channel_title="Manual Queue",
            score=0.95,
            status=TopicStatus.PENDING,
        )
        IntelStore(cfg.db_path).add_topic_ideas([idea])
        return {"topic": idea.model_dump(mode="json")}

    @app.put("/api/automation/topics/{topic_id}")
    def edit_automation_topic(topic_id: str, req: UpdateTopicRequest) -> dict:
        updated = IntelStore(cfg.db_path).update_topic(topic_id, topic=req.topic, angle=req.angle)
        if not updated:
            raise HTTPException(status_code=404, detail="Topic not found")
        return {"topic": updated.model_dump(mode="json")}

    @app.post("/api/automation/topics/autofill")
    def autofill_automation_topics(req: FillTopicsRequest) -> dict:
        sched_cfg = SchedulerStore(cfg.db_path).get_settings()
        ideas = auto_fill_topic_queue(
            cfg,
            count=req.count,
            niche=req.niche or sched_cfg.niche,
            language=(req.language or sched_cfg.language).value,
        )
        return {"added": len(ideas), "topics": [t.model_dump(mode="json") for t in ideas]}

    @app.delete("/api/automation/topics/{topic_id}")
    def delete_automation_topic(topic_id: str) -> dict:
        removed = IntelStore(cfg.db_path).delete_topic(topic_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Topic not found")
        return {"deleted": topic_id}

    @app.delete("/api/automation/runs/{run_id}")
    def delete_automation_run(run_id: str) -> dict:
        removed = SchedulerStore(cfg.db_path).delete_run(run_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Run record not found")
        return {"deleted": run_id}

    @app.delete("/api/automation/runs")
    def clear_automation_runs() -> dict:
        count = SchedulerStore(cfg.db_path).clear_runs()
        return {"cleared": count}

    @app.post("/api/automation/run-now")
    def trigger_daily_run() -> dict:
        with active_lock:
            if automation_state.get("running"):
                return {"queued": False, "already_running": True}
            automation_state.update({"running": True, "percent": 5, "detail": "Starting automation cycle...", "error": None})

        def _bg_daily() -> None:
            def _on_prog(pct: int, msg: str) -> None:
                with active_lock:
                    automation_state.update({"percent": pct, "detail": msg})

            try:
                DailyAutomationRunner(cfg).run_once(progress_cb=_on_prog)
                with active_lock:
                    automation_state.update({"running": False, "percent": 100, "detail": "Automation cycle completed!"})
            except Exception as exc:
                with active_lock:
                    automation_state.update({"running": False, "error": str(exc), "detail": f"Failed: {exc}"})

        executor.submit(_bg_daily)
        return {"queued": True}

    return app


STUDIO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>CreatorOS Web Studio</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap" rel="stylesheet" />
<style>
  :root {
    --bg: #070a12; --surface: #0e1320; --surface-2: #141b2d; --surface-3: #1b243b;
    --line: rgba(255,255,255,0.08); --line-strong: rgba(255,255,255,0.16);
    --text: #f3f6fc; --muted: #94a3b8; --dim: #64748b;
    --blue: #38bdf8; --indigo: #6366f1; --amber: #f59e0b; --emerald: #10b981; --rose: #ef4444;
    --font-ui: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
    --font-head: 'Plus Jakarta Sans', 'Inter', system-ui, sans-serif;
    --font-mono: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: var(--font-ui); background: var(--bg); color: var(--text);
    min-height: 100vh; line-height: 1.5; -webkit-font-smoothing: antialiased;
    background-image: radial-gradient(ellipse 80% 45% at 50% -10%, rgba(56,189,248,0.11), transparent);
  }
  h1, h2, h3, .brand { font-family: var(--font-head); }
  code, .mono { font-family: var(--font-mono); }

  /* Sticky Top Navigation Bar */
  header.topbar {
    position: sticky; top: 0; z-index: 40; height: 64px; padding: 0 28px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
    background: rgba(7,10,18,0.82); backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--line);
  }
  .brand-wrap { display: flex; align-items: center; gap: 12px; min-width: 0; }
  .logo-mark {
    width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center;
    background: linear-gradient(135deg, #f59e0b, #fbbf24); color: #070a12; font-weight: 800; font-size: 15px;
    box-shadow: 0 4px 16px rgba(245,158,11,0.35); flex-shrink: 0;
  }
  .brand { font-size: 17px; font-weight: 800; letter-spacing: -0.02em; white-space: nowrap; }
  .brand span { color: var(--amber); }

  .nav-pills { display: flex; gap: 4px; background: var(--surface); padding: 4px; border-radius: 11px; border: 1px solid var(--line); }
  .tab {
    padding: 6px 14px; border-radius: 8px; border: none; background: transparent;
    color: var(--muted); cursor: pointer; font-weight: 600; font-size: 13px; transition: all 0.15s;
    font-family: var(--font-ui);
  }
  .tab:hover { color: var(--text); }
  .tab.active { background: var(--surface-3); color: var(--text); box-shadow: 0 1px 4px rgba(0,0,0,0.35); }

  .badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .badge {
    display: inline-flex; align-items: center; gap: 6px; padding: 5px 11px; border-radius: 999px;
    background: var(--surface); border: 1px solid var(--line); color: var(--muted); font-size: 12px; font-weight: 600;
  }
  .badge.ok { color: #a7f3d0; border-color: rgba(16,185,129,0.28); background: rgba(16,185,129,0.08); }
  .badge.live-pill {
    cursor: pointer; color: #fde68a; border-color: rgba(245,158,11,0.45);
    background: rgba(245,158,11,0.14); transition: transform 0.12s;
  }
  .badge.live-pill:hover { transform: translateY(-1px); background: rgba(245,158,11,0.22); }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--emerald); display: inline-block; }
  .dot.spin {
    width: 11px; height: 11px; border: 2px solid rgba(253,230,138,0.25); border-top-color: #fbbf24;
    background: transparent; animation: rot 0.8s linear infinite;
  }
  @keyframes rot { to { transform: rotate(360deg); } }

  main { max-width: 1440px; margin: 0 auto; padding: 22px 26px 48px; }

  /* Live Render Monitor Banner */
  .monitor-card {
    background: linear-gradient(135deg, rgba(14,23,41,0.96), rgba(20,27,45,0.96));
    border: 1px solid rgba(56,189,248,0.32); border-radius: 16px; padding: 16px 20px;
    margin-bottom: 20px; box-shadow: 0 12px 32px rgba(0,0,0,0.35), inset 0 1px 0 rgba(255,255,255,0.05);
  }
  .monitor-top { display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 10px; }
  .bar-track { height: 8px; border-radius: 999px; background: rgba(255,255,255,0.07); overflow: hidden; margin: 10px 0 12px; }
  .bar-fill {
    height: 100%; border-radius: 999px;
    background: linear-gradient(90deg, #0284c7, #38bdf8, #f59e0b);
    background-size: 200% 100%; animation: shimmer 2s linear infinite; transition: width 0.35s ease;
  }
  @keyframes shimmer { 0%{background-position:200% 0} 100%{background-position:-200% 0} }

  .stepper { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; }
  @media (max-width: 820px) { .stepper { grid-template-columns: repeat(3, 1fr); } }
  .step-box {
    padding: 7px 10px; border-radius: 9px; background: rgba(7,10,18,0.55); border: 1px solid var(--line);
    font-size: 11px; font-weight: 600; color: var(--dim); display: flex; align-items: center; gap: 6px;
  }
  .step-box.done { color: #86efac; border-color: rgba(16,185,129,0.28); background: rgba(16,185,129,0.07); }
  .step-box.curr { color: #f8fafc; border-color: rgba(56,189,248,0.5); background: rgba(56,189,248,0.12); }

  /* Two-Column Workspace */
  .grid { display: grid; grid-template-columns: 400px 1fr; gap: 22px; align-items: start; }
  @media (max-width: 1060px) { .grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--surface); border: 1px solid var(--line); border-radius: 16px;
    padding: 20px; margin-bottom: 18px; box-shadow: 0 8px 24px rgba(0,0,0,0.22);
  }
  .card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 14px; }
  .card-head h2, h2.sec-h { font-size: 13px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); font-weight: 700; margin: 0; }
  .sub-h { font-size: 12px; font-weight: 700; color: var(--blue); text-transform: uppercase; letter-spacing: 0.06em; margin: 14px 0 8px; display: flex; justify-content: space-between; align-items: center; }

  label { display: block; font-size: 12px; font-weight: 500; color: var(--muted); margin-bottom: 5px; }
  input, select, textarea {
    width: 100%; padding: 9px 12px; border-radius: 10px; border: 1px solid var(--line-strong);
    background: #080c16; color: var(--text); font-size: 13px; margin-bottom: 10px;
    font-family: var(--font-ui); transition: border-color 0.15s, box-shadow 0.15s;
  }
  input:focus, select:focus, textarea:focus {
    outline: none; border-color: var(--blue); box-shadow: 0 0 0 3px rgba(56,189,248,0.15);
  }

  button.btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 7px;
    padding: 9px 15px; border-radius: 10px; border: 1px solid transparent; cursor: pointer;
    font-weight: 600; font-size: 13px; font-family: var(--font-ui); transition: all 0.14s;
  }
  button.primary { background: linear-gradient(135deg, #f59e0b, #fbbf24); color: #090d16; font-weight: 700; }
  button.primary:hover:not(:disabled) { filter: brightness(1.06); box-shadow: 0 6px 18px rgba(245,158,11,0.28); }
  button.secondary { background: var(--surface-2); border-color: var(--line-strong); color: var(--text); }
  button.secondary:hover:not(:disabled) { background: var(--surface-3); border-color: rgba(255,255,255,0.25); }
  button.info { background: linear-gradient(135deg, #0284c7, #0ea5e9); color: #fff; }
  button.danger-sm {
    padding: 3px 8px; border-radius: 7px; background: rgba(239,68,68,0.1); border: 1px solid rgba(239,68,68,0.26);
    color: #fca5a5; font-size: 11px; font-weight: 600; cursor: pointer;
  }
  button.danger-sm:hover { background: rgba(239,68,68,0.24); }
  button:disabled { opacity: 0.48; cursor: not-allowed; }

  .chip-row { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
  .chip {
    font-size: 11.5px; padding: 4px 10px; border-radius: 999px; background: var(--surface-2);
    border: 1px solid var(--line); color: var(--muted); cursor: pointer; font-weight: 600; transition: all 0.12s;
  }
  .chip:hover, .chip.active { color: var(--text); border-color: var(--blue); background: rgba(56,189,248,0.14); }

  .seg-wrap { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 4px; background: #080c16; border: 1px solid var(--line); border-radius: 10px; margin-bottom: 10px; }
  .seg-btn { border: none; background: transparent; color: var(--muted); padding: 7px 10px; border-radius: 7px; font-size: 12px; font-weight: 600; cursor: pointer; font-family: var(--font-ui); }
  .seg-btn.active { background: var(--surface-3); color: var(--text); }

  /* Jobs Library */
  .jobs-scroll { max-height: 490px; overflow-y: auto; padding-right: 4px; }
  .job-item {
    padding: 12px; border-radius: 12px; border: 1px solid var(--line); background: var(--surface-2);
    margin-bottom: 8px; cursor: pointer; transition: all 0.15s;
  }
  .job-item:hover { border-color: rgba(255,255,255,0.22); }
  .job-item.selected { border-color: var(--blue); background: rgba(56,189,248,0.09); box-shadow: inset 3px 0 0 var(--blue); }
  .job-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 5px; }
  .job-title { font-size: 13px; font-weight: 600; color: var(--text); line-height: 1.35; word-break: break-word; }

  .pill { font-size: 10.5px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: rgba(56,189,248,0.14); color: #7dd3fc; white-space: nowrap; }
  .pill.QA_PASSED, .pill.ready { background: rgba(16,185,129,0.16); color: #6ee7b7; }
  .pill.FAILED, .pill.QA_FAILED { background: rgba(239,68,68,0.16); color: #fca5a5; }
  .pill.running { background: rgba(245,158,11,0.18); color: #fde047; }
  .pill.queued { background: rgba(99,102,241,0.20); color: #c7d2fe; }
  .pill.paused { background: rgba(148,163,184,0.16); color: #cbd5e1; }
  .pill.narrator { background: rgba(139,92,246,0.16); color: #ddd6fe; }
  .pill.dialogue { background: rgba(245,158,11,0.18); color: #fde68a; }

  .preview-wrap { display: grid; grid-template-columns: 290px 1fr; gap: 22px; align-items: start; }
  @media (max-width: 860px) { .preview-wrap { grid-template-columns: 1fr; } }
  .phone-frame {
    padding: 8px; border-radius: 22px; background: #05070d; border: 1px solid rgba(255,255,255,0.14);
    box-shadow: 0 20px 44px rgba(0,0,0,0.45);
  }
  video, img.thumb { width: 100%; border-radius: 15px; display: block; background: #000; }

  .subtabs { display: flex; gap: 6px; border-bottom: 1px solid var(--line); padding-bottom: 12px; margin-bottom: 18px; flex-wrap: wrap; }
  .subtab {
    padding: 7px 14px; border-radius: 9px; background: transparent; border: 1px solid var(--line);
    color: var(--muted); font-size: 12.5px; font-weight: 600; cursor: pointer; font-family: var(--font-ui);
  }
  .subtab.active { background: var(--surface-3); border-color: var(--blue); color: var(--text); }

  .beat-card { padding: 14px; border-radius: 12px; background: #090d17; border: 1px solid var(--line); margin-bottom: 12px; }
  .beat-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
  .beat-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 6px; }
  @media (max-width: 680px) { .beat-grid { grid-template-columns: 1fr 1fr; } }

  .cast-chip { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; padding: 2px 8px; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--line); color: var(--muted); }
  .swatch { width: 9px; height: 9px; border-radius: 50%; display: inline-block; border: 1px solid rgba(255,255,255,0.4); }

  .meta-box { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin-bottom: 16px; }
  .stat-mini { padding: 11px 13px; border-radius: 11px; background: #090d17; border: 1px solid var(--line); }
  .stat-mini .k { font-size: 11px; color: var(--dim); text-transform: uppercase; font-weight: 700; letter-spacing: 0.04em; }
  .stat-mini .v { font-size: 15px; font-weight: 700; color: var(--text); margin-top: 3px; }

  .notice {
    padding: 10px 12px; border-radius: 10px; font-size: 12px; line-height: 1.45; margin-top: 10px;
    background: rgba(245,158,11,0.10); border: 1px solid rgba(245,158,11,0.3); color: #fde68a;
  }
  .hidden { display: none !important; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--line); }
  th { color: var(--muted); font-weight: 600; font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }

  .toast {
    position: fixed; right: 24px; bottom: 24px; z-index: 99; max-width: 440px;
    padding: 12px 16px; border-radius: 12px; background: var(--surface-2); color: var(--text);
    border: 1px solid var(--blue); box-shadow: 0 14px 36px rgba(0,0,0,0.5);
    font-size: 13px; font-weight: 600; display: none;
  }
  .toast.show { display: block; animation: fadein 0.18s ease-out; }
  @keyframes fadein { from{opacity:0;transform:translateY(8px)} to{opacity:1;transform:translateY(0)} }
</style>
</head>
<body>
<header class="topbar">
  <div class="brand-wrap">
    <div class="logo-mark">C</div>
    <div class="brand">Creator<span>OS</span> Web Studio</div>
  </div>
  <div class="nav-pills">
    <button class="tab active" onclick="switchTab('studio', this)">Video Studio</button>
    <button class="tab" onclick="switchTab('intel', this)">Intelligence</button>
    <button class="tab" onclick="switchTab('publish', this)">Publish &amp; Automation</button>
  </div>
  <div class="badges" id="health-badges"></div>
</header>

<main>
  <!-- Live Render & Queue Monitor (Always visible when active or queued!) -->
  <div id="render-monitor" class="monitor-card hidden"></div>

  <section id="tab-studio" class="grid">
    <div>
      <div class="card">
        <div class="card-head">
          <h2>New Video Production</h2>
          <span class="pill ready" title="Three.js 3D Engine runs 100% locally">$0 3D Engine</span>
        </div>

        <div class="sub-h"><span>1. Genre &amp; Premise</span><span class="pill" id="genre-pill">Smart Mix</span></div>
        <select id="story-mode-input" onchange="document.getElementById('genre-pill').textContent=this.options[this.selectedIndex].text.split('(')[0].trim()">
          <option value="auto">Smart Mix (Funny / Horror / Movies / Twist / What-If)</option>
          <option value="comedy_skit">Funny / Comedy Skit</option>
          <option value="horror">Horror / Scary Story</option>
          <option value="movie_series">Movie &amp; Series Breakdown (Snowpiercer, Dark...)</option>
          <option value="twist_story">Shocking Plot Twist</option>
          <option value="mystery">Mystery &amp; Suspense</option>
          <option value="whatif">What-If / Imagined World</option>
          <option value="alt_world">In This Town / World (Tiny / Superpower / Weird Rules)</option>
          <option value="true_story">Wild True Story (Wikipedia Facts)</option>
          <option value="custom">My Own Script / Custom Direction Only</option>
        </select>
        <select id="style-profile-input" title="Optional visual style profile override (Smart Mix picks automatically)">
          <option value="auto">Visual Style: Auto (Smart Mix by Genre &amp; Topic)</option>
          <option value="comedy_skit">Visual Style: Comedy Skit (Sunny Pop)</option>
          <option value="horror">Visual Style: Horror (Midnight Crimson)</option>
          <option value="movie_series">Visual Style: Movie Series (Cinematic Teal &amp; Gold)</option>
          <option value="twist_story">Visual Style: Plot Twist (Twilight Mystery)</option>
          <option value="mystery">Visual Style: Mystery (Detective Nocturne)</option>
          <option value="whatif">Visual Style: What-If (Wonder Pop)</option>
          <option value="alt_world">Visual Style: Alt World (Surreal Pastel)</option>
          <option value="true_story">Visual Style: True Story (Crisp Documentary)</option>
          <option value="money_economy">Visual Style: Money &amp; Economy (Emerald Vault)</option>
          <option value="tech">Visual Style: Tech &amp; Code (Cyber Cyan)</option>
          <option value="history">Visual Style: History &amp; Oddity (Sepia Archive)</option>
          <option value="custom">Visual Style: Custom (Studio Clean)</option>
        </select>
        <input id="topic-input" placeholder="Enter topic / premise (blank = Random in selected genre)" />
        <div class="chip-row">
          <span class="chip" onclick="useIdeaChip('Snowpiercer tail vs luxury dining car','movie_series')">Snowpiercer</span>
          <span class="chip" onclick="useIdeaChip('Every night at 3 AM my smart fridge orders coffins','horror')">3 AM Fridge</span>
          <span class="chip" onclick="useIdeaChip('Intern accidentally deletes production and blames the coffee machine','comedy_skit')">Office Comedy</span>
          <span class="chip" onclick="useIdeaChip('What if everyone grew a money tree in their backyard','whatif')">Money Tree</span>
        </div>

        <div class="sub-h"><span>2. Script or Direction</span><span class="pill mono" id="word-counter">0w &bull; ~0s</span></div>
        <div class="seg-wrap">
          <button type="button" class="seg-btn active" id="seg-direction" onclick="setScriptMode(false)">AI Writes From Direction</button>
          <button type="button" class="seg-btn" id="seg-exact" onclick="setScriptMode(true)">Exact Spoken Script</button>
        </div>
        <select id="exact-script-input" class="hidden">
          <option value="false">AI Writes Story From Direction</option>
          <option value="true">Keep My Exact Spoken Words</option>
        </select>
        <textarea id="custom-script-input" rows="3" oninput="updateWordCounter()" placeholder="Optional: write creative direction OR paste your exact script lines..."></textarea>

        <div class="sub-h"><span>3. Voice &amp; Settings</span></div>
        <div style="display:grid;grid-template-columns:0.75fr 1.25fr;gap:8px;align-items:start;">
          <div>
            <label>Language</label>
            <select id="lang-input" onchange="resetVoicePreview()">
              <option value="hinglish" selected>Hinglish (Default)</option>
              <option value="en">English</option>
              <option value="hi">Hindi (हिंदी)</option>
            </select>
          </div>
          <div style="min-width:0;">
            <label>Voice Actor</label>
            <div style="display:flex;gap:6px;align-items:stretch;">
              <select id="voice-input" onchange="resetVoicePreview()" style="min-width:0;flex:1;margin-bottom:0;">
                <option value="Kabir">Kabir (Hindi Deep YouTube Bass • Unlimited)</option>
                <option value="Aarav">Aarav (Viral Hindi Host • Warm Bass)</option>
                <option value="Brian">Brian (Hinglish Deep Baritone • Unlimited)</option>
                <option value="Andrew">Andrew (Hinglish Smooth Pro • Unlimited)</option>
                <option value="Swara">Swara (Hindi Expressive Female • Unlimited)</option>
                <option value="Neerja">Neerja (Indian Expressive Female • Unlimited)</option>
                <option value="Prabhat">Prabhat (Hindi Crisp Documentary • Unlimited)</option>
                <option value="Madhur">Madhur (Hindi Classic Bass • Unlimited)</option>
                <option value="Puck" selected>Puck (Default Viral Storyteller)</option>
                <option value="Zephyr">Zephyr (Upbeat Expressive)</option>
                <option value="Roger">Roger (Lively Always-On)</option>
                <option value="Fable">Fable (British Storyteller • Unlimited)</option>
                <option value="KPuck">Cartoon Puck (Snappy • Unlimited)</option>
                <option value="Ava">Ava (Expressive Female)</option>
                <option value="auto">Auto (Adapt to Horror / Cinema)</option>
                <option value="Fenrir">Fenrir (Suspense / Deep)</option>
                <option value="Orus">Orus (Calm Cinema)</option>
                <option value="Charon">Charon (Mystery / Deadpan)</option>
                <option value="Aoede">Aoede (Female Story)</option>
                <option value="Kore">Kore (Female Warm)</option>
              </select>
              <button type="button" id="btn-voice-preview" class="secondary" onclick="toggleVoicePreview()" title="Listen to a quick voice sample before generating" style="width:auto;white-space:nowrap;padding:0 10px;font-size:12px;">&#9654; Listen</button>
              <button type="button" id="btn-set-default-voice" class="secondary" onclick="setAsDefaultVoice()" title="Save selected voice as your permanent default voice" style="width:auto;white-space:nowrap;padding:0 10px;font-size:12px;">&#9733; Default</button>
            </div>
          </div>
        </div>
        <div id="voice-preview-bar" class="hidden" style="margin:2px 0 10px 0;padding:8px 10px;border-radius:10px;background:#080c16;border:1px solid var(--line);">
          <div id="voice-preview-meta" class="muted" style="font-size:11px;margin-bottom:5px;"></div>
          <audio id="voice-preview-audio" controls style="width:100%;height:32px;border-radius:8px;"></audio>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
          <div>
            <label>Style</label>
            <select id="style-input">
              <option value="ricks_v11" selected>RicksClips V1.1 (PBR + 150 Cast + Motion)</option>
              <option value="documentary">Documentary</option>
            </select>
          </div>
          <div>
            <label>Format</label>
            <select id="aspect-input">
              <option value="9:16">9:16 Short</option>
              <option value="16:9">16:9 Wide</option>
            </select>
          </div>
          <div>
            <label>Director</label>
            <select id="ai-director-input">
              <option value="true">AI Director</option>
              <option value="false">$0 Local</option>
            </select>
          </div>
        </div>
        <div style="display:grid;grid-template-columns:1fr auto;gap:8px;margin-top:4px;">
          <button class="btn primary" id="btn-generate" onclick="submitJob()">&#10024; Generate Video</button>
          <button class="btn secondary" id="btn-random" onclick="submitJob('auto')">&#127922; Random</button>
        </div>
        <div id="queue-busy-note" class="notice hidden"></div>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>Videos Library</h2>
          <span class="pill mono" id="jobs-count">0</span>
        </div>
        <input id="job-search" placeholder="Search videos by title or ID..." oninput="renderJobsList()" />
        <div class="chip-row" id="job-filters">
          <span class="chip active" onclick="setJobFilter('ALL', this)">All</span>
          <span class="chip" onclick="setJobFilter('QA_PASSED', this)">Ready</span>
          <span class="chip" onclick="setJobFilter('ACTIVE', this)">Active</span>
          <span class="chip" onclick="setJobFilter('PAUSED', this)">Paused</span>
          <span class="chip" onclick="setJobFilter('FAILED', this)">Failed</span>
        </div>
        <div class="jobs-scroll" id="jobs-list">Loading...</div>
      </div>
    </div>

    <div class="card" id="job-detail">
      <div class="card-head"><h2>Studio Workbench</h2></div>
      <p style="color:var(--muted);font-size:14px;">Select a project on the left or create a new story to start rendering.</p>
    </div>
  </section>

  <section id="tab-intel" class="hidden">
    <div class="grid">
      <div>
        <div class="card">
          <div class="card-head">
            <h2>AI Niche Analyzer &amp; Idea Engine</h2>
            <span class="pill ready">Smart Intelligence</span>
          </div>
          <label>Target Niche or Content Theme</label>
          <input id="niche-input" placeholder="e.g. Funny Office Comedy Skits, Scary 3 AM Horror, What-If Twists..." value="Funny Office Comedy & What-If Plot Twists" />
          <div style="display:grid;grid-template-columns:1fr auto;gap:8px;align-items:end;">
            <div>
              <label>Primary Genre Focus</label>
              <select id="niche-mode-input" style="margin-bottom:0;">
                <option value="auto">Smart Auto Match</option>
                <option value="comedy_skit">Funny / Comedy Skit</option>
                <option value="whatif">What-If Scenario</option>
                <option value="alt_world">In This Town / World (Tiny / Superpower / Weird Rules)</option>
                <option value="horror">Horror / Scary 3 AM</option>
                <option value="mystery">Mystery / Suspense</option>
                <option value="twist_story">Plot Twist Story</option>
                <option value="true_story">Wild True Story</option>
              </select>
            </div>
            <button class="btn primary" onclick="analyzeNiche()">&#128640; Analyze Niche &amp; Generate Ideas</button>
          </div>
          <div id="niche-report-box" class="hidden" style="margin-top:12px;padding:12px;border-radius:12px;background:#080c16;border:1px solid var(--line);"></div>
        </div>
        <div class="card">
          <div class="card-head"><h2>Add &amp; Sync Benchmark Channel</h2></div>
          <label>YouTube Handle, Channel URL, or UC... ID</label>
          <input id="channel-input" placeholder="e.g. @Veritasium or https://www.youtube.com/@Mustard" />
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button class="btn info" onclick="syncChannel()">Sync Channel</button>
            <button class="btn primary" onclick="analyzeIntel()">Extract Patterns &amp; Topics</button>
          </div>
          <div id="intel-msg" style="font-size:12px;color:var(--amber);margin-top:10px;"></div>
        </div>
        <div class="card">
          <div class="card-head"><h2>Learned Playbook Rules</h2></div>
          <div id="patterns-list"></div>
        </div>
      </div>
      <div>
        <div class="card">
          <div class="card-head"><h2>Discovered Topic Backlog</h2></div>
          <div id="topics-list"></div>
        </div>
        <div class="card">
          <div class="card-head"><h2>Synced Channel Videos (Outlier Ranked)</h2></div>
          <div id="intel-videos"></div>
        </div>
      </div>
    </div>
  </section>

  <section id="tab-publish" class="hidden">
    <div class="grid">
      <div>
        <div class="card">
          <div class="card-head">
            <h2>YouTube Channel &amp; OAuth Setup</h2>
            <span class="pill" id="yt-conn-pill">Checking...</span>
          </div>
          <div id="oauth-status" style="font-size:13px;line-height:1.6;color:var(--muted)">Loading...</div>
          <div id="yt-setup-box" class="hidden" style="margin-top:12px;padding:12px;border-radius:12px;background:#080c16;border:1px solid var(--line);">
            <div style="font-size:12px;color:var(--text);font-weight:700;margin-bottom:6px;">Connect Your YouTube Channel in 2 Steps</div>
            <div style="font-size:11.5px;color:var(--muted);line-height:1.5;margin-bottom:8px;">
              1. In Google Cloud Console &rarr; APIs &amp; Services &rarr; Credentials, create an <strong>OAuth Client ID (Desktop App)</strong> and download the JSON.<br/>
              2. Paste or upload that JSON below, then click <strong>Connect YouTube Channel</strong>.
            </div>
            <textarea id="oauth-json-input" rows="3" placeholder='Paste client_secret_...json here ({"installed":{...}})' style="font-family:var(--font-mono);font-size:11px;"></textarea>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
              <button type="button" class="btn secondary" onclick="saveClientSecret()">Save OAuth JSON</button>
              <label class="btn secondary" style="display:inline-flex;align-items:center;margin:0;cursor:pointer;">
                Upload .json File
                <input type="file" accept=".json,application/json" style="display:none" onchange="uploadSecretFile(this)" />
              </label>
            </div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px;">
            <button id="btn-yt-connect" class="btn primary" onclick="connectYouTube()">Connect YouTube Channel</button>
            <button type="button" id="btn-yt-replace" class="btn secondary" onclick="toggleOAuthSetupBox()">Edit / Replace OAuth JSON</button>
            <button id="btn-yt-sync" class="btn info" onclick="syncAnalytics()">Sync Analytics &amp; Reach CSV</button>
            <button id="btn-yt-disconnect" class="btn danger-sm hidden" style="padding:9px 12px;font-size:12px;" onclick="disconnectYouTube()">Disconnect</button>
          </div>
          <div id="yt-auth-link-box" class="hidden" style="margin-top:12px;padding:12px;border-radius:12px;background:rgba(56,189,248,0.08);border:1px solid rgba(56,189,248,0.35);">
            <div style="font-size:12.5px;font-weight:700;color:var(--blue);margin-bottom:6px;">Complete Google Sign-In in Browser</div>
            <div style="font-size:12px;color:var(--muted);margin-bottom:8px;">Click the button below, approve YouTube access in Google, and CreatorOS will automatically update once finished.<br/><span style="font-size:11px;color:var(--amber);">Tip: If Google says "App has not completed verification" or "Access blocked", add your Gmail under Google Cloud Console &rarr; Google Auth Platform &rarr; Audience &rarr; Test users.</span></div>
            <a id="yt-auth-link" href="#" target="_blank" rel="noopener" class="btn primary" style="display:inline-flex;text-decoration:none;">Open Google Sign-In Page &rarr;</a>
          </div>
          <div id="pub-msg" style="font-size:12px;color:var(--amber);margin-top:8px;"></div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>Autopilot Cycles &amp; Background Service</h2>
            <span class="pill" id="auto-status-pill">OFF</span>
          </div>
          <div id="bg-service-box" style="margin-bottom:12px;padding:10px 12px;border-radius:10px;background:#080c16;border:1px solid var(--line);font-size:12px;"></div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
            <span style="font-size:12px;font-weight:700;color:var(--text);">Saved Automation Cycles</span>
            <button type="button" class="btn secondary" style="padding:4px 10px;font-size:11px;" onclick="startNewCycle()">+ New Cycle</button>
          </div>
          <div id="auto-cycles-list" style="display:flex;flex-direction:column;gap:6px;margin-bottom:12px;"></div>
          <div id="auto-editing-label" class="muted" style="font-size:11.5px;margin-bottom:6px;">Editing: Primary Daily Cycle</div>
          <div id="auto-next-run" class="muted" style="font-size:12px;margin-bottom:10px;"></div>
          <label>Cycle Name</label>
          <input id="auto-cycle-name" placeholder="e.g. Evening Viral Shorts Cycle" />
          <div id="auto-live-box" class="hidden" style="margin-bottom:12px;padding:10px 12px;border-radius:10px;background:#080c16;border:1px solid rgba(56,189,248,0.3);">
            <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:6px;">
              <strong id="auto-live-detail" style="color:var(--blue)">Running...</strong>
              <span class="mono" id="auto-live-pct">0%</span>
            </div>
            <div class="bar-track" style="height:8px;"><div class="bar-fill" id="auto-live-bar" style="width:4%"></div></div>
          </div>

          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div>
              <label>Autopilot Timer</label>
              <select id="auto-enabled">
                <option value="false">Disabled (Manual Run Only)</option>
                <option value="true">Enabled (Daily Auto Run)</option>
              </select>
            </div>
            <div>
              <label>Videos Per Cycle</label>
              <select id="auto-videos-count" onchange="renderUploadSlotInputs()">
                <option value="1">1 Video / Cycle</option>
                <option value="2">2 Videos / Cycle</option>
                <option value="3">3 Videos / Cycle</option>
                <option value="4">4 Videos / Cycle</option>
                <option value="5">5 Videos / Cycle</option>
              </select>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div>
              <label>Schedule Type</label>
              <select id="auto-cadence-mode" onchange="onCadenceModeChange()">
                <option value="interval">Every N Hours (Cycle Interval)</option>
                <option value="daily">Fixed Time Daily (UTC)</option>
              </select>
            </div>
            <div id="auto-interval-wrap">
              <label>Cycle Every (Hours)</label>
              <input id="auto-interval-hours" type="number" min="1" max="168" value="24" oninput="onIntervalHoursInput()" />
            </div>
          </div>

          <div id="auto-clock-wrap" style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div>
              <label>Run Hour (UTC 0-23)</label>
              <input id="auto-hour" type="number" min="0" max="23" value="6" oninput="updateLocalRunTimeHint()" />
            </div>
            <div>
              <label>Run Minute (0-59)</label>
              <input id="auto-minute" type="number" min="0" max="59" value="0" oninput="updateLocalRunTimeHint()" />
            </div>
          </div>
          <div id="auto-local-hint" style="font-size:11px;color:var(--blue);margin:-4px 0 10px 0;"></div>

          <div style="margin-bottom:8px;">
            <label>YouTube Upload Mode</label>
            <select id="auto-upload-mode" onchange="renderUploadSlotInputs()">
              <option value="scheduled">Upload &amp; Auto-Schedule (Daily Slots)</option>
              <option value="private">Upload Private (Safe Review)</option>
              <option value="unlisted">Upload Unlisted</option>
              <option value="public">Auto-Publish Public Live</option>
              <option value="none">Render Locally Only</option>
            </select>
          </div>

          <div id="auto-upload-slots-wrap" style="display:flex;flex-direction:column;gap:6px;margin-bottom:10px;"></div>

          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div>
              <label>Story Genre</label>
              <select id="auto-story-mode">
                <option value="auto">Auto / Viral Story</option>
                <option value="whatif">What-If Scenario</option>
                <option value="alt_world">In This Town / World (Tiny / Superpower / Weird Rules)</option>
                <option value="comedy_skit">Comedy Skit</option>
                <option value="twist_story">Mind-Blowing Twist</option>
                <option value="horror">Horror / 3 AM</option>
                <option value="mystery">Suspense / Mystery</option>
                <option value="true_story">Wild True Story</option>
                <option value="movie_series">Movie / Series Breakdown</option>
              </select>
            </div>
            <div>
              <label>Voice Actor</label>
              <select id="auto-voice">
                <option value="Kabir">Kabir (Hindi Deep YouTube Bass • Unlimited)</option>
                <option value="Aarav">Aarav (Viral Hindi Host • Warm Bass)</option>
                <option value="Brian">Brian (Hinglish Deep Baritone • Unlimited)</option>
                <option value="Andrew">Andrew (Hinglish Smooth Pro • Unlimited)</option>
                <option value="Swara">Swara (Hindi Expressive Female • Unlimited)</option>
                <option value="Neerja">Neerja (Indian Expressive Female • Unlimited)</option>
                <option value="Prabhat">Prabhat (Hindi Crisp Documentary • Unlimited)</option>
                <option value="Madhur">Madhur (Hindi Classic Bass • Unlimited)</option>
                <option value="Puck">Puck (Default Viral)</option>
                <option value="Zephyr">Zephyr (Upbeat Expressive)</option>
                <option value="Roger">Roger (Lively Always-On)</option>
                <option value="Fable">Fable (British • Unlimited)</option>
                <option value="KPuck">Cartoon Puck (Unlimited)</option>
                <option value="Ava">Ava (Expressive Female)</option>
                <option value="auto">Auto (Match Mood)</option>
                <option value="Fenrir">Fenrir (Horror Deep)</option>
                <option value="Orus">Orus (Calm Cinema)</option>
                <option value="Charon">Charon (Mystery)</option>
                <option value="Aoede">Aoede (Female)</option>
                <option value="Kore">Kore (Warm Female)</option>
              </select>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
            <div>
              <label>Language</label>
              <select id="auto-lang">
                <option value="hinglish" selected>Hinglish (Default)</option>
                <option value="en">English</option>
                <option value="hi">Hindi</option>
              </select>
            </div>
            <div>
              <label>Style</label>
              <select id="auto-style">
                <option value="ricks_v11" selected>RicksClips V1.1 (PBR + 150 Cast + Motion)</option>
                <option value="documentary">Documentary</option>
              </select>
            </div>
            <div>
              <label>Format</label>
              <select id="auto-aspect">
                <option value="9:16">9:16 Short</option>
                <option value="16:9">16:9 Wide</option>
              </select>
            </div>
          </div>

          <label>Channel Niche / Content Theme</label>
          <input id="auto-niche" placeholder="e.g. What-If Stories & Mind-Blowing Concepts" />

          <label>Human Critic Minimum Publish Score (0–100)</label>
          <input id="auto-min-score" type="number" min="0" max="100" value="76" />

          <label style="display:flex;align-items:center;gap:8px;text-transform:none;letter-spacing:0;font-size:12.5px;color:var(--text);margin-bottom:12px;">
            <input type="checkbox" id="auto-upload-existing" style="width:auto;margin:0;" />
            Also upload un-uploaded Ready library videos during cycle (<span id="auto-ready-count">0</span> ready)
          </label>

          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <button type="button" class="btn secondary" id="btn-save-cycle" onclick="saveAutomation()">Save Cycle</button>
            <button type="button" class="btn secondary" onclick="saveAutomation(true)">Save as New Cycle</button>
            <button type="button" class="btn primary" id="btn-run-daily" onclick="runDailyNow()">&#9889; Run Cycle Now</button>
            <button type="button" class="danger-sm" id="btn-delete-cycle" onclick="deleteEditingCycle()">Delete Cycle</button>
          </div>
          <div id="auto-msg" style="font-size:12px;color:var(--amber);margin-top:8px;"></div>
        </div>
      </div>

      <div>
        <div class="card">
          <div class="card-head">
            <h2>Automation Topic Queue</h2>
            <button type="button" class="btn secondary" style="padding:6px 12px;font-size:12px;" onclick="autoFillQueue()">&#10024; Auto-Fill 5 Ideas</button>
          </div>
          <div style="display:flex;gap:8px;margin-bottom:10px;">
            <input id="queue-topic-input" placeholder="Add a story premise to the automation queue..." style="margin:0;flex:1;" />
            <button type="button" class="btn info" onclick="addQueueTopic()">+ Add</button>
          </div>
          <div id="auto-queue-list" style="max-height:260px;overflow-y:auto;"></div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2>Smart Publish Queue &amp; Generated Videos</h2>
              <div id="smart-queue-summary" style="font-size:11.5px;color:var(--muted);margin-top:2px;">Spaces scheduled uploads automatically around any manual YouTube uploads.</div>
            </div>
            <button type="button" class="danger-sm" onclick="clearPublishQueue()">Clear Queue</button>
          </div>
          <div style="font-size:11.5px;font-weight:700;color:var(--blue);margin-bottom:6px;">SCHEDULED FOR AUTOPILOT UPLOAD (IN ORDER)</div>
          <div id="smart-publish-queue" style="display:flex;flex-direction:column;gap:6px;margin-bottom:12px;"></div>
          <div style="font-size:11.5px;font-weight:700;color:var(--text);margin-bottom:6px;">READY GENERATED VIDEOS (CLICK TO ADD TO SCHEDULE OR PUBLISH NOW)</div>
          <div id="ready-videos-pool" style="max-height:230px;overflow-y:auto;display:flex;flex-direction:column;gap:6px;"></div>
        </div>

        <div class="card">
          <div class="card-head">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <h2>Full YouTube Analytics</h2>
              <span class="pill" id="pub-api-pill">Data API v3</span>
            </div>
            <button type="button" class="btn secondary" style="padding:6px 12px;font-size:12px;" onclick="syncAnalytics()">&#8635; Sync Live Stats</button>
          </div>
          <div id="pub-analytics-notice" class="notice hidden" style="margin:0 0 12px 0;"></div>
          <div id="pub-kpi-grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:8px;margin-bottom:12px;"></div>
          <div id="pub-trends-box" class="hidden" style="display:grid;grid-template-columns:1.2fr 0.8fr;gap:10px;margin-bottom:14px;"></div>
          <div id="pub-retention-box" class="hidden" style="margin-bottom:14px;padding:10px 12px;border-radius:10px;background:#080c16;border:1px solid var(--line);"></div>
          <div id="pub-table" style="overflow-x:auto;"></div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>Daily Automation Run History</h2>
            <button type="button" class="danger-sm" onclick="clearRunHistory()">Clear History</button>
          </div>
          <div id="runs-table"></div>
        </div>
      </div>
    </div>
  </section>
</main>
<div class="toast" id="toast"></div>
<script>
let selectedJobId = null;
let lastJobSignature = null;
let cachedJobs = [];
let latestHealth = null;
let jobStatusFilter = 'ALL';
let activeDetailTab = 'preview';
let editorDirty = false;
let submitCooldownUntil = 0;
let pollTimer = null;
const esc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
const fmtTime = sec => {
  const s = Math.max(0, Math.round(sec || 0));
  return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
};
const STAGE_ORDER = ['research', 'script', 'tts', 'align', 'render_3d', 'compose', 'qa', 'done'];
const STAGES_UI = [
  ['research', '1. Context'],
  ['script', '2. Script'],
  ['tts', '3. Voice'],
  ['align', '4. Sync'],
  ['render_3d', '5. 3D Engine'],
  ['compose', '6. Mix & QA'],
];

function stageStepperHtml(currStage, pct) {
  let idx = STAGE_ORDER.indexOf(currStage);
  if (currStage === 'qa') idx = 5;
  if (currStage === 'done') idx = 6;
  return '<div class="stepper">' + STAGES_UI.map(([key, label], i) => {
    const done = idx > i || currStage === 'done';
    const curr = idx === i && currStage !== 'done';
    const cls = done ? 'done' : (curr ? 'curr' : '');
    const icon = done ? '&#10003;' : (curr ? '&#9679;' : '&#9675;');
    return `<div class="step-box ${cls}"><span>${icon}</span><span>${label}</span></div>`;
  }).join('') + '</div>';
}

function showToast(txt) {
  const t = document.getElementById('toast');
  if (!t) return;
  t.textContent = txt;
  t.classList.add('show');
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => t.classList.remove('show'), 4500);
}

function setScriptMode(preserveExact) {
  document.getElementById('exact-script-input').value = preserveExact ? 'true' : 'false';
  document.getElementById('seg-direction').classList.toggle('active', !preserveExact);
  document.getElementById('seg-exact').classList.toggle('active', preserveExact);
  updateWordCounter();
}

function useIdeaChip(premise, mode) {
  document.getElementById('topic-input').value = premise;
  const sm = document.getElementById('story-mode-input');
  sm.value = mode;
  document.getElementById('genre-pill').textContent = sm.options[sm.selectedIndex].text.split('(')[0].trim();
  showToast(`Loaded "${premise}"`);
}

function updateWordCounter() {
  const txt = (document.getElementById('custom-script-input').value || '').trim();
  const words = txt ? txt.split(/\\s+/).length : 0;
  const secs = Math.round(words * 0.40);
  document.getElementById('word-counter').textContent = `${words}w • ~${secs}s`;
}

function resetVoicePreview() {
  const aud = document.getElementById('voice-preview-audio');
  const btn = document.getElementById('btn-voice-preview');
  const bar = document.getElementById('voice-preview-bar');
  if (aud) { aud.pause(); aud.removeAttribute('src'); aud.load(); }
  if (bar) bar.classList.add('hidden');
  if (btn) { btn.disabled = false; btn.innerHTML = '&#9654; Listen'; }
}

async function toggleVoicePreview() {
  const aud = document.getElementById('voice-preview-audio');
  const btn = document.getElementById('btn-voice-preview');
  const bar = document.getElementById('voice-preview-bar');
  const meta = document.getElementById('voice-preview-meta');
  if (!aud || !btn) return;
  if (!aud.paused && aud.src) {
    aud.pause();
    aud.currentTime = 0;
    btn.innerHTML = '&#9654; Listen';
    return;
  }
  const voice = document.getElementById('voice-input')?.value || 'Puck';
  const language = document.getElementById('lang-input')?.value || 'hinglish';
  const story_mode = document.getElementById('story-mode-input')?.value || 'auto';
  btn.disabled = true;
  btn.textContent = 'Loading...';
  try {
    const url = `/api/voices/preview?voice=${encodeURIComponent(voice)}&language=${encodeURIComponent(language)}&story_mode=${encodeURIComponent(story_mode)}`;
    const res = await fetch(url);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(err.detail || 'Could not generate voice preview.');
      btn.innerHTML = '&#9654; Listen';
      return;
    }
    const eng = res.headers.get('X-Voice-Engine') || voice;
    const blob = await res.blob();
    if (window._voiceBlobUrl) URL.revokeObjectURL(window._voiceBlobUrl);
    window._voiceBlobUrl = URL.createObjectURL(blob);
    aud.src = window._voiceBlobUrl;
    if (meta) meta.textContent = `Previewing ${voice} (${eng})`;
    if (bar) bar.classList.remove('hidden');
    aud.onended = () => { btn.innerHTML = '&#9654; Listen'; };
    aud.onpause = () => { if (aud.ended || aud.currentTime === 0) btn.innerHTML = '&#9654; Listen'; };
    await aud.play().catch(() => {});
    btn.innerHTML = '&#9632; Stop';
  } finally {
    btn.disabled = false;
  }
}

function switchTab(name, el) {
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  el.classList.add('active');
  document.getElementById('tab-studio').classList.toggle('hidden', name !== 'studio');
  document.getElementById('tab-intel').classList.toggle('hidden', name !== 'intel');
  document.getElementById('tab-publish').classList.toggle('hidden', name !== 'publish');
  if (name === 'intel') loadIntel();
  if (name === 'publish') loadPublishAndAutomation();
}

function switchDetailTab(tabName) {
  activeDetailTab = tabName;
  ['preview', 'editor', 'ai-edit'].forEach(k => {
    const p = document.getElementById('dtab-' + k);
    const b = document.getElementById('dbtn-' + k);
    if (p) p.classList.toggle('hidden', k !== tabName);
    if (b) b.classList.toggle('active', k === tabName);
  });
}

function renderMonitorBanner() {
  const mon = document.getElementById('render-monitor');
  const note = document.getElementById('queue-busy-note');
  if (!latestHealth) return;
  const act = latestHealth.active_render;
  const q = latestHealth.render_queue || [];
  if (!act && !q.length) {
    mon.classList.add('hidden');
    if (note) note.classList.add('hidden');
    return;
  }
  const primary = act || q[0];
  mon.classList.remove('hidden');
  mon.innerHTML = `
    <div class="monitor-top">
      <div style="display:flex;align-items:center;gap:10px;min-width:0;">
        <span class="dot spin"></span>
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="pill ${esc(primary.state)}">${primary.state === 'running' ? 'CURRENTLY RENDERING' : 'QUEUED #' + primary.queue_position}</span>
            <strong style="font-size:14px;">${esc(primary.topic)}</strong>
          </div>
          <div style="font-size:12px;color:var(--muted);margin-top:2px;">${esc(primary.detail)}</div>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:12px;">
        <span class="mono" style="font-size:13px;color:var(--muted);">${fmtTime(primary.elapsed_sec)}</span>
        <span class="mono" style="font-size:18px;font-weight:700;color:var(--blue);">${primary.percent}%</span>
        <button class="btn secondary" onclick="selectJob('${esc(primary.job_id)}')">Inspect Live</button>
      </div>
    </div>
    <div class="bar-track"><div class="bar-fill" style="width:${Math.max(4, primary.percent)}%"></div></div>
    ${stageStepperHtml(primary.stage, primary.percent)}
    ${q.length ? `
      <div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--line);display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <span style="font-size:11px;font-weight:700;color:var(--dim);text-transform:uppercase;">Up Next (${q.length}):</span>
        ${q.map(it => `<span class="chip" onclick="selectJob('${esc(it.job_id)}')">#${it.queue_position} ${esc(it.topic.slice(0,36))}</span>`).join('')}
      </div>
    ` : ''}
  `;
  if (note) {
    note.classList.remove('hidden');
    note.innerHTML = `&#9203; Rendering <strong>${esc(primary.topic.slice(0, 40))}</strong> (${primary.percent}%)${q.length ? ` + ${q.length} queued` : ''}. Submitting a new idea queues safely without overwriting it.`;
  }
}

async function loadHealth() {
  const res = await fetch('/api/health');
  const h = await res.json();
  latestHealth = h;
  if (h.default_voice && !window._defaultVoiceApplied) {
    applyDefaultVoiceSelection(h.default_voice);
    window._defaultVoiceApplied = true;
  }
  const act = h.active_render;
  const qLen = (h.render_queue || []).length;
  const statusPill = act
    ? `<span class="badge live-pill" onclick="selectJob('${esc(act.job_id)}')" title="Click to inspect live render"><span class="dot spin"></span> Rendering ${esc(act.topic.slice(0, 22))} &bull; ${act.percent}%${qLen ? ` (+${qLen})` : ''}</span>`
    : `<span class="badge ok"><span class="dot"></span> Studio Idle</span>`;
  document.getElementById('health-badges').innerHTML = [
    statusPill,
    `<span class="badge ${h.youtube_connected ? 'ok' : ''}" onclick="switchTab('publish', document.querySelectorAll('.tab')[2])" style="cursor:pointer" title="Open Publish & Automation">YT: ${h.youtube_connected ? 'Connected' : 'Not Linked'}</span>`,
    `<span class="badge ${h.automation_enabled ? 'ok' : ''}" onclick="switchTab('publish', document.querySelectorAll('.tab')[2])" style="cursor:pointer" title="Open Daily Autopilot">Auto: ${h.automation_running ? 'Running' : (h.automation_enabled ? 'ON' : 'OFF')}</span>`,
    `<span class="badge ${h.ffmpeg ? 'ok' : ''}">FFmpeg: ${h.ffmpeg ? 'Ready' : 'Missing'}</span>`,
    `<span class="badge ${h.llm_providers.length ? 'ok' : ''}">LLM: ${esc(h.llm_providers.join(', ') || 'Local')}</span>`,
  ].join('');
  renderMonitorBanner();
  scheduleNextPoll(Boolean(act || qLen || h.automation_running));
}

function scheduleNextPoll(busy) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    const pubOpen = !document.getElementById('tab-publish').classList.contains('hidden');
    try {
      await Promise.all([loadHealth(), loadJobs(), pubOpen ? loadPublishAndAutomation() : Promise.resolve()]);
    } catch (_err) {
      latestHealth = null;
      renderMonitorBanner();
      scheduleNextPoll(false);
    }
  }, busy ? 1800 : 6000);
}

function setJobFilter(f, el) {
  jobStatusFilter = f;
  document.querySelectorAll('#job-filters .chip').forEach(c => c.classList.remove('active'));
  if (el) el.classList.add('active');
  renderJobsList();
}

function jobVisualBadge(j) {
  const rp = j.render_progress;
  if (rp && rp.state === 'running') return `<span class="pill running">RENDERING ${rp.percent}%</span>`;
  if (rp && rp.state === 'queued') return `<span class="pill queued">QUEUED #${rp.queue_position}</span>`;
  if (rp && rp.state === 'paused') return `<span class="pill paused">PAUSED</span>`;
  return `<span class="pill ${esc(j.status)}">${j.status === 'QA_PASSED' ? 'READY' : esc(j.status)}</span>`;
}

function renderJobsList() {
  const list = document.getElementById('jobs-list');
  const q = (document.getElementById('job-search')?.value || '').trim().toLowerCase();
  const filtered = cachedJobs.filter(j => {
    const rp = j.render_progress;
    const isActive = rp && (rp.state === 'running' || rp.state === 'queued');
    const isPaused = rp && rp.state === 'paused';
    const okQ = !q || j.topic.toLowerCase().includes(q) || j.job_id.toLowerCase().includes(q);
    if (!okQ) return false;
    if (jobStatusFilter === 'ALL') return true;
    if (jobStatusFilter === 'QA_PASSED') return j.status === 'QA_PASSED' || j.status === 'UPLOADED';
    if (jobStatusFilter === 'ACTIVE') return isActive;
    if (jobStatusFilter === 'PAUSED') return isPaused;
    return j.status === 'FAILED' || j.status === 'QA_FAILED';
  });
  document.getElementById('jobs-count').textContent = `${filtered.length}/${cachedJobs.length}`;
  if (!filtered.length) { list.innerHTML = '<p style="color:var(--muted);font-size:13px;">No videos match this filter.</p>'; return; }
  list.innerHTML = filtered.map(j => {
    const rp = j.render_progress;
    const isBusy = rp && (rp.state === 'running' || rp.state === 'queued');
    return `
    <div class="job-item ${j.job_id === selectedJobId ? 'selected' : ''}" onclick="selectJob('${esc(j.job_id)}')">
      <div class="job-top">
        <div class="job-title">${esc(j.topic)}</div>
        ${jobVisualBadge(j)}
      </div>
      ${rp && rp.state === 'running' ? `<div class="bar-track" style="height:5px;margin:6px 0;"><div class="bar-fill" style="width:${Math.max(5, rp.percent)}%"></div></div><div style="font-size:11px;color:var(--blue);margin-bottom:4px;">${esc(rp.detail)}</div>` : ''}
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
        <span class="mono" style="font-size:11px;color:var(--dim);">${esc(j.job_id)} &bull; ${esc(j.aspect_ratio)}</span>
        ${!isBusy ? `<button class="danger-sm" title="Delete job" onclick="event.stopPropagation(); deleteJob('${esc(j.job_id)}')">Delete</button>` : ''}
      </div>
    </div>`;
  }).join('');
}

async function loadJobs() {
  const res = await fetch('/api/jobs');
  cachedJobs = await res.json();
  if (!selectedJobId && cachedJobs.length) selectedJobId = cachedJobs[0].job_id;
  renderJobsList();
  if (selectedJobId && !editorDirty) {
    const sel = cachedJobs.find(x => x.job_id === selectedJobId);
    const rp = sel && sel.render_progress ? `${sel.render_progress.state}:${sel.render_progress.percent}:${sel.render_progress.detail}` : '';
    const sig = sel ? `${sel.job_id}:${sel.status}:${sel.updated_at}:${rp}` : null;
    if (sig !== lastJobSignature) {
      lastJobSignature = sig;
      loadJobDetail(selectedJobId);
    }
  }
}

async function selectJob(id) {
  if (selectedJobId === id && !editorDirty) return;
  selectedJobId = id;
  editorDirty = false;
  lastJobSignature = null;
  renderJobsList();
  loadJobDetail(id);
}

async function deleteJob(id) {
  if (!confirm(`Delete "${id}" and its files?`)) return;
  const res = await fetch(`/api/jobs/${id}`, {method: 'DELETE'});
  if (res.ok) {
    showToast(`Deleted ${id}`);
    if (selectedJobId === id) { selectedJobId = null; lastJobSignature = null; }
    await loadJobs();
  } else {
    const d = await res.json().catch(() => ({}));
    showToast(d.detail || 'Could not delete job');
  }
}

async function loadJobDetail(id) {
  const res = await fetch(`/api/jobs/${id}`);
  if (!res.ok) return;
  const data = await res.json();
  const j = data.job;
  const sc = data.script;
  const rp = data.render_progress;
  const isBusy = rp && (rp.state === 'running' || rp.state === 'queued');
  const isPaused = rp && rp.state === 'paused';
  const el = document.getElementById('job-detail');

  let previewStageHtml = '';
  if (isBusy) {
    previewStageHtml = `
      <div style="padding:26px;border-radius:14px;background:#090d17;border:1px solid rgba(56,189,248,0.35);margin-bottom:18px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span class="dot spin"></span>
            <strong style="font-size:16px;">${rp.state === 'running' ? 'Rendering Video Now...' : `Queued at Position #${rp.queue_position}`}</strong>
          </div>
          <span class="mono" style="font-size:22px;font-weight:800;color:var(--blue);">${rp.percent}%</span>
        </div>
        <p style="font-size:13px;color:var(--muted);margin-top:8px;">${esc(rp.detail)}</p>
        <div class="bar-track" style="height:10px;margin:14px 0;"><div class="bar-fill" style="width:${Math.max(4, rp.percent)}%"></div></div>
        ${stageStepperHtml(rp.stage, rp.percent)}
      </div>
    `;
  }

  const videoHtml = data.has_video && !isBusy
    ? `<div class="phone-frame"><video controls src="/api/jobs/${esc(id)}/video?t=${Date.now()}"></video></div>
       <a href="/api/jobs/${esc(id)}/video" download="${esc(id)}.mp4" style="display:block;text-align:center;text-decoration:none;margin-top:10px;padding:9px;border-radius:10px;background:var(--surface-2);border:1px solid var(--line-strong);color:var(--blue);font-size:12.5px;font-weight:600;">&#11015; Download MP4 Video</a>`
    : (!isBusy ? `<div style="padding:44px 18px;text-align:center;border:1px dashed var(--line-strong);border-radius:14px;color:var(--muted)">
         <div style="font-size:15px;font-weight:700;color:${isPaused ? 'var(--amber)' : 'var(--rose)'};margin-bottom:6px;">${isPaused ? 'Paused Mid-Pipeline' : esc(j.status)}</div>
         <div style="font-size:12px;">${esc(j.error_message || (isPaused ? 'This render was interrupted before finishing. Click Resume Render above to continue.' : 'No video rendered yet.'))}</div>
       </div>` : '');
  const thumbHtml = data.has_thumbnail && !isBusy
    ? `<div style="margin-top:14px"><label>Thumbnail Preview</label><div class="phone-frame"><img class="thumb" src="/api/jobs/${esc(id)}/thumbnail?t=${Date.now()}" /></div></div>` : '';
  const qaRows = data.qa ? data.qa.checks.map(c =>
    `<tr><td>${esc(c.name)}</td><td><span class="pill ${c.passed ? 'QA_PASSED' : 'QA_FAILED'}">${c.passed ? 'PASS' : 'FAIL'}</span></td><td>${esc(c.detail)}</td></tr>`
  ).join('') : '<tr><td colspan="3" style="color:var(--muted)">Pending QA checks...</td></tr>';

  const themes = ['default', 'luxury_gold', 'gritty_slum', 'lush_greenhouse', 'industrial_engine', 'spooky_haunted', 'cyber_tech', 'royal_palace'];
  const settingsList = ['medieval_bridge', 'blacksmith_shop', 'royal_tent', 'train_car', 'snowy_rails', 'apartment_room', 'office_desk', 'grand_hall', 'city_avenue', 'cafe_street', 'village_square', 'courtroom', 'workshop_lab', 'ocean_ship', 'vault_bank', 'outback_plains', 'space_cosmos'];
  const camerasList = ['establishing_crane', 'crane_pullback', 'desk_closeup', 'impact_shake', 'two_shot', 'over_shoulder', 'close_up', 'dramatic_zoom', 'reaction_cut', 'dutch_tilt', 'orbit_pan', 'tracking_shot', 'handheld_shake', 'low_angle', 'wide_shot'];
  const actionsList = ['talk', 'walk', 'run', 'raise_weapon', 'thrust', 'block', 'sweat', 'lean_in', 'peek', 'drop', 'nod', 'shiver', 'sneak', 'film', 'water_plant', 'type', 'recoil', 'whisper', 'shush', 'point', 'celebrate', 'panic', 'facepalm', 'stamp'];
  const weathersList = ['auto', 'clear', 'clouds', 'snow', 'rain', 'night_stars', 'embers', 'none'];

  const totalWords = sc ? sc.beats.reduce((a, b) => a + (b.narration || '').trim().split(/\\s+/).filter(Boolean).length, 0) : 0;
  const beatsHtml = sc ? sc.beats.map((b) => {
    const spkMode = b.speak_mode || 'narrator';
    const castChips = (b.cast || []).map(c =>
      `<span class="cast-chip"><span class="swatch" style="background:${esc(c.outfit_color || '#334155')}"></span>${esc(c.name)} (${esc(c.shirt_style)}, ${esc(c.hair_style)})</span>`
    ).join('');
    return `
    <div class="beat-card">
      <div class="beat-head">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <strong style="color:var(--amber)">${esc(b.beat_id)}</strong>
          <span class="pill ${esc(spkMode)}">${spkMode === 'dialogue' ? '&#128172; DIALOGUE' : '&#127897; NARRATOR'}</span>
          ${b.split_view ? `<span class="pill">SPLIT: ${esc(b.split_view.left_label)} vs ${esc(b.split_view.right_label)}</span>` : ''}
          ${(b.cues && b.cues.length) ? `<span class="pill">&#9889; ${b.cues.length} Word Cues</span>` : ''}
        </div>
        <span style="font-size:11px;color:var(--dim);">${esc((b.story_objects || []).join(', ') || 'scene world')}</span>
      </div>
      ${castChips ? `<div class="chip-row" style="margin-bottom:6px">${castChips}</div>` : ''}
      <textarea class="edit-beat-narration" data-beat="${esc(b.beat_id)}" oninput="editorDirty=true" rows="2" style="margin-bottom:6px;">${esc(b.narration)}</textarea>
      <input class="edit-beat-caption" data-beat="${esc(b.beat_id)}" oninput="editorDirty=true" value="${esc(b.caption || '')}" placeholder="Optional English on-screen caption (auto-synced when Hinglish speaks Hindi)" style="margin-bottom:6px;font-size:12px;" />
      <div class="beat-grid">
        <div>
          <label>Speaking</label>
          <select class="edit-beat-speak" data-beat="${esc(b.beat_id)}" onchange="editorDirty=true" style="margin:0;font-size:12px;padding:6px;">
            <option value="narrator" ${spkMode === 'narrator' ? 'selected' : ''}>Narrator (Silent Acting)</option>
            <option value="dialogue" ${spkMode === 'dialogue' ? 'selected' : ''}>Character Speaks</option>
          </select>
        </div>
        <div>
          <label>Location</label>
          <select class="edit-beat-setting" data-beat="${esc(b.beat_id)}" onchange="editorDirty=true" style="margin:0;font-size:12px;padding:6px;">
            ${settingsList.map(st => `<option value="${st}" ${b.setting === st ? 'selected' : ''}>${st}</option>`).join('')}
          </select>
        </div>
        <div>
          <label>Theme</label>
          <select class="edit-beat-theme" data-beat="${esc(b.beat_id)}" onchange="editorDirty=true" style="margin:0;font-size:12px;padding:6px;">
            ${themes.map(th => `<option value="${th}" ${(b.arch_theme || 'default') === th ? 'selected' : ''}>${th}</option>`).join('')}
          </select>
        </div>
        <div>
          <label>Camera</label>
          <select class="edit-beat-camera" data-beat="${esc(b.beat_id)}" onchange="editorDirty=true" style="margin:0;font-size:12px;padding:6px;">
            ${camerasList.map(cm => `<option value="${cm}" ${(b.camera || 'two_shot') === cm ? 'selected' : ''}>${cm}</option>`).join('')}
          </select>
        </div>
        <div>
          <label>Body Action</label>
          <select class="edit-beat-action" data-beat="${esc(b.beat_id)}" onchange="editorDirty=true" style="margin:0;font-size:12px;padding:6px;">
            ${actionsList.map(ac => `<option value="${ac}" ${(b.action || 'talk') === ac ? 'selected' : ''}>${ac}</option>`).join('')}
          </select>
        </div>
        <div>
          <label>Weather</label>
          <select class="edit-beat-weather" data-beat="${esc(b.beat_id)}" onchange="editorDirty=true" style="margin:0;font-size:12px;padding:6px;">
            ${weathersList.map(wt => `<option value="${wt}" ${(b.weather || 'auto') === wt ? 'selected' : ''}>${wt}</option>`).join('')}
          </select>
        </div>
      </div>
    </div>`;
  }).join('') : '<p style="color:var(--muted)">Storyboard will appear here once Stage 2 finishes.</p>';

  const pub = data.published;
  const uploadBtn = j.status === 'QA_PASSED' && !isBusy
    ? (pub
        ? `<div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
             <a class="btn primary" href="https://youtu.be/${esc(pub.youtube_video_id)}" target="_blank" style="text-decoration:none;display:inline-flex;align-items:center;gap:6px;">${pub.scheduled_publish_at ? '&#128197; Scheduled: ' + esc(new Date(pub.scheduled_publish_at).toLocaleString()) : '&#127916; YouTube (' + esc(pub.privacy_status) + ')'}</a>
             <button type="button" class="btn secondary" onclick="upgradeLiveYtDescription('${esc(j.job_id)}')" title="Push rich expanded story description &amp; hashtags to YouTube">&#10024; Upgrade YT Desc</button>
           </div>`
        : `<div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
             <select id="job-upload-mode" onchange="onJobUploadModeChange()" style="width:auto;margin:0;padding:8px 10px;font-size:12px;">
               <option value="smart_slot">Smart Auto-Slot (+Gap)</option>
               <option value="scheduled_custom">Custom Date &amp; Time</option>
               <option value="private">Private Now</option>
               <option value="unlisted">Unlisted Now</option>
               <option value="public">Public Live Now</option>
             </select>
             <input id="job-schedule-dt" type="datetime-local" class="hidden" style="width:auto;margin:0;padding:6px 8px;font-size:12px;" />
             <button class="btn primary" onclick="uploadJobWithMode('${esc(j.job_id)}')">Publish / Schedule</button>
             ${data.in_publish_queue
               ? `<button type="button" class="danger-sm" onclick="removeFromPublishQueue('${esc(j.job_id)}')">&#10005; Remove from Queue</button>`
               : `<button type="button" class="btn secondary" onclick="queueJobForAutopilot('${esc(j.job_id)}')" title="Add this generated video to the Smart Publish Queue">+ Smart Queue</button>`}
           </div>`)
    : '';
  const retryBtnLabel = isBusy
    ? `&#9203; ${rp.state === 'running' ? 'Rendering (' + rp.percent + '%)' : 'Queued #' + rp.queue_position}`
    : (data.has_video ? '&#8635; Re-Render Video' : '&#9654; Resume Render');
  const retryFreshFlag = data.has_video ? 'true' : 'false';

  el.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;margin-bottom:14px;">
      <div>
        <h2 style="font-size:18px;font-weight:700;color:var(--text);margin-bottom:4px;">${esc(j.topic)}</h2>
        <div style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          ${jobVisualBadge(data)}
          <span class="mono">${esc(j.job_id)}</span>
          ${sc ? `<span>&bull; ${sc.beats.length} scenes &bull; ${totalWords} words</span>` : ''}
        </div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        ${uploadBtn}
        <button class="btn secondary" ${isBusy ? 'disabled' : ''} onclick="retryJob('${esc(j.job_id)}', ${retryFreshFlag})">${retryBtnLabel}</button>
      </div>
    </div>

    <div class="subtabs">
      <button id="dbtn-preview" class="subtab ${activeDetailTab==='preview'?'active':''}" onclick="switchDetailTab('preview')">Video &amp; QA</button>
      <button id="dbtn-editor" class="subtab ${activeDetailTab==='editor'?'active':''}" onclick="switchDetailTab('editor')">Scene &amp; Script Editor (${sc ? sc.beats.length : 0})</button>
      <button id="dbtn-ai-edit" class="subtab ${activeDetailTab==='ai-edit'?'active':''}" onclick="switchDetailTab('ai-edit')">AI Edit With Prompt</button>
    </div>

    <div id="detail-msg" style="font-size:12px;color:var(--amber);margin-bottom:10px;"></div>

    <div id="dtab-preview" class="${activeDetailTab==='preview'?'':'hidden'}">
      ${previewStageHtml}
      <div class="${isBusy && !data.has_video ? '' : 'preview-wrap'}">
        ${videoHtml || thumbHtml ? `<div>${videoHtml}${thumbHtml}</div>` : ''}
        <div>
          ${sc ? `
          <div class="meta-box">
            <div class="stat-mini"><div class="k">Suggested Title</div><div class="v" style="font-size:13px">${esc((sc.title_candidates || [])[0] || j.topic)}</div></div>
            <div class="stat-mini"><div class="k">Duration</div><div class="v mono">${data.qa ? esc(data.qa.duration_sec) + 's' : '~' + Math.round(totalWords * 0.4) + 's'}</div></div>
            <div class="stat-mini"><div class="k">Audio LUFS</div><div class="v mono">${data.qa && data.qa.integrated_lufs != null ? esc(data.qa.integrated_lufs) + ' dB' : 'Pending'}</div></div>
            <div class="stat-mini"><div class="k">Voice Actor</div><div class="v" style="font-size:13px">${esc((data.meta && data.meta.voice) || 'Puck')} <span class="muted" style="font-size:11px;font-weight:500;">${(data.meta && data.meta.voice_engine) ? '(' + esc(data.meta.voice_engine) + ')' : ''}</span></div></div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:14px;padding:10px 12px;border-radius:10px;background:#0a1120;border:1px solid var(--line);">
            <span style="font-size:12px;color:var(--muted);font-weight:600;">Edit Video Voice:</span>
            <select id="job-voice-select" style="width:auto;min-width:190px;margin:0;padding:7px 10px;font-size:12.5px;"></select>
            <button type="button" class="btn secondary" onclick="previewJobVoice()" title="Preview selected voice">&#9654; Listen</button>
            <button type="button" class="btn secondary" ${isBusy ? 'disabled' : ''} onclick="changeJobVoice('${esc(j.job_id)}')">&#127908; Apply Voice &amp; Re-Render</button>
            <button type="button" class="btn secondary" onclick="setAsDefaultVoice(document.getElementById('job-voice-select')?.value)" title="Save as permanent default voice">&#9733; Set Default</button>
            <audio id="job-voice-audio" class="hidden" controls style="height:30px;margin-top:4px;width:100%;"></audio>
          </div>
          ${(() => {
            const ar = data.audience_report;
            if (!ar) return '';
            const badgeCls = ar.verdict === 'AUDIENCE_HIT' ? 'QA_PASSED' : (ar.verdict === 'PASSABLE' ? 'paused' : 'QA_FAILED');
            const verdictLabel = ar.verdict === 'AUDIENCE_HIT' ? 'AUDIENCE HIT' : (ar.verdict === 'PASSABLE' ? 'PASSABLE' : 'NEEDS POLISH');
            const issuesHtml = (ar.issues || []).length
              ? `<div style="margin-top:8px;font-size:12px;color:var(--amber);"><strong>Watch-outs:</strong> ${ar.issues.map(x => esc(x)).join(' &bull; ')}</div>`
              : '';
            const strHtml = (ar.strengths || []).length
              ? `<div style="margin-top:6px;font-size:12px;color:var(--green);"><strong>Highlights:</strong> ${ar.strengths.map(x => esc(x)).join(' &bull; ')}</div>`
              : '';
            return `
            <div style="margin-bottom:14px;padding:12px 14px;border-radius:12px;background:#09101f;border:1px solid rgba(56,189,248,0.28);">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                  <strong style="font-size:13.5px;color:var(--text);">Audience &amp; Animation Appeal Check</strong>
                  <span class="pill ${badgeCls}">${verdictLabel} &bull; ${ar.overall_score}/100</span>
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn secondary" onclick="runJobCritique('${esc(j.job_id)}', false)">&#128269; AI Audience Verdict</button>
                  <button type="button" class="btn primary" ${isBusy ? 'disabled' : ''} onclick="runJobCritique('${esc(j.job_id)}', true)">&#10024; Auto-Polish &amp; Re-Render</button>
                </div>
              </div>
              <div style="font-size:12.5px;color:var(--text);line-height:1.45;margin-bottom:10px;">${esc(ar.will_audience_like)}</div>
              <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;">
                <div class="stat-mini"><div class="k">Hook Power</div><div class="v mono">${ar.hook_score}/100</div></div>
                <div class="stat-mini"><div class="k">Story Flow</div><div class="v mono">${ar.story_flow_score}/100</div></div>
                <div class="stat-mini"><div class="k">3D Animation</div><div class="v mono">${ar.animation_score}/100</div></div>
                <div class="stat-mini"><div class="k">Voice Pacing</div><div class="v mono">${ar.voice_fit_score}/100</div></div>
              </div>
              ${strHtml}${issuesHtml}
              ${(() => {
                const vc = data.visual_critique;
                if (!vc) return '';
                const vCol = vc.passed ? 'var(--green)' : 'var(--amber)';
                return `<div style="margin-top:8px;padding-top:8px;border-top:1px solid rgba(148,163,184,0.16);font-size:12px;color:var(--muted);">
                  <strong style="color:${vCol};">Rendered Frame Critic (${vc.overall_visual_score}/100${vc.vision_used ? ' &bull; Vision AI' : ''}):</strong>
                  ${esc(vc.critique || '')}
                </div>`;
              })()}
            </div>`;
          })()}` : ''}
          ${(() => {
            const pr = data.production_review;
            if (!pr) {
              return sc ? `
              <div style="margin-bottom:14px;padding:12px 14px;border-radius:12px;background:#0a1222;border:1px solid rgba(16,185,129,0.28);display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
                <div>
                  <strong style="font-size:13.5px;color:var(--text);">Human Director Pre-Publish Gate</strong>
                  <div style="font-size:12px;color:var(--muted);margin-top:2px;">Inspect scroll-stop hook, story loop, acting sync &amp; rendered frames before YouTube publish.</div>
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn secondary" onclick="runProductionReview('${esc(j.job_id)}', false)">&#128373; Run Human Critic</button>
                  <button type="button" class="btn primary" ${isBusy ? 'disabled' : ''} onclick="runProductionReview('${esc(j.job_id)}', true)">&#128640; Auto-Fix &amp; Re-Render</button>
                </div>
              </div>` : '';
            }
            const pCls = pr.verdict === 'PUBLISH_APPROVED' ? 'QA_PASSED' : (pr.verdict === 'NEEDS_UPGRADE' ? 'paused' : 'QA_FAILED');
            const pLbl = pr.verdict === 'PUBLISH_APPROVED' ? 'PUBLISH APPROVED' : (pr.verdict === 'NEEDS_UPGRADE' ? 'NEEDS UPGRADE' : 'REJECTED');
            const blkHtml = (pr.blockers || []).length
              ? `<div style="margin-top:8px;font-size:12px;color:var(--red);"><strong>Blockers:</strong> ${pr.blockers.map(x => esc(x)).join(' &bull; ')}</div>`
              : '';
            const impHtml = (pr.improvements_applied || []).length
              ? `<div style="margin-top:6px;font-size:12px;color:var(--green);"><strong>Auto-Upgrades:</strong> ${pr.improvements_applied.map(x => esc(x)).join(' &bull; ')}</div>`
              : '';
            const beatNotesHtml = (pr.beat_notes || []).length
              ? `<div style="margin-top:8px;display:flex;flex-direction:column;gap:4px;">${pr.beat_notes.slice(0, 6).map(n => `
                  <div style="font-size:11.5px;color:var(--muted);padding:4px 8px;border-radius:6px;background:rgba(15,23,42,0.7);">
                    <strong style="color:${n.status === 'PASS' ? 'var(--green)' : 'var(--amber)'};">[${esc(n.beat_id || '')} &bull; ${esc(n.status || 'CHECK')}]</strong> ${esc(n.note || '')}
                  </div>`).join('')}</div>`
              : '';
            return `
            <div style="margin-bottom:14px;padding:12px 14px;border-radius:12px;background:#0a1222;border:1px solid rgba(16,185,129,0.32);">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                  <strong style="font-size:13.5px;color:var(--text);">Human Director Pre-Publish Gate</strong>
                  <span class="pill ${pCls}">${pLbl} &bull; ${pr.overall_score}/100</span>
                  ${pr.vision_used ? '<span class="pill paused">Vision AI</span>' : ''}
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn secondary" onclick="runProductionReview('${esc(j.job_id)}', false)">&#128373; Run Human Critic</button>
                  <button type="button" class="btn primary" ${isBusy ? 'disabled' : ''} onclick="runProductionReview('${esc(j.job_id)}', true)">&#128640; Auto-Fix &amp; Re-Render</button>
                </div>
              </div>
              <div style="font-size:12.5px;color:var(--text);line-height:1.45;margin-bottom:6px;">${esc(pr.director_summary || '')}</div>
              <div style="font-size:12px;color:var(--muted);margin-bottom:10px;"><strong>Viewer Reaction:</strong> ${esc(pr.audience_reaction || '')}</div>
              <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;">
                <div class="stat-mini"><div class="k">Scroll-Stop Hook</div><div class="v mono">${pr.scroll_stop_hook_score}/100</div></div>
                <div class="stat-mini"><div class="k">Story &amp; Loop</div><div class="v mono">${pr.story_loop_score}/100</div></div>
                <div class="stat-mini"><div class="k">Character Acting</div><div class="v mono">${pr.character_acting_score}/100</div></div>
                <div class="stat-mini"><div class="k">Visual Production</div><div class="v mono">${pr.visual_production_score}/100</div></div>
              </div>
              ${impHtml}${blkHtml}${beatNotesHtml}
            </div>`;
          })()}
          <h2 class="sec-h" style="margin-bottom:8px">Automated QA Checks</h2>
          <table><thead><tr><th>Check</th><th>Status</th><th>Detail</th></tr></thead><tbody>${qaRows}</tbody></table>
        </div>
      </div>
    </div>

    <div id="dtab-editor" class="${activeDetailTab==='editor'?'':'hidden'}">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;gap:8px;flex-wrap:wrap;">
        <span style="font-size:12.5px;color:var(--muted)">Control narrator commentary vs spoken character lines, locations, cameras, actions &amp; weather.</span>
        ${sc ? `<div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn secondary" ${isBusy ? 'disabled' : ''} onclick="saveScriptEdits('${esc(j.job_id)}', false)">Save Draft Only</button>
          <button class="btn primary" ${isBusy ? 'disabled' : ''} onclick="saveScriptEdits('${esc(j.job_id)}', true)">${isBusy ? 'Currently Rendering...' : 'Save Edits &amp; Re-Render'}</button>
        </div>` : ''}
      </div>
      ${beatsHtml}
    </div>

    <div id="dtab-ai-edit" class="${activeDetailTab==='ai-edit'?'':'hidden'}">
      ${sc ? `
        <label>Tell AI How To Modify This Existing Story &amp; Scenes</label>
        <div class="chip-row">
          <span class="chip" onclick="fillRewrite('Add a 50/50 split-screen contrast beat showing both sides side by side')">+ Split-Screen Contrast</span>
          <span class="chip" onclick="fillRewrite('Make characters speak dialogue out loud with speak_mode=dialogue in dramatic confrontation beats')">+ Character Dialogue</span>
          <span class="chip" onclick="fillRewrite('Make the story and ending much funnier with comedic reactions and exaggerated facial expressions')">+ Funnier Ending</span>
          <span class="chip" onclick="fillRewrite('Make atmosphere darker, spooky haunted mood, stormy rain weather, and suspenseful closing twist')">+ Darker / Horror</span>
        </div>
        <textarea id="rewrite-prompt-input" rows="4" oninput="editorDirty=true" placeholder="e.g. 'On beat 2 show the starving tail vs luxury dining hall side by side, change beat 4 action to run, and rewrite the ending twist...'"></textarea>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn primary" id="btn-rewrite-render" ${isBusy ? 'disabled' : ''} onclick="rewriteJob('${esc(j.job_id)}', true)">${isBusy ? 'Currently Rendering...' : 'AI Edit &amp; Re-Render Video'}</button>
          <button class="btn secondary" id="btn-rewrite-preview" ${isBusy ? 'disabled' : ''} onclick="rewriteJob('${esc(j.job_id)}', false)">Preview AI Script Edit Only</button>
        </div>
      ` : '<p style="color:var(--muted)">Wait for storyboard generation before AI rewriting.</p>'}
    </div>
  `;
  const srcVoice = document.getElementById('voice-input');
  const dstVoice = document.getElementById('job-voice-select');
  if (srcVoice && dstVoice) {
    dstVoice.innerHTML = srcVoice.innerHTML;
    const usedVoice = (data.meta && data.meta.voice) ? String(data.meta.voice) : 'Puck';
    if (![...dstVoice.options].some(o => o.value === usedVoice)) {
      const opt = document.createElement('option');
      opt.value = usedVoice;
      opt.textContent = usedVoice;
      dstVoice.appendChild(opt);
    }
    dstVoice.value = usedVoice;
  }
}

function fillRewrite(txt) {
  const el = document.getElementById('rewrite-prompt-input');
  if (el) { el.value = txt; editorDirty = true; }
}

async function rewriteJob(id, rerender) {
  const txt = document.getElementById('rewrite-prompt-input').value.trim();
  if (!txt) { showToast('Enter an AI edit prompt first.'); return; }
  const b1 = document.getElementById('btn-rewrite-render'), b2 = document.getElementById('btn-rewrite-preview');
  if (b1) b1.disabled = true; if (b2) b2.disabled = true;
  const language = document.getElementById('lang-input') ? document.getElementById('lang-input').value : 'hinglish';
  const voice = document.getElementById('voice-input') ? document.getElementById('voice-input').value : 'Puck';
  try {
    const res = await fetch(`/api/jobs/${id}/rewrite`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({instruction: txt, language, voice, rerender})
    });
    const d = await res.json().catch(() => ({}));
    if (res.ok) {
      editorDirty = false;
      activeDetailTab = rerender ? 'preview' : 'editor';
      showToast(rerender ? 'Story rewritten! Rendering updated video...' : 'Storyboard updated in Scene Editor!');
      lastJobSignature = null;
      await Promise.all([loadHealth(), loadJobs()]);
      await loadJobDetail(id);
    } else {
      showToast(d.detail || `Rewrite failed (${res.status})`);
    }
  } finally {
    if (b1) b1.disabled = false; if (b2) b2.disabled = false;
  }
}

async function saveScriptEdits(id, rerender=true) {
  const getMap = cls => Object.fromEntries([...document.querySelectorAll(cls)].map(e => [e.dataset.beat, e.value]));
  const caps = getMap('.edit-beat-caption');
  const speaks = getMap('.edit-beat-speak');
  const sets = getMap('.edit-beat-setting');
  const themes = getMap('.edit-beat-theme');
  const cams = getMap('.edit-beat-camera');
  const acts = getMap('.edit-beat-action');
  const weaths = getMap('.edit-beat-weather');
  const beats = [...document.querySelectorAll('.edit-beat-narration')].map(el => ({
    beat_id: el.dataset.beat,
    narration: el.value,
    caption: caps[el.dataset.beat] !== undefined ? caps[el.dataset.beat] : null,
    speak_mode: speaks[el.dataset.beat],
    setting: sets[el.dataset.beat],
    arch_theme: themes[el.dataset.beat],
    camera: cams[el.dataset.beat],
    action: acts[el.dataset.beat],
    weather: weaths[el.dataset.beat],
  }));
  const language = document.getElementById('lang-input') ? document.getElementById('lang-input').value : 'hinglish';
  const voice = document.getElementById('voice-input') ? document.getElementById('voice-input').value : 'Puck';
  const res = await fetch(`/api/jobs/${id}/script`, {
    method: 'PUT', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({beats, language, voice, rerender})
  });
  const d = await res.json().catch(() => ({}));
  if (res.ok) {
    editorDirty = false;
    if (rerender) activeDetailTab = 'preview';
    showToast(rerender ? 'Saved scene edits! Re-rendering video...' : 'Saved script draft!');
    lastJobSignature = null;
    await Promise.all([loadHealth(), loadJobs()]);
    await loadJobDetail(id);
  } else {
    showToast(d.detail || 'Failed to save edits.');
  }
}

async function submitJob(topicOverride=null, topicId=null) {
  const now = Date.now();
  if (now < submitCooldownUntil) {
    showToast('Submission cooldown — switching to active render...');
    return;
  }
  const b1 = document.getElementById('btn-generate'), b2 = document.getElementById('btn-random');
  if (b1) { b1.disabled = true; b1.textContent = 'Queuing...'; }
  if (b2) b2.disabled = true;
  submitCooldownUntil = now + 3500;
  try {
    const customEl = document.getElementById('custom-script-input');
    const custom_script = customEl ? customEl.value.trim() : '';
    const topic = (topicOverride || document.getElementById('topic-input').value.trim()) || 'auto';
    const aspect_ratio = document.getElementById('aspect-input').value;
    const styleEl = document.getElementById('style-input');
    const visual_style = styleEl ? styleEl.value : 'ricks_v11';
    const modeEl = document.getElementById('story-mode-input');
    const selected_mode = modeEl ? modeEl.value : 'auto';
    const spEl = document.getElementById('style-profile-input');
    const style_profile = (spEl && spEl.value && spEl.value !== 'auto') ? spEl.value : null;
    const exactEl = document.getElementById('exact-script-input');
    const preserve_exact_script = exactEl ? (exactEl.value === 'true') : false;
    const story_mode = (custom_script && preserve_exact_script) ? 'custom' : selected_mode;
    const langEl = document.getElementById('lang-input');
    const language = langEl ? langEl.value : 'hinglish';
    const voiceEl = document.getElementById('voice-input');
    const voice = voiceEl ? voiceEl.value : 'Puck';
    const aiDirEl = document.getElementById('ai-director-input');
    const use_llm_director = aiDirEl ? (aiDirEl.value === 'true') : true;
    const client_token = (crypto && crypto.randomUUID) ? crypto.randomUUID() : String(now);
    const res = await fetch('/api/jobs', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        topic, aspect_ratio, visual_style, story_mode, style_profile, language, voice,
        custom_script: custom_script || null,
        preserve_exact_script,
        use_llm_director,
        topic_id: topicId,
        client_token
      })
    });
    const data = await res.json();
    selectedJobId = data.job.job_id;
    editorDirty = false;
    lastJobSignature = null;
    activeDetailTab = 'preview';
    if (!data.already_running) {
      document.getElementById('topic-input').value = '';
      if (customEl) { customEl.value = ''; updateWordCounter(); }
      showToast(data.queue_position > 1 ? `Added "${data.job.topic}" to queue (#${data.queue_position})` : `Started rendering "${data.job.topic}"!`);
    } else {
      showToast(data.message || 'Already rendering/queued — opened active video!');
    }
    await Promise.all([loadHealth(), loadJobs()]);
  } finally {
    setTimeout(() => {
      if (b1) { b1.disabled = false; b1.innerHTML = '&#10024; Generate Video'; }
      if (b2) b2.disabled = false;
    }, Math.max(0, submitCooldownUntil - Date.now()));
  }
}

async function retryJob(id, fresh=false) {
  const res = await fetch(`/api/jobs/${id}/retry?fresh=${fresh ? 'true' : 'false'}`, {method: 'POST'});
  const data = await res.json().catch(() => ({}));
  if (data.already_running) {
    showToast('This video is already rendering!');
  } else {
    showToast(fresh ? `Started fresh re-render for ${id}` : `Resumed ${id}`);
  }
  lastJobSignature = null;
  activeDetailTab = 'preview';
  await Promise.all([loadHealth(), loadJobs()]);
}

function previewJobVoice() {
  const voice = document.getElementById('job-voice-select')?.value || 'Puck';
  const lang = document.getElementById('lang-input')?.value || 'hinglish';
  const audioEl = document.getElementById('job-voice-audio');
  if (!audioEl) return;
  audioEl.classList.remove('hidden');
  audioEl.src = `/api/voices/preview?voice=${encodeURIComponent(voice)}&language=${encodeURIComponent(lang)}&t=${Date.now()}`;
  audioEl.play().catch(() => {});
}

async function changeJobVoice(id) {
  const sel = document.getElementById('job-voice-select');
  const voice = sel ? sel.value : 'Puck';
  const msg = document.getElementById('detail-msg');
  if (msg) msg.textContent = `Switching voice to ${voice} and queueing re-render...`;
  const res = await fetch(`/api/jobs/${id}/voice`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({voice, rerender: true})
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = data.detail || 'Could not change voice';
    if (msg) msg.textContent = err;
    showToast(err);
    return;
  }
  showToast(`Voice updated to ${voice} — re-rendering whole video!`);
  lastJobSignature = null;
  activeDetailTab = 'preview';
  await Promise.all([loadHealth(), loadJobs()]);
}

function applyDefaultVoiceSelection(v) {
  ['voice-input', 'auto-voice'].forEach((elId) => {
    const sel = document.getElementById(elId);
    if (!sel || !v) return;
    if (![...sel.options].some(o => o.value === v)) {
      const opt = document.createElement('option');
      opt.value = v; opt.textContent = v;
      sel.appendChild(opt);
    }
    sel.value = v;
  });
}

async function setAsDefaultVoice(explicitVoice) {
  const voice = explicitVoice || document.getElementById('voice-input')?.value || 'Puck';
  const res = await fetch('/api/settings/voice', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({voice})
  });
  const d = await res.json().catch(() => ({}));
  if (res.ok) {
    applyDefaultVoiceSelection(d.default_voice);
    showToast(`Saved "${d.default_voice}" as your default voice!`);
  } else {
    showToast(d.detail || 'Could not save default voice.');
  }
}

async function runJobCritique(id, autoFix=false) {
  const msg = document.getElementById('detail-msg');
  if (msg) msg.textContent = autoFix
    ? 'AI critic polishing hook, flow & 3D animation and re-rendering...'
    : 'Running deep audience appeal & animation quality check...';
  const res = await fetch(`/api/jobs/${id}/critique`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      use_llm: true,
      auto_fix: Boolean(autoFix),
      rerender: Boolean(autoFix),
      language: document.getElementById('lang-input')?.value || 'hinglish'
    })
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = d.detail || 'Critique failed';
    if (msg) msg.textContent = err;
    showToast(err);
    return;
  }
  const rep = d.audience_report;
  showToast(d.rerendering
    ? `Polished script (${rep.overall_score}/100) — re-rendering video!`
    : `Audience Score: ${rep.overall_score}/100 (${rep.verdict})`);
  lastJobSignature = null;
  await Promise.all([loadHealth(), loadJobs(), loadJobDetail(id)]);
}

async function runProductionReview(id, autoUpgrade=false) {
  const msg = document.getElementById('detail-msg');
  if (msg) msg.textContent = autoUpgrade
    ? 'Human Director agent upgrading weak beats & queueing re-render...'
    : 'Human Director agent inspecting hook, loop pacing, acting & keyframes...';
  const res = await fetch(`/api/jobs/${id}/production-review`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      use_vision: true,
      auto_upgrade: Boolean(autoUpgrade),
      rerender: Boolean(autoUpgrade),
      min_publish_score: 76,
      language: document.getElementById('lang-input')?.value || 'hinglish'
    })
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = d.detail || 'Pre-publish review failed';
    if (msg) msg.textContent = err;
    showToast(err);
    return;
  }
  const pr = d.production_review;
  showToast(d.rerendering
    ? `Director upgraded (${pr.overall_score}/100) — re-rendering!`
    : `Director Verdict: ${pr.overall_score}/100 (${pr.verdict})`);
  lastJobSignature = null;
  await Promise.all([loadHealth(), loadJobs(), loadJobDetail(id)]);
}

async function analyzeNiche() {
  const niche = (document.getElementById('niche-input')?.value || '').trim();
  if (!niche) { showToast('Enter a niche first.'); return; }
  const mode = document.getElementById('niche-mode-input')?.value || 'auto';
  const box = document.getElementById('niche-report-box');
  document.getElementById('intel-msg').textContent = `Analyzing niche "${niche}"...`;
  const res = await fetch('/api/intel/analyze-niche', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      niche,
      language: document.getElementById('lang-input')?.value || 'hinglish',
      story_mode: mode
    })
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) {
    document.getElementById('intel-msg').textContent = `Error: ${d.detail || 'Analysis failed'}`;
    return;
  }
  document.getElementById('intel-msg').textContent = `Analyzed "${d.niche}" — extracted ${d.patterns.length} rules & ${d.topic_ideas.length} viral topic ideas!`;
  if (box) {
    box.classList.remove('hidden');
    const compCls = d.competition_level === 'LOW' ? 'QA_PASSED' : (d.competition_level === 'MEDIUM' ? 'paused' : 'QA_FAILED');
    box.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <span class="pill QA_PASSED">Demand: ${d.demand_score}/100</span>
          <span class="pill ${compCls}">Competition: ${esc(d.competition_level)}</span>
          <span class="pill">Genre: ${esc(d.recommended_story_mode)}</span>
          <span class="pill">Best Voice: ${esc(d.recommended_voice)}</span>
        </div>
        <button type="button" class="btn secondary" style="padding:6px 10px;font-size:11.5px;" onclick="applyNicheRecommendation('${esc(d.recommended_story_mode)}', '${esc(d.recommended_voice)}')">Apply to Studio</button>
      </div>
      <div style="font-size:12.5px;color:var(--text);line-height:1.45;margin-bottom:8px;">${esc(d.viewer_psychology)}</div>
      ${(d.winning_hooks || []).length ? `<div style="font-size:11.5px;color:var(--blue);margin-bottom:4px;"><strong>Winning Hooks:</strong> ${d.winning_hooks.map(h => esc(h)).join(' &bull; ')}</div>` : ''}
      ${(d.visual_tropes || []).length ? `<div style="font-size:11.5px;color:var(--muted);"><strong>Visual Tropes:</strong> ${d.visual_tropes.map(v => esc(v)).join(' &bull; ')}</div>` : ''}
    `;
  }
  loadIntel();
}

function applyNicheRecommendation(mode, voice) {
  const mSel = document.getElementById('story-mode-input');
  if (mSel && mode) mSel.value = mode;
  applyDefaultVoiceSelection(voice);
  switchTab('studio', document.querySelector('.tab'));
  showToast(`Applied ${mode} + ${voice} voice to Video Studio!`);
}

async function syncChannel() {
  const channel = document.getElementById('channel-input').value.trim();
  if (!channel) return;
  document.getElementById('intel-msg').textContent = 'Syncing channel & transcripts...';
  const res = await fetch('/api/intel/sync', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({channel, max_videos: 10})
  });
  const data = await res.json();
  document.getElementById('intel-msg').textContent = res.ok
    ? `Synced ${data.channel.title} (${data.videos_synced} videos)`
    : `Error: ${data.detail}`;
  loadIntel();
}

async function analyzeIntel() {
  document.getElementById('intel-msg').textContent = 'Distilling patterns & topics...';
  const res = await fetch('/api/intel/analyze', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({})
  });
  const data = await res.json();
  document.getElementById('intel-msg').textContent = res.ok
    ? `Extracted ${data.patterns.length} rules & ${data.topic_ideas.length} topic ideas.`
    : `Error: ${data.detail}`;
  loadIntel();
}

async function loadIntel() {
  const res = await fetch('/api/intel');
  const d = await res.json();
  document.getElementById('patterns-list').innerHTML = d.patterns.length
    ? d.patterns.map(p => `<div class="beat-card"><strong>[${esc(p.pattern_type.toUpperCase())}] ${esc(p.title)}</strong><br/><span style="color:var(--muted)">${esc(p.guidance)}</span></div>`).join('')
    : '<p style="color:var(--muted)">Sync a channel and click Extract Patterns.</p>';
  document.getElementById('topics-list').innerHTML = d.topics.length
    ? d.topics.map(t => `
        <div class="beat-card" style="display:flex;justify-content:space-between;align-items:center;gap:12px">
          <div><strong>${esc(t.topic)}</strong> <span class="pill">${esc(t.status)}</span><br/>
          <span style="color:var(--muted)">${esc(t.angle)}</span></div>
          <button class="btn primary" data-topic="${esc(t.topic)}" data-id="${esc(t.topic_id)}" onclick="produceTopic(this.dataset.topic, this.dataset.id)">Produce</button>
        </div>`).join('')
    : '<p style="color:var(--muted)">No topic ideas yet.</p>';
  document.getElementById('intel-videos').innerHTML = d.videos.length
    ? `<table><thead><tr><th>Title</th><th>Views</th><th>Outlier</th></tr></thead><tbody>` +
      d.videos.slice(0, 15).map(v => `<tr><td>${esc(v.title)}</td><td>${v.view_count ?? 'RSS'}</td><td>${v.outlier_score ? v.outlier_score + 'x' : '-'}</td></tr>`).join('') +
      '</tbody></table>'
    : '<p style="color:var(--muted)">No channels synced yet.</p>';
}

function produceTopic(topic, topicId) {
  switchTab('studio', document.querySelector('.tab'));
  submitJob(topic, topicId);
}

async function onJobUploadModeChange() {
  const mode = document.getElementById('job-upload-mode')?.value || 'smart_slot';
  const dtEl = document.getElementById('job-schedule-dt');
  if (!dtEl) return;
  if (mode === 'scheduled_custom') {
    dtEl.classList.remove('hidden');
    if (!dtEl.value) {
      try {
        const d = await (await fetch('/api/publish/next-slot')).json();
        const iso = d.next_publish_at || new Date(Date.now() + 2 * 3600 * 1000).toISOString();
        const local = new Date(iso);
        const pad = n => String(n).padStart(2, '0');
        dtEl.value = `${local.getFullYear()}-${pad(local.getMonth()+1)}-${pad(local.getDate())}T${pad(local.getHours())}:${pad(local.getMinutes())}`;
      } catch (e) {}
    }
  } else {
    dtEl.classList.add('hidden');
  }
}

async function uploadJobWithMode(jobId, explicitMode=null, explicitIso=null) {
  const mode = explicitMode || document.getElementById('job-upload-mode')?.value || 'private';
  const msg = document.getElementById('detail-msg');
  if (latestHealth && !latestHealth.youtube_connected) {
    if (msg) {
      msg.innerHTML = `YouTube channel not connected yet. <button type="button" class="btn primary" style="padding:4px 10px;font-size:11.5px;margin-left:6px;" onclick="switchTab('publish', document.querySelectorAll('.tab')[2]); connectYouTube();">Connect YouTube Now</button>`;
    }
    showToast('Connect your YouTube channel first in Publish & Automation.');
    return;
  }
  if (msg) msg.textContent = `Uploading (${mode}) to YouTube...`;
  const payload = { privacy_status: (mode === 'smart_slot' || mode === 'scheduled_custom' || mode === 'scheduled') ? 'private' : mode };
  if (mode === 'smart_slot' || mode === 'scheduled') {
    payload.use_smart_slot = true;
  } else if (mode === 'scheduled_custom') {
    const rawLocal = explicitIso || document.getElementById('job-schedule-dt')?.value;
    if (!rawLocal) {
      showToast('Pick a date & time first.');
      return;
    }
    const dt = new Date(rawLocal);
    if (isNaN(dt.getTime())) { showToast('Invalid date/time.'); return; }
    payload.scheduled_publish_at = dt.toISOString().split('.')[0] + 'Z';
  }
  const res = await fetch(`/api/jobs/${jobId}/upload`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  const data = await res.json();
  const slotInfo = data.slot_reason ? ` (${data.slot_reason})` : '';
  const txt = res.ok
    ? `Uploaded (${data.published.scheduled_publish_at ? 'scheduled ' + new Date(data.published.scheduled_publish_at).toLocaleString() : data.published.privacy_status})${slotInfo}: https://youtu.be/${data.published.youtube_video_id}`
    : `Upload blocked: ${data.detail}`;
  if (msg) msg.textContent = txt;
  showToast(txt);
  if (res.ok) {
    lastJobSignature = null;
    if (selectedJobId === jobId) loadJobDetail(jobId);
    loadPublishAndAutomation();
  }
}

async function queueJobForAutopilot(jobId, explicitIso=null) {
  const mode = document.getElementById('job-upload-mode')?.value || 'smart_slot';
  let desiredIso = explicitIso;
  if (!desiredIso && mode === 'scheduled_custom') {
    const rawLocal = document.getElementById('job-schedule-dt')?.value;
    if (rawLocal) {
      const dt = new Date(rawLocal);
      if (!isNaN(dt.getTime())) desiredIso = dt.toISOString().split('.')[0] + 'Z';
    }
  }
  const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/queue-schedule`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ desired_publish_at: desiredIso || null, privacy_status: 'scheduled' })
  });
  const d = await res.json().catch(() => ({}));
  showToast(res.ok ? 'Added generated video to Smart Publish Queue!' : (d.detail || 'Could not queue video'));
  if (res.ok && selectedJobId === jobId) { lastJobSignature = null; loadJobDetail(jobId); }
  loadPublishAndAutomation();
}

async function upgradeLiveYtDescription(jobId) {
  const msg = document.getElementById('detail-msg');
  if (msg) msg.textContent = 'Generating rich story description & updating YouTube...';
  const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/upgrade-description`, { method: 'POST' });
  const d = await res.json().catch(() => ({}));
  showToast(res.ok ? 'Updated YouTube video with rich story description!' : (d.detail || 'Could not update description'));
  if (msg) msg.textContent = res.ok ? 'Live YouTube description upgraded cleanly!' : (d.detail || '');
}

function onCadenceModeChange() {
  const mode = document.getElementById('auto-cadence-mode')?.value || 'daily';
  const ivWrap = document.getElementById('auto-interval-wrap');
  const ckWrap = document.getElementById('auto-clock-wrap');
  if (ivWrap) ivWrap.style.display = mode === 'interval' ? 'block' : 'none';
  if (ckWrap) ckWrap.style.display = mode === 'daily' ? 'grid' : 'none';
  updateLocalRunTimeHint();
}

function onIntervalHoursInput() {
  updateLocalRunTimeHint();
}

function renderUploadSlotInputs(existingUtcList) {
  const wrap = document.getElementById('auto-upload-slots-wrap');
  if (!wrap) return;
  const count = Math.max(1, Math.min(5, parseInt(document.getElementById('auto-videos-count')?.value || '1', 10) || 1));
  const mode = document.getElementById('auto-upload-mode')?.value || 'scheduled';
  if (mode !== 'scheduled') {
    wrap.innerHTML = `<div style="font-size:11.5px;color:var(--muted);padding:6px 10px;border:1px dashed var(--line);border-radius:10px;">Upload times apply when Upload Mode is <b>Upload &amp; Auto-Schedule</b> (currently: ${esc(mode)}).</div>`;
    updateLocalRunTimeHint();
    return;
  }
  const currentLocal = Array.isArray(existingUtcList)
    ? existingUtcList.map(u => utcHhmmToLocal(u || ''))
    : Array.from({ length: 5 }, (_, idx) => (document.getElementById(`auto-upload-slot-${idx}`)?.value || '').trim());
  let html = '';
  for (let i = 0; i < count; i++) {
    const val = currentLocal[i] || '';
    html += `
      <div style="display:grid;grid-template-columns:1fr auto;gap:8px;align-items:end;">
        <div>
          <label>Video ${i + 1} Upload Time (Your Local Time &bull; blank = Auto Best Time)</label>
          <input id="auto-upload-slot-${i}" type="time" value="${esc(val)}" style="margin-bottom:0;" oninput="updateLocalRunTimeHint()" />
        </div>
        <button type="button" class="btn secondary" style="padding:8px 11px;font-size:11.5px;" onclick="const el=document.getElementById('auto-upload-slot-${i}');if(el)el.value='';updateLocalRunTimeHint();">Auto Best Time</button>
      </div>`;
  }
  wrap.innerHTML = html;
  updateLocalRunTimeHint();
}

function collectUploadSlotTimesUtc() {
  const count = Math.max(1, Math.min(5, parseInt(document.getElementById('auto-videos-count')?.value || '1', 10) || 1));
  const out = [];
  for (let i = 0; i < count; i++) {
    const v = (document.getElementById(`auto-upload-slot-${i}`)?.value || '').trim();
    out.push(v ? localHhmmToUtc(v) : '');
  }
  return out;
}

function utcHhmmToLocal(utcStr) {
  const m = /^(\\d{1,2}):(\\d{2})$/.exec((utcStr || '').trim());
  if (!m) return '';
  const d = new Date();
  d.setUTCHours(parseInt(m[1], 10), parseInt(m[2], 10), 0, 0);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function localHhmmToUtc(localStr) {
  const m = /^(\\d{1,2}):(\\d{2})$/.exec((localStr || '').trim());
  if (!m) return '';
  const d = new Date();
  d.setHours(parseInt(m[1], 10), parseInt(m[2], 10), 0, 0);
  return `${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}`;
}

function updateLocalRunTimeHint() {
  const mode = document.getElementById('auto-cadence-mode')?.value || 'daily';
  const iv = parseInt(document.getElementById('auto-interval-hours')?.value || '24', 10);
  const count = Math.max(1, Math.min(5, parseInt(document.getElementById('auto-videos-count')?.value || '1', 10) || 1));
  const slotLabels = [];
  for (let i = 0; i < count; i++) {
    const v = (document.getElementById(`auto-upload-slot-${i}`)?.value || '').trim();
    slotLabels.push(v ? `${v}` : 'Auto Best Time');
  }
  const upMode = document.getElementById('auto-upload-mode')?.value || 'scheduled';
  const upNote = upMode === 'scheduled' ? ` \u2022 Upload: ${slotLabels.join(', ')}` : '';
  const el = document.getElementById('auto-local-hint');
  if (mode === 'interval') {
    if (el) el.textContent = `Repeats automatically every ${iv}h${upNote}`;
    return;
  }
  const h = parseInt(document.getElementById('auto-hour')?.value || '6', 10);
  const m = parseInt(document.getElementById('auto-minute')?.value || '0', 10);
  const d = new Date();
  d.setUTCHours(isNaN(h) ? 6 : h, isNaN(m) ? 0 : m, 0, 0);
  if (el) el.textContent = `Runs daily at ${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')} UTC (~${d.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})} local)${upNote}`;
}

async function saveClientSecret() {
  const secret_json = (document.getElementById('oauth-json-input')?.value || '').trim();
  if (!secret_json) { showToast('Paste Google OAuth JSON first.'); return; }
  const res = await fetch('/api/youtube/client-secret', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ secret_json })
  });
  const d = await res.json().catch(() => ({}));
  showToast(res.ok ? 'OAuth client secret saved! Click Connect YouTube Channel next.' : (d.detail || 'Invalid OAuth JSON'));
  if (res.ok) {
    window._manualSecretEdit = false;
    await loadPublishAndAutomation();
    document.getElementById('pub-msg').textContent = 'OAuth JSON saved cleanly! Now click "Connect YouTube Channel" above.';
  } else {
    document.getElementById('pub-msg').textContent = d.detail || 'Invalid OAuth JSON';
  }
}

function uploadSecretFile(inputEl) {
  const f = inputEl?.files?.[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    document.getElementById('oauth-json-input').value = String(reader.result || '');
    saveClientSecret();
  };
  reader.readAsText(f);
}

async function connectYouTube() {
  const btn = document.getElementById('btn-yt-connect');
  const linkBox = document.getElementById('yt-auth-link-box');
  const linkEl = document.getElementById('yt-auth-link');
  const pubMsg = document.getElementById('pub-msg');
  // Open blank tab synchronously on user gesture so Firefox/Chrome popup blockers never block it after await
  let authWin = null;
  try { authWin = window.open('about:blank', '_blank'); } catch (_) {}
  if (btn) { btn.disabled = true; btn.textContent = 'Preparing Google Sign-In...'; }
  try {
    const res = await fetch('/api/youtube/auth', { method: 'POST' });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (authWin && !authWin.closed) authWin.close();
      showToast(d.detail || 'Authorization failed.');
      if (pubMsg) pubMsg.textContent = d.detail || 'Authorization failed.';
      return;
    }
    if (d.authorized) {
      if (authWin && !authWin.closed) authWin.close();
      linkBox?.classList.add('hidden');
      showToast(d.channel ? `Connected to ${d.channel.title}!` : 'YouTube channel authorized!');
      loadPublishAndAutomation();
      loadHealth();
      return;
    }
    if (d.auth_url) {
      if (linkEl) linkEl.href = d.auth_url;
      linkBox?.classList.remove('hidden');
      if (pubMsg) pubMsg.textContent = 'Google Sign-In link ready! Complete sign-in in the new tab (or click "Open Google Sign-In Page" above).';
      if (authWin && !authWin.closed) {
        authWin.location.href = d.auth_url;
      }
      clearInterval(window._oauthWaitTimer);
      let tries = 0;
      window._oauthWaitTimer = setInterval(async () => {
        tries += 1;
        if (tries > 100) { clearInterval(window._oauthWaitTimer); return; }
        const chk = await fetch('/api/publish').then(r => r.json()).catch(() => null);
        if (chk?.oauth?.token_present) {
          clearInterval(window._oauthWaitTimer);
          linkBox?.classList.add('hidden');
          if (pubMsg) pubMsg.textContent = chk.channel ? `Connected to ${chk.channel.title}!` : 'YouTube channel connected!';
          showToast(chk.channel ? `Connected to ${chk.channel.title}!` : 'YouTube channel connected!');
          loadPublishAndAutomation();
          loadHealth();
        }
      }, 1500);
    }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = 'Connect YouTube Channel'; }
  }
}

function toggleOAuthSetupBox() {
  const setupBox = document.getElementById('yt-setup-box');
  if (!setupBox) return;
  const opening = setupBox.classList.contains('hidden');
  setupBox.classList.toggle('hidden');
  window._manualSecretEdit = opening;
}

async function disconnectYouTube() {
  await fetch('/api/youtube/disconnect', { method: 'POST' });
  showToast('Disconnected YouTube channel token.');
  loadPublishAndAutomation();
  loadHealth();
}

async function loadPublishAndAutomation() {
  const [pRes, aRes] = await Promise.all([fetch('/api/publish'), fetch('/api/automation')]);
  const p = await pRes.json();
  const a = await aRes.json();

  const connPill = document.getElementById('yt-conn-pill');
  const setupBox = document.getElementById('yt-setup-box');
  const btnConn = document.getElementById('btn-yt-connect');
  const btnDisc = document.getElementById('btn-yt-disconnect');
  if (p.oauth.token_present) {
    connPill.textContent = 'CONNECTED';
    connPill.className = 'pill QA_PASSED';
    if (!window._manualSecretEdit) setupBox?.classList.add('hidden');
    btnConn?.classList.add('hidden');
    btnDisc?.classList.remove('hidden');
    document.getElementById('yt-auth-link-box')?.classList.add('hidden');
  } else {
    connPill.textContent = p.oauth.client_secrets_present ? 'READY TO SIGN IN' : 'SETUP NEEDED';
    connPill.className = 'pill paused';
    if (!p.oauth.client_secrets_present || window._manualSecretEdit) setupBox?.classList.remove('hidden');
    else setupBox?.classList.add('hidden');
    btnConn?.classList.remove('hidden');
    btnDisc?.classList.add('hidden');
  }

  const chHtml = p.channel ? `
    <div style="display:flex;align-items:center;gap:12px;padding:10px 12px;border-radius:10px;background:#080c16;border:1px solid var(--line);margin-bottom:8px;">
      ${p.channel.avatar_url ? `<img src="${esc(p.channel.avatar_url)}" style="width:42px;height:42px;border-radius:50%;" />` : ''}
      <div>
        <div style="font-weight:700;color:var(--text);font-size:14px;">${esc(p.channel.title)} <span style="color:var(--blue);font-size:12px;">${esc(p.channel.custom_url || '')}</span></div>
        <div style="font-size:12px;color:var(--muted);">${p.channel.subscriber_count.toLocaleString()} subs &bull; ${p.channel.video_count.toLocaleString()} videos &bull; ${p.channel.view_count.toLocaleString()} views</div>
      </div>
    </div>` : '';

  document.getElementById('oauth-status').innerHTML = `
    ${chHtml}
    <div>Client Secrets JSON: <strong>${p.oauth.client_secrets_present ? '&#10003; Saved (.cache/youtube_client_secret.json)' : 'Missing (paste or upload below)'}</strong></div>
    <div>OAuth User Token: <strong>${p.oauth.token_present ? '&#10003; Authorized' : 'Not signed in yet'}</strong> &bull; Self-Learned Playbook Rules: <strong>${p.patterns_count || 0}</strong></div>
  `;

  const perfByVid = Object.fromEntries((p.performance || []).map(m => [m.youtube_video_id, m]));
  const snap = p.analytics || {};
  const chSum = snap.channel_summary || p.channel || {};
  const ov = snap.overview_90d || {};
  const apiPill = document.getElementById('pub-api-pill');
  const noticeEl = document.getElementById('pub-analytics-notice');
  if (apiPill) {
    if (snap.synced_at) {
      apiPill.textContent = snap.analytics_api_enabled ? 'Analytics v2 + Data v3' : 'Data API v3 Live';
      apiPill.className = snap.analytics_api_enabled ? 'pill QA_PASSED' : 'pill paused';
    } else {
      apiPill.textContent = p.oauth.token_present ? 'Ready to Sync' : 'Not Connected';
      apiPill.className = 'pill';
    }
  }
  if (noticeEl) {
    if (snap.synced_at && snap.analytics_api_enabled === false) {
      noticeEl.classList.remove('hidden');
      const linkBtn = snap.enable_analytics_url
        ? ` <a href="${esc(snap.enable_analytics_url)}" target="_blank" rel="noopener" style="color:#93c5fd;font-weight:700;text-decoration:underline;margin-left:6px;">Enable YouTube Analytics API &rarr;</a>`
        : '';
      noticeEl.innerHTML = `Showing live Views, Likes &amp; Comments via YouTube Data API v3. To unlock Watch Time, Retention Curves &amp; Traffic Sources, enable Analytics API in Google Cloud Console and re-sync.${linkBtn}`;
    } else {
      noticeEl.classList.add('hidden');
    }
  }

  // Merge Studio uploads + live synced YouTube channel videos cleanly
  const snapVideos = Array.isArray(snap.videos) ? snap.videos : [];
  const mergedMap = {};
  snapVideos.forEach(v => { mergedMap[v.youtube_video_id] = Object.assign({}, v); });
  (p.published || []).forEach(v => {
    const m = perfByVid[v.youtube_video_id] || {};
    const existing = mergedMap[v.youtube_video_id] || {};
    mergedMap[v.youtube_video_id] = Object.assign({
      youtube_video_id: v.youtube_video_id,
      title: v.title,
      privacy_status: v.privacy_status,
      scheduled_publish_at: v.scheduled_publish_at,
      published_at: v.uploaded_at,
      is_studio_upload: true,
    }, existing, m);
  });
  const allVideos = Object.values(mergedMap).sort((a, b) => (b.views || 0) - (a.views || 0));
  window._ytAnalyticsVideos = mergedMap;

  const totalViewsSum = (chSum.view_count || chSum.total_views || ov.views || allVideos.reduce((acc, v) => acc + (v.views || 0), 0));
  const totalLikes = ov.likes != null ? ov.likes : allVideos.reduce((acc, v) => acc + (v.likes || 0), 0);
  const totalComments = ov.comments != null ? ov.comments : allVideos.reduce((acc, v) => acc + (v.comments || 0), 0);
  const avgRet = ov.average_view_percentage != null && ov.average_view_percentage > 0
    ? ov.average_view_percentage.toFixed(1) + '%'
    : (() => {
        const withRet = allVideos.filter(v => (v.average_view_percentage || 0) > 0);
        return withRet.length ? (withRet.reduce((a, v) => a + v.average_view_percentage, 0) / withRet.length).toFixed(1) + '%' : '-';
      })();
  const kpiEl = document.getElementById('pub-kpi-grid');
  if (kpiEl) {
    kpiEl.innerHTML = [
      ['Subscribers', (chSum.subscriber_count != null ? Number(chSum.subscriber_count).toLocaleString() : '-')],
      ['Total Views', Number(totalViewsSum || 0).toLocaleString()],
      ['Watch Time (90d)', ov.watch_time_minutes != null ? `${Number(ov.watch_time_minutes).toLocaleString()} min` : '-'],
      ['Avg Retention', avgRet],
      ['Likes / Comments', `${Number(totalLikes).toLocaleString()} / ${Number(totalComments).toLocaleString()}`],
      ['Videos Tracked', `${allVideos.length} (${chSum.video_count || chSum.total_videos || allVideos.length} total)`],
    ].map(([k, v]) => `<div class="stat-mini"><div class="k">${esc(k)}</div><div class="v mono" style="font-size:13.5px;">${esc(v)}</div></div>`).join('');
  }

  // 28d Daily Trend + Traffic Sources
  const trendsBox = document.getElementById('pub-trends-box');
  const trendRows = Array.isArray(snap.daily_trend) ? snap.daily_trend : [];
  const srcRows = Array.isArray(snap.traffic_sources) ? snap.traffic_sources : [];
  if (trendsBox) {
    if (trendRows.length || srcRows.length) {
      trendsBox.classList.remove('hidden');
      const maxDayViews = Math.max(1, ...trendRows.map(d => d.views || 0));
      const barsHtml = trendRows.length
        ? `<div style="padding:10px;border-radius:10px;background:#080c16;border:1px solid var(--line);">
             <div style="font-size:11px;font-weight:700;color:var(--muted);margin-bottom:8px;">28-DAY DAILY VIEWS</div>
             <div style="display:flex;align-items:flex-end;gap:3px;height:68px;">
               ${trendRows.slice(-28).map(d => {
                 const h = Math.max(6, Math.round(((d.views || 0) / maxDayViews) * 62));
                 return `<div title="${esc(d.day)}: ${d.views} views" style="flex:1;height:${h}px;background:linear-gradient(180deg,var(--blue),#2563eb);border-radius:3px 3px 0 0;"></div>`;
               }).join('')}
             </div>
           </div>`
        : '';
      const srcHtml = srcRows.length
        ? `<div style="padding:10px;border-radius:10px;background:#080c16;border:1px solid var(--line);">
             <div style="font-size:11px;font-weight:700;color:var(--muted);margin-bottom:6px;">TOP TRAFFIC SOURCES (90D)</div>
             ${srcRows.slice(0, 5).map(r => `<div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:3px;"><span>${esc(r.source.replace(/_/g,' '))}</span><strong class="mono">${Number(r.views).toLocaleString()}</strong></div>`).join('')}
           </div>`
        : '';
      trendsBox.innerHTML = barsHtml + srcHtml;
    } else {
      trendsBox.classList.add('hidden');
    }
  }

  document.getElementById('pub-table').innerHTML = allVideos.length
    ? `<table><thead><tr><th>Title</th><th>Visibility</th><th>Views</th><th>Likes</th><th>Comments</th><th>Watch Min</th><th>Avg Ret</th><th>CTR</th><th>Weak Beat</th><th>Curve</th></tr></thead><tbody>` +
      allVideos.map(v => {
        const schedNote = v.scheduled_publish_at ? ` (${v.scheduled_publish_at.slice(0,16).replace('T',' ')}Z)` : '';
        const hasCurve = Array.isArray(v.retention_curve) && v.retention_curve.length >= 2;
        const curveBtn = hasCurve ? `<button type="button" class="btn secondary" style="padding:3px 8px;font-size:11px;" onclick="showRetentionCurve('${esc(v.youtube_video_id)}')">View</button>` : '-';
        return `<tr>
          <td><a href="https://youtu.be/${esc(v.youtube_video_id)}" target="_blank" style="color:var(--blue);text-decoration:none;font-weight:600;">${esc((v.title || v.youtube_video_id).slice(0, 44))}</a>${v.is_studio_upload ? ' <span class="pill" style="font-size:10px;">Studio</span>' : ''}</td>
          <td><span class="pill">${esc(v.privacy_status || 'public')}${esc(schedNote)}</span></td>
          <td class="mono">${v.views != null ? Number(v.views).toLocaleString() : '-'}</td>
          <td class="mono">${v.likes != null ? Number(v.likes).toLocaleString() : '-'}</td>
          <td class="mono">${v.comments != null ? Number(v.comments).toLocaleString() : '-'}</td>
          <td class="mono">${v.watch_time_minutes ? Number(v.watch_time_minutes).toFixed(1) : '-'}</td>
          <td class="mono">${v.average_view_percentage ? Number(v.average_view_percentage).toFixed(1) + '%' : '-'}</td>
          <td class="mono">${v.impressions_ctr != null ? (v.impressions_ctr * 100).toFixed(1) + '%' : '-'}</td>
          <td class="mono">${v.weakest_beat_id ? esc(v.weakest_beat_id) : '-'}</td>
          <td>${curveBtn}</td>
        </tr>`;
      }).join('') + '</tbody></table>'
    : '<p style="color:var(--muted)">No videos synced yet. Click "Sync Analytics &amp; Reach CSV" after publishing or linking your channel.</p>';

  const firstWithCurve = allVideos.find(v => Array.isArray(v.retention_curve) && v.retention_curve.length >= 2);
  if (firstWithCurve) showRetentionCurve(firstWithCurve.youtube_video_id);
  else document.getElementById('pub-retention-box')?.classList.add('hidden');

  const cycles = Array.isArray(a.cycles) ? a.cycles : [];
  window._cyclesById = {};
  cycles.forEach(c => { window._cyclesById[c.cycle_id] = c; });
  if (window._editingCycleId !== '__NEW__') {
    if (cycles.length) {
      if (!window._editingCycleId || !window._cyclesById[window._editingCycleId]) {
        window._editingCycleId = cycles[0].cycle_id;
      }
      populateCycleForm(window._cyclesById[window._editingCycleId], a);
    } else {
      populateCycleForm(Object.assign({ cycle_id: '__NEW__', name: 'Main Daily Cycle' }, a.settings, { enabled: false }), a);
      window._editingCycleId = '__NEW__';
      const delBtn = document.getElementById('btn-delete-cycle');
      if (delBtn) delBtn.disabled = true;
    }
  }
  document.getElementById('auto-ready-count').textContent = String(a.ready_to_upload_count || 0);

  const bgBox = document.getElementById('bg-service-box');
  if (bgBox) {
    const bg = a.background_service || {};
    const bgBadge = bg.installed ? 'QA_PASSED' : 'paused';
    const bgTitle = bg.installed ? 'ACTIVE (24/7 Headless)' : 'NOT INSTALLED';
    const bgBtn = bg.installed
      ? `<button type="button" class="danger-sm" onclick="uninstallBgAutopilot()">Uninstall Background Task</button>`
      : (bg.supported !== false
          ? `<button type="button" class="btn primary" style="padding:5px 11px;font-size:11.5px;" onclick="installBgAutopilot()">Enable 24/7 Background Autopilot</button>`
          : '');
    bgBox.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <div>
          <span class="pill ${bgBadge}">${bgTitle}</span>
          <span style="margin-left:6px;color:var(--text);font-weight:600;">Headless Windows Autopilot</span>
          <div style="font-size:11.5px;color:var(--muted);margin-top:4px;">${esc(bg.detail || 'Runs due upload cycles automatically even when Web Studio & browser are closed.')}</div>
        </div>
        <div>${bgBtn}</div>
      </div>`;
  }

  const cyclesList = document.getElementById('auto-cycles-list');
  if (cyclesList) {
    cyclesList.innerHTML = cycles.map(c => {
      const activeBorder = window._editingCycleId === c.cycle_id ? 'border-color:var(--blue);background:#0c1427;' : '';
      const hh = String(c.daily_hour_utc ?? 6).padStart(2, '0');
      const mm = String(c.daily_minute_utc ?? 0).padStart(2, '0');
      const localDt = new Date();
      localDt.setUTCHours(Number(c.daily_hour_utc || 0), Number(c.daily_minute_utc || 0), 0, 0);
      const localLabel = localDt.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
      const cadenceBadge = c.cadence_mode === 'interval'
        ? `Every ${c.cycle_interval_hours || 24}h`
        : `${hh}:${mm} UTC (${localLabel} local)`;
      const slotList = Array.isArray(c.preferred_publish_times_utc) && c.preferred_publish_times_utc.length
        ? c.preferred_publish_times_utc
        : (c.preferred_publish_time_utc ? [c.preferred_publish_time_utc] : []);
      const upBadge = (c.upload_mode || 'private') === 'scheduled'
        ? ` &bull; Upload: ${slotList.length ? slotList.map(u => u ? (utcHhmmToLocal(u) + ' local') : 'Auto Best Time').join(', ') : 'Auto Best Time'}`
        : '';
      return `
        <div class="beat-card" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:9px 11px;${activeBorder}">
          <div style="min-width:0;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong style="font-size:12.5px;">${esc(c.name || c.cycle_id)}</strong>
              <span class="pill ${c.enabled ? 'QA_PASSED' : 'paused'}">${c.enabled ? 'ACTIVE' : 'PAUSED'}</span>
            </div>
            <div style="font-size:11px;color:var(--muted);margin-top:2px;">
              ${cadenceBadge}${upBadge} &bull; ${c.videos_per_run || 1}x &bull; ${esc(c.upload_mode || 'private')} &bull; Gate &ge;${c.min_publish_score ?? 76}/100${c.last_run_date ? ` &bull; Last: ${esc(c.last_run_date)}` : ''}
            </div>
          </div>
          <div style="display:flex;gap:5px;flex-shrink:0;flex-wrap:wrap;">
            <button type="button" class="btn secondary" style="padding:4px 8px;font-size:11px;" onclick="editCycle('${esc(c.cycle_id)}')">Edit</button>
            <button type="button" class="btn secondary" style="padding:4px 8px;font-size:11px;" onclick="toggleCycleEnabled('${esc(c.cycle_id)}')">${c.enabled ? 'Pause' : 'Enable'}</button>
            <button type="button" class="btn primary" style="padding:4px 8px;font-size:11px;" onclick="runCycleNow('${esc(c.cycle_id)}')">Run</button>
            <button type="button" class="danger-sm" onclick="deleteCycle('${esc(c.cycle_id)}')">&#10005;</button>
          </div>
        </div>`;
    }).join('');
  }

  const live = a.live_state || {};
  const liveBox = document.getElementById('auto-live-box');
  if (live.running) {
    liveBox?.classList.remove('hidden');
    document.getElementById('auto-live-detail').textContent = live.detail || 'Running automation cycle...';
    document.getElementById('auto-live-pct').textContent = `${live.percent || 0}%`;
    document.getElementById('auto-live-bar').style.width = `${Math.max(4, live.percent || 4)}%`;
  } else {
    liveBox?.classList.add('hidden');
  }

  const topics = a.pending_topics || [];
  document.getElementById('auto-queue-list').innerHTML = topics.length
    ? topics.map((t, idx) => `
        <div class="beat-card" style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 12px;">
          <div style="min-width:0;">
            <strong style="font-size:12.5px;">#${idx + 1} ${esc(t.topic)}</strong>
            <div style="font-size:11px;color:var(--muted);">${esc(t.source_channel_title || 'Backlog')} &bull; score ${t.score.toFixed(2)}</div>
          </div>
          <div style="display:flex;gap:6px;flex-shrink:0;">
            <button type="button" class="btn secondary" style="padding:4px 9px;font-size:11px;" data-topic="${esc(t.topic)}" data-id="${esc(t.topic_id)}" onclick="produceTopic(this.dataset.topic, this.dataset.id)">Run</button>
            <button type="button" class="btn secondary" style="padding:4px 9px;font-size:11px;" data-id="${esc(t.topic_id)}" data-topic="${esc(t.topic)}" data-angle="${esc(t.angle || '')}" onclick="editQueueTopic(this.dataset.id, this.dataset.topic, this.dataset.angle)">Edit</button>
            <button type="button" class="danger-sm" onclick="deleteQueueTopic('${esc(t.topic_id)}')">&#10005;</button>
          </div>
        </div>`).join('')
    : '<p style="color:var(--muted);font-size:13px;">Topic queue empty — AI will auto-generate fresh ideas on run, or click Auto-Fill 5 Ideas above.</p>';

  document.getElementById('runs-table').innerHTML = a.runs.length
    ? `<table><thead><tr><th>Run ID</th><th>Status</th><th>When</th><th>Summary</th><th></th></tr></thead><tbody>` +
      a.runs.map(r => `<tr><td class="mono">${esc(r.run_id)}</td><td><span class="pill ${r.status === 'SUCCEEDED' ? 'QA_PASSED' : 'QA_FAILED'}">${esc(r.status)}</span></td><td>${new Date(r.started_at).toLocaleString()}</td><td>${esc(r.summary || r.error_message || '')}</td><td><button type="button" class="danger-sm" onclick="deleteRunHistory('${esc(r.run_id)}')">&#10005;</button></td></tr>`).join('') + '</tbody></table>'
    : '<p style="color:var(--muted)">No scheduled runs yet.</p>';

  renderSmartPublishQueue(a);
}

function renderSmartPublishQueue(a) {
  const qEl = document.getElementById('smart-publish-queue');
  const rEl = document.getElementById('ready-videos-pool');
  const sumEl = document.getElementById('smart-queue-summary');
  const queue = a.publish_queue || [];
  const ready = a.ready_videos || [];
  const gapH = (a.settings && a.settings.publish_gap_hours) ? a.settings.publish_gap_hours : 6;
  if (sumEl) {
    sumEl.textContent = `Smart spacing: minimum ${gapH}h gap after any manual or automated YouTube upload (${queue.length} queued, ${ready.length} ready generated).`;
  }
  if (qEl) {
    qEl.innerHTML = queue.length
      ? queue.map((q, idx) => {
          const dt = new Date(q.projected_publish_at);
          const localVal = isNaN(dt.getTime()) ? '' : `${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')}T${String(dt.getHours()).padStart(2,'0')}:${String(dt.getMinutes()).padStart(2,'0')}`;
          return `
          <div class="beat-card" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:9px 11px;flex-wrap:wrap;">
            <div style="min-width:0;flex:1 1 240px;">
              <strong style="font-size:12.5px;">#${idx + 1} ${esc(q.title || q.job_id)}</strong>
              <div style="font-size:11px;color:var(--blue);margin-top:2px;">
                Smart Slot: ${new Date(q.projected_publish_at).toLocaleString()} &bull; ${esc(q.slot_reason || '')}
              </div>
              <div style="display:flex;gap:4px;align-items:center;margin-top:5px;flex-wrap:wrap;">
                <input id="qtime-${esc(q.job_id)}" type="datetime-local" value="${esc(localVal)}" style="width:auto;font-size:11px;padding:3px 6px;margin:0;" />
                <button type="button" class="btn secondary" style="padding:3px 8px;font-size:11px;" onclick="applyPublishQueueTime('${esc(q.job_id)}')">Save Upload Time</button>
                <button type="button" class="btn secondary" style="padding:3px 7px;font-size:11px;" onclick="queueJobForAutopilot('${esc(q.job_id)}', null)">Auto</button>
              </div>
            </div>
            <div style="display:flex;gap:4px;flex-shrink:0;flex-wrap:wrap;">
              <button type="button" class="btn secondary" style="padding:3px 7px;font-size:11px;" onclick="movePublishQueue('${esc(q.job_id)}','up')">&#9650;</button>
              <button type="button" class="btn secondary" style="padding:3px 7px;font-size:11px;" onclick="movePublishQueue('${esc(q.job_id)}','down')">&#9660;</button>
              <button type="button" class="btn primary" style="padding:3px 8px;font-size:11px;" onclick="uploadJobWithMode('${esc(q.job_id)}','smart_slot')">Schedule Now</button>
              <button type="button" class="danger-sm" onclick="removeFromPublishQueue('${esc(q.job_id)}')">&#10005;</button>
            </div>
          </div>`;
        }).join('')
      : '<p style="color:var(--muted);font-size:12px;">No videos explicitly queued yet — click "+ Add to Auto Schedule" on any ready video below or from Video Studio.</p>';
  }
  if (rEl) {
    rEl.innerHTML = ready.length
      ? ready.map(v => `
          <div class="beat-card" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;">
            <div style="min-width:0;">
              <strong style="font-size:12px;">${esc(v.title)}</strong>
              <div style="font-size:11px;color:var(--muted);">${esc(v.job_id)} &bull; ${esc(v.aspect_ratio)}</div>
            </div>
            <div style="display:flex;gap:5px;flex-shrink:0;">
              ${v.in_queue
                ? `<span class="pill QA_PASSED">IN QUEUE</span><button type="button" class="danger-sm" onclick="removeFromPublishQueue('${esc(v.job_id)}')">Remove</button>`
                : `<button type="button" class="btn secondary" style="padding:4px 8px;font-size:11px;" onclick="queueJobForAutopilot('${esc(v.job_id)}')">+ Auto Queue</button>`}
              <button type="button" class="btn primary" style="padding:4px 8px;font-size:11px;" onclick="uploadJobWithMode('${esc(v.job_id)}','smart_slot')">Smart Schedule</button>
            </div>
          </div>`).join('')
      : '<p style="color:var(--muted);font-size:12px;">All ready QA-passed videos have already been uploaded!</p>';
  }
}

async function movePublishQueue(jobId, direction) {
  await fetch(`/api/publish/queue/${encodeURIComponent(jobId)}/move`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ direction })
  });
  loadPublishAndAutomation();
}

async function removeFromPublishQueue(jobId) {
  const res = await fetch(`/api/publish/queue/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
  showToast(res.ok ? 'Removed video from Smart Publish Queue.' : 'Could not remove from queue.');
  if (selectedJobId === jobId) { lastJobSignature = null; loadJobDetail(jobId); }
  loadPublishAndAutomation();
}

async function clearPublishQueue() {
  const res = await fetch('/api/publish/queue', { method: 'DELETE' });
  showToast(res.ok ? 'Cleared Smart Publish Queue.' : 'Could not clear queue.');
  if (selectedJobId) { lastJobSignature = null; loadJobDetail(selectedJobId); }
  loadPublishAndAutomation();
}

async function applyPublishQueueTime(jobId) {
  const inp = document.getElementById(`qtime-${jobId}`);
  const raw = (inp?.value || '').trim();
  if (!raw) {
    await queueJobForAutopilot(jobId, null);
    return;
  }
  const d = new Date(raw);
  if (isNaN(d.getTime())) { showToast('Invalid date/time selected.'); return; }
  const iso = d.toISOString().split('.')[0] + 'Z';
  await queueJobForAutopilot(jobId, iso);
}

async function pinPublishQueueTime(jobId) {
  await applyPublishQueueTime(jobId);
}

function populateCycleForm(s, autoData) {
  if (!s) return;
  window._gapEditedManually = false;
  document.getElementById('auto-cycle-name').value = String(s.name || 'Main Daily Cycle');
  document.getElementById('auto-enabled').value = String(Boolean(s.enabled));
  document.getElementById('auto-videos-count').value = String(s.videos_per_run || 1);
  const cadEl = document.getElementById('auto-cadence-mode');
  if (cadEl) cadEl.value = String(s.cadence_mode || 'daily');
  const ivEl = document.getElementById('auto-interval-hours');
  if (ivEl) ivEl.value = String(s.cycle_interval_hours || 24);
  document.getElementById('auto-hour').value = String(s.daily_hour_utc ?? 6);
  document.getElementById('auto-minute').value = String(s.daily_minute_utc || 0);
  document.getElementById('auto-upload-mode').value = String(s.upload_mode || (s.auto_upload_private ? 'private' : 'none'));
  const slotList = Array.isArray(s.preferred_publish_times_utc) && s.preferred_publish_times_utc.length
    ? s.preferred_publish_times_utc
    : (s.preferred_publish_time_utc ? [s.preferred_publish_time_utc] : []);
  renderUploadSlotInputs(slotList);
  document.getElementById('auto-story-mode').value = String(s.story_mode || 'auto');
  document.getElementById('auto-voice').value = String(s.voice || 'Puck');
  document.getElementById('auto-lang').value = String(s.language || 'hinglish');
  const rawStyle = String(s.visual_style || 'ricks_v11');
  document.getElementById('auto-style').value = (rawStyle === 'documentary') ? 'documentary' : 'ricks_v11';
  document.getElementById('auto-aspect').value = String(s.aspect_ratio || '9:16');
  document.getElementById('auto-niche').value = String(s.niche || '');
  const minScoreEl = document.getElementById('auto-min-score');
  if (minScoreEl) minScoreEl.value = String(s.min_publish_score ?? 76);
  document.getElementById('auto-upload-existing').checked = Boolean(s.auto_upload_existing_ready);
  onCadenceModeChange();

  const lbl = document.getElementById('auto-editing-label');
  if (lbl) lbl.textContent = `Editing cycle: ${s.name || s.cycle_id} (${s.cycle_id})`;
  const delBtn = document.getElementById('btn-delete-cycle');
  if (delBtn) delBtn.disabled = false;

  const autoPill = document.getElementById('auto-status-pill');
  const anyEnabled = Object.values(window._cyclesById || {}).some(c => c.enabled) || Boolean(s.enabled);
  autoPill.textContent = anyEnabled ? 'ACTIVE' : 'OFF';
  autoPill.className = anyEnabled ? 'pill QA_PASSED' : 'pill paused';
  const nextIso = autoData && autoData.next_run_utc ? autoData.next_run_utc : null;
  document.getElementById('auto-next-run').textContent = s.enabled
    ? (nextIso ? `Next scheduled run: ${new Date(nextIso).toLocaleString()}` : `Scheduled at ${String(s.daily_hour_utc).padStart(2,'0')}:${String(s.daily_minute_utc||0).padStart(2,'0')} UTC daily.`)
    : 'Selected cycle paused — toggle Active or click Run Cycle Now anytime.';
}

function editCycle(cid) {
  const cyc = (window._cyclesById || {})[cid];
  if (!cyc) return;
  window._editingCycleId = cid;
  populateCycleForm(cyc);
  loadPublishAndAutomation();
}

function startNewCycle() {
  window._editingCycleId = '__NEW__';
  document.getElementById('auto-cycle-name').value = 'New Shorts Cycle';
  document.getElementById('auto-enabled').value = 'true';
  const lbl = document.getElementById('auto-editing-label');
  if (lbl) lbl.textContent = 'Creating a new cycle — click Save Cycle to create.';
  const delBtn = document.getElementById('btn-delete-cycle');
  if (delBtn) delBtn.disabled = true;
}

async function editQueueTopic(tid, curTopic, curAngle) {
  const nextTopic = window.prompt('Edit queued topic:', curTopic || '');
  if (!nextTopic || !nextTopic.trim()) return;
  const res = await fetch(`/api/automation/topics/${encodeURIComponent(tid)}`, {
    method: 'PUT', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ topic: nextTopic.trim(), angle: curAngle || null })
  });
  if (res.ok) {
    showToast('Topic updated!');
    loadPublishAndAutomation();
  } else {
    showToast('Could not update topic.');
  }
}

async function deleteRunHistory(runId) {
  await fetch(`/api/automation/runs/${encodeURIComponent(runId)}`, { method: 'DELETE' });
  loadPublishAndAutomation();
}

async function clearRunHistory() {
  await fetch('/api/automation/runs', { method: 'DELETE' });
  showToast('Cleared cycle run history.');
  loadPublishAndAutomation();
}

async function installBgAutopilot() {
  const res = await fetch('/api/automation/background-service/install', { method: 'POST' });
  const d = await res.json().catch(() => ({}));
  showToast(res.ok ? '24/7 Background Autopilot installed!' : (d.detail || 'Install failed'));
  loadPublishAndAutomation();
}

async function uninstallBgAutopilot() {
  const res = await fetch('/api/automation/background-service', { method: 'DELETE' });
  showToast(res.ok ? 'Background Autopilot uninstalled.' : 'Could not uninstall');
  loadPublishAndAutomation();
}

async function addQueueTopic() {
  const inp = document.getElementById('queue-topic-input');
  const topic = (inp?.value || '').trim();
  if (!topic) return;
  const res = await fetch('/api/automation/topics', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ topic })
  });
  if (res.ok) {
    inp.value = '';
    showToast('Added topic to automation queue!');
    loadPublishAndAutomation();
  }
}

async function autoFillQueue() {
  showToast('Generating 5 viral topic ideas...');
  const res = await fetch('/api/automation/topics/autofill', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ count: 5 })
  });
  const d = await res.json().catch(() => ({}));
  showToast(res.ok ? `Added ${d.added} ideas to queue!` : (d.detail || 'Could not generate ideas.'));
  loadPublishAndAutomation();
}

async function deleteQueueTopic(tid) {
  await fetch(`/api/automation/topics/${tid}`, { method: 'DELETE' });
  loadPublishAndAutomation();
}

function showRetentionCurve(vid) {
  const box = document.getElementById('pub-retention-box');
  const v = (window._ytAnalyticsVideos || {})[vid];
  if (!box || !v || !Array.isArray(v.retention_curve) || !v.retention_curve.length) return;
  box.classList.remove('hidden');
  const pts = v.retention_curve;
  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
      <strong style="font-size:12px;">Audience Retention Curve: ${esc((v.title || vid).slice(0, 48))}</strong>
      ${v.weakest_beat_id ? `<span class="pill QA_FAILED">Drop-off Beat: ${esc(v.weakest_beat_id)}</span>` : ''}
    </div>
    <div style="display:flex;align-items:flex-end;gap:4px;height:66px;">
      ${pts.map(pt => {
        const pct = Math.max(0, Math.min(120, Math.round((pt.audience_watch_ratio || 0) * 100)));
        const h = Math.max(6, Math.round((Math.min(100, pct) / 100) * 58));
        const col = pct >= 70 ? 'var(--green)' : (pct >= 45 ? 'var(--blue)' : 'var(--amber)');
        return `<div title="${Math.round((pt.elapsed_ratio || 0)*100)}% elapsed: ${pct}% watching" style="flex:1;height:${h}px;background:${col};border-radius:3px 3px 0 0;"></div>`;
      }).join('')}
    </div>`;
}

async function syncAnalytics() {
  document.getElementById('pub-msg').textContent = 'Syncing YouTube Data v3, Analytics v2 & Reach CSV...';
  const res = await fetch('/api/analytics/sync', {method: 'POST'});
  const d = await res.json().catch(() => ({}));
  if (res.ok) {
    const snap = d.analytics || {};
    const count = (snap.videos || []).length || d.synced || 0;
    document.getElementById('pub-msg').textContent = snap.analytics_api_enabled === false
      ? `Synced live Data API v3 stats for ${count} video(s). (Enable YouTube Analytics API in Google Cloud Console for watch time & retention curves.)`
      : `Synced full YouTube Analytics for ${count} video(s)!`;
    showToast(`Synced analytics for ${count} video(s)!`);
  } else {
    document.getElementById('pub-msg').textContent = `Error: ${d.detail}`;
  }
  loadPublishAndAutomation();
}

async function saveAutomation(asNew=false) {
  const upload_mode = document.getElementById('auto-upload-mode').value || 'private';
  const minScore = parseInt(document.getElementById('auto-min-score')?.value || '76', 10);
  const payload = {
    name: (document.getElementById('auto-cycle-name')?.value || '').trim() || 'Daily Shorts Cycle',
    enabled: document.getElementById('auto-enabled').value === 'true',
    cadence_mode: document.getElementById('auto-cadence-mode')?.value || 'daily',
    cycle_interval_hours: parseInt(document.getElementById('auto-interval-hours')?.value || '24', 10),
    videos_per_run: parseInt(document.getElementById('auto-videos-count').value || '1', 10),
    daily_hour_utc: parseInt(document.getElementById('auto-hour').value || '6', 10),
    daily_minute_utc: parseInt(document.getElementById('auto-minute').value || '0', 10),
    upload_mode,
    auto_upload_private: upload_mode !== 'none',
    schedule_delay_hours: 2,
    publish_gap_hours: 6,
    preferred_publish_times_utc: collectUploadSlotTimesUtc(),
    preferred_publish_time_utc: (collectUploadSlotTimesUtc().find(x => Boolean(x)) || ''),
    story_mode: document.getElementById('auto-story-mode').value || 'auto',
    voice: document.getElementById('auto-voice').value || 'Puck',
    language: document.getElementById('auto-lang').value || 'hinglish',
    visual_style: document.getElementById('auto-style').value || 'ricks_v11',
    aspect_ratio: document.getElementById('auto-aspect').value || '9:16',
    niche: document.getElementById('auto-niche').value.trim() || 'What-If Stories & Mind-Blowing Concepts',
    auto_upload_existing_ready: Boolean(document.getElementById('auto-upload-existing')?.checked),
    min_publish_score: Number.isNaN(minScore) ? 76 : Math.max(0, Math.min(100, minScore)),
  };
  const createMode = Boolean(asNew) || window._editingCycleId === '__NEW__' || !window._editingCycleId;
  const url = createMode ? '/api/automation/cycles' : `/api/automation/cycles/${encodeURIComponent(window._editingCycleId)}`;
  const method = createMode ? 'POST' : 'PUT';
  const res = await fetch(url, {
    method, headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  const d = await res.json().catch(() => ({}));
  if (res.ok && d.cycle) window._editingCycleId = d.cycle.cycle_id;
  document.getElementById('auto-msg').textContent = res.ok ? `Saved cycle "${d.cycle?.name || payload.name}"!` : (d.detail || 'Failed to save cycle.');
  showToast(res.ok ? 'Automation cycle saved!' : 'Failed to save cycle.');
  if (res.ok) { loadPublishAndAutomation(); loadHealth(); }
}

async function toggleCycleEnabled(cid) {
  const cyc = (window._cyclesById || {})[cid];
  if (!cyc) return;
  const payload = Object.assign({}, cyc, { enabled: !cyc.enabled });
  const res = await fetch(`/api/automation/cycles/${encodeURIComponent(cid)}`, {
    method: 'PUT', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  if (res.ok) {
    showToast(`${cyc.name}: ${payload.enabled ? 'Enabled' : 'Paused'}`);
    loadPublishAndAutomation();
    loadHealth();
  }
}

async function deleteCycle(cid) {
  const res = await fetch(`/api/automation/cycles/${encodeURIComponent(cid)}`, { method: 'DELETE' });
  if (res.ok) {
    if (window._editingCycleId === cid) window._editingCycleId = null;
    showToast('Deleted automation cycle.');
    loadPublishAndAutomation();
    loadHealth();
  } else {
    showToast('Could not delete cycle.');
  }
}

async function deleteEditingCycle() {
  if (!window._editingCycleId || window._editingCycleId === '__NEW__') return;
  await deleteCycle(window._editingCycleId);
}

async function runCycleNow(cid) {
  const res = await fetch(`/api/automation/cycles/${encodeURIComponent(cid)}/run`, {method: 'POST'});
  const d = await res.json().catch(() => ({}));
  document.getElementById('auto-msg').textContent = d.already_running
    ? 'Automation cycle is already running!'
    : `Started cycle (${cid}) with Human Critic Gate enabled!`;
  showToast(d.already_running ? 'Automation cycle already in progress.' : 'Started automation cycle!');
  loadHealth();
  setTimeout(loadPublishAndAutomation, 800);
}

async function runDailyNow() {
  if (window._editingCycleId && window._editingCycleId !== '__NEW__' && (window._cyclesById || {})[window._editingCycleId]) {
    return runCycleNow(window._editingCycleId);
  }
  const res = await fetch('/api/automation/run-now', {method: 'POST'});
  const d = await res.json().catch(() => ({}));
  document.getElementById('auto-msg').textContent = d.already_running
    ? 'Automation cycle is already running!'
    : 'Full YouTube automation cycle started!';
  showToast(d.already_running ? 'Automation cycle already in progress.' : 'Started full automation cycle!');
  loadHealth();
  setTimeout(loadPublishAndAutomation, 800);
}

loadHealth();
loadJobs();
</script>
</body>
</html>
"""
