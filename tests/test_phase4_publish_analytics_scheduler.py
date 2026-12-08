"""Tests for Phase 4 YouTube OAuth publisher, Analytics/Reporting loop, scheduler, and Web routes."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from creatoros.analytics import YouTubeAnalyticsSync, find_weakest_beat, parse_reach_csv
from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore, PublishStore, SchedulerStore
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    JobStatus,
    PublishedVideoRecord,
    PublishStatus,
    QACheck,
    QAReport,
    RetentionPoint,
    SFXType,
    SceneType,
    StoryboardBeat,
    TopicIdea,
    TopicStatus,
    VideoScript,
)
from creatoros.scheduler import DailyAutomationRunner
from creatoros.web import create_app
from creatoros.youtube_publisher import YouTubePublisher


class _FakeExec:
    def __init__(self, payload):
        self.payload = payload

    def execute(self):
        return self.payload


class _FakeChunkReq:
    def __init__(self, payload):
        self.payload = payload

    def next_chunk(self):
        return None, self.payload


class _FakeYouTubeService:
    def __init__(self) -> None:
        self.thumb_called = False
        self.poll_count = 0

    def videos(self):
        parent = self

        class _V:
            def insert(self, **kwargs):
                return _FakeChunkReq({"id": "yt_vid_999", "status": {"privacyStatus": "private"}})

            def list(self, **kwargs):
                parent.poll_count += 1
                status = "processing" if parent.poll_count == 1 else "succeeded"
                return _FakeExec({"items": [{"processingDetails": {"processingStatus": status}}]})

        return _V()

    def thumbnails(self):
        parent = self

        class _T:
            def set(self, **kwargs):
                parent.thumb_called = True
                return _FakeExec({"items": [{}]})

        return _T()


class _FakeAnalyticsService:
    def reports(self):
        class _R:
            def query(self, **kwargs):
                if kwargs.get("dimensions") == "elapsedVideoTimeRatio":
                    return _FakeExec(
                        {
                            "rows": [
                                [0.05, 0.98, 1.05],
                                [0.30, 0.88, 1.01],
                                [0.55, 0.52, 0.72],
                                [0.95, 0.45, 0.80],
                            ]
                        }
                    )
                return _FakeExec({"rows": [[1250, 420.5, 22.4, 68.5, 19]]})

        return _R()


class _FakeReportingService:
    def jobs(self):
        class _J:
            def list(self):
                return _FakeExec({"jobs": [{"id": "rep_job_1", "reportTypeId": "channel_reach_basic_a1"}]})

            def reports(self):
                class _JR:
                    def list(self, **kwargs):
                        return _FakeExec(
                            {
                                "reports": [
                                    {"id": "rep_file_1", "createTime": "2026-12-01T00:00:00Z", "downloadUrl": "https://dl/1"}
                                ]
                            }
                        )

                return _JR()

        return _J()

    def media(self):
        csv_body = (
            "date,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
            "20261130,yt_vid_999,5000,0.08\n"
            "20261201,yt_vid_999,5000,0.12\n"
        ).encode("utf-8")

        class _M:
            def download(self, **kwargs):
                return _FakeExec(csv_body)

        return _M()


def _seed_qa_passed_job(settings: Settings, job_id: str = "apollo-test") -> Path:
    job_dir = settings.output_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "final_video.mp4").write_bytes(b"mp4")
    (job_dir / "thumbnail.png").write_bytes(b"png")
    script = VideoScript(
        topic="Apollo 13",
        title_candidates=["Apollo 13 Failure"],
        description="Grounded breakdown.",
        hashtags=["#engineering", "#shorts"],
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="Opening hook.", scene_type=SceneType.HOOK_CARD, source_fact_ids=["f1"]),
            StoryboardBeat(beat_id="b2", narration="Main tension.", scene_type=SceneType.STAT_CALLOUT, source_fact_ids=["f1"]),
            StoryboardBeat(beat_id="b3", narration="Closing loop.", scene_type=SceneType.OUTRO_LOOP, source_fact_ids=["f1"]),
        ],
    )
    (job_dir / "script.json").write_text(script.model_dump_json(), encoding="utf-8")
    (job_dir / "aligned_beats.json").write_text(
        json.dumps([
            {"beat_id": "b1", "start_sec": 0.0, "end_sec": 8.0, "duration_sec": 8.0, "audio_path": "a.wav", "sfx": "impact", "words": []},
            {"beat_id": "b2", "start_sec": 8.0, "end_sec": 22.0, "duration_sec": 14.0, "audio_path": "b.wav", "sfx": "pop", "words": []},
            {"beat_id": "b3", "start_sec": 22.0, "end_sec": 30.0, "duration_sec": 8.0, "audio_path": "c.wav", "sfx": "whoosh", "words": []},
        ]),
        encoding="utf-8",
    )
    store = JobStore(settings.db_path)
    store.create_job(job_id, "Apollo 13", job_dir, AspectRatio.SHORTS)
    store.update_status(job_id, JobStatus.QA_PASSED, output_video_path=str(job_dir / "final_video.mp4"))
    return job_dir


def test_parse_reach_csv_and_find_weakest_beat() -> None:
    csv_text = (
        "date,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
        "20261130,v1,1000,0.05\n"
        "20261201,v1,3000,0.09\n"
    )
    parsed = parse_reach_csv(csv_text)
    assert parsed["v1"] == (4000, 0.08)

    beats = [
        AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=8.0, duration_sec=8.0, audio_path="1.wav", sfx=SFXType.IMPACT),
        AlignedBeat(beat_id="b2", start_sec=8.0, end_sec=22.0, duration_sec=14.0, audio_path="2.wav", sfx=SFXType.POP),
        AlignedBeat(beat_id="b3", start_sec=22.0, end_sec=30.0, duration_sec=8.0, audio_path="3.wav", sfx=SFXType.WHOOSH),
    ]
    curve = [
        RetentionPoint(elapsed_ratio=0.1, audience_watch_ratio=0.95),
        RetentionPoint(elapsed_ratio=0.5, audience_watch_ratio=0.55),
        RetentionPoint(elapsed_ratio=0.9, audience_watch_ratio=0.50),
    ]
    assert find_weakest_beat(curve, beats) == "b2"


def test_youtube_publisher_blocks_non_qa_and_uploads_private_with_thumbnail(tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "p.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    store = JobStore(settings.db_path)
    store.create_job("unready", "Topic", settings.output_dir / "unready", AspectRatio.SHORTS)

    fake_yt = _FakeYouTubeService()
    pub = YouTubePublisher(settings, youtube_service=fake_yt)
    with pytest.raises(ValueError, match="QA_PASSED required"):
        pub.upload_job("unready")

    _seed_qa_passed_job(settings, "apollo-test")
    rec = pub.upload_job("apollo-test", privacy_status=PublishStatus.PRIVATE, poll_interval_sec=0.0)
    assert rec.youtube_video_id == "yt_vid_999"
    assert rec.privacy_status == PublishStatus.PRIVATE
    assert rec.thumbnail_applied is True
    assert fake_yt.thumb_called is True
    assert fake_yt.poll_count == 2


def test_analytics_sync_and_self_learning(tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "a.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    _seed_qa_passed_job(settings, "job-1")
    _seed_qa_passed_job(settings, "job-2")
    pub_store = PublishStore(settings.db_path)
    pub_store.save_published_video(PublishedVideoRecord(youtube_video_id="yt_vid_999", job_id="job-1", title="V1"))
    pub_store.save_published_video(PublishedVideoRecord(youtube_video_id="yt_vid_998", job_id="job-2", title="V2"))

    sync = YouTubeAnalyticsSync(
        settings,
        analytics_service=_FakeAnalyticsService(),
        reporting_service=_FakeReportingService(),
    )
    perfs = sync.sync_all()
    assert len(perfs) == 2
    by_vid = {p.youtube_video_id: p for p in perfs}
    assert by_vid["yt_vid_999"].views == 1250
    assert by_vid["yt_vid_999"].impressions == 10000
    assert by_vid["yt_vid_999"].impressions_ctr == 0.1
    assert by_vid["yt_vid_999"].weakest_beat_id == "b2"

    patterns = IntelStore(settings.db_path).list_patterns()
    assert any(p.pattern_id == "self_retention_baseline" for p in patterns)
    assert any(p.pattern_id == "self_dropoff_guard" for p in patterns)


def test_daily_automation_runner_and_phase4_web_routes(monkeypatch, tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "d.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    intel_store = IntelStore(settings.db_path)
    intel_store.add_topic_ideas(
        [
            TopicIdea(
                topic_id="t1",
                topic="Tacoma Narrows Bridge",
                angle="Aeroelastic flutter",
                hook_concept="42 mph winds tore steel apart.",
                score=0.95,
                status=TopicStatus.PENDING,
            )
        ]
    )

    def fake_run(self, topic: str, *, aspect_ratio=AspectRatio.SHORTS, **kwargs):
        jdir = settings.output_dir / "tacoma-1"
        jdir.mkdir(parents=True, exist_ok=True)
        j = self.store.create_job("tacoma-1", topic, jdir, aspect_ratio)
        j = self.store.update_status("tacoma-1", JobStatus.QA_PASSED)
        qa = QAReport(passed=True, video_path=str(jdir / "final.mp4"), duration_sec=40.0, width=1080, height=1920, checks=[QACheck(name="ok", passed=True, detail="ok")])
        return j, None, qa

    monkeypatch.setattr("creatoros.scheduler.VideoFactoryPipeline.run", fake_run)
    run = DailyAutomationRunner(settings).run_once(auto_upload_private=False)
    assert run.status == "SUCCEEDED"
    assert "rendered:tacoma-1(QA_PASSED)" in run.summary
    assert intel_store.get_topic("t1").status == TopicStatus.PRODUCED

    client = TestClient(create_app(settings))
    assert client.get("/api/publish").status_code == 200
    auto = client.get("/api/automation").json()
    assert len(auto["runs"]) == 1
    put_res = client.put("/api/automation", json={"enabled": True, "daily_hour_utc": 9, "auto_upload_private": True})
    assert put_res.status_code == 200
    assert SchedulerStore(settings.db_path).get_settings().enabled is True


def test_full_youtube_automation_onboarding_queue_and_batch_scheduler(monkeypatch, tmp_path: Path) -> None:
    from creatoros.models import SchedulerSettings, StoryMode

    settings = Settings(
        db_path=tmp_path / "full.db",
        cache_dir=tmp_path / ".c",
        output_dir=tmp_path / "out",
        YOUTUBE_CLIENT_SECRETS_FILE=str(tmp_path / ".c" / "yt_secret.json"),
    )
    intel_store = IntelStore(settings.db_path)
    intel_store.add_topic_ideas(
        [
            TopicIdea(topic_id="t1", topic="Invisible Gravity Day", angle="A1", hook_concept="H1", score=0.95, status=TopicStatus.PENDING),
            TopicIdea(topic_id="t2", topic="The Silent Elevator", angle="A2", hook_concept="H2", score=0.90, status=TopicStatus.PENDING),
        ]
    )
    sched_store = SchedulerStore(settings.db_path)
    sched_store.save_settings(
        SchedulerSettings(
            enabled=True,
            daily_hour_utc=14,
            daily_minute_utc=30,
            videos_per_run=2,
            upload_mode="scheduled",
            schedule_delay_hours=3,
            voice="Puck",
            story_mode=StoryMode.WHATIF,
        )
    )
    loaded = sched_store.get_settings()
    assert loaded.videos_per_run == 2
    assert loaded.daily_minute_utc == 30
    assert loaded.upload_mode == "scheduled"
    assert loaded.voice == "Puck"

    seen_voices: list[str | None] = []

    def fake_run(self, topic: str, *, aspect_ratio=AspectRatio.SHORTS, **kwargs):
        seen_voices.append(kwargs.get("voice"))
        jid = f"job-{len(seen_voices)}"
        jdir = settings.output_dir / jid
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "final_video.mp4").write_bytes(b"mp4")
        j = self.store.create_job(jid, topic, jdir, aspect_ratio)
        j = self.store.update_status(jid, JobStatus.QA_PASSED, output_video_path=str(jdir / "final_video.mp4"))
        qa = QAReport(passed=True, video_path=str(jdir / "final_video.mp4"), duration_sec=35.0, width=1080, height=1920, checks=[QACheck(name="ok", passed=True, detail="ok")])
        return j, None, qa

    monkeypatch.setattr("creatoros.scheduler.VideoFactoryPipeline.run", fake_run)

    # Simulate OAuth token already present and mock publisher upload
    settings.youtube_token_file.parent.mkdir(parents=True, exist_ok=True)
    settings.youtube_token_file.write_text('{"token":"fake"}', encoding="utf-8")
    uploaded_calls: list[tuple[str, str | None]] = []

    def fake_upload(self, job_id: str, *, privacy_status=PublishStatus.PRIVATE, scheduled_publish_at=None, **kwargs):
        uploaded_calls.append((job_id, scheduled_publish_at))
        return PublishedVideoRecord(
            youtube_video_id=f"yt_{job_id}",
            job_id=job_id,
            title=job_id,
            privacy_status=privacy_status,
            scheduled_publish_at=scheduled_publish_at,
        )

    monkeypatch.setattr("creatoros.scheduler.YouTubePublisher.upload_job", fake_upload)

    run = DailyAutomationRunner(settings).run_once()
    assert run.status == "SUCCEEDED"
    assert len(seen_voices) == 2 and all(v == "Puck" for v in seen_voices)
    assert len(uploaded_calls) == 2
    assert all(sched is not None and sched.endswith("Z") for _, sched in uploaded_calls)
    assert "scheduled:yt_job-1@" in run.summary and "scheduled:yt_job-2@" in run.summary

    client = TestClient(create_app(settings))
    bad_sec = client.post("/api/youtube/client-secret", json={"secret_json": '{"installed":{"client_id":"cid","client_secret":"csec"}}'})
    assert bad_sec.status_code == 400
    assert client.get("/api/publish").json()["oauth"]["client_secrets_present"] is False
    good_sec = client.post(
        "/api/youtube/client-secret",
        json={"secret_json": json.dumps({"installed": {"client_id": "1234567890.apps.googleusercontent.com", "client_secret": "GOCSPX-valid-secret-1234"}})},
    )
    assert good_sec.status_code == 200
    assert good_sec.json()["oauth"]["client_secrets_present"] is True

    settings.youtube_token_file.unlink(missing_ok=True)
    auth_start = client.post("/api/youtube/auth")
    assert auth_start.status_code == 200
    auth_payload = auth_start.json()
    assert auth_payload["authorized"] is False
    assert str(auth_payload["auth_url"]).startswith("https://accounts.google.com/o/oauth2/auth")
    from creatoros.youtube_publisher import stop_pending_oauth_flow
    stop_pending_oauth_flow()

    add_t = client.post("/api/automation/topics", json={"topic": "The Clockwork Suburb"})
    assert add_t.status_code == 200
    tid = add_t.json()["topic"]["topic_id"]
    auto_state = client.get("/api/automation").json()
    assert any(t["topic_id"] == tid for t in auto_state["pending_topics"])
    assert "next_run_utc" in auto_state
    assert client.delete(f"/api/automation/topics/{tid}").status_code == 200


def test_full_analytics_sync_with_data_v3_and_graceful_403_analytics_fallback(tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "full_ana.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    pub_store = PublishStore(settings.db_path)
    JobStore(settings.db_path).create_job("j1", "The 12-Foot Truth", settings.output_dir / "j1")
    pub_store.save_published_video(
        PublishedVideoRecord(youtube_video_id="vid_studio_1", job_id="j1", title="The 12-Foot Truth", privacy_status=PublishStatus.PUBLIC)
    )

    class _FakeYTDataV3:
        def channels(self):
            class _C:
                def list(self, **kwargs):
                    return _FakeExec({
                        "items": [{
                            "id": "UC_TEST",
                            "snippet": {"title": "My Studio"},
                            "statistics": {"subscriberCount": "1420", "viewCount": "88000", "videoCount": "12"},
                            "contentDetails": {"relatedPlaylists": {"uploads": "UU_TEST"}},
                        }]
                    })
            return _C()

        def playlistItems(self):
            class _P:
                def list(self, **kwargs):
                    return _FakeExec({"items": [{"contentDetails": {"videoId": "vid_chan_2"}}]})
            return _P()

        def videos(self):
            class _V:
                def list(self, **kwargs):
                    return _FakeExec({
                        "items": [
                            {
                                "id": "vid_studio_1",
                                "snippet": {"title": "The 12-Foot Truth", "publishedAt": "2026-12-01T10:00:00Z"},
                                "statistics": {"viewCount": "2500", "likeCount": "190", "commentCount": "14"},
                                "contentDetails": {"duration": "PT38S"},
                                "status": {"privacyStatus": "public"},
                            },
                            {
                                "id": "vid_chan_2",
                                "snippet": {"title": "Older Viral Short", "publishedAt": "2026-11-20T10:00:00Z"},
                                "statistics": {"viewCount": "5400", "likeCount": "410", "commentCount": "31"},
                                "contentDetails": {"duration": "PT42S"},
                                "status": {"privacyStatus": "public"},
                            },
                        ]
                    })
            return _V()

    class _DisabledAnalytics403:
        def reports(self):
            class _R:
                def query(self, **kwargs):
                    class _Err:
                        def execute(self):
                            raise RuntimeError(
                                'HttpError 403: YouTube Analytics API has not been used in project 12345 before or it is disabled. '
                                'Enable it by visiting https://console.developers.google.com/apis/api/youtubeanalytics.googleapis.com/overview?project=12345'
                            )
                    return _Err()
            return _R()

    sync = YouTubeAnalyticsSync(
        settings,
        analytics_service=_DisabledAnalytics403(),
        reporting_service=_FakeReportingService(),
        youtube_service=_FakeYTDataV3(),
    )
    out = sync.sync_full()
    snap = out["snapshot"]
    assert snap["analytics_api_enabled"] is False
    assert snap["enable_analytics_url"] == "https://console.developers.google.com/apis/api/youtubeanalytics.googleapis.com/overview?project=12345"
    assert snap["channel_summary"]["subscriber_count"] == 1420
    assert len(snap["videos"]) == 2
    assert {v["youtube_video_id"]: v["views"] for v in snap["videos"]} == {"vid_studio_1": 2500, "vid_chan_2": 5400}

    # Publish endpoint immediately exposes cached full analytics snapshot
    client = TestClient(create_app(settings))
    pub_json = client.get("/api/publish").json()
    assert pub_json["analytics"]["channel_summary"]["subscriber_count"] == 1420
    assert len(pub_json["analytics"]["videos"]) == 2


def test_youtube_upload_routes_shorts_category_language_and_tags(tmp_path: Path) -> None:
    captured_bodies: list[dict] = []

    class _CapturingYT:
        def videos(self):
            class _V:
                def insert(self, **kwargs):
                    captured_bodies.append(kwargs["body"])
                    return _FakeChunkReq({"id": "yt_cat_1", "status": {"privacyStatus": "public"}})

                def list(self, **kwargs):
                    return _FakeExec({"items": [{"processingDetails": {"processingStatus": "succeeded"}}]})

            return _V()

        def thumbnails(self):
            class _T:
                def set(self, **kwargs):
                    return _FakeExec({"items": [{}]})

            return _T()

    settings = Settings(db_path=tmp_path / "cat.db", output_dir=tmp_path / "out", cache_dir=tmp_path / "c")
    js = JobStore(settings.db_path)
    jdir = tmp_path / "out" / "hi-comedy"
    jdir.mkdir(parents=True)
    (jdir / "final_video.mp4").write_bytes(b"mp4")
    (jdir / "job_meta.json").write_text(json.dumps({"visual_style": "cartoon", "story_mode": "comedy_skit", "language": "hi"}), encoding="utf-8")
    (jdir / "script.json").write_text(
        VideoScript(
            topic="Roommate WiFi",
            title_candidates=["My Roommate Set WiFi Password to Truth!"],
            description="Funny Hindi Short",
            hook_summary="Hook",
            hashtags=["#comedy", "#storytime"],
            beats=[
                StoryboardBeat(beat_id="b1", narration="One.", scene_type=SceneType.HOOK_CARD, sfx=SFXType.POP),
                StoryboardBeat(beat_id="b2", narration="Two.", scene_type=SceneType.STAT_CALLOUT, sfx=SFXType.POP),
                StoryboardBeat(beat_id="b3", narration="Three.", scene_type=SceneType.OUTRO_LOOP, sfx=SFXType.POP),
            ],
        ).model_dump_json(),
        encoding="utf-8",
    )
    js.create_job("hi-comedy", "Roommate WiFi", jdir, aspect_ratio=AspectRatio.SHORTS)
    js.update_status("hi-comedy", JobStatus.QA_PASSED, output_video_path=str(jdir / "final_video.mp4"))

    YouTubePublisher(settings, youtube_service=_CapturingYT()).upload_job("hi-comedy", privacy_status=PublishStatus.PUBLIC)
    snip = captured_bodies[0]["snippet"]
    assert snip["categoryId"] == "23"
    assert snip["defaultAudioLanguage"] == "hi"
    assert "shorts" in snip["tags"]
    assert "#shorts" in snip["description"].lower()


def test_multi_cycle_crud_headless_due_cycles_bg_installer_and_critic_upload_gate(monkeypatch, tmp_path: Path) -> None:
    import subprocess
    from creatoros.models import ProductionReviewReport, SchedulerSettings
    from creatoros.scheduler import (
        AUTOPILOT_TASK_NAME,
        get_background_service_status,
        install_windows_background_autopilot,
        run_due_cycles,
        uninstall_windows_background_autopilot,
    )

    settings = Settings(
        db_path=tmp_path / "cycles.db",
        cache_dir=tmp_path / ".c",
        output_dir=tmp_path / "out",
    )
    settings.youtube_token_file.parent.mkdir(parents=True, exist_ok=True)
    settings.youtube_token_file.write_text('{"token":"fake"}', encoding="utf-8")

    client = TestClient(create_app(settings))

    # 1. Cycle CRUD via REST API
    create_res = client.post(
        "/api/automation/cycles",
        json={
            "name": "Night Mystery Shorts",
            "enabled": True,
            "daily_hour_utc": 0,
            "daily_minute_utc": 0,
            "upload_mode": "public",
            "videos_per_run": 1,
            "min_publish_score": 80,
            "niche": "Mystery Shorts",
        },
    )
    assert create_res.status_code == 200
    cid = create_res.json()["cycle"]["cycle_id"]
    assert create_res.json()["cycle"]["min_publish_score"] == 80

    edit_res = client.put(
        f"/api/automation/cycles/{cid}",
        json={
            "name": "Morning Viral Shorts",
            "enabled": True,
            "daily_hour_utc": 0,
            "daily_minute_utc": 0,
            "upload_mode": "public",
            "videos_per_run": 1,
            "min_publish_score": 78,
            "niche": "What-If Twists",
        },
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["cycle"]["name"] == "Morning Viral Shorts"

    # Topic edit route
    IntelStore(settings.db_path).add_topic_ideas(
        [
            TopicIdea(topic_id="tp1", topic="Original Topic", angle="A1", hook_concept="H1", score=0.95, status=TopicStatus.PENDING),
            TopicIdea(topic_id="tp2", topic="Second Strong Topic", angle="A2", hook_concept="H2", score=0.94, status=TopicStatus.PENDING),
        ]
    )
    tp_put = client.put("/api/automation/topics/tp1", json={"topic": "Edited Viral Topic", "angle": "Stronger Twist"})
    assert tp_put.status_code == 200
    assert tp_put.json()["topic"]["topic"] == "Edited Viral Topic"

    # 2. Critic gate blocks low-scoring video from YouTube upload, allows high-scoring video
    produced_idx = 0
    uploaded_ids: list[str] = []

    def fake_run(self, topic: str, *, aspect_ratio=AspectRatio.SHORTS, **kwargs):
        nonlocal produced_idx
        produced_idx += 1
        jid = f"gate-job-{produced_idx}"
        jdir = settings.output_dir / jid
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "final_video.mp4").write_bytes(b"mp4")
        approved = produced_idx > 1
        review = ProductionReviewReport(
            overall_score=86 if approved else 54,
            approved_for_publish=approved,
            verdict="PUBLISH_APPROVED" if approved else "NEEDS_UPGRADE",
            scroll_stop_hook_score=88 if approved else 50,
            story_loop_score=85 if approved else 55,
            character_acting_score=84 if approved else 52,
            visual_production_score=86 if approved else 58,
            director_summary="Summary",
            audience_reaction="Reaction",
            blockers=[] if approved else ["Weak hook"],
        )
        (jdir / "production_review.json").write_text(review.model_dump_json(), encoding="utf-8")
        j = self.store.create_job(jid, topic, jdir, aspect_ratio)
        j = self.store.update_status(jid, JobStatus.QA_PASSED, output_video_path=str(jdir / "final_video.mp4"))
        qa = QAReport(passed=True, video_path=str(jdir / "final_video.mp4"), duration_sec=22.0, width=1080, height=1920, checks=[QACheck(name="ok", passed=True, detail="ok")])
        return j, None, qa

    def fake_upload(self, job_id: str, *, privacy_status=PublishStatus.PRIVATE, **kwargs):
        uploaded_ids.append(job_id)
        return PublishedVideoRecord(youtube_video_id=f"yt_{job_id}", job_id=job_id, title=job_id, privacy_status=privacy_status)

    monkeypatch.setattr("creatoros.scheduler.VideoFactoryPipeline.run", fake_run)
    monkeypatch.setattr("creatoros.scheduler.YouTubePublisher.upload_job", fake_upload)

    # Disable legacy default cycle so only our newly edited cycle is due
    SchedulerStore(settings.db_path).save_settings(SchedulerSettings(enabled=False))
    due_runs = run_due_cycles(settings)
    assert len(due_runs) == 1
    assert "held_by_critic:gate-job-1" in due_runs[0].summary
    assert uploaded_ids == []  # Critic blocked upload!

    # Same UTC day re-tick should NOT duplicate run
    assert run_due_cycles(settings) == []

    # Manual run of next topic (approved score 86 >= 78) DOES upload
    cyc = SchedulerStore(settings.db_path).get_cycle(cid)
    run2 = DailyAutomationRunner(settings).run_once(cycle=cyc)
    assert "rendered:gate-job-2(APPROVED:86/100)" in run2.summary
    assert uploaded_ids == ["gate-job-2"]

    # Production review API endpoint on gate-job-1
    (settings.output_dir / "gate-job-1" / "script.json").write_text(
        VideoScript(
            topic="T",
            title_candidates=["Why Nobody Noticed This?"],
            description="d",
            hook_summary="h",
            hashtags=["#shorts"],
            beats=[
                StoryboardBeat(beat_id="b1", narration="Wait—look closely at that door.", scene_type=SceneType.HOOK_CARD, camera="hook_zoom", action="think"),
                StoryboardBeat(beat_id="b2", narration="Alex asked, 'Is that moving?'", scene_type=SceneType.STAT_CALLOUT, camera="wide_shot", action="point", speak_mode="dialogue"),
                StoryboardBeat(beat_id="b3", narration="And that's why nobody opened it twice.", scene_type=SceneType.OUTRO_LOOP, camera="dramatic_zoom", action="recoil"),
            ],
        ).model_dump_json(),
        encoding="utf-8",
    )
    pr_res = client.post("/api/jobs/gate-job-1/production-review", json={"use_vision": False, "auto_upgrade": False})
    assert pr_res.status_code == 200
    assert "production_review" in pr_res.json()

    # Delete run & cycle routes
    del_run = client.delete(f"/api/automation/runs/{due_runs[0].run_id}")
    assert del_run.status_code == 200
    clr = client.delete("/api/automation/runs")
    assert clr.status_code == 200
    del_cyc = client.delete(f"/api/automation/cycles/{cid}")
    assert del_cyc.status_code == 200
    assert SchedulerStore(settings.db_path).get_cycle(cid) is None

    # 3. Windows Background Autopilot service installer (mocked schtasks.exe)
    sch_calls: list[list[str]] = []
    task_present = {"active": False}

    def fake_subprocess_run(cmd, **kwargs):
        sch_calls.append(list(cmd))
        if "/Create" in cmd:
            task_present["active"] = True
            return subprocess.CompletedProcess(cmd, 0, stdout="SUCCESS", stderr="")
        if "/Query" in cmd:
            return subprocess.CompletedProcess(cmd, 0 if task_present["active"] else 1, stdout="", stderr="")
        if "/Delete" in cmd:
            task_present["active"] = False
            return subprocess.CompletedProcess(cmd, 0, stdout="SUCCESS", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("creatoros.scheduler.os.name", "nt")
    monkeypatch.setattr("creatoros.scheduler.subprocess.run", fake_subprocess_run)
    st0 = get_background_service_status(settings)
    assert st0["installed"] is False
    st1 = install_windows_background_autopilot(settings)
    assert st1["installed"] is True
    assert st1["task_name"] == AUTOPILOT_TASK_NAME
    vbs = settings.cache_dir / "creatoros_autopilot_bg.vbs"
    assert vbs.exists() and "autopilot-tick" in vbs.read_text(encoding="utf-8")
    st2 = uninstall_windows_background_autopilot(settings)
    assert st2["installed"] is False
    assert not vbs.exists()


def test_channel_switch_clears_stale_snapshot_and_isolates_foreign_uploads(monkeypatch, tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "switch.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    settings.youtube_token_file.parent.mkdir(parents=True, exist_ok=True)
    settings.youtube_token_file.write_text('{"token":"fake"}', encoding="utf-8")

    js = JobStore(settings.db_path)
    ps = PublishStore(settings.db_path)
    js.create_job("old_j", "Old Channel Vid", settings.output_dir / "old_j")
    ps.save_published_video(
        PublishedVideoRecord(youtube_video_id="vid_old_ch", job_id="old_j", title="Old Channel Vid", privacy_status=PublishStatus.PUBLIC)
    )
    js.set_preference(
        YouTubeAnalyticsSync.SNAPSHOT_KEY,
        json.dumps({"channel_summary": {"channel_id": "UC_OLD", "title": "OldChan"}, "videos": [{"youtube_video_id": "vid_old_ch", "views": 9999}]}),
    )

    class _FakeNewChanYT:
        def channels(self):
            class _C:
                def list(self, **kwargs):
                    return _FakeExec({
                        "items": [{
                            "id": "UC_NEW",
                            "snippet": {"title": "NewChan"},
                            "statistics": {"subscriberCount": "25", "viewCount": "6455", "videoCount": "7"},
                            "contentDetails": {"relatedPlaylists": {"uploads": "UU_NEW"}},
                        }]
                    })
            return _C()

        def playlistItems(self):
            class _P:
                def list(self, **kwargs):
                    return _FakeExec({"items": [{"contentDetails": {"videoId": "vid_new_ch"}}]})
            return _P()

        def videos(self):
            class _V:
                def list(self, **kwargs):
                    return _FakeExec({
                        "items": [
                            {
                                "id": "vid_old_ch",
                                "snippet": {"channelId": "UC_OLD", "title": "Old Channel Vid", "publishedAt": "2026-12-01T10:00:00Z"},
                                "statistics": {"viewCount": "9999"},
                                "contentDetails": {"duration": "PT25S"},
                                "status": {"privacyStatus": "public"},
                            },
                            {
                                "id": "vid_new_ch",
                                "snippet": {"channelId": "UC_NEW", "title": "New Channel Short", "publishedAt": "2026-12-03T10:00:00Z"},
                                "statistics": {"viewCount": "350"},
                                "contentDetails": {"duration": "PT22S"},
                                "status": {"privacyStatus": "public"},
                            },
                        ]
                    })
            return _V()

    class _FakeAnalytics:
        def reports(self):
            class _R:
                def query(self, **kwargs):
                    return _FakeExec({"rows": []})
            return _R()

    sync = YouTubeAnalyticsSync(
        settings,
        analytics_service=_FakeAnalytics(),
        reporting_service=_FakeReportingService(),
        youtube_service=_FakeNewChanYT(),
    )
    res = sync.sync_full()
    snap = res["snapshot"]
    assert snap["channel_summary"]["channel_id"] == "UC_NEW"
    assert [v["youtube_video_id"] for v in snap["videos"]] == ["vid_new_ch"]

    js.set_preference(
        YouTubeAnalyticsSync.SNAPSHOT_KEY,
        json.dumps({"channel_summary": {"channel_id": "UC_OLD", "title": "OldChan"}, "videos": [{"youtube_video_id": "vid_old_ch"}]}),
    )
    monkeypatch.setattr(
        "creatoros.web.get_connected_channel_info",
        lambda _cfg: {"channel_id": "UC_NEW", "title": "NewChan", "subscriber_count": 25},
    )
    monkeypatch.setattr(
        "creatoros.web.YouTubeAnalyticsSync.sync_full",
        lambda self: {"records": [], "snapshot": snap},
    )
    client = TestClient(create_app(settings))
    pub = client.get("/api/publish").json()
    assert pub["analytics"]["channel_summary"]["channel_id"] == "UC_NEW"
    assert pub["published"] == []

    assert client.post("/api/youtube/disconnect").status_code == 200
    assert YouTubeAnalyticsSync(settings).get_cached_snapshot() == {}


def test_smart_collision_free_scheduling_manual_and_publish_queue_routes(monkeypatch, tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone
    from creatoros.models import ProductionReviewReport, SchedulerSettings
    from creatoros.scheduler import compute_smart_publish_slot

    settings = Settings(db_path=tmp_path / "smart_sched.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    settings.youtube_token_file.parent.mkdir(parents=True, exist_ok=True)
    settings.youtube_token_file.write_text('{"token":"fake"}', encoding="utf-8")

    js = JobStore(settings.db_path)
    ps = PublishStore(settings.db_path)
    SchedulerStore(settings.db_path).save_settings(
        SchedulerSettings(enabled=True, upload_mode="scheduled", schedule_delay_hours=2, publish_gap_hours=6)
    )

    now = datetime.now(timezone.utc).replace(microsecond=0)

    # Create 2 ready QA_PASSED generated videos + 1 manual earlier upload
    for idx, jid in enumerate(["manual-done", "gen-1", "gen-2"]):
        jdir = settings.output_dir / jid
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "final_video.mp4").write_bytes(b"mp4")
        review = ProductionReviewReport(
            overall_score=88,
            approved_for_publish=True,
            verdict="PUBLISH_APPROVED",
            scroll_stop_hook_score=90,
            story_loop_score=87,
            character_acting_score=88,
            visual_production_score=87,
            director_summary="Ready",
            audience_reaction="Great",
        )
        (jdir / "production_review.json").write_text(review.model_dump_json(), encoding="utf-8")
        js.create_job(jid, f"Story {jid}", jdir, AspectRatio.SHORTS)
        js.update_status(jid, JobStatus.QA_PASSED, output_video_path=str(jdir / "final_video.mp4"))

    # Simulate user already uploaded "manual-done" manually 30 minutes ago!
    manual_ts = now - timedelta(minutes=30)
    ps.save_published_video(
        PublishedVideoRecord(
            youtube_video_id="yt_manual_1",
            job_id="manual-done",
            title="Manual Video",
            privacy_status=PublishStatus.PUBLIC,
            uploaded_at=manual_ts,
        )
    )

    # Smart slot MUST push at least 6h after manual_ts (so ~now+5.5h, NOT now+2h!)
    slot_dt, reason = compute_smart_publish_slot(settings, min_delay_hours=2, gap_hours=6, now=now)
    assert slot_dt >= manual_ts + timedelta(hours=6) - timedelta(seconds=2)
    assert "6h" in reason

    client = TestClient(create_app(settings))
    # Queue gen-1 then gen-2, reorder gen-2 above gen-1
    q1 = client.post("/api/jobs/gen-1/queue-schedule", json={"privacy_status": "scheduled"})
    assert q1.status_code == 200
    q2 = client.post("/api/jobs/gen-2/queue-schedule", json={"privacy_status": "scheduled"})
    assert q2.status_code == 200
    moved = client.post("/api/publish/queue/gen-2/move", json={"direction": "up"}).json()
    assert [x["job_id"] for x in moved["queue"]] == ["gen-2", "gen-1"]

    t_first = datetime.fromisoformat(moved["queue"][0]["projected_publish_at"].replace("Z", "+00:00"))
    t_second = datetime.fromisoformat(moved["queue"][1]["projected_publish_at"].replace("Z", "+00:00"))
    assert t_second >= t_first + timedelta(hours=6) - timedelta(seconds=2)

    next_slot_res = client.get("/api/publish/next-slot").json()
    assert "next_publish_at" in next_slot_res

    # Manual smart upload of gen-2 directly from Video Studio -> schedules & removes gen-2 from queue
    uploaded_slots: list[tuple[str, str | None]] = []

    def fake_upload(self, job_id: str, *, privacy_status=PublishStatus.PRIVATE, scheduled_publish_at=None, **kwargs):
        uploaded_slots.append((job_id, scheduled_publish_at))
        rec = PublishedVideoRecord(
            youtube_video_id=f"yt_{job_id}",
            job_id=job_id,
            title=job_id,
            privacy_status=privacy_status,
            scheduled_publish_at=scheduled_publish_at,
        )
        self.publish_store.save_published_video(rec)
        return rec

    monkeypatch.setattr("creatoros.web.YouTubePublisher.upload_job", fake_upload)
    monkeypatch.setattr("creatoros.scheduler.YouTubePublisher.upload_job", fake_upload)

    up_res = client.post("/api/jobs/gen-2/upload", json={"privacy_status": "private", "use_smart_slot": True})
    assert up_res.status_code == 200
    assert [x["job_id"] for x in client.get("/api/publish/queue").json()["queue"]] == ["gen-1"]

    # Automation cycle runs with 0 new videos rendered (focus on uploading remaining queued gen-1 cleanly +6h after gen-2!)
    monkeypatch.setattr(
        "creatoros.scheduler.VideoFactoryPipeline.run",
        lambda self, topic, **kwargs: (
            self.store.get_job("gen-1"),
            None,
            QAReport(passed=True, video_path="x.mp4", duration_sec=20.0, width=1080, height=1920, checks=[]),
        ),
    )
    IntelStore(settings.db_path).add_topic_ideas(
        [TopicIdea(topic_id="noop1", topic="Noop Topic", angle="A", hook_concept="H", score=0.9, status=TopicStatus.PENDING)]
    )
    run = DailyAutomationRunner(settings).run_once()
    assert run.status == "SUCCEEDED"
    assert uploaded_slots[0][0] == "gen-2"
    assert uploaded_slots[1][0] == "gen-1"
    s_gen2 = datetime.fromisoformat(uploaded_slots[0][1].replace("Z", "+00:00"))
    s_gen1 = datetime.fromisoformat(uploaded_slots[1][1].replace("Z", "+00:00"))
    assert s_gen1 >= s_gen2 + timedelta(hours=6) - timedelta(seconds=2)
    assert client.get("/api/publish/queue").json()["queue"] == []

    # Queue clear + job detail `in_publish_queue` + rich description builder
    from creatoros.models import CharacterSpec
    from creatoros.youtube_publisher import build_rich_youtube_description

    (settings.output_dir / "gen-1" / "script.json").write_text(
        VideoScript(
            topic="Mystery Door",
            title_candidates=["Why Nobody Opened Door #3"],
            description="A weird lock appeared at midnight.",
            hook_summary="Someone knocked from inside!",
            hashtags=["#mystery"],
            beats=[
                StoryboardBeat(beat_id="b1", narration="Hindi audio line.", caption="He heard knocking inside the vault!", setting="vault_bank", scene_type=SceneType.HOOK_CARD, cast=[CharacterSpec(name="Alex")]),
                StoryboardBeat(beat_id="b2", narration="Hindi audio two.", caption="Then the keypad turned green.", setting="hallway_catwalk", scene_type=SceneType.STAT_CALLOUT),
                StoryboardBeat(beat_id="b3", narration="Hindi audio three.", caption="And the door swung open.", setting="apartment_room", scene_type=SceneType.OUTRO_LOOP),
            ],
        ).model_dump_json(),
        encoding="utf-8",
    )
    rich_desc = build_rich_youtube_description(
        VideoScript.model_validate_json((settings.output_dir / "gen-1" / "script.json").read_text(encoding="utf-8")),
        js.get_job("gen-1"),
    )
    assert "Inside This Story:" in rich_desc
    assert "He heard knocking inside the vault!" in rich_desc
    assert "Characters: Alex" in rich_desc
    assert "Drop your thoughts in the comments" in rich_desc
    assert "#shorts" in rich_desc.lower()

    # Re-create an un-uploaded ready job to test queue add -> in_publish_queue -> delete/clear
    j_clr = settings.output_dir / "gen-clr"
    j_clr.mkdir(parents=True, exist_ok=True)
    js.create_job("gen-clr", "Clearable Video", j_clr, AspectRatio.SHORTS)
    js.update_status("gen-clr", JobStatus.QA_PASSED)
    assert client.post("/api/jobs/gen-clr/queue-schedule", json={"privacy_status": "scheduled"}).status_code == 200
    assert client.get("/api/jobs/gen-clr").json()["in_publish_queue"] is True
    assert client.delete("/api/publish/queue/gen-clr").status_code == 200
    assert client.get("/api/jobs/gen-clr").json()["in_publish_queue"] is False
    assert client.post("/api/jobs/gen-clr/queue-schedule", json={"privacy_status": "scheduled"}).status_code == 200
    assert client.delete("/api/publish/queue").json()["cleared"] == 1


def test_interval_cycle_20h_effective_gap_and_concurrent_slot_reservation(monkeypatch, tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone
    from creatoros.scheduler import compute_next_cycle_run_utc, reserve_smart_publish_slot, run_due_cycles

    settings = Settings(db_path=tmp_path / "iv20.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    js = JobStore(settings.db_path)
    sched_store = SchedulerStore(settings.db_path)
    intel_store = IntelStore(settings.db_path)

    for jid in ("j-1", "j-2"):
        jdir = settings.output_dir / jid
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "final_video.mp4").write_bytes(b"mp4")
        js.create_job(jid, f"Topic {jid}", jdir, AspectRatio.SHORTS)
        js.update_status(jid, JobStatus.QA_PASSED, output_video_path=str(jdir / "final_video.mp4"))

    intel_store.add_topic_ideas(
        [
            TopicIdea(topic_id="t1", topic="Cycle Topic 1", angle="A", hook_concept="H", score=0.9, status=TopicStatus.PENDING),
            TopicIdea(topic_id="t2", topic="Cycle Topic 2", angle="A", hook_concept="H", score=0.89, status=TopicStatus.PENDING),
        ]
    )

    client = TestClient(create_app(settings))
    # Configure a 20h interval cycle with 20h publish gap on a non-default cycle
    res = client.post(
        "/api/automation/cycles",
        json={
            "cycle_id": "cyc-20h",
            "name": "Every 20h Shorts",
            "enabled": True,
            "cadence_mode": "interval",
            "cycle_interval_hours": 20,
            "publish_gap_hours": 20,
            "schedule_delay_hours": 2,
            "upload_mode": "scheduled",
            "videos_per_run": 1,
        },
    )
    assert res.status_code == 200
    assert sched_store.get_effective_settings().publish_gap_hours == 20

    # Concurrent slot reservations must space >= 20h cleanly without colliding on the same timestamp
    base_now = datetime(2026, 12, 4, 5, 0, 0, tzinfo=timezone.utc)
    s1, _ = reserve_smart_publish_slot(settings, min_delay_hours=2, gap_hours=20, now=base_now)
    s2, _ = reserve_smart_publish_slot(settings, min_delay_hours=2, gap_hours=20, now=base_now)
    assert s2 >= s1 + timedelta(hours=20)

    # Queue both ready jobs and confirm /api/publish/next-slot and /api/publish/queue report 20h spacing
    client.post("/api/jobs/j-1/queue-schedule", json={"privacy_status": "scheduled"})
    client.post("/api/jobs/j-2/queue-schedule", json={"privacy_status": "scheduled"})
    q_data = client.get("/api/publish/queue").json()
    assert q_data["gap_hours"] == 20
    q_t1 = datetime.fromisoformat(q_data["queue"][0]["projected_publish_at"].replace("Z", "+00:00"))
    q_t2 = datetime.fromisoformat(q_data["queue"][1]["projected_publish_at"].replace("Z", "+00:00"))
    assert q_t2 >= q_t1 + timedelta(hours=20)

    # Disable default cycle if seeded and test 20h interval trigger timing in run_due_cycles
    def_cyc = sched_store.get_cycle("default")
    if def_cyc:
        def_cyc.enabled = False
        sched_store.upsert_cycle(def_cyc, sync_legacy=False)

    run_counter = 0

    def fake_run(self, topic: str, *, aspect_ratio=AspectRatio.SHORTS, **kwargs):
        nonlocal run_counter
        run_counter += 1
        jid = f"auto-{run_counter}"
        jdir = settings.output_dir / jid
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "final_video.mp4").write_bytes(b"mp4")
        j = self.store.create_job(jid, topic, jdir, aspect_ratio)
        j = self.store.update_status(jid, JobStatus.QA_PASSED, output_video_path=str(jdir / "final_video.mp4"))
        qa = QAReport(passed=True, video_path=str(jdir / "final_video.mp4"), duration_sec=25.0, width=1080, height=1920, checks=[])
        return j, None, qa

    monkeypatch.setattr("creatoros.scheduler.VideoFactoryPipeline.run", fake_run)

    # First tick executes immediately since never run before
    t0 = datetime(2026, 12, 4, 4, 0, 0, tzinfo=timezone.utc)
    ran1 = run_due_cycles(settings, now=t0)
    assert len(ran1) == 1

    # Re-pin last_run_at cleanly to t0 for deterministic timing assertions
    sched_store.mark_cycle_ran("cyc-20h", t0.date().isoformat(), ran_at_iso=t0.isoformat())
    cyc_loaded = sched_store.get_cycle("cyc-20h")
    assert compute_next_cycle_run_utc(cyc_loaded, now=t0) == t0 + timedelta(hours=20)

    # At +10h and +19.5h: MUST NOT run yet
    assert run_due_cycles(settings, now=t0 + timedelta(hours=10)) == []
    assert run_due_cycles(settings, now=t0 + timedelta(hours=19, minutes=30)) == []

    # At +20h: due and runs!
    ran2 = run_due_cycles(settings, now=t0 + timedelta(hours=20))
    assert len(ran2) == 1


def test_preferred_publish_time_utc_and_queue_reschedule(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone
    from creatoros.scheduler import compute_smart_publish_slot, reserve_smart_publish_slot

    settings = Settings(db_path=tmp_path / "pref_time.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    app = create_app(settings)
    client = TestClient(app)

    # 1. Save preferred_publish_time_utc on an automation cycle via REST API
    res = client.post(
        "/api/automation/cycles",
        json={
            "cycle_id": "cyc-daily-clock",
            "name": "Evening Prime Slot",
            "enabled": True,
            "cadence_mode": "daily",
            "run_hour_utc": 10,
            "run_minute_utc": 0,
            "preferred_publish_time_utc": "14:30",
            "min_publish_delay_hours": 2,
            "publish_gap_hours": 6,
            "story_mode": "alt_world",
            "language": "hinglish",
        },
    )
    assert res.status_code == 200
    saved_cycle = res.json()["cycle"]
    assert saved_cycle["preferred_publish_time_utc"] == "14:30"
    assert saved_cycle["story_mode"] == "alt_world"

    # 2. Smart slot honors preferred clock time 14:30 UTC (after min delay, avoiding collisions by >= gap_hours)
    base_now = datetime(2026, 12, 5, 9, 0, 0, tzinfo=timezone.utc)
    slot1, _ = compute_smart_publish_slot(
        settings,
        min_delay_hours=2,
        gap_hours=6,
        preferred_time_utc="14:30",
        now=base_now,
    )
    assert slot1 == datetime(2026, 12, 5, 14, 30, 0, tzinfo=timezone.utc)

    res_s1, _ = reserve_smart_publish_slot(
        settings,
        min_delay_hours=2,
        gap_hours=6,
        preferred_time_utc="14:30",
        now=base_now,
    )
    res_s2, _ = reserve_smart_publish_slot(
        settings,
        min_delay_hours=2,
        gap_hours=6,
        preferred_time_utc="14:30",
        now=base_now,
    )
    assert res_s1 == datetime(2026, 12, 5, 14, 30, 0, tzinfo=timezone.utc)
    # With 6h batch gap, 2nd slot spaces cleanly by +6h while preserving minute offset
    assert res_s2 == datetime(2026, 12, 5, 20, 30, 0, tzinfo=timezone.utc)

    # With daily-scale gap (>= 14h), collision bumps cleanly to exact preferred clock next day
    slot_next_day, _ = compute_smart_publish_slot(
        settings,
        min_delay_hours=2,
        gap_hours=20,
        preferred_time_utc="14:30",
        occupied=[res_s1],
        now=base_now,
    )
    assert slot_next_day == datetime(2026, 12, 6, 14, 30, 0, tzinfo=timezone.utc)

    # 3. Inline Smart Publish Queue reschedule via /api/jobs/{job_id}/queue-schedule
    job_dir = settings.output_dir / "q-time-1"
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "final_video.mp4").write_bytes(b"mp4")
    jstore = JobStore(settings.db_path)
    jstore.create_job("q-time-1", "Tiny Humans", job_dir, AspectRatio.SHORTS)
    jstore.update_status("q-time-1", JobStatus.QA_PASSED, output_video_path=str(job_dir / "final_video.mp4"))

    future_dt = (datetime.now(timezone.utc) + timedelta(days=2)).replace(hour=16, minute=45, second=0, microsecond=0)
    custom_iso = future_dt.strftime("%Y-%m-%dT16:45:00Z")
    q_res = client.post(
        "/api/jobs/q-time-1/queue-schedule",
        json={"privacy_status": "scheduled", "desired_publish_at": custom_iso},
    )
    assert q_res.status_code == 200
    q_items = q_res.json()["queue"]
    assert any(
        item["job_id"] == "q-time-1" and item["projected_publish_at"].startswith(future_dt.strftime("%Y-%m-%dT16:45"))
        for item in q_items
    )


def test_per_video_upload_times_and_auto_best_time(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timezone
    from creatoros.scheduler import DailyAutomationRunner, compute_smart_publish_slot

    settings = Settings(
        db_path=tmp_path / "slots2.db",
        cache_dir=tmp_path / ".c",
        output_dir=tmp_path / "out",
        YOUTUBE_CLIENT_SECRETS_FILE=str(tmp_path / ".c" / "yt_secret.json"),
    )
    settings.youtube_token_file.parent.mkdir(parents=True, exist_ok=True)
    settings.youtube_token_file.write_text('{"token":"fake"}', encoding="utf-8")

    # Auto Best Time selects two distinct prime-time slots without manual gap math
    base_now = datetime(2026, 12, 5, 5, 0, 0, tzinfo=timezone.utc)
    b1, reason1 = compute_smart_publish_slot(settings, auto_best_time=True, occupied=[], now=base_now)
    b2, reason2 = compute_smart_publish_slot(settings, auto_best_time=True, occupied=[b1], now=base_now)
    assert "Auto Best Time" in reason1
    assert "Auto Best Time" in reason2
    assert b1 != b2
    assert abs((b2 - b1).total_seconds()) >= 3 * 3600

    # Per-video explicit times (e.g. 12:30 and 15:00 — only 2.5h apart) are honored directly in 2-video cycle
    client = TestClient(create_app(settings))
    res = client.post(
        "/api/automation/cycles",
        json={
            "cycle_id": "cyc-two-slots",
            "name": "2x Daily Direct Times",
            "enabled": True,
            "videos_per_run": 2,
            "upload_mode": "scheduled",
            "preferred_publish_times_utc": ["12:30", "15:00"],
        },
    )
    assert res.status_code == 200
    assert res.json()["cycle"]["preferred_publish_times_utc"] == ["12:30", "15:00"]

    intel = IntelStore(settings.db_path)
    intel.add_topic_ideas(
        [
            TopicIdea(topic_id="t1", topic="Town One", angle="A", hook_concept="H", score=0.95, status=TopicStatus.PENDING),
            TopicIdea(topic_id="t2", topic="Town Two", angle="A", hook_concept="H", score=0.92, status=TopicStatus.PENDING),
        ]
    )

    counter = 0

    def fake_run(self, topic: str, *, aspect_ratio=AspectRatio.SHORTS, **kwargs):
        nonlocal counter
        counter += 1
        jid = f"two-{counter}"
        jdir = settings.output_dir / jid
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "final_video.mp4").write_bytes(b"mp4")
        j = self.store.create_job(jid, topic, jdir, aspect_ratio)
        j = self.store.update_status(jid, JobStatus.QA_PASSED, output_video_path=str(jdir / "final_video.mp4"))
        qa = QAReport(passed=True, video_path=str(jdir / "final_video.mp4"), duration_sec=25.0, width=1080, height=1920, checks=[])
        return j, None, qa

    monkeypatch.setattr("creatoros.scheduler.VideoFactoryPipeline.run", fake_run)

    scheduled_times: list[str] = []

    def fake_upload(self, job_id: str, *, privacy_status=PublishStatus.PRIVATE, scheduled_publish_at=None, **kwargs):
        scheduled_times.append(str(scheduled_publish_at))
        return PublishedVideoRecord(
            youtube_video_id=f"yt_{job_id}",
            job_id=job_id,
            title=job_id,
            privacy_status=PublishStatus.SCHEDULED if scheduled_publish_at else privacy_status,
            scheduled_publish_at=scheduled_publish_at,
        )

    monkeypatch.setattr("creatoros.scheduler.YouTubePublisher.upload_job", fake_upload)
    monkeypatch.setattr("creatoros.scheduler.YouTubeAnalyticsSync.sync_all", lambda self: [])

    runner = DailyAutomationRunner(settings)
    rec = runner.run_once(cycle_id="cyc-two-slots", enforce_critic_gate=False)
    assert rec.status == "SUCCEEDED"
    assert len(scheduled_times) == 2
    assert "T12:30:00Z" in scheduled_times[0]
    assert "T15:00:00Z" in scheduled_times[1]


def test_step4_learning_memory_won_avoid_rules_and_channel_guards(tmp_path: Path) -> None:
    from creatoros.models import ProductionReviewReport, VideoPerformanceRecord
    from creatoros.qa import record_qa_learning

    settings = Settings(
        db_path=tmp_path / "memory.db",
        cache_dir=tmp_path / ".c",
        output_dir=tmp_path / "out",
    )
    jstore = JobStore(settings.db_path)
    pstore = PublishStore(settings.db_path)
    istore = IntelStore(settings.db_path)

    # Winner Hinglish/Hindi job
    win_dir = settings.output_dir / "win-1"
    win_dir.mkdir(parents=True, exist_ok=True)
    jstore.create_job("win-1", "Jhooth Bolte Hi Mendhak", win_dir, AspectRatio.SHORTS)
    win_sc = VideoScript(
        topic="Jhooth Bolte Hi Mendhak",
        title_candidates=["Winner"],
        description="Desc",
        hook_summary="Hook",
        llm_provider_used="gemini",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="मीटिंग में झूठ बोलते ही मेंढक निकला!", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="beat_2", narration="बॉस ने मशीन ऑन कर दी!", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="beat_3", narration="तुम कौनसा झूठ बोलते?", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    (win_dir / "script.json").write_text(win_sc.model_dump_json(indent=2), encoding="utf-8")
    pstore.upsert_performance(VideoPerformanceRecord(
        youtube_video_id="yt_win",
        job_id="win-1",
        views=2400,
        average_view_percentage=55.5,
        weakest_beat_id="beat_2",
    ))

    # Underperforming job
    lose_dir = settings.output_dir / "lose-1"
    lose_dir.mkdir(parents=True, exist_ok=True)
    jstore.create_job("lose-1", "Slow English Essay", lose_dir, AspectRatio.SHORTS)
    lose_sc = VideoScript(
        topic="Slow English Essay",
        title_candidates=["Loser"],
        description="Desc",
        hook_summary="Hook",
        llm_provider_used="gemini",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="On a quiet historical afternoon.", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="beat_2", narration="Nothing happened.", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="beat_3", narration="Done.", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    (lose_dir / "script.json").write_text(lose_sc.model_dump_json(indent=2), encoding="utf-8")
    pstore.upsert_performance(VideoPerformanceRecord(
        youtube_video_id="yt_lose",
        job_id="lose-1",
        views=28,
        average_view_percentage=26.0,
        weakest_beat_id="beat_1",
    ))

    rules = YouTubeAnalyticsSync(settings).compute_performance_learnings()
    pids = {r.pattern_id for r in rules}
    assert "self_won_patterns" in pids
    assert "self_avoid_rules" in pids

    qa_rules = record_qa_learning(
        lose_sc,
        {"overall_visual_score": 52, "flagged_beats": [{"beat_id": "beat_1", "issue": "Empty office background", "recommended_setting": "desert_highway", "recommended_camera": "low_angle"}]},
        settings,
    )
    assert qa_rules and qa_rules[0].pattern_id == "qa_avoid_visual_mismatch"
    assert any(p.pattern_id == "qa_avoid_visual_mismatch" for p in istore.list_patterns(limit=10))

    # Channel Guards in DailyAutomationRunner._passes_human_director_gate
    runner = DailyAutomationRunner(settings)

    # Guard 1: creative_fallback blocked even if review file looks approved
    fb_dir = settings.output_dir / "fb-job"
    fb_dir.mkdir(parents=True, exist_ok=True)
    jstore.create_job("fb-job", "Brand New Story", fb_dir, AspectRatio.SHORTS)
    fb_sc = win_sc.model_copy(update={"topic": "Brand New Story", "llm_provider_used": "creative_fallback"})
    (fb_dir / "script.json").write_text(fb_sc.model_dump_json(indent=2), encoding="utf-8")
    (fb_dir / "production_review.json").write_text(
        ProductionReviewReport(
            overall_score=92,
            approved_for_publish=True,
            verdict="PUBLISH_APPROVED",
            scroll_stop_hook_score=90,
            story_loop_score=92,
            character_acting_score=91,
            visual_production_score=93,
            director_summary="Looks fine",
            audience_reaction="Good",
        ).model_dump_json(),
        encoding="utf-8",
    )
    ok_fb, _, reason_fb = runner._passes_human_director_gate("fb-job", min_score=76, niche="Stories", language="hi")
    assert ok_fb is False
    assert reason_fb == "blocked_fallback:creative_fallback"

    # Guard 2: language mismatch blocked
    lang_dir = settings.output_dir / "lang-job"
    lang_dir.mkdir(parents=True, exist_ok=True)
    jstore.create_job("lang-job", "Another Fresh Topic", lang_dir, AspectRatio.SHORTS)
    (lang_dir / "script.json").write_text(win_sc.model_dump_json(indent=2), encoding="utf-8")
    (lang_dir / "job_meta.json").write_text(json.dumps({"language": "en"}), encoding="utf-8")
    ok_lang, _, reason_lang = runner._passes_human_director_gate("lang-job", min_score=76, niche="Stories", language="hi")
    assert ok_lang is False
    assert reason_lang == "blocked_language_mismatch:en!=hi"

    # Guard 3: duplicate published topic blocked
    pstore.save_published_video(PublishedVideoRecord(youtube_video_id="yt_existing", job_id="other-1", title="Jhooth Bolte Hi Mendhak", privacy_status=PublishStatus.PUBLIC))
    dup_dir = settings.output_dir / "dup-job"
    dup_dir.mkdir(parents=True, exist_ok=True)
    jstore.create_job("dup-job", "Jhooth Bolte Hi Mendhak", dup_dir, AspectRatio.SHORTS)
    (dup_dir / "script.json").write_text(win_sc.model_dump_json(indent=2), encoding="utf-8")
    ok_dup, _, reason_dup = runner._passes_human_director_gate("dup-job", min_score=76, niche="Stories", language="hi")
    assert ok_dup is False
    assert reason_dup.startswith("blocked_duplicate_topic")









