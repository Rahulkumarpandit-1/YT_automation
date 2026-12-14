"""Tests for Phase 2 Channel Intelligence (RSS, YouTube API, 30-day ToS purge) and Phase 3 FastAPI Web Studio."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient

from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore
from creatoros.intel import ChannelIntelligence, parse_iso8601_duration
from creatoros.models import AspectRatio, ChannelRecord, ChannelVideoRecord, JobStatus
from creatoros.web import create_app


def test_parse_iso8601_duration() -> None:
    assert parse_iso8601_duration("PT45S") == 45
    assert parse_iso8601_duration("PT2M10S") == 130
    assert parse_iso8601_duration("PT1H5M") == 3900


def test_intel_store_30_day_purge_and_outliers(tmp_path: Path) -> None:
    store = IntelStore(tmp_path / "test.db")
    ch = ChannelRecord(channel_id="UC1234567890123456789012", handle_or_url="@eng", title="Eng Channel")
    store.upsert_channel(ch)

    now = datetime.now(timezone.utc)
    old_vid = ChannelVideoRecord(
        video_id="old1",
        channel_id=ch.channel_id,
        title="Expired video",
        published_at=now - timedelta(days=40),
        view_count=50000,
        fetched_at=now - timedelta(days=31),
    )
    v1 = ChannelVideoRecord(video_id="v1", channel_id=ch.channel_id, title="Normal A", published_at=now, view_count=10000)
    v2 = ChannelVideoRecord(video_id="v2", channel_id=ch.channel_id, title="Normal B", published_at=now, view_count=20000)
    v3 = ChannelVideoRecord(video_id="v3", channel_id=ch.channel_id, title="Outlier Hit", published_at=now, view_count=100000)
    store.upsert_channel_videos([old_vid, v1, v2, v3])

    purged = store.purge_expired_channel_videos(30)
    assert purged == 1

    med = store.recompute_channel_outliers(ch.channel_id)
    assert med == 20000.0
    vids = store.list_channel_videos(ch.channel_id)
    assert [v.video_id for v in vids] == ["v3", "v2", "v1"]
    assert vids[0].outlier_score == 5.0


@respx.mock
def test_sync_channel_via_zero_key_rss_and_youtube_api(tmp_path: Path) -> None:
    # 1. Zero-key official RSS mode
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
      <title>Sample Engineering</title>
      <entry>
        <yt:videoId>vid_abc123</yt:videoId>
        <title>Why This Dam Failed</title>
        <published>2026-11-25T10:00:00+00:00</published>
        <media:group>
          <media:thumbnail url="https://i.ytimg.com/vi/vid_abc123/hqdefault.jpg"/>
          <media:description>Engineering failure analysis.</media:description>
        </media:group>
      </entry>
    </feed>"""
    cid = "UC1234567890123456789012"
    respx.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}").mock(
        return_value=httpx.Response(200, text=rss_xml)
    )

    s_rss = Settings(db_path=tmp_path / "rss.db", cache_dir=tmp_path / ".c1", output_dir=tmp_path / "o1")
    intel_rss = ChannelIntelligence(s_rss)
    ch, vids = intel_rss.sync_channel(cid, fetch_transcripts=False)
    assert ch.title == "Sample Engineering"
    assert len(vids) == 1
    assert vids[0].video_id == "vid_abc123"

    # 2. YouTube Data API v3 mode
    respx.get("https://www.googleapis.com/youtube/v3/channels").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": cid,
                        "snippet": {"title": "API Engineering"},
                        "contentDetails": {"relatedPlaylists": {"uploads": "UU123"}},
                        "statistics": {"subscriberCount": "500000"},
                    }
                ]
            },
        )
    )
    respx.get("https://www.googleapis.com/youtube/v3/playlistItems").mock(
        return_value=httpx.Response(200, json={"items": [{"contentDetails": {"videoId": "v_api_1"}}]})
    )
    respx.get("https://www.googleapis.com/youtube/v3/videos").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "v_api_1",
                        "snippet": {
                            "title": "Why SR-71 Leaked Fuel",
                            "description": "Titanium thermal expansion.",
                            "publishedAt": "2026-11-28T12:00:00Z",
                            "thumbnails": {"high": {"url": "https://img/1.jpg"}},
                        },
                        "contentDetails": {"duration": "PT48S"},
                        "statistics": {"viewCount": "250000", "likeCount": "14000", "commentCount": "310"},
                    }
                ]
            },
        )
    )

    s_api = Settings(
        db_path=tmp_path / "api.db",
        cache_dir=tmp_path / ".c2",
        output_dir=tmp_path / "o2",
        YOUTUBE_API_KEY="fake-yt-key",
    )
    intel_api = ChannelIntelligence(s_api)
    ch_api, vids_api = intel_api.sync_channel("@apieng", fetch_transcripts=False)
    assert ch_api.title == "API Engineering"
    assert vids_api[0].duration_sec == 48
    assert vids_api[0].view_count == 250000


