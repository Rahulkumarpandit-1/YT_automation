"""Tests for scene frame viewer, targeted prompt scene edits, brightness/sitting fixes, and YouTube Studio metadata APIs."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from creatoros.config import Settings
from creatoros.db import JobStore
from creatoros.models import AlignedBeat, AspectRatio, JobStatus, SceneType, StoryboardBeat, VideoScript
from creatoros.ricks_v11_architect import build_deterministic_set_js, classify_v11_place, map_v11_pose_and_prop
from creatoros.ricks_v11_renderer import RicksV11Renderer
from creatoros.web import create_app
from creatoros.youtube_publisher import YouTubePublisher


def _make_sample_job(tmp_path: Path) -> tuple[Settings, str]:
    cfg = Settings(
        workspace_dir=tmp_path,
        db_path=tmp_path / "creatoros.db",
        cache_dir=tmp_path / ".cache",
        output_dir=tmp_path / "output",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
    )
    job_id = "time-flies-test"
    work_dir = cfg.output_dir / job_id
    vis_dir = work_dir / "visuals"
    vis_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "final_video.mp4").write_bytes(b"fake-mp4")
    (work_dir / "thumbnail.png").write_bytes(b"fake-png")
    (work_dir / "job_meta.json").write_text(json.dumps({"language": "en", "voice": "Puck", "visual_style": "ricks_v11"}), encoding="utf-8")

    script = VideoScript(
        topic="Why does time fly when you're having fun?",
        title_candidates=["Why Time Flies When Gaming!", "3 Hours Disappeared in 5 Minutes"],
        description="Ever wondered why time races during games and crawls while waiting?",
        hook_summary="One 5-minute game steals 3 hours.",
        hashtags=["#shorts", "#animation", "#gaming"],
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="A boy sits down to play a video game at 4 PM.", scene_type=SceneType.HOOK_CARD, action="sit", story_objects=["gaming_rig", "wall_clock"], setting="gaming_bedroom", biome="gaming_bedroom"),
            StoryboardBeat(beat_id="beat_2", narration="Suddenly he enters a colorful sunset sky outside.", scene_type=SceneType.TIMELINE_CARD, action="walk", story_objects=["sunset_sky", "clouds"], setting="town_street", biome="town_street"),
            StoryboardBeat(beat_id="beat_3", narration="He looks at the clock in shock as three hours vanish.", scene_type=SceneType.OUTRO_LOOP, action="panic", story_objects=["wall_clock"], setting="gaming_bedroom", biome="gaming_bedroom"),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path=str(work_dir / "narration.wav"), subtitle_text=script.beats[0].narration),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path=str(work_dir / "narration.wav"), subtitle_text=script.beats[1].narration),
        AlignedBeat(beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path=str(work_dir / "narration.wav"), subtitle_text=script.beats[2].narration),
    ]
    (work_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
    (work_dir / "aligned_beats.json").write_text(json.dumps([a.model_dump() for a in aligned], indent=2), encoding="utf-8")
    (vis_dir / "beat_1_strip.jpg").write_bytes(b"jpg-strip-1")

    store = JobStore(cfg.db_path)
    store.create_job(job_id, script.topic, work_dir, aspect_ratio=AspectRatio.SHORTS)
    store.update_status(job_id, JobStatus.QA_PASSED, output_video_path=str(work_dir / "final_video.mp4"))
    return cfg, job_id


def test_sitting_laptop_and_sunrise_sunset_classification() -> None:
    p0, _, _, _ = map_v11_pose_and_prop("talk", "The character sits down and starts coding on his laptop", ["laptop", "desk"])
    assert p0 == "sit_chair"
    p_game, _, _, _ = map_v11_pose_and_prop("talk", "He is playing a video game with a controller", [])
    assert p_game == "sit_chair"

    sun_place = classify_v11_place(
        StoryboardBeat(beat_id="b1", narration="At sunrise over the town street, golden clouds fill the open sky", scene_type=SceneType.HOOK_CARD),
        "Sunrise in town",
    )
    assert sun_place["light"] == "sunrise"
    assert sun_place["sky_kind"] == "sunrise"

    set_js = build_deterministic_set_js(
        "gaming_day",
        {"kind": "gaming_bedroom", "light": "interior", "sky_kind": "clear-day", "biome": "gaming_bedroom"},
        VideoScript(topic="Time flies gaming", title_candidates=["Why Time Flies Fast?"], description="d", hook_summary="h", beats=[
            StoryboardBeat(beat_id="beat_1", narration="Boy plays video game with two clocks behind him", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="beat_2", narration="Hours fly away fast while gaming", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="beat_3", narration="He stares at the clock in shock", scene_type=SceneType.OUTRO_LOOP),
        ]),
        [StoryboardBeat(beat_id="beat_1", narration="Boy plays video game with two clocks behind him", scene_type=SceneType.HOOK_CARD)],
    )
    assert "gaming_bedroom" in set_js
    assert "sculpt.wallClock" in set_js


def test_youtube_studio_metadata_endpoints_and_upload_override(tmp_path: Path) -> None:
    cfg, job_id = _make_sample_job(tmp_path)
    app = create_app(cfg)
    client = TestClient(app)

    r_get = client.get(f"/api/jobs/{job_id}/youtube-metadata")
    assert r_get.status_code == 200
    data = r_get.json()
    assert data["title"] == "Why Time Flies When Gaming!"
    assert "category_options" in data and len(data["category_options"]) >= 5

    r_put = client.put(
        f"/api/jobs/{job_id}/youtube-metadata",
        json={
            "title": "Edited Custom Shorts Title",
            "description": "Custom edited YouTube description #shorts",
            "tags": ["time", "gaming", "psychology"],
            "category_id": "23",
            "made_for_kids": False,
            "default_audio_language": "en",
        },
    )
    assert r_put.status_code == 200
    assert r_put.json()["saved"] is True

    # Verify YouTubePublisher honors the saved YouTube Studio metadata overrides
    mock_yt = MagicMock()
    mock_req = MagicMock()
    mock_req.next_chunk.return_value = (None, {"id": "yt_123", "status": {"privacyStatus": "unlisted"}})
    mock_yt.videos.return_value.insert.return_value = mock_req
    mock_yt.videos.return_value.list.return_value.execute.return_value = {"items": [{"processingDetails": {"processingStatus": "succeeded"}}]}

    pub = YouTubePublisher(cfg, youtube_service=mock_yt)
    rec = pub.upload_job(job_id, allow_unpassed_qa=True)
    assert rec.title == "Edited Custom Shorts Title"
    insert_kwargs = mock_yt.videos.return_value.insert.call_args.kwargs
    assert insert_kwargs["body"]["snippet"]["title"] == "Edited Custom Shorts Title"
    assert insert_kwargs["body"]["snippet"]["categoryId"] == "23"
    assert "psychology" in insert_kwargs["body"]["snippet"]["tags"]


def test_frames_viewer_and_targeted_scene_edit(tmp_path: Path, monkeypatch) -> None:
    cfg, job_id = _make_sample_job(tmp_path)
    app = create_app(cfg)
    client = TestClient(app)

    r_frames = client.get(f"/api/jobs/{job_id}/frames")
    assert r_frames.status_code == 200
    scenes = r_frames.json()["scenes"]
    assert len(scenes) == 3
    assert scenes[0]["strip_url"] == f"/api/jobs/{job_id}/frame-image?file=beat_1_strip.jpg"

    r_img = client.get(f"/api/jobs/{job_id}/frame-image?file=beat_1_strip.jpg")
    assert r_img.status_code == 200
    assert r_img.content == b"jpg-strip-1"

    # Prevent real subprocess/chromium in unit test while verifying targeted scene patching logic
    monkeypatch.setattr(RicksV11Renderer, "run_plan_gates", lambda self, ep_dir: {"passed": True, "fails": 0})
    monkeypatch.setattr(RicksV11Renderer, "run_frame_checks", lambda self, ep_dir: {"summary": {"fail": 0, "warn": 0, "pass": 5}, "rows": []})

    ep_dir = tmp_path / "kit" / "episodes" / f"{job_id}"
    ep_dir.mkdir(parents=True, exist_ok=True)
    (ep_dir / "film.json").write_text(
        json.dumps({
            "fps": 30,
            "places": {"gaming_bedroom": {"set": "gaming_bedroom", "light": "interior", "sky_kind": "clear-day"}},
            "takes": [{"id": "t1", "place": "gaming_bedroom", "stations": [{"at": 0}]}],
            "acts": [{"who": "actor_0", "at": 0, "pos": [0.0, 1.2, 0.0], "pose": "stand", "visible": False}],
        }),
        encoding="utf-8",
    )
    (ep_dir / "sets").mkdir(exist_ok=True)
    (ep_dir / "sets" / "gaming_bedroom.js").write_text("export function build(){return {anchors:{center:[0,0,0]}, update:()=>{}};}", encoding="utf-8")

    # Test apply_scene_prompt_edit directly against our isolated kit_dir
    script = VideoScript.model_validate_json((cfg.output_dir / job_id / "script.json").read_text(encoding="utf-8"))
    aligned = [AlignedBeat.model_validate(x) for x in json.loads((cfg.output_dir / job_id / "aligned_beats.json").read_text(encoding="utf-8"))]
    rend = RicksV11Renderer(kit_dir=tmp_path / "kit", settings=cfg)
    patched = rend.apply_scene_prompt_edit(
        ep_dir,
        script,
        aligned,
        "beat_1",
        "Person is collapsing behind object, bring front, make him sit with laptop and brighten lighting",
    )
    assert patched["beat_id"] == "beat_1"
    updated_film = json.loads((ep_dir / "film.json").read_text(encoding="utf-8"))
    act0 = updated_film["acts"][0]
    assert act0["visible"] is True
    assert act0["pos"][1] < 1.0  # pulled forward in front of object
    assert act0["pose"] == "sit_chair"
    assert updated_film["places"]["gaming_bedroom"]["light_over"]["si"] >= 2.8


def test_seated_chair_forward_clearance_and_story_expression_sync(tmp_path: Path, monkeypatch) -> None:
    import creatoros.ricks_v11_architect as arch

    script = VideoScript(
        topic="Why Does Time Fly When You're Having Fun?",
        title_candidates=["Why Time Flies Fast?"],
        description="d",
        hook_summary="h",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Played a game for 5 minutes and 3 HOURS vanished?!", scene_type=SceneType.HOOK_CARD, setting="apartment_room", biome="gaming_bedroom", action="sit", mood="shocked", story_objects=["chair", "gaming_rig"]),
            StoryboardBeat(beat_id="beat_2", narration="Waiting at a sunset bus stop feels like five long years!", scene_type=SceneType.TIMELINE_CARD, setting="town_street", biome="town_street", action="wait", mood="deadpan", story_objects=["bench", "bus_stop"]),
            StoryboardBeat(beat_id="beat_3", narration="Inside a colorful video game world full of coins and rewards!", scene_type=SceneType.TIMELINE_CARD, setting="city_avenue", biome="game_world", action="cheer", mood="happy", story_objects=["gold_coin"]),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", duration_sec=3.0, start_sec=0.0, end_sec=3.0, subtitle_text="Played 5m"),
        AlignedBeat(beat_id="beat_2", audio_path="b.wav", duration_sec=4.0, start_sec=3.0, end_sec=7.0, subtitle_text="Bus stop wait"),
        AlignedBeat(beat_id="beat_3", audio_path="c.wav", duration_sec=4.0, start_sec=7.0, end_sec=11.0, subtitle_text="Game world"),
    ]
    fake_bp = {
        "actors": [{"who": "actor_0", "name": "Gamer Boy", "puppet": "gamer", "height": 1.64}],
        "places": {
            "gaming_bedroom": {"biome": "gaming_bedroom", "light": "interior", "sky_kind": "clear-day", "props": [{"name": "chair", "pos": [0.0, 1.25, 0.0], "desc": "gaming chair"}]},
            "bus_stop": {"biome": "town_street", "light": "golden", "sky_kind": "golden-sunset", "props": [{"name": "bench", "pos": [0.5, 1.8, 0.0], "desc": "bus stop bench"}]},
            "game_world": {"biome": "game_world", "light": "day", "sky_kind": "clear-day", "props": [{"name": "gold_coin", "pos": [0.5, 1.8, 0.0], "desc": "floating coins"}]},
        },
        "shots": [
            {"place": "gaming_bedroom", "t_start": 0.0, "t_end": 3.0, "framing": "W", "subject": "actor_0", "cam_start": {}, "cam_end": {}, "acts": [{"who": "actor_0", "at_s": 0.0, "pose": "hands_hips", "face": "k:angry", "pos": [0.0, 1.15, 0.0]}]},
            {"place": "bus_stop", "t_start": 3.0, "t_end": 7.0, "framing": "W", "subject": "actor_0", "cam_start": {}, "cam_end": {}, "acts": [{"who": "actor_0", "at_s": 3.2, "pose": "sit_chair", "face": "k:angry", "pos": [-0.3, 0.7, 0.0]}]},
            {"place": "game_world", "t_start": 7.0, "t_end": 11.0, "framing": "W", "subject": "actor_0", "cam_start": {}, "cam_end": {}, "acts": [{"who": "actor_0", "at_s": 7.2, "pose": "sit_chair", "face": "k:sad", "pos": [0.0, 0.6, 0.0]}]},
        ],
    }
    monkeypatch.setattr(arch, "_author_v11_episode_blueprint", lambda *a, **k: fake_bp)
    monkeypatch.setattr(arch, "generate_v11_set_js", lambda *a, **k: "export function build(){return {anchors:{},update:()=>{}};}")
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "db.sqlite", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out", GEMINI_API_KEY="k")
    film, _, _ = arch.build_v11_film_package(script, aligned, settings=cfg)
    acts = film["acts"]
    # Smart outfit change: cast:gamer at home -> actor_0_street casual outfit at bus_stop, commuters only in public bus_stop!
    assert "actor_0_street" in film["cast"]
    assert film["cast"]["actor_0"]["puppet"] == "cast:gamer"
    assert film["cast"]["actor_0_street"]["puppet"] != "cast:gamer"
    # Beat 1: sitting in front of chair backrest (y <= 0.80), pose=sit_chair, no angry teeth-clenching!
    hero_b1 = next(a for a in acts if a["who"] == "actor_0" and a.get("visible", True))
    assert hero_b1["pose"] == "sit_chair"
    assert hero_b1["pos"][1] <= 0.80
    assert hero_b1["face"] != "k:angry"
    # Beat 2 (waiting at bus stop): casual street outfit visible + commuter bystander present, bored/sad, NEVER angry!
    hero_bus = next(a for a in acts if a["who"] == "actor_0_street" and a.get("visible", True))
    assert hero_bus["face"] == "k:sad"
    assert any(a["who"].startswith("extra_") and a.get("visible", True) for a in acts)
    # Beat 3 (game world): switches back to gamer outfit cheering & happy smiling face!
    hero_gw = [a for a in acts if a["who"] == "actor_0" and a.get("visible", True)][-1]
    assert hero_gw["pose"] == "cheer"
    assert hero_gw["face"] == "k:happy"


def test_expired_youtube_token_clears_invalid_grant(tmp_path: Path, monkeypatch) -> None:
    import sys
    import types
    import pytest
    from creatoros.youtube_publisher import load_youtube_credentials, oauth_status

    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "db.sqlite", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    cfg.youtube_token_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.youtube_token_file.write_text('{"token":"dead"}', encoding="utf-8")

    class _DeadCreds:
        valid = False
        expired = True
        refresh_token = "revoked"

        def refresh(self, req) -> None:  # noqa: ANN001
            raise RuntimeError("invalid_grant: Token has been expired or revoked.")

    fake_creds_mod = types.SimpleNamespace(Credentials=types.SimpleNamespace(from_authorized_user_file=lambda *a, **k: _DeadCreds()))
    fake_req_mod = types.SimpleNamespace(Request=lambda: None)
    monkeypatch.setitem(sys.modules, "google.oauth2.credentials", fake_creds_mod)
    monkeypatch.setitem(sys.modules, "google.auth.transport.requests", fake_req_mod)

    with pytest.raises(RuntimeError, match="expired or was revoked"):
        load_youtube_credentials(cfg, interactive=False)
    assert oauth_status(cfg)["token_present"] is False


def test_clean_cast_no_random_magnifier_and_hud_events(tmp_path: Path, monkeypatch) -> None:
    import creatoros.ricks_v11_architect as arch

    puppet, _ = arch.resolve_v11_puppet("Market Woman", "woman shopping at supermarket", "", "", "Market shopping habit")
    assert puppet != "cast:soccermom"

    script = VideoScript(
        topic="How your brain controls your time and shopping!",
        title_candidates=["Brain Controls Your Time"],
        description="d",
        hook_summary="h",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Two clocks run at totally different speeds!", scene_type=SceneType.HOOK_CARD, action="point", story_objects=["clock"]),
            StoryboardBeat(beat_id="beat_2", narration="She pushes the cart past fresh fruit stalls.", scene_type=SceneType.TIMELINE_CARD, action="walk", story_objects=["shopping_cart"]),
            StoryboardBeat(beat_id="beat_3", narration="Next time before shopping, control your brain first!", scene_type=SceneType.OUTRO_LOOP, action="talk", story_objects=["brain"]),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", duration_sec=3.0, start_sec=0.0, end_sec=3.0, subtitle_text="Two clocks"),
        AlignedBeat(beat_id="beat_2", audio_path="b.wav", duration_sec=3.0, start_sec=3.0, end_sec=6.0, subtitle_text="Cart stall"),
        AlignedBeat(beat_id="beat_3", audio_path="c.wav", duration_sec=3.5, start_sec=6.0, end_sec=9.5, subtitle_text="Control brain"),
    ]
    fake_bp = {
        "actors": [{"who": "actor_0", "name": "Shopper", "puppet": "gamer", "height": 1.72}, {"who": "extra_0", "name": "Woman", "puppet": "soccermom", "height": 1.68}],
        "places": {"market_square": {"biome": "town_street", "light": "day", "sky_kind": "clear-day", "props": []}},
        "shots": [
            {"place": "market_square", "t_start": 0.0, "t_end": 3.0, "framing": "W", "subject": "actor_0", "cam_start": {}, "cam_end": {}, "acts": [{"who": "actor_0", "at_s": 0.0, "pose": "point_out", "face": "k:open", "pos": [0.0, 0.7, 0.0]}]},
        ],
    }
    monkeypatch.setattr(arch, "_author_v11_episode_blueprint", lambda *a, **k: fake_bp)
    monkeypatch.setattr(arch, "generate_v11_set_js", lambda *a, **k: "export function build(){return {anchors:{},update:()=>{}};}")
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "db.sqlite", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out", GEMINI_API_KEY="k")
    film, _, _ = arch.build_v11_film_package(script, aligned, settings=cfg)
    assert all(not str(c.get("puppet") or "").endswith("soccermom") for c in film["cast"].values())
    assert all(a.get("pose") != "m:inspect/A+props" for a in film["acts"])
    hud_kinds = {h["kind"] for h in film.get("hud_events", [])}
    assert "clock_compare" in hud_kinds
    assert "meter" in hud_kinds


def test_frames_nonzero_timestamps_autofix_and_preview_endpoints(tmp_path: Path, monkeypatch) -> None:
    cfg, job_id = _make_sample_job(tmp_path)
    # Remove beat_3 from aligned_beats.json to verify no '0s - 0s' regression on unaligned/edited beats!
    aligned_p = cfg.output_dir / job_id / "aligned_beats.json"
    aligned_raw = json.loads(aligned_p.read_text(encoding="utf-8"))
    aligned_p.write_text(json.dumps(aligned_raw[:2]), encoding="utf-8")
    (cfg.output_dir / job_id / "frame_audit.json").write_text(
        json.dumps({"overall_score": 68, "passed": False, "per_beat": [{"beat_id": "beat_2", "status": "WARN", "issue": "character is not pointing and controlling the brain missing; MOM badge"}]}),
        encoding="utf-8",
    )
    ep_dir = cfg.workspace_dir / "ricksclips-v11-kit" / "episodes" / job_id
    # Isolate kit_dir on settings by pointing RicksV11Renderer init cleanly
    monkeypatch.setattr(RicksV11Renderer, "run_plan_gates", lambda self, ed: {"passed": True, "fails": 0})
    monkeypatch.setattr(RicksV11Renderer, "run_frame_checks", lambda self, ed: {"summary": {"fail": 0, "warn": 0, "pass": 4}, "rows": []})
    monkeypatch.setattr(RicksV11Renderer, "render_keyframes_preview", lambda self, *a, **k: {"motion_strips": ["beat_1", "beat_2"], "gates": {"passed": True}})
    real_init = RicksV11Renderer.__init__

    def _patched_init(self, kit_dir=None, settings=None):  # noqa: ANN001
        real_init(self, kit_dir=tmp_path / "kit", settings=settings)

    monkeypatch.setattr(RicksV11Renderer, "__init__", _patched_init)
    iso_ep = tmp_path / "kit" / "episodes" / job_id
    (iso_ep / "sets").mkdir(parents=True, exist_ok=True)
    (iso_ep / "film.json").write_text(
        json.dumps({
            "fps": 30,
            "cast": {"extra_0": {"puppet": "cast:soccermom", "height": 1.68}},
            "places": {"town_street": {"set": "town_street", "light": "day", "sky_kind": "clear-day"}},
            "takes": [{"id": "t1", "place": "town_street", "stations": [{"at": 0}]}],
            "acts": [{"who": "actor_0", "at": {"s": 3.2}, "pos": [0.0, 0.8, 0.0], "pose": "m:inspect/A+props", "visible": True}],
        }),
        encoding="utf-8",
    )
    (iso_ep / "sets" / "town_street.js").write_text("export function build(){return {anchors:{},update:()=>{}};}", encoding="utf-8")

    app = create_app(cfg)
    client = TestClient(app)

    r_frames = client.get(f"/api/jobs/{job_id}/frames")
    assert r_frames.status_code == 200
    s3 = r_frames.json()["scenes"][2]
    assert s3["end_sec"] > s3["start_sec"]

    r_prev = client.post(f"/api/jobs/{job_id}/preview-storyboard")
    assert r_prev.status_code == 200
    assert r_prev.json()["previewed"] == 2

    r_fix = client.post(f"/api/jobs/{job_id}/auto-fix-scenes?rerender=false")
    assert r_fix.status_code == 200
    assert r_fix.json()["flagged_count"] == 1
    fixed_film = json.loads((iso_ep / "film.json").read_text(encoding="utf-8"))
    assert fixed_film["cast"]["extra_0"]["puppet"] == "form:lady"
    assert fixed_film["acts"][0]["pose"] == "point_out"
    assert any(h["kind"] == "meter" for h in fixed_film.get("hud_events", []))


def test_dynamic_environments_mall_airport_and_critique_repair(tmp_path: Path) -> None:
    from creatoros.pipeline import _apply_visual_critique_fixes
    from creatoros.qa import evaluate_rendered_keyframes

    mall_p = classify_v11_place(
        StoryboardBeat(beat_id="b1", narration="He pushes a cart inside the shopping mall past an escalator.", scene_type=SceneType.HOOK_CARD),
        "Shopping Mall Trick",
    )
    assert mall_p["biome"] == "shopping_mall" and mall_p["light"] == "interior"

    air_p = classify_v11_place(
        StoryboardBeat(beat_id="b2", narration="At the airport terminal, his luggage rolls toward the airplane.", scene_type=SceneType.TIMELINE_CARD),
        "Airport Mystery",
    )
    assert air_p["biome"] == "airport_terminal" and air_p["light"] == "interior"

    mus_p = classify_v11_place(
        StoryboardBeat(beat_id="b3", narration="He enters the quiet science museum hall.", scene_type=SceneType.OUTRO_LOOP, setting="science_museum"),
        "Museum Night",
    )
    assert mus_p["biome"] == "museum" and mus_p["light"] == "interior"

    mall_js = build_deterministic_set_js(
        "mall_hall",
        mall_p,
        VideoScript(topic="Mall", title_candidates=["Mall Shopping Trick"], description="d", hook_summary="h", beats=[
            StoryboardBeat(beat_id="beat_1", narration="Pushing shopping cart in shopping mall", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="beat_2", narration="Escalator rises cleanly", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="beat_3", narration="Payoff at mall exit", scene_type=SceneType.OUTRO_LOOP),
        ]),
        [StoryboardBeat(beat_id="beat_1", narration="Pushing shopping cart in shopping mall", scene_type=SceneType.HOOK_CARD)],
    )
    assert '"shopping_mall"' in mall_js

    # Test deterministic mismatch catch + _apply_visual_critique_fixes upgrading wrong setting & physics_fix
    bad_script = VideoScript(
        topic="Airport Mall Dash",
        title_candidates=["Airport Mall Dash Story"],
        description="d",
        hook_summary="h",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Walking past shops in the shopping mall with a cart", scene_type=SceneType.HOOK_CARD, setting="town_street", action="talk"),
            StoryboardBeat(beat_id="beat_2", narration="At the airport boarding gate looking at the airplane", scene_type=SceneType.TIMELINE_CARD, setting="town_street", action="talk"),
            StoryboardBeat(beat_id="beat_3", narration="Sitting down with his laptop at the gate desk", scene_type=SceneType.OUTRO_LOOP, setting="airport_terminal", action="talk"),
        ],
    )
    (tmp_path / "beat_1_keyframe.jpg").write_bytes(b"img")
    (tmp_path / "beat_2_keyframe.jpg").write_bytes(b"img")
    (tmp_path / "beat_3_keyframe.jpg").write_bytes(b"img")
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "db.sqlite", cache_dir=tmp_path / ".c", GEMINI_API_KEY="")
    crit = evaluate_rendered_keyframes(bad_script, tmp_path, settings=cfg, use_vision=False)
    bids_flagged = {f["beat_id"]: f for f in crit["flagged_beats"]}
    assert bids_flagged["beat_1"]["recommended_setting"] == "shopping_mall"
    assert bids_flagged["beat_2"]["recommended_setting"] == "airport_terminal"

    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", duration_sec=3.0, start_sec=0.0, end_sec=3.0, subtitle_text="1"),
        AlignedBeat(beat_id="beat_2", audio_path="b.wav", duration_sec=3.0, start_sec=3.0, end_sec=6.0, subtitle_text="2"),
        AlignedBeat(beat_id="beat_3", audio_path="c.wav", duration_sec=3.0, start_sec=6.0, end_sec=9.0, subtitle_text="3"),
    ]
    crit["flagged_beats"].append({"beat_id": "beat_3", "issue": "standing instead of sitting", "physics_fix": "make actor sit on chair with laptop"})
    repaired = _apply_visual_critique_fixes(bad_script, aligned, crit, settings=cfg, score_threshold=99, max_beats=4)
    assert len(repaired) == 3
    assert bad_script.beats[0].biome == "shopping_mall"
    assert bad_script.beats[1].biome == "airport_terminal"
    assert bad_script.beats[2].action == "sit"


def test_viral_topic_filter_and_script_logic_doctor(tmp_path: Path, monkeypatch) -> None:
    from creatoros.intel import _is_non_story_noise
    from creatoros.llm import (
        LLMRouter,
        audit_script_logic_with_llm,
        evaluate_script_logic,
        is_coherent_topic_premise,
    )

    # 1. Surreal nonsense & sports/noise filters
    assert is_coherent_topic_premise("Why a smart alien fridge ordering pizza online got arrested")[0] is False
    assert is_coherent_topic_premise("Magic coin")[0] is False
    assert is_coherent_topic_premise("Why airplane windows have a tiny pin-sized hole so cabins don't tear apart")[0] is True
    assert _is_non_story_noise("IND vs AUS Live Score Highlights") is True
    assert _is_non_story_noise("kenan thompson") is True
    assert _is_non_story_noise("Olivia Wilde (American actress)") is True
    assert _is_non_story_noise("Why airplane windows have a tiny hole that saves lives") is False

    # 2. Deterministic logic gate catches slow intro, clichés, and mismatched police setting
    flawed_payload = {
        "topic": "Decoy pricing trick in shopping malls",
        "title_candidates": ["Mall Pricing Trick"],
        "beats": [
            {"beat_id": "beat_1", "narration": "Once upon a time a boy went shopping and spent too much money.", "setting": "police_precinct", "story_objects": ["shopping_cart"]},
            {"beat_id": "beat_2", "narration": "You see he never knew why the medium drink cost nearly as much as large.", "setting": "shopping_mall", "story_objects": ["cup"]},
            {"beat_id": "beat_3", "narration": "Comment below if this tricked you too!", "setting": "shopping_mall", "story_objects": ["cup"]},
        ],
    }
    rep = evaluate_script_logic(flawed_payload)
    assert rep["passed"] is False
    assert rep["hook_issues"]
    assert rep["cliche_hits"]
    assert any("police_precinct" in c for c in rep["continuity_issues"])

    # 3. Logic Doctor LLM pass upgrades the flawed draft cleanly
    fixed_payload = {
        "topic": "Decoy pricing trick in shopping malls",
        "title_candidates": ["Why Medium Popcorn Costs Almost As Much As Large"],
        "beats": [
            {"beat_id": "beat_1", "narration": "Medium popcorn costs $6.50 right next to large at $7.00—on purpose!", "setting": "shopping_mall", "story_objects": ["shopping_cart"]},
            {"beat_id": "beat_2", "narration": "Nobody actually wants the medium cup because it feels like a bad deal.", "setting": "shopping_mall", "story_objects": ["popcorn_cup"]},
            {"beat_id": "beat_3", "narration": "The medium cup only exists as a decoy to push shoppers straight into buying large!", "setting": "shopping_mall", "story_objects": ["popcorn_cup"]},
        ],
    }
    monkeypatch.setattr(LLMRouter, "complete_json", lambda self, sys, usr: (fixed_payload, "gemini"))
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "db.sqlite", cache_dir=tmp_path / ".c", GEMINI_API_KEY="k")
    repaired, post_rep, upgraded = audit_script_logic_with_llm(flawed_payload, cfg, language="en", genre="mystery")
    assert upgraded is True
    assert post_rep["passed"] is True and post_rep["score"] >= 88
    assert repaired["beats"][0]["setting"] == "shopping_mall"

    # 4. Real-world explainer questions route to factual true_story, while flat Beat-1 / Hinglish transliteration fillers fail logic audit
    from creatoros.llm import classify_story_mode

    assert classify_story_mode("Jab city ki power grid 3 sec ke liye blackout ho, traffic lights kaise react karte?", "auto") == "true_story"
    assert classify_story_mode("Why do airplane windows have a tiny pinhole so cabins survive?", "auto") == "true_story"
    assert classify_story_mode("What if traffic lights stayed green forever?", "auto") == "whatif"

    weak_hi = {
        "topic": "Power grid blackout",
        "beats": [
            {"beat_id": "beat_1", "narration": "तीन सेकंड का ब्लैकआउट, फिर हर सिग्नल लाल हो गया।", "setting": "town_street"},
            {"beat_id": "beat_2", "narration": "बट सड्डनली लाइट बदल गई और गाड़ी रुक गई।", "setting": "town_street"},
            {"beat_id": "beat_3", "narration": "टर्न्स आउट सब सुरक्षित बच गए।", "setting": "town_street"},
        ],
    }
    hi_rep = evaluate_script_logic(weak_hi, language="hinglish")
    assert hi_rep["passed"] is False
    assert hi_rep["hook_issues"]
    assert hi_rep["cliche_hits"]
