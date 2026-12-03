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