def test_web_studio_endpoints_and_media_streaming(monkeypatch, tmp_path: Path) -> None:
    settings = Settings(
        db_path=tmp_path / "web.db",
        cache_dir=tmp_path / ".cache",
        output_dir=tmp_path / "output",
    )
    job_dir = settings.output_dir / "demo-job"
    job_dir.mkdir(parents=True)
    (job_dir / "final_video.mp4").write_bytes(b"mp4-bytes")
    (job_dir / "thumbnail.png").write_bytes(b"png-bytes")
    (job_dir / "qa_report.json").write_text(
        json.dumps({"passed": True, "video_path": "x", "duration_sec": 30.0, "width": 1080, "height": 1920, "checks": []}),
        encoding="utf-8",
    )

    store = JobStore(settings.db_path)
    store.create_job("demo-job", "Apollo 13", job_dir, AspectRatio.SHORTS)
    store.update_status("demo-job", JobStatus.QA_PASSED, output_video_path=str(job_dir / "final_video.mp4"))

    monkeypatch.setattr("creatoros.web.VideoFactoryPipeline.run", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("noop")))

    client = TestClient(create_app(settings))
    assert client.get("/").status_code == 200
    home_html = client.get("/").text
    assert "Creator<span>OS</span> Web Studio" in home_html
    assert '<option value="Puck" selected>' in home_html
    assert 'id="btn-voice-preview"' in home_html
    assert client.get("/api/health").status_code == 200

    jobs = client.get("/api/jobs").json()
    assert len(jobs) == 1 and jobs[0]["job_id"] == "demo-job"

    detail = client.get("/api/jobs/demo-job").json()
    assert detail["has_video"] is True and detail["has_thumbnail"] is True

    assert client.get("/api/jobs/demo-job/video").content == b"mp4-bytes"
    assert client.get("/api/jobs/demo-job/thumbnail").content == b"png-bytes"
    assert client.get("/api/intel").status_code == 200

    post_res = client.post("/api/jobs", json={"topic": "SR-71 Blackbird", "aspect_ratio": "9:16"})
    assert post_res.status_code == 200
    assert post_res.json()["queued"] is True
    posted_meta = json.loads((settings.output_dir / post_res.json()["job"]["job_id"] / "job_meta.json").read_text(encoding="utf-8"))
    assert posted_meta["voice"] == "Puck"

    # Inline script editing saves cleanly
    from creatoros.models import SFXType, SceneType, StoryboardBeat, VideoScript
    demo_script = VideoScript(
        topic="Apollo 13",
        title_candidates=["Title"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="Old line.", scene_type=SceneType.HOOK_CARD, sfx=SFXType.POP),
            StoryboardBeat(beat_id="b2", narration="Middle line.", scene_type=SceneType.TIMELINE_CARD, sfx=SFXType.TICK),
            StoryboardBeat(beat_id="b3", narration="End line.", scene_type=SceneType.OUTRO_LOOP, sfx=SFXType.WHOOSH),
        ],
    )
    (job_dir / "script.json").write_text(demo_script.model_dump_json(indent=2), encoding="utf-8")
    put_res = client.put(
        "/api/jobs/demo-job/script",
        json={
            "beats": [
                {
                    "beat_id": "b1",
                    "narration": "Updated hook line.",
                    "speak_mode": "dialogue",
                    "arch_theme": "luxury_gold",
                    "camera": "close_up",
                    "action": "film",
                    "weather": "rain",
                }
            ],
            "rerender": False,
        },
    )
    assert put_res.status_code == 200
    b1 = put_res.json()["script"]["beats"][0]
    assert b1["narration"] == "Updated hook line."
    assert b1["speak_mode"] == "dialogue"
    assert b1["arch_theme"] == "luxury_gold"
    assert b1["camera"] == "close_up"
    assert b1["action"] == "film"
    assert b1["weather"] == "rain"

    del_res = client.delete("/api/jobs/demo-job")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] == "demo-job"
    assert client.get("/api/jobs/demo-job").status_code == 404


def test_web_studio_live_render_queue_and_duplicate_guard(monkeypatch, tmp_path: Path) -> None:
    import threading

    started = threading.Event()
    release = threading.Event()
    settings = Settings(db_path=tmp_path / "q.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")

    def _slow_run(self, topic, **kwargs):
        cb = kwargs.get("progress_cb")
        if cb:
            cb("render_3d", 55, "Rendering scene 3/5")
        started.set()
        release.wait(timeout=30.0)
        raise RuntimeError("stopped-for-test")

    monkeypatch.setattr("creatoros.web.VideoFactoryPipeline.run", _slow_run)
    with TestClient(create_app(settings)) as client:
        r1 = client.post("/api/jobs", json={"topic": "Snowpiercer Engine", "client_token": "tok-1"})
        assert r1.status_code == 200
        assert r1.json()["queued"] is True
        jid = r1.json()["job"]["job_id"]
        assert started.wait(timeout=5.0)

        # Duplicate click with same client_token or identical topic must NOT spawn a 2nd video
        r_dup_tok = client.post("/api/jobs", json={"topic": "Something Else", "client_token": "tok-1"})
        assert r_dup_tok.json()["already_running"] is True
        assert r_dup_tok.json()["job"]["job_id"] == jid

        r_dup_sig = client.post("/api/jobs", json={"topic": "Snowpiercer Engine"})
        assert r_dup_sig.json()["already_running"] is True
        assert r_dup_sig.json()["job"]["job_id"] == jid

        # Health & job endpoints expose active progress cleanly
        h = client.get("/api/health").json()
        assert h["active_render"]["job_id"] == jid
        assert h["active_render"]["percent"] == 55
        assert "Rendering scene 3/5" in h["active_render"]["detail"]

        # Re-render / delete / rewrite while active are safely blocked
        assert client.post(f"/api/jobs/{jid}/retry").json()["already_running"] is True
        assert client.delete(f"/api/jobs/{jid}").status_code == 409

        release.set()


def test_web_job_meta_voice_detail_and_change_voice_endpoint(monkeypatch, tmp_path: Path) -> None:
    from creatoros.models import SceneType, StoryboardBeat, VideoScript

    settings = Settings(db_path=tmp_path / "voice.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    job_dir = settings.output_dir / "voice-job"
    (job_dir / "audio").mkdir(parents=True, exist_ok=True)
    JobStore(settings.db_path).create_job("voice-job", "Candy Jar Secret", job_dir)

    script = VideoScript(
        topic="Candy Jar Secret",
        title_candidates=["Candy Jar Secret"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="One sweet bite.", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="b2", narration="She smiled back.", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="b3", narration="What happens next?", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    (job_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
    (job_dir / "job_meta.json").write_text(
        json.dumps({"voice": "Puck", "voice_engine": "gemini-tts:Puck(lively_story)", "language": "en"}),
        encoding="utf-8",
    )
    (job_dir / "audio" / "narration.wav").write_bytes(b"RIFF")
    (job_dir / "final_video.mp4").write_bytes(b"MP4")

    captured_swap: dict = {}
    captured_full: dict = {}

    def _fake_swap(self, *, job_id, voice, language=None, progress_cb=None):
        captured_swap.update({"job_id": job_id, "voice": voice, "language": language})
        return JobStore(self.settings.db_path).get_job(job_id), None

    def _fake_run(self, topic, **kwargs):
        captured_full.update(kwargs)
        raise RuntimeError("stop-after-capture")

    monkeypatch.setattr("creatoros.web.VideoFactoryPipeline.replace_voice_only", _fake_swap)
    monkeypatch.setattr("creatoros.web.VideoFactoryPipeline.run", _fake_run)
    client = TestClient(create_app(settings))

    detail = client.get("/api/jobs/voice-job")
    assert detail.status_code == 200
    assert detail.json()["meta"]["voice"] == "Puck"
    assert detail.json()["meta"]["voice_engine"] == "gemini-tts:Puck(lively_story)"

    # Default Apply Voice on an already-rendered job swaps ONLY audio & keeps existing video
    chg = client.post("/api/jobs/voice-job/voice", json={"voice": "Fenrir", "rerender": True})
    assert chg.status_code == 200
    assert chg.json()["voice"] == "Fenrir"
    assert chg.json()["rerendering"] is True
    assert chg.json()["voice_only"] is True
    assert chg.json()["video_rerendered"] is False

    updated_meta = json.loads((job_dir / "job_meta.json").read_text(encoding="utf-8"))
    assert updated_meta["voice"] == "Fenrir"
    assert (job_dir / "script.json").exists()
    assert (job_dir / "final_video.mp4").exists()

    import time
    for _ in range(40):
        if "voice" in captured_swap and client.get("/api/jobs/voice-job").json().get("render") is None:
            break
        time.sleep(0.05)
    assert captured_swap.get("voice") == "Fenrir"
    assert captured_full == {}

    # Explicit voice_only=False still triggers full pipeline re-render if requested
    chg_full = client.post("/api/jobs/voice-job/voice", json={"voice": "Charon", "rerender": True, "voice_only": False})
    assert chg_full.status_code == 200
    assert chg_full.json()["voice_only"] is False
    assert chg_full.json()["video_rerendered"] is True
    assert not (job_dir / "final_video.mp4").exists()
    for _ in range(20):
        if "voice" in captured_full:
            break
        time.sleep(0.05)
    assert captured_full.get("voice") == "Charon"
    assert captured_full.get("preserve_exact_script") is True


def test_global_default_voice_setting_niche_analyzer_and_job_critique(monkeypatch, tmp_path: Path) -> None:
    from creatoros.models import SceneType, StoryboardBeat, VideoScript

    settings = Settings(
        db_path=tmp_path / "full.db",
        cache_dir=tmp_path / ".c",
        output_dir=tmp_path / "out",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
    )
    captured_create: dict = {}

    def _capture_create(self, topic, **kwargs):
        captured_create.update(kwargs)
        raise RuntimeError("stop")

    monkeypatch.setattr("creatoros.web.VideoFactoryPipeline.run", _capture_create)
    client = TestClient(create_app(settings))

    # 1. Default voice save & retrieval + auto-use when POST /api/jobs omits voice
    v_set = client.post("/api/settings/voice", json={"voice": "Zephyr"})
    assert v_set.status_code == 200
    assert v_set.json()["default_voice"] == "Zephyr"
    assert client.get("/api/settings/voice").json()["default_voice"] == "Zephyr"
    assert client.get("/api/health").json()["default_voice"] == "Zephyr"

    r_job = client.post("/api/jobs", json={"topic": "Testing Default Voice Persistence"})
    assert r_job.status_code == 200
    import time
    for _ in range(20):
        if "voice" in captured_create:
            break
        time.sleep(0.05)
    assert captured_create.get("voice") == "Zephyr"

    # 2. Standalone Niche Analyzer works cleanly without synced benchmark channels
    niche_res = client.post(
        "/api/intel/analyze-niche",
        json={"niche": "Funny Office Comedy Skits", "story_mode": "comedy_skit"},
    )
    assert niche_res.status_code == 200
    nr = niche_res.json()
    assert nr["demand_score"] >= 70
    assert nr["recommended_story_mode"] == "comedy_skit"
    assert len(nr["topic_ideas"]) >= 5
    assert len(nr["patterns"]) >= 2

    # 3. Job Critique endpoint evaluates script & animation quality and persists audience_report.json
    cdir = settings.output_dir / "critique-job"
    cdir.mkdir(parents=True, exist_ok=True)
    JobStore(settings.db_path).create_job("critique-job", "Candy Mystery", cdir)
    sc = VideoScript(
        topic="Candy Mystery",
        title_candidates=["Candy Mystery"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="Wait—why did that mint glow bright blue?!", scene_type=SceneType.HOOK_CARD, camera="establishing_crane", action="point", mood="shocked"),
            StoryboardBeat(beat_id="b2", narration="Because one bite erases your last embarrassing hour!", scene_type=SceneType.TIMELINE_CARD, camera="close_up", action="sweat", mood="worried"),
            StoryboardBeat(beat_id="b3", narration="Turns out the chef ate the whole jar himself.", scene_type=SceneType.OUTRO_LOOP, camera="dramatic_zoom", action="facepalm", mood="embarrassed"),
        ],
    )
    (cdir / "script.json").write_text(sc.model_dump_json(indent=2), encoding="utf-8")
    crit = client.post("/api/jobs/critique-job/critique", json={"use_llm": False, "auto_fix": False})
    assert crit.status_code == 200
    rep = crit.json()["audience_report"]
    assert 0 <= rep["overall_score"] <= 100
    assert "hook_score" in rep and "animation_score" in rep
    assert (cdir / "audience_report.json").exists()


def test_live_trend_scout_mines_trends_reddit_and_wikipedia_without_duplicates(tmp_path: Path, respx_mock) -> None:
    import json
    import httpx
    from datetime import datetime, timezone
    from creatoros.intel import ChannelIntelligence

    settings = Settings(
        db_path=tmp_path / "trends.db",
        cache_dir=tmp_path / ".cache",
        output_dir=tmp_path / "out",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
    )

    rss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?><rss><channel>'
        '<item><title>Subterranean Lava Lake Discovered</title></item>'
        '<item><title>Deep Sea Glow Squid Swarms</title></item>'
        '</channel></rss>'
    )
    respx_mock.get("https://trends.google.com/trending/rss?geo=IN").mock(
        return_value=httpx.Response(200, text=rss_xml)
    )
    respx_mock.get("https://www.reddit.com/r/todayilearned/top.json?t=day&limit=6").mock(
        return_value=httpx.Response(
            200,
            json={"data": {"children": [{"data": {"title": "TIL that wombats produce cube shaped poop", "ups": 4200, "over_18": False, "stickied": False}}]}},
        )
    )
    respx_mock.get("https://www.reddit.com/r/Weird/top.json?t=day&limit=6").mock(
        return_value=httpx.Response(
            200,
            json={"data": {"children": [{"data": {"title": "Strange glowing ring appeared above desert road", "ups": 1900, "over_18": False, "stickied": False}}]}},
        )
    )
    now_d = datetime.now(timezone.utc)
    respx_mock.get(f"https://en.wikipedia.org/api/rest_v1/feed/featured/{now_d:%Y/%m/%d}").mock(
        return_value=httpx.Response(
            200,
            json={"mostread": {"articles": [{"normalizedtitle": "Great Molasses Flood", "description": "1919 Boston disaster"}]}},
        )
    )

    intel = ChannelIntelligence(settings)
    ideas = intel.discover_live_trends(
        niche="What-If & Weird History",
        language="hi",
        max_topics=5,
        exclude_topics={"Subterranean Lava Lake Discovered"},
    )
    topics = [i.topic for i in ideas]
    assert "Subterranean Lava Lake Discovered" not in topics
    assert any("Glow Squid" in t or "wombats" in t or "Molasses" in t for t in topics)
    assert len(IntelStore(settings.db_path).list_topics()) == len(ideas)


