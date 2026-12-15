"""Unit and integration smoke tests for RicksClips V1.1 (`threejs_film` + `look3d` + `film_plan.py`) bridge."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from creatoros.config import Settings
from creatoros.models import (
    AlignedBeat,
    CharacterSpec,
    SceneType,
    SFXType,
    StoryboardBeat,
    VideoScript,
    WordTimestamp,
)
from creatoros.ricks_v11_architect import (
    build_v11_film_package,
    choose_v11_story_face,
    classify_v11_place,
    map_v11_face,
    map_v11_pose_and_prop,
    resolve_v11_puppet,
)
from creatoros.ricks_v11_renderer import RicksV11Renderer


def _sample_v11_script() -> tuple[VideoScript, list[AlignedBeat]]:
    cast = [
        CharacterSpec(char_id="hero", name="Aarav Farmer", role="villager", hat="none", shirt_style="casual"),
        CharacterSpec(char_id="skeptic", name="Ramesh Boss", role="merchant", hat="none", shirt_style="suit"),
    ]
    b1 = StoryboardBeat(
        beat_id="beat_1",
        narration="Ajnabiyon ko paise dekar usne vishal ped katwaya!",
        scene_type=SceneType.HOOK_CARD,
        setting="forest_woods",
        action="chop",
        mood="smug",
        speak_mode="narrator",
        sfx=SFXType.IMPACT,
        story_objects=["giant oak tree", "coins"],
        cast=cast,
    )
    b2 = StoryboardBeat(
        beat_id="beat_2",
        narration="Ye aadmi pagal hai kya? Sab chillaye par usne ek chandi ka paudha lagaya.",
        scene_type=SceneType.TIMELINE_CARD,
        setting="forest_woods",
        action="dig",
        mood="shocked",
        speak_mode="dialogue",
        active_speaker=1,
        sfx=SFXType.POP,
        story_objects=["silver sapling", "shovel"],
        cast=cast,
    )
    b3 = StoryboardBeat(
        beat_id="beat_3",
        narration="Raat ko bhayanak toofan aaya aur bijli giri, par uski jadein zameen pakad chuki thin!",
        scene_type=SceneType.OUTRO_LOOP,
        setting="forest_woods",
        weather="storm",
        scene_palette="noir_night",
        action="celebrate",
        mood="excited",
        speak_mode="narrator",
        sfx=SFXType.IMPACT,
        story_objects=["storm", "lightning", "silver roots"],
        cast=cast[:1],
    )
    script = VideoScript(
        topic="He paid strangers to chop a giant tree and planted a silver sapling",
        title_candidates=["Paid Strangers To Chop Giant Tree"],
        description="Twist story.",
        hook_summary="Paid strangers to chop a giant tree",
        beats=[b1, b2, b3],
    )
    aligned: list[AlignedBeat] = []
    cur = 0.0
    for b in script.beats:
        toks = b.narration.split()
        words = []
        t0 = cur
        for tok in toks:
            words.append(WordTimestamp(word=tok, start=round(t0, 3), end=round(t0 + 0.3, 3)))
            t0 += 0.32
        aligned.append(
            AlignedBeat(
                beat_id=b.beat_id,
                start_sec=round(cur, 3),
                end_sec=round(t0 + 0.15, 3),
                duration_sec=round((t0 + 0.15) - cur, 3),
                subtitle_text=b.narration,
                words=words,
                audio_path="narration.wav",
            )
        )
        cur = t0 + 0.15
    return script, aligned


def test_v11_cast_face_pose_and_place_mapping() -> None:
    p1, h1 = resolve_v11_puppet("Nikola Tesla", role="scientist")
    p2, _ = resolve_v11_puppet("King Vikram", role="monarch")
    p3, _ = resolve_v11_puppet("Inspector Vijay", role="police")
    assert p1 == "cast:tesla" and h1 >= 1.75
    assert p2 == "cast:king"
    assert p3 == "cast:police_inspector"

    assert map_v11_face("shocked") == "jawdrop"
    assert map_v11_face("angry") == "rage"
    assert choose_v11_story_face("shocked", pose="m:inspect/A+props", focus="cctv_evidence") == "k:open"
    assert choose_v11_story_face("shocked", focus="payoff_resolve", is_punch=True) == "k:surprised"
    assert choose_v11_story_face("angry", is_partner=True) == "k:angry"
    pose0, pose1, prop, hand = map_v11_pose_and_prop("chop", "chop the tree with axe", ["oak"])
    assert pose0 == "kneel_hammer" and pose1 == "kneel_hammer_hit" and hand == "R"
    pose_p, _, prop_p, _ = map_v11_pose_and_prop("present", "he paid coins", ["coin"])
    assert pose_p == "hold_out" and prop_p == "coin"

    sb_storm = StoryboardBeat(
        beat_id="s1",
        narration="Raat ko bhayanak toofan aa gaya!",
        scene_type=SceneType.TIMELINE_CARD,
        setting="forest_woods",
        weather="storm",
        scene_palette="noir_night",
    )
    ps = classify_v11_place(sb_storm, "Stormy forest")
    assert ps["kind"] == "forest" and ps["light"] == "night" and ps["sky_kind"] == "night-storm"


def test_v11_prepare_project_gates_and_pbr_sets(tmp_path: Path) -> None:
    script, aligned = _sample_v11_script()
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")
    film_dict, set_modules, words_list = build_v11_film_package(script, aligned, settings=None)

    assert film_dict["kit3d"] is True
    assert film_dict["face_shadow"] is True
    assert "costume_shade" in film_dict and "post" in film_dict
    assert len(words_list) >= 15
    assert any("actor_0" in a["who"] for a in film_dict["acts"])
    assert any("extra_0" in a["who"] for a in film_dict["acts"])
    assert len(set_modules) >= 2
    for js_code in set_modules.values():
        assert "relief(" in js_code and "trees.tree(" in js_code and "sky.clouds(" in js_code

    renderer = RicksV11Renderer(settings=cfg)
    ep_dir = renderer.prepare_project(script, aligned, job_name="pytest_v11_smoke")
    try:
        gate_res = renderer.run_plan_gates(ep_dir)
        assert (ep_dir / "out" / "plan" / "camera_baked.json").exists()
        assert (ep_dir / "out" / "plan" / "performance_baked.json").exists()
        assert gate_res["total_gates"] >= 20
        vis_dir = tmp_path / "vis_v11"
        prev = renderer.render_keyframes_preview(script, aligned, vis_dir, job_name="pytest_v11_smoke", reuse_sets=True)
        assert len(prev["rendered_keyframes"]) == 3
        for bid in ("beat_1", "beat_2", "beat_3"):
            p = vis_dir / f"{bid}_keyframe.jpg"
            assert p.exists() and p.stat().st_size > 8000
    finally:
        shutil.rmtree(ep_dir, ignore_errors=True)


def test_v11_episode_blueprint_compiler_and_ricks_checker(tmp_path: Path) -> None:
    from creatoros.ricks_checker import evaluate_ricks_style
    from creatoros.ricks_v11_architect import _compile_blueprint_to_film_package, _words_from_aligned

    script, aligned = _sample_v11_script()
    words_list = _words_from_aligned(aligned)
    total_end = round(aligned[-1].end_sec + 0.35, 3)
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")

    bp = {
        "camera_idea": {"name": "Valve Stem Reveal", "why": "Track wheel + notebook clocks", "signature": "Macro glow on red valve stem"},
        "actors": [
            {"who": "actor_0", "name": "Driver", "puppet": "business", "height": 1.76},
            {"who": "actor_1", "name": "Warden", "puppet": "police", "height": 1.78},
        ],
        "places": {
            "street_day": {
                "light": "day",
                "sky_kind": "clear-day",
                "set_brief": "Sunny brick sidewalk with blue sedan & front right tire",
                "props": [
                    {"name": "front_tire", "pos": [0.35, 1.12, 0.34], "desc": "Front tire with red valve stem at 2 o'clock"},
                    {"name": "parking_sign", "pos": [-1.1, 2.1, 1.5], "desc": "2 HOUR PARKING sign", "canvas_text": "2 HOUR PARKING"},
                ],
                "animated_events": [{"t0": 0.0, "t1": 2.0, "target": "front_tire", "behavior": "wipe_chalk", "detail": "scrub chalk"}],
            },
            "street_golden": {
                "light": "golden",
                "sky_kind": "dusk-storm",
                "set_brief": "Golden afternoon curb beside sedan + spiral notebook",
                "props": [
                    {"name": "notebook_clocks", "pos": [0.0, 1.05, 1.1], "desc": "Notebook LTR 482 FRONT 2 BACK 7", "canvas_text": "LTR 482"},
                ],
                "animated_events": [],
            },
        },
        "shots": [
            {
                "place": "street_day",
                "t_start": 0.0,
                "t_end": 2.6,
                "framing": "W",
                "target_prop": "front_tire",
                "subject": "actor_0",
                "cam_start": {"pos": [-0.8, -1.6, 1.15], "aim": [0.1, 0.9, 0.78], "lens": 24, "hold": 0.45},
                "cam_end": {"pos": [-0.5, -1.3, 1.10], "aim": [0.2, 1.0, 0.65], "lens": 28, "travel": 0.6},
                "acts": [
                    {"who": "actor_0", "at_s": 0.0, "pos": [-0.32, 0.85, 0.0], "view": "34", "dir": 1, "pose": "bend_down", "face": "k:smirk", "hand_at_prop": "front_tire"},
                ],
                "fx": [{"at_s": 1.5, "kind": "glint", "target": "front_tire"}],
                "highlights": [{"at_s": 1.3, "s": 0.9, "on": "front_tire", "flare": True}],
            },
            {
                "place": "street_golden",
                "t_start": 2.6,
                "t_end": total_end,
                "framing": "O",
                "target_prop": "notebook_clocks",
                "subject": "actor_1",
                "cam_start": {"pos": [0.0, -0.25, 1.15], "aim": [0.0, 1.05, 1.1], "lens": 42, "hold": 0.45},
                "cam_end": {"pos": [0.1, -0.15, 1.15], "aim": [0.0, 1.05, 1.1], "lens": 48, "travel": 0.55},
                "acts": [
                    {"who": "actor_1", "at_s": 2.6, "pos": [-0.55, 0.9, 0.0], "view": "34", "dir": 1, "pose": "m:write/A", "face": "k:open", "say": True},
                ],
                "transition": {"at_s": 2.6, "kind": "calendar", "days": 5, "label": "FRIDAY"},
            },
        ],
    }
    res = _compile_blueprint_to_film_package(bp, script, aligned, words_list, total_end, cfg)
    assert res is not None
    film_dict, set_modules, _ = res
    assert film_dict["cast"]["actor_1"]["puppet"] == "cast:police_inspector"
    assert set(film_dict["places"].keys()) == {"street_day", "street_golden"}
    assert "hand_at" in film_dict and film_dict["hand_at"][0]["at"] == [0.35, 1.12, 0.34]
    assert film_dict["transitions"][0]["kind"] == "calendar"
    assert any("say" in a for a in film_dict["acts"])
    assert "street_day" in set_modules and "street_golden" in set_modules

    fake_ff = tmp_path / "ffmpeg.exe"
    fake_ff.write_bytes(b"")
    cfg_mock_ff = Settings(
        workspace_dir=tmp_path,
        db_path=tmp_path / "c.db",
        cache_dir=tmp_path / ".c",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        CREATOROS_FFMPEG_BIN=str(fake_ff),
        CREATOROS_FFPROBE_BIN=str(fake_ff),
    )
    fake_mp4 = tmp_path / "dummy.mp4"
    fake_mp4.write_bytes(b"0")
    out_json = tmp_path / "ricks_check.json"
    from creatoros.ricks_checker import detect_script_cliches
    bad_words = [{"w": "you", "s": 0.0, "e": 0.2}, {"w": "see", "s": 0.2, "e": 0.4}, {"w": "comment", "s": 0.5, "e": 0.8}]
    cliches = detect_script_cliches(bad_words)
    assert len(cliches) == 2
    chk = evaluate_ricks_style(fake_mp4, words_list=bad_words, settings=cfg_mock_ff, out_json_path=out_json)
    assert chk["mocked"] is True and chk["passed"] is True


def test_v11_render_video_streams_animatic_progress(tmp_path: Path, monkeypatch) -> None:
    import creatoros.ricks_v11_renderer as rmod

    script, aligned = _sample_v11_script()
    kit_dir = tmp_path / "kit"
    ep_dir = kit_dir / "episodes" / "prog_smoke"
    (ep_dir / "out" / "plan").mkdir(parents=True, exist_ok=True)
    (ep_dir / "film.json").write_text("{}", encoding="utf-8")
    (ep_dir / "out" / "plan" / "camera_baked.json").write_text("{}", encoding="utf-8")
    three_dir = kit_dir / "templates" / "threejs_film"
    three_dir.mkdir(parents=True, exist_ok=True)
    (three_dir / "render.mjs").write_text("", encoding="utf-8")

    class _FakeProc:
        def __init__(self) -> None:
            self.stdout = iter([
                "film: 100 frames at 30 fps, 1080x1920\n",
                "ANIMATIC_PROGRESS 20/100 320 ms/frame\n",
                "ANIMATIC_PROGRESS 100/100 310 ms/frame\n",
            ])

        def wait(self) -> int:
            (ep_dir / "out" / "animatic.mp4").write_bytes(b"mp4")
            return 0

    monkeypatch.setattr(rmod.subprocess, "Popen", lambda *a, **kw: _FakeProc())
    monkeypatch.setattr(rmod, "_playwright_chrome_exe", lambda: "chrome.exe")

    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")
    renderer = RicksV11Renderer(kit_dir=kit_dir, settings=cfg)
    events: list[tuple[int, int, str]] = []
    out_mp4 = tmp_path / "raw.mp4"
    res = renderer.render_video(
        script,
        aligned,
        tmp_path / "narr.wav",
        out_mp4,
        job_name="prog_smoke",
        reuse_prepared=True,
        progress_cb=lambda d, t, m: events.append((d, t, m)),
    )
    assert res == out_mp4 and out_mp4.exists()
    assert events == [
        (20, 100, "Rendering 1080x1920 V1.1 3D animation frame 20/100 (320 ms/frame)..."),
        (100, 100, "Rendering 1080x1920 V1.1 3D animation frame 100/100 (310 ms/frame)..."),
    ]


def test_v11_walking_props_and_sculpted_builders(tmp_path: Path) -> None:
    from creatoros.ricks_v11_architect import _compile_blueprint_to_film_package, _words_from_aligned

    script, aligned = _sample_v11_script()
    words_list = _words_from_aligned(aligned)
    total_end = round(aligned[-1].end_sec + 0.35, 3)
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")

    bp = {
        "actors": [{"who": "actor_0", "name": "Farmer", "puppet": "farmer", "height": 1.76}],
        "places": {
            "outback_day": {
                "light": "day",
                "sky_kind": "clear-day",
                "set_brief": "Outback farm",
                "props": [{"name": "army_truck", "pos": [2.2, 2.4, 0.0], "desc": "Army truck"}],
            }
        },
        "shots": [
            {
                "place": "outback_day",
                "t_start": 0.0,
                "t_end": 2.1,
                "framing": "W",
                "subject": "actor_0",
                "cam_start": {"pos": [-0.8, -2.0, 1.2], "aim": [-0.2, 0.9, 1.0], "lens": 24, "hold": 0.5},
                "cam_end": {"pos": [-0.3, -1.8, 1.2], "aim": [0.0, 1.0, 1.0], "lens": 24, "travel": 0.6},
                "acts": [
                    {"who": "actor_0", "at_s": 0.0, "pos": [-0.45, 0.65, 0.0], "view": "34", "dir": 1, "pose": "stand", "face": "k:smirk"},
                ],
            },
            {
                "place": "outback_day",
                "t_start": 2.1,
                "t_end": total_end,
                "framing": "M",
                "subject": "actor_0",
                "cam_start": {"pos": [-0.1, -1.8, 1.2], "aim": [0.2, 0.9, 1.1], "lens": 24, "hold": 0.5},
                "cam_end": {"pos": [0.3, -1.7, 1.2], "aim": [0.25, 0.9, 1.1], "lens": 24, "travel": 0.6},
                "acts": [
                    {"who": "actor_0", "at_s": 2.1, "pos": [-0.45, 0.65, 0.0], "view": "34", "dir": 1, "pose": "m:write/A", "prop": "notebook", "face": "k:open", "say": True},
                ],
            },
        ],
    }
    res = _compile_blueprint_to_film_package(bp, script, aligned, words_list, total_end, cfg)
    assert res is not None
    film_dict, _, _ = res
    acts = [a for a in film_dict["acts"] if a.get("visible", True)]
    assert any(a.get("walk") for a in acts), f"Expected walking transition across beats, got {acts}"
    assert any(a.get("prop") == "notebook" for a in acts), f"Expected held prop preserved on act, got {acts}"

    sculpt_src = (Path(__file__).resolve().parents[1] / "ricksclips-v11-kit" / "templates" / "threejs_film" / "sculpt3d.mjs").read_text(encoding="utf-8")
    for fn_name in ("sedan", "truck", "bird", "newsBoard", "fence", "crate"):
        assert fn_name in sculpt_src


def test_v11_prop_deconfliction_and_frame_check_healing(tmp_path: Path, monkeypatch) -> None:
    from creatoros.ricks_v11_architect import _deconflict_place_props, _prop_footprint, _push_actor_clear_of_props
    import creatoros.ricks_v11_renderer as rmod

    raw_props = [
        {"name": "army_truck", "pos": [1.0, 1.4, 0.0], "desc": "Army truck"},
        {"name": "car_sedan", "pos": [1.1, 1.5, 0.0], "desc": "Sedan"},
        {"name": "emu", "pos": [1.2, 1.4, 0.0], "desc": "Emu bird"},
        {"name": "news_board", "pos": [0.0, 0.9, 0.0], "desc": "Press board"},
    ]
    clean, pcoords, descs = _deconflict_place_props(raw_props)
    assert len(clean) == 4
    # Verify zero pairwise AABB overlap across resolved props
    names = [p["name"] for p in clean]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = pcoords[names[i]], pcoords[names[j]]
            hxa, hya = _prop_footprint(names[i], descs[names[i]])
            hxb, hyb = _prop_footprint(names[j], descs[names[j]])
            assert not (abs(a[0] - b[0]) < hxa + hxb and abs(a[1] - b[1]) < hya + hyb), (names[i], a, names[j], b)
    # Actor placed inside truck must be pushed clear
    cleared = _push_actor_clear_of_props(list(pcoords["army_truck"]), pcoords, descs)
    hxt, hyt = _prop_footprint("army_truck", descs["army_truck"])
    assert not (abs(cleared[0] - pcoords["army_truck"][0]) < hxt + 0.40 and abs(cleared[1] - pcoords["army_truck"][1]) < hyt + 0.40)

    # Frame check healing pulls colliding actors/cameras cleanly out
    ep = tmp_path / "ep"
    ep.mkdir()
    film = {
        "fps": 30,
        "acts": [{"who": "actor_0", "at": {"s": 1.0}, "pos": [-0.3, 1.2, 0.0], "visible": True}],
        "takes": [{"id": "t1", "stations": [{"at": {"s": 1.0}, "pos": [-0.5, -1.5, 1.2], "lens": 25}]}],
    }
    (ep / "film.json").write_text(json.dumps(film), encoding="utf-8")
    ren = RicksV11Renderer(kit_dir=tmp_path)
    monkeypatch.setattr(rmod.RicksV11Renderer, "run_plan_gates", lambda self, d: {"passed": True})
    heals = ren.heal_collisions_from_frame_checks(
        ep,
        {"rows": [{"status": "FAIL", "who": "actor_0", "check": "face_covered", "frame": 30}, {"status": "FAIL", "who": "actor_0", "check": "head_cut", "frame": 30}]},
    )
    assert heals >= 2
    healed = json.loads((ep / "film.json").read_text(encoding="utf-8"))
    assert healed["acts"][0]["pos"][1] < 1.2
    assert healed["takes"][0]["stations"][0]["lens"] < 25


def test_storyboard_shot_table_verbs_zones_and_camera_sweep(tmp_path: Path) -> None:
    from creatoros.llm import _sanitize_storyboard_payload
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_architect import _compile_blueprint_to_film_package, _words_from_aligned
    from creatoros.tts import build_dynamic_voice_direction

    # 1. StoryboardBeat sanitizer preserves & normalizes action_verb / biome / weather_fx
    raw_payload = {
        "topic": "Snow rescue",
        "title_candidates": ["Snow Rescue Twist"],
        "beats": [
            {
                "beat_id": "beat_1",
                "narration": "Truck stopped in snow and welding sparks flew everywhere.",
                "scene_type": SceneType.HOOK_CARD.value,
                "action_verb": "welding sparks",
                "action_target": "welding_torch",
                "biome": "snowy mountain street",
                "weather_fx": "snow",
            },
            {
                "beat_id": "beat_2",
                "narration": "He caught both falling people and landed safely on ground.",
                "scene_type": SceneType.TIMELINE_CARD.value,
                "action_verb": "intercept_and_land",
                "action_target": "falling_person",
                "biome": "town street",
                "weather_fx": "none",
            },
        ],
    }
    _sanitize_storyboard_payload(raw_payload, valid_facts=set(), valid_media=[], visual_style="ricks_v11", is_creative=True)
    assert raw_payload["beats"][0]["action_verb"] == "emit_at_tip"
    assert raw_payload["beats"][0]["biome"] == "snow_mountain"
    assert raw_payload["beats"][1]["action_verb"] == "intercept_and_land"
    assert raw_payload["beats"][1]["biome"] == "town_street"

    # 2. Voice direction enforces fast Shorts cadence outside horror
    script = VideoScript(
        topic="Snow rescue",
        title_candidates=["Snow Rescue Twist"],
        description="Dynamic test",
        hook_summary="Dynamic test",
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narration="Truck stopped in snow and welding sparks flew everywhere.",
                scene_type=SceneType.HOOK_CARD,
                action_verb="emit_at_tip",
                action_target="welding_torch",
                biome="snow_mountain",
                weather_fx="snow",
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narration="He caught both falling people and landed safely on ground.",
                scene_type=SceneType.TIMELINE_CARD,
                action_verb="intercept_and_land",
                action_target="falling_person",
                biome="town_street",
                weather_fx="none",
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narration="Everyone cheered safely on the road.",
                scene_type=SceneType.OUTRO_LOOP,
                action_verb="react",
                action_target="falling_person",
                biome="town_street",
                weather_fx="none",
            ),
        ],
    )
    cue_lively = build_dynamic_voice_direction(script, "Voice direction (LIVELY)")
    assert "175-195 WPM" in cue_lively
    cue_horror = build_dynamic_voice_direction(script, "Voice direction (HORROR / SUSPENSE)")
    assert "175-195 WPM" not in cue_horror

    # 3. Architect compiles film['verbs'], multi-zone files exist & pass assets check
    wav_dummy = str(tmp_path / "dummy.wav")
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path=wav_dummy, start_sec=0.0, end_sec=2.6, duration_sec=2.6, narration=script.beats[0].narration, words=[WordTimestamp(word="Truck", start=0.0, end=0.35), WordTimestamp(word="stopped", start=0.35, end=0.8), WordTimestamp(word="sparks", start=1.2, end=1.8)]),
        AlignedBeat(beat_id="beat_2", audio_path=wav_dummy, start_sec=2.6, end_sec=5.4, duration_sec=2.8, narration=script.beats[1].narration, words=[WordTimestamp(word="He", start=2.6, end=2.85), WordTimestamp(word="caught", start=2.85, end=3.4), WordTimestamp(word="landed", start=4.1, end=4.9)]),
        AlignedBeat(beat_id="beat_3", audio_path=wav_dummy, start_sec=5.4, end_sec=7.8, duration_sec=2.4, narration=script.beats[2].narration, words=[WordTimestamp(word="Everyone", start=5.4, end=6.0), WordTimestamp(word="cheered", start=6.0, end=6.8), WordTimestamp(word="road", start=6.8, end=7.6)]),
    ]
    words_list = _words_from_aligned(aligned)
    bp = {
        "actors": [{"who": "actor_0", "name": "Mechanic", "puppet": "mechanic", "height": 1.75}],
        "places": {"snow_town": {"biome": "snow_mountain", "weather_fx": "snow", "light": "morning", "props": [{"name": "welding_torch", "pos": [0.9, 1.5, 0.0], "desc": "Torch"}]}},
        "shots": [
            {"place": "snow_town", "t_start": 0.0, "t_end": 2.6, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [-1.2, -2.5, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "cam_end": {"pos": [1.0, -2.4, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 0.0, "pos": [-0.4, 0.7, 0.0], "pose": "stand", "face": "k:open"}]},
            {"place": "snow_town", "t_start": 2.6, "t_end": 5.4, "framing": "M", "subject": "actor_0", "cam_start": {"pos": [0.8, -2.2, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "cam_end": {"pos": [-0.9, -2.2, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 2.6, "pos": [0.2, 0.7, 0.0], "pose": "point_out", "face": "k:happy"}]},
            {"place": "snow_town", "t_start": 5.4, "t_end": 7.8, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [-0.8, -2.6, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "cam_end": {"pos": [0.9, -2.6, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 5.4, "pos": [0.0, 0.7, 0.0], "pose": "cheer", "face": "k:happy"}]},
        ],
    }
    res = _compile_blueprint_to_film_package(bp, script, aligned, words_list, 7.8, Settings())
    assert res is not None
    film_dict, _, _ = res
    assert len(film_dict.get("verbs") or []) == 3
    assert film_dict["verbs"][0]["kind"] == "emit_at_tip"
    assert film_dict["verbs"][1]["kind"] == "intercept_and_land"
    # Verify brisk lateral glide delta >= 1.25m on 2-station takes
    sts = film_dict["takes"][0]["stations"]
    assert len(sts) >= 2
    dx_glide = abs(sts[1]["pos"][0] - sts[0]["pos"][0])
    assert dx_glide >= 1.25, f"Expected brisk camera glide >= 1.25m, got {dx_glide}"
    # Verify template modules exist
    kit_three = Path(__file__).resolve().parents[1] / "ricksclips-v11-kit" / "templates" / "threejs_film"
    assert (kit_three / "verbs.mjs").exists()
    assert (kit_three / "zones3d.mjs").exists()
    assert "createVerbEngine" in (kit_three / "film.js").read_text(encoding="utf-8")


def test_repair_sets_from_critique_handles_aligned_beat_subtitle_and_filters_windows(tmp_path: Path, monkeypatch) -> None:
    from creatoros.config import Settings
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_architect import _compile_blueprint_to_film_package, _sanitize_v11_puppet
    from creatoros.ricks_v11_renderer import RicksV11Renderer

    # Truck driver should never resolve to mechanic sprite (which carries a baked-in wrench)
    assert _sanitize_v11_puppet("cast:mechanic", name="Truck Driver", topic="Coffee stop") == "cast:bepari"

    script = VideoScript(
        topic="Driver stops for hot coffee",
        title_candidates=["Coffee Stop"],
        description="Coffee stop twist",
        hook_summary="Break stopped everything!",
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narration="Driver takes a sip of coffee inside the diner.",
                scene_type=SceneType.HOOK_CARD,
                setting="diner_interior",
                emotion="calm",
                action="drink coffee",
                action_verb="hold_tool",
                action_target="coffee_mug",
                biome="diner_interior",
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narration="A loose tire rolls toward the window.",
                scene_type=SceneType.TIMELINE_CARD,
                setting="highway_outside",
                emotion="shock",
                action="tire rolls",
                action_verb="launch_and_hit",
                action_target="diner_window",
                biome="highway_road",
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narration="Driver freezes in total shock.",
                scene_type=SceneType.OUTRO_LOOP,
                setting="diner_interior",
                emotion="shock",
                action="shocked",
                action_verb="react",
                action_target="coffee_mug",
                biome="diner_interior",
            ),
        ],
    )
    wav_dummy = str(tmp_path / "dummy.wav")
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path=wav_dummy, start_sec=0.0, end_sec=3.0, duration_sec=3.0, subtitle_text="Driver takes a sip.", words=[WordTimestamp(word="Driver", start=0.0, end=0.8)]),
        AlignedBeat(beat_id="beat_2", audio_path=wav_dummy, start_sec=3.0, end_sec=6.0, duration_sec=3.0, subtitle_text="A loose tire rolls.", words=[WordTimestamp(word="Tire", start=3.0, end=3.8)]),
        AlignedBeat(beat_id="beat_3", audio_path=wav_dummy, start_sec=6.0, end_sec=8.5, duration_sec=2.5, subtitle_text="Driver freezes.", words=[WordTimestamp(word="freezes", start=6.0, end=6.8)]),
    ]
    # Static architecture like diner_window must NEVER pass through launch_and_hit
    bp = {
        "places": {
            "highway_outside": {
                "biome": "highway_road",
                "props": [{"name": "truck_tire", "pos": [2.2, 2.0, 0.0], "desc": "Tire"}],
            }
        },
        "actors": [{"who": "actor_0", "puppet": "cast:mechanic", "name": "Truck Driver", "height": 1.76}],
        "verbs": [{"kind": "launch_and_hit", "actor": "actor_0", "obj": "diner_window", "t0": 3.0, "t1": 5.5}],
        "shots": [
            {"place": "highway_outside", "t_start": 0.0, "t_end": 3.0, "framing": "M", "subject": "actor_0", "cam_start": {"pos": [0, -2.2, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "cam_end": {"pos": [1.3, -2.2, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 0.0, "pos": [-0.3, 0.7, 0.0], "pose": "m:drink/A", "face": "k:standard"}]},
            {"place": "highway_outside", "t_start": 3.0, "t_end": 6.0, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [-1.0, -2.5, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "cam_end": {"pos": [0.8, -2.5, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 3.0, "pos": [0.0, 0.7, 0.0], "pose": "m:react/backaway", "face": "omg"}]},
            {"place": "highway_outside", "t_start": 6.0, "t_end": 8.5, "framing": "M", "subject": "actor_0", "cam_start": {"pos": [0.5, -2.2, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "cam_end": {"pos": [-0.8, -2.2, 1.2], "aim": [0, 0.8, 1.1], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 6.0, "pos": [0.0, 0.7, 0.0], "pose": "m:react/backaway", "face": "omg"}]},
        ],
    }
    words_list = [{"s": 0.0, "e": 0.8, "w": "Driver"}, {"s": 3.0, "e": 3.8, "w": "Tire"}, {"s": 6.0, "e": 6.8, "w": "freezes"}]
    compiled = _compile_blueprint_to_film_package(bp, script, aligned, words_list, 8.5, Settings())
    assert compiled is not None
    film_dict, _, _ = compiled
    # Architecture target 'diner_window' must be filtered/replaced with a real movable prop, never 'diner_window'
    assert all(v.get("obj") != "diner_window" for v in (film_dict.get("verbs") or []))

    # RicksV11Renderer.repair_sets_from_critique must work cleanly with AlignedBeat (uses subtitle_text fallback)
    ep_dir = tmp_path / "episodes" / "job_1"
    (ep_dir / "sets").mkdir(parents=True)
    (ep_dir / "sets" / "diner_interior.js").write_text(
        "export function build() { return { anchors: {}, update: () => {} }; }",
        encoding="utf-8",
    )
    (ep_dir / "film.json").write_text(
        json.dumps({"places": {"diner": {"set": "diner_interior"}}, "takes": [{"place": "diner", "stations": [{"at": 0}]}]}),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "creatoros.ricks_v11_architect.generate_v11_set_js",
        lambda *a, **k: "export function build() { return { anchors: { center: [0,0,0] }, update: () => {} }; }",
    )
    renderer = RicksV11Renderer(kit_dir=tmp_path, settings=Settings())
    vis_crit = {
        "critique": "Remove highway road from inside diner room",
        "flagged_beats": [{"beat_id": "beat_1", "issue": "Highway truck rendered inside diner"}],
    }
    patched = renderer.repair_sets_from_critique(script, aligned, vis_crit, job_name="job_1")
    assert "diner_interior" in patched
    assert "center" in patched["diner_interior"]


def test_zone_regex_no_office_ice_and_aligner_preserves_spoken_words(tmp_path: Path) -> None:
    import re
    import wave
    import numpy as np
    from creatoros.aligner import AudioAligner
    from creatoros.models import SceneType, StoryboardBeat, VideoScript
    from creatoros.ricks_v11_architect import build_deterministic_set_js

    kit_three = Path(__file__).resolve().parents[1] / "ricksclips-v11-kit" / "templates" / "threejs_film"
    zones_src = (kit_three / "zones3d.mjs").read_text(encoding="utf-8")
    sculpt_src = (kit_three / "sculpt3d.mjs").read_text(encoding="utf-8")
    assert "function tire(" in sculpt_src
    # office_interior must NEVER match substring 'ice' -> 'snow_mountain'
    assert "/\\b(snow|snowy|ice|icy|winter|arctic|mountain|alpine|cold)\\b/" in zones_src
    assert zones_src.index("office_interior") < zones_src.index("snow_mountain")

    # 'snapped' must NEVER trigger 'ped' -> 'hero_stump' in deterministic set fallback
    sb_hw = StoryboardBeat(
        beat_id="beat_1",
        narration="Three bolts snapped off the semi-truck tire on the highway.",
        caption="Snap bolts",
        scene_type=SceneType.HOOK_CARD,
        setting="highway_outside",
        biome="highway_road",
    )
    sc = VideoScript(
        topic="Loose truck tire on highway",
        title_candidates=["Loose Tire"],
        description="Tire slips off highway truck",
        hook_summary="Three bolts snapped off.",
        beats=[
            sb_hw,
            StoryboardBeat(beat_id="beat_2", narration="The tire rolled down the highway lane.", scene_type=SceneType.TIMELINE_CARD, biome="highway_road"),
            StoryboardBeat(beat_id="beat_3", narration="Everyone froze in shock.", scene_type=SceneType.OUTRO_LOOP, biome="highway_road"),
        ],
    )
    js_hw = build_deterministic_set_js("highway_golden", {"kind": "highway", "light": "golden"}, sc, [sb_hw])
    assert "hero_stump" not in js_hw
    assert "sculpt.tire(" in js_hw

    # English narration with 2-word caption keeps full spoken word timestamps (never 27 WPM!)
    wav_path = tmp_path / "speech.wav"
    sr = 16000
    samples = np.zeros(int(sr * 3.0), dtype=np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())

    aligner = AudioAligner(model_size="tiny")
    aligned = aligner.align_continuous_narration([sb_hw], wav_path, use_whisper=False, language="en")
    assert len(aligned) == 1
    assert len(aligned[0].words) >= 8
    assert not any(re.search(r"[\u0900-\u097f]", w.word) for w in aligned[0].words)


def test_mixed_indoor_outdoor_blueprint_synthesizes_separate_sets() -> None:
    from creatoros.config import Settings
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_architect import _compile_blueprint_to_film_package

    script = VideoScript(
        topic="Driver sips coffee inside diner while tire rolls outside",
        title_candidates=["Diner Tire"],
        description="Mixed indoor and outdoor story",
        hook_summary="Tire slips outside.",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="A semi-truck tire wobbles on the highway outside.", scene_type=SceneType.HOOK_CARD, biome="highway_road"),
            StoryboardBeat(beat_id="beat_2", narration="Inside the diner, Marcus sips coffee peacefully.", scene_type=SceneType.TIMELINE_CARD, biome="diner_interior"),
            StoryboardBeat(beat_id="beat_3", narration="The tire smashes through the glass outside.", scene_type=SceneType.OUTRO_LOOP, biome="highway_road"),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", start_sec=0.0, end_sec=3.0, duration_sec=3.0, words=[WordTimestamp(word="Tire", start=0.0, end=0.5)]),
        AlignedBeat(beat_id="beat_2", audio_path="a.wav", start_sec=3.0, end_sec=6.0, duration_sec=3.0, words=[WordTimestamp(word="Diner", start=3.0, end=3.5)]),
        AlignedBeat(beat_id="beat_3", audio_path="a.wav", start_sec=6.0, end_sec=9.0, duration_sec=3.0, words=[WordTimestamp(word="Crash", start=6.0, end=6.5)]),
    ]
    # LLM collapses places to just one place ('highway_road') even though beat_2 is indoor
    bp = {
        "places": {
            "highway_road": {
                "biome": "highway_road",
                "light": "day",
                "props": [
                    {"name": "truck_tire", "pos": [1.8, 2.2, 0.0], "desc": "Tire"},
                    {"name": "coffee_mug", "pos": [-0.3, 1.5, 0.9], "desc": "Coffee mug"},
                ],
            }
        },
        "actors": [{"who": "actor_0", "puppet": "cast:bepari", "name": "Marcus", "height": 1.76}],
        "shots": [
            {"place": "highway_road", "t_start": 0.0, "t_end": 3.0, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.3, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 0.0, "pos": [0, 0.6, 0], "pose": "point_out", "face": "k:standard"}]},
            {"place": "highway_road", "t_start": 3.0, "t_end": 6.0, "framing": "M", "subject": "actor_0", "cam_start": {"pos": [0, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.3, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 3.0, "pos": [0, 0.6, 0], "pose": "m:drink/A", "face": "k:happy"}]},
            {"place": "highway_road", "t_start": 6.0, "t_end": 9.0, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [-1.3, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 6.0, "pos": [0, 0.6, 0], "pose": "m:react/backaway", "face": "omg"}]},
        ],
    }
    words_list = [{"w": "Tire", "s": 0.0, "e": 0.5}, {"w": "Diner", "s": 3.0, "e": 3.5}, {"w": "Crash", "s": 6.0, "e": 6.5}]
    res = _compile_blueprint_to_film_package(bp, script, aligned, words_list, 9.0, Settings(_env_file=None))
    assert res is not None
    film_dict, _, _ = res
    places = film_dict["places"]
    assert len(places) >= 2
    sets_used = {v["set"] for v in places.values()}
    assert len(sets_used) >= 2, f"Expected separate sets for indoor vs outdoor, got {places}"
    assert any(v["light"] == "interior" for v in places.values())
    assert any(v["light"] != "interior" for v in places.values())


def test_crowd_dance_story_spawns_multiple_dancing_actors_and_filters_street_verbs() -> None:
    from creatoros.config import Settings
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_architect import _compile_blueprint_to_film_package

    script = VideoScript(
        topic="Dancing Plague of 1518",
        title_candidates=["Dancing Plague"],
        description="Group of people dancing nonstop",
        hook_summary="Hundreds of people started dancing!",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Four hundred people danced nonstop in the street.", scene_type=SceneType.HOOK_CARD, action="dance", bg_crowd=2, biome="town_street", action_verb="move_along_path", action_target="cobblestone street"),
            StoryboardBeat(beat_id="beat_2", narration="Soon a whole crowd joined in dancing wildly.", scene_type=SceneType.TIMELINE_CARD, action="dance", bg_crowd=2, biome="town_street", action_verb="move_along_path", action_target="crowd"),
            StoryboardBeat(beat_id="beat_3", narration="Doctors stood confused watching the town.", scene_type=SceneType.OUTRO_LOOP, action="inspect", bg_crowd=0, biome="town_street"),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", start_sec=0.0, end_sec=3.0, duration_sec=3.0, words=[WordTimestamp(word="Four", start=0.0, end=0.5)]),
        AlignedBeat(beat_id="beat_2", audio_path="a.wav", start_sec=3.0, end_sec=6.0, duration_sec=3.0, words=[WordTimestamp(word="Crowd", start=3.0, end=3.5)]),
        AlignedBeat(beat_id="beat_3", audio_path="a.wav", start_sec=6.0, end_sec=9.0, duration_sec=3.0, words=[WordTimestamp(word="Doctors", start=6.0, end=6.5)]),
    ]
    # Simulate LLM blueprint that forgot to add extras and emitted static stand pose + raw fountain slide!
    bp = {
        "places": {"town_day": {"biome": "town_street", "light": "day", "props": [{"name": "fountain", "pos": [0.0, 3.2, 0.0], "desc": "Stone fountain"}]}},
        "actors": [{"who": "actor_0", "puppet": "cast:farmer", "name": "Frau Troffea", "height": 1.72}],
        "verbs": [{"kind": "move_along_path", "place": "town_day", "obj": "fountain", "at_s": 0.0, "until_s": 3.0}],
        "shots": [
            {"place": "town_day", "t_start": 0.0, "t_end": 3.0, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [0, -2.8, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.3, -2.8, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 0.0, "pos": [0, 0.6, 0], "pose": "stand", "face": "k:sad"}]},
            {"place": "town_day", "t_start": 3.0, "t_end": 6.0, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [0, -2.8, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [-1.3, -2.8, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 3.0, "pos": [0, 0.6, 0], "pose": "stand", "face": "k:sad"}]},
            {"place": "town_day", "t_start": 6.0, "t_end": 9.0, "framing": "M", "subject": "actor_0", "cam_start": {"pos": [0, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.3, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 6.0, "pos": [0, 0.6, 0], "pose": "point_out", "face": "k:open"}]},
        ],
    }
    words_list = [{"w": "Four", "s": 0.0, "e": 0.5}, {"w": "Crowd", "s": 3.0, "e": 3.5}, {"w": "Doctors", "s": 6.0, "e": 6.5}]
    res = _compile_blueprint_to_film_package(bp, script, aligned, words_list, 9.0, Settings(_env_file=None))
    assert res is not None
    film_dict, _, _ = res
    # Must spawn >= 4 cast members total for crowd scenes!
    assert len(film_dict["cast"]) >= 4
    # Crowd & actor_0 must dance dynamically instead of standing frozen!
    dance_acts = [a for a in film_dict["acts"] if a.get("pose") in ("m:react/dance", "m:cheer/A", "m:laugh/C") and a.get("visible", True)]
    assert len(dance_acts) >= 4
    # Must NOT slide 'cobblestone street', 'fountain', or 'crowd' as fake moving vehicles!
    assert not any(v.get("kind") == "move_along_path" for v in (film_dict.get("verbs") or []))


def test_solo_diner_ignores_default_bg_crowd_flag() -> None:
    from creatoros.config import Settings
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_architect import _compile_blueprint_to_film_package

    script = VideoScript(
        topic="Driver sips coffee inside diner",
        title_candidates=["Coffee Stop"],
        description="Driver sits alone at counter",
        hook_summary="Quiet morning coffee.",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Marcus leaned back at the booth.", scene_type=SceneType.HOOK_CARD, bg_crowd=2, biome="diner_interior"),
            StoryboardBeat(beat_id="beat_2", narration="He checked his silver watch.", scene_type=SceneType.TIMELINE_CARD, bg_crowd=2, biome="diner_interior"),
            StoryboardBeat(beat_id="beat_3", narration="He took a warm sip of coffee.", scene_type=SceneType.OUTRO_LOOP, bg_crowd=2, biome="diner_interior"),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", start_sec=0.0, end_sec=3.0, duration_sec=3.0, words=[WordTimestamp(word="Marcus", start=0.0, end=0.5)]),
        AlignedBeat(beat_id="beat_2", audio_path="a.wav", start_sec=3.0, end_sec=6.0, duration_sec=3.0, words=[WordTimestamp(word="Watch", start=3.0, end=3.5)]),
        AlignedBeat(beat_id="beat_3", audio_path="a.wav", start_sec=6.0, end_sec=9.0, duration_sec=3.0, words=[WordTimestamp(word="Sip", start=6.0, end=6.5)]),
    ]
    bp = {
        "places": {"diner_room": {"biome": "diner_interior", "light": "interior", "props": [{"name": "coffee_mug", "pos": [0.1, 1.5, 0.9], "desc": "Mug"}]}},
        "actors": [{"who": "actor_0", "puppet": "cast:bepari", "name": "Marcus", "height": 1.76}],
        "shots": [
            {"place": "diner_room", "t_start": 0.0, "t_end": 3.0, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.3, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 0.0, "pos": [0, 0.6, 0], "pose": "sit_chair", "face": "k:standard"}]},
            {"place": "diner_room", "t_start": 3.0, "t_end": 6.0, "framing": "M", "subject": "actor_0", "cam_start": {"pos": [0, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [-1.3, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 3.0, "pos": [0, 0.6, 0], "pose": "hold_watch", "face": "k:smirk"}]},
            {"place": "diner_room", "t_start": 6.0, "t_end": 9.0, "framing": "M", "subject": "actor_0", "cam_start": {"pos": [0, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.3, -2.2, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 6.0, "pos": [0, 0.6, 0], "pose": "m:drink/A", "face": "k:happy"}]},
        ],
    }
    words_list = [{"w": "Marcus", "s": 0.0, "e": 0.5}, {"w": "Watch", "s": 3.0, "e": 3.5}, {"w": "Sip", "s": 6.0, "e": 6.5}]
    res = _compile_blueprint_to_film_package(bp, script, aligned, words_list, 9.0, Settings(_env_file=None))
    assert res is not None
    film_dict, _, _ = res
    assert not any(k.startswith("extra_") for k in film_dict["cast"]), f"Solo story must not spawn crowd extras: {film_dict['cast']}"

    # 'silver wristwatch' must NEVER match sapling/oak courtyard in deterministic set fallback
    from creatoros.ricks_v11_architect import build_deterministic_set_js
    js_silver = build_deterministic_set_js("highway_outside", {"kind": "highway", "light": "day", "biome": "highway_road"}, script, script.beats)
    assert "sapling_stem" not in js_silver
    assert "highway_road" in js_silver


def test_v11_projectile_priority_historical_guard_and_climax_preservation(tmp_path: Path) -> None:
    from creatoros.config import Settings
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_architect import (
        _compile_blueprint_to_film_package,
        _compile_verbs_list,
        _sanitize_v11_puppet,
        classify_v11_place,
    )
    from creatoros.tts import evaluate_voice_quality
    from creatoros.qa import evaluate_rendered_keyframes

    # 1. Indoor diner crash beat with loose tire must route to diner_interior, never highway_road
    crash_beat = StoryboardBeat(
        beat_id="beat_6",
        narration="CRASH! The rogue tire smashed through the glass window straight into his table.",
        scene_type=SceneType.TIMELINE_CARD,
        setting="cafe_street",
        mood="shocked",
        action_verb="launch_and_hit",
        action_target="diner_window",
        story_objects=["shattered_glass", "truck_tire", "coffee_mug", "broken_table"],
    )
    cls = classify_v11_place(crash_beat, "Truck driver sips hot coffee inside a highway diner")
    assert cls["biome"] == "diner_interior" and cls["light"] == "interior"

    # 2. _compile_verbs_list must launch truck_tire + hit_obj diner_window (NEVER coffee_mug!)
    filler_b1 = StoryboardBeat(beat_id="beat_1", narration="Marcus drove his semi-truck.", scene_type=SceneType.HOOK_CARD, setting="highway_road")
    filler_b2 = StoryboardBeat(beat_id="beat_2", narration="He drank hot coffee inside the diner.", scene_type=SceneType.STAT_CALLOUT, setting="diner_interior")
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", start_sec=0.0, end_sec=2.0, duration_sec=2.0, words=[WordTimestamp(word="Marcus", start=0.0, end=0.5)]),
        AlignedBeat(beat_id="beat_2", audio_path="a.wav", start_sec=2.0, end_sec=4.0, duration_sec=2.0, words=[WordTimestamp(word="He", start=2.0, end=2.5)]),
        AlignedBeat(beat_id="beat_6", audio_path="a.wav", start_sec=4.0, end_sec=8.2, duration_sec=4.2, words=[WordTimestamp(word="CRASH", start=4.0, end=4.5)]),
    ]
    verbs = _compile_verbs_list(
        None,
        VideoScript(topic="Truck diner crash", title_candidates=["T"], description="D", hook_summary="H", beats=[filler_b1, filler_b2, crash_beat]),
        aligned,
        {"beat_1": "highway_road", "beat_2": "diner_interior", "beat_6": "diner_interior"},
        {
            "highway_road": {"semi_truck": [2.5, 4.0, 0.0]},
            "diner_interior": {"coffee_mug": [0.4, 1.4, 0.8], "diner_window": [2.2, 3.2, 0.0], "truck_tire": [3.0, 4.0, 0.0]},
        },
        {"actor_0": {"puppet": "cast:bepari"}},
        "diner_interior",
        8.2,
    )
    crash_verbs = [v for v in verbs if v.get("kind") == "launch_and_hit"]
    assert crash_verbs
    assert crash_verbs[0]["obj"] == "truck_tire"
    assert "diner_window" in str(crash_verbs[0].get("hit_obj") or "")

    # 3. Subdivided climax shot must keep shocked expression/flinch, never reset to k:standard + point_out
    bp = {
        "places": {"diner_interior": {"biome": "diner_interior", "light": "interior", "props": [{"name": "coffee_mug", "pos": [0.2, 1.5, 0.9]}, {"name": "truck_tire", "pos": [2.2, 3.0, 0.0]}, {"name": "diner_window", "pos": [2.4, 3.2, 0.0]}]}},
        "actors": [{"who": "actor_0", "puppet": "cast:bepari", "name": "Marcus", "height": 1.76}],
        "shots": [
            {"place": "diner_interior", "t_start": 0.0, "t_end": 4.0, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [0, -2.6, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 0.0, "pos": [0, 0.6, 0], "pose": "hands_hips", "face": "k:smirk"}]},
            {"place": "diner_interior", "t_start": 4.0, "t_end": 8.2, "framing": "W", "subject": "actor_0", "cam_start": {"pos": [0, -2.6, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "cam_end": {"pos": [1.0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24}, "acts": [{"who": "actor_0", "at_s": 4.0, "pos": [0, 0.6, 0], "pose": "point_out", "face": "k:standard"}]},
        ],
    }
    res = _compile_blueprint_to_film_package(bp, VideoScript(topic="Truck diner crash", title_candidates=["T"], description="D", hook_summary="H", beats=[filler_b1, filler_b2, crash_beat]), aligned, [{"w": "CRASH", "s": 4.0, "e": 4.5}], 8.2, Settings(_env_file=None))
    assert res is not None
    film_dict, _, _ = res
    assert any(a.get("visible") and a.get("face") not in ("k:standard", "k:smirk", "k:happy") for a in film_dict["acts"])

    # 4. Historical era blocks "MOM" visor / "$999.99 BILL" props and redirects fake diner_interior
    assert _sanitize_v11_puppet("cast:soccermom", "Villager", "Dancing Plague of 1518") != "cast:soccermom"
    assert _sanitize_v11_puppet("cast:khoddeder2", "Man", "Dancing Plague of 1518") != "cast:khoddeder2"

    # 5. Deterministic vision audit catches outdoor/indoor crash mismatch & evaluate_voice_quality catches leaked en-US / Roman Hindi
    import numpy as np, soundfile as sf
    from PIL import Image
    vis_dir = tmp_path / "vis"
    vis_dir.mkdir()
    Image.new("RGB", (64, 64), (120, 130, 140)).save(vis_dir / "beat_6_keyframe.jpg")
    bad_beat = crash_beat.model_copy(update={"mood": "smug", "story_objects": ["truck_tire"]})
    aud_v = evaluate_rendered_keyframes(
        VideoScript(topic="Truck diner crash", title_candidates=["T"], description="D", hook_summary="H", beats=[filler_b1, filler_b2, bad_beat]),
        vis_dir,
        use_vision=False,
    )
    assert any(f.get("beat_id") == "beat_6" for f in aud_v["flagged_beats"])

    wav_p = tmp_path / "nar.wav"
    sr = 24000
    t = np.linspace(0, 2.0, int(sr * 2.0), endpoint=False)
    sf.write(str(wav_p), (0.15 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), sr)
    hi_bad_script = VideoScript(
        topic="Dancing Plague", title_candidates=["T"], description="D", hook_summary="H",
        beats=[
            StoryboardBeat(beat_id="b1", narration="Kuch hi dino mein log nachne lage aur shamil ho gaye.", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="b2", narration="चार सौ लोग नाचते रहे।", scene_type=SceneType.STAT_CALLOUT),
            StoryboardBeat(beat_id="b3", narration="आज भी यह रहस्य है।", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    vc = evaluate_voice_quality(
        wav_p,
        [
            AlignedBeat(beat_id="b1", audio_path=str(wav_p), start_sec=0.0, end_sec=0.7, duration_sec=0.7),
            AlignedBeat(beat_id="b2", audio_path=str(wav_p), start_sec=0.7, end_sec=1.4, duration_sec=0.7),
            AlignedBeat(beat_id="b3", audio_path=str(wav_p), start_sec=1.4, end_sec=2.0, duration_sec=0.6),
        ],
        hi_bad_script,
        used_voice_engine="edge-tts:hi-IN-MadhurNeural+en-US-AndrewMultilingualNeural",
        language="hinglish",
    )
    assert not vc["passed"]
    assert vc["roman_hindi_beats"] == ["b1"]
    assert any("en-us" in iss.lower() or "english voice" in iss.lower() for iss in vc["issues"])


def test_v11_dynamic_custom_props_flock_scholar_and_beat1_crowd() -> None:
    from creatoros.config import Settings
    from creatoros.models import AlignedBeat, PropPrimitive, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_architect import (
        _compile_blueprint_to_film_package,
        _sanitize_v11_puppet,
        build_deterministic_set_js,
    )

    # 1. Procedural custom_props + flock ("crows" & "town") compile dynamically without hardcoding
    town_beat = StoryboardBeat(
        beat_id="beat_1",
        narration="Four hundred people danced non-stop in the town while dark crows circled overhead.",
        scene_type=SceneType.HOOK_CARD,
        setting="town_square",
        action="dance",
        story_objects=["crows", "chronicle_bell"],
        custom_props=[
            PropPrimitive(shape="cylinder", color="#eab308", label="BELL", x=0.0, y=0.6, z=0.0, sx=0.7, sy=0.8, sz=0.7, motion="swing" if False else "bob"),
        ],
    )
    study_beat = StoryboardBeat(
        beat_id="beat_2",
        narration="Historian examined the parchment inside the archive study.",
        scene_type=SceneType.TIMELINE_CARD,
        setting="library_hall",
        biome="scholar_study",
        story_objects=["parchment_chart"],
    )
    outro_beat = StoryboardBeat(
        beat_id="beat_3",
        narration="The mysterious dance continued across the town.",
        scene_type=SceneType.OUTRO_LOOP,
        setting="town_square",
        action="dance",
    )
    script = VideoScript(
        topic="Dancing Plague of 1518",
        title_candidates=["Strasbourg 1518"],
        description="History mystery",
        hook_summary="400 danced",
        beats=[town_beat, study_beat, outro_beat],
    )
    js_town = build_deterministic_set_js("town_square", {"kind": "village", "light": "day", "biome": "town_street"}, script, [town_beat, outro_beat])
    assert "sculpt.flock" in js_town
    assert "sculpt.fromParts" in js_town
    assert "sculpt.sedan" not in js_town

    js_study = build_deterministic_set_js("scholar_study", {"kind": "office", "light": "interior", "biome": "scholar_study"}, script, [study_beat])
    assert "scholar_study" in js_study
    assert "office_interior" not in js_study

    # 2. Historical cast sanitization blocks ninja / modern props in 1518 Europe
    assert _sanitize_v11_puppet("cast:ninja", "Villager", "Dancing Plague of 1518") != "cast:ninja"

    # 3. Beat 1 crowd opening activates hidden actor_1..actor_4 even when bp already defined 5 actors
    aligned = [
        AlignedBeat(beat_id="beat_1", audio_path="a.wav", start_sec=0.0, end_sec=3.0, duration_sec=3.0, words=[WordTimestamp(word="Four", start=0.0, end=0.4)]),
        AlignedBeat(beat_id="beat_2", audio_path="a.wav", start_sec=3.0, end_sec=6.0, duration_sec=3.0, words=[WordTimestamp(word="Historian", start=3.0, end=3.5)]),
        AlignedBeat(beat_id="beat_3", audio_path="a.wav", start_sec=6.0, end_sec=9.0, duration_sec=3.0, words=[WordTimestamp(word="Mystery", start=6.0, end=6.5)]),
    ]
    bp = {
        "places": {
            "town_square": {"biome": "town_street", "light": "day", "props": [{"name": "crows", "pos": [0.0, 2.5, 0.0]}]},
            "library_hall": {"biome": "office_interior", "light": "interior", "props": [{"name": "parchment_chart", "pos": [0.2, 1.8, 0.0]}]},
        },
        "actors": [
            {"who": "actor_0", "puppet": "form:standard", "name": "Frau Troffea", "height": 1.68},
            {"who": "actor_1", "puppet": "form:lady", "name": "Villager 1", "height": 1.68},
            {"who": "actor_2", "puppet": "form:elder", "name": "Villager 2", "height": 1.70},
            {"who": "actor_3", "puppet": "cast:monk", "name": "Villager 3", "height": 1.74},
        ],
        "shots": [
            {
                "place": "town_square", "t_start": 0.0, "t_end": 3.0, "framing": "W", "subject": "actor_0",
                "cam_start": {"pos": [0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 20},
                "cam_end": {"pos": [0.8, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 20},
                "acts": [
                    {"who": "actor_0", "at_s": 0.0, "pos": [0.0, 0.8, 0], "pose": "m:react/dance", "face": "k:open"},
                    {"who": "actor_1", "at_s": 0.0, "visible": False},
                    {"who": "actor_2", "at_s": 0.0, "visible": False},
                    {"who": "actor_3", "at_s": 0.0, "visible": False},
                ],
            },
            {
                "place": "library_hall", "t_start": 3.0, "t_end": 6.0, "framing": "M", "subject": "actor_2",
                "cam_start": {"pos": [0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24},
                "cam_end": {"pos": [0.8, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 24},
                "acts": [{"who": "actor_2", "at_s": 3.0, "pos": [0.0, 0.7, 0], "pose": "point_out", "face": "k:smirk"}],
            },
            {
                "place": "town_square", "t_start": 6.0, "t_end": 9.0, "framing": "W", "subject": "actor_0",
                "cam_start": {"pos": [0, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 20},
                "cam_end": {"pos": [-0.8, -2.5, 1.2], "aim": [0, 0.8, 1.0], "lens": 20},
                "acts": [{"who": "actor_0", "at_s": 6.0, "pos": [0.0, 0.8, 0], "pose": "m:react/dance", "face": "k:open"}],
            },
        ],
    }
    res = _compile_blueprint_to_film_package(bp, script, aligned, [{"w": "Four", "s": 0.0, "e": 0.4}, {"w": "Historian", "s": 3.0, "e": 3.5}, {"w": "Mystery", "s": 6.0, "e": 6.5}], 9.0, Settings(_env_file=None))
    assert res is not None
    film_dict, _, _ = res
    t0_visible = [a["who"] for a in film_dict["acts"] if a.get("at") == 0 and a.get("visible") is True]
    assert len(t0_visible) >= 3, f"Crowd beat 1 must activate multiple actors at t=0, got {t0_visible}"
    # Historical era redirects hallucinated office_interior away from office neon banners
    assert any(v.get("set") != "office_interior" for v in film_dict["places"].values())


def test_v11_critique_repair_auto_synthesizes_custom_props(tmp_path: Path) -> None:
    from creatoros.config import Settings
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, WordTimestamp
    from creatoros.ricks_v11_renderer import RicksV11Renderer

    cfg = Settings(
        workspace_dir=tmp_path,
        db_path=tmp_path / "c.db",
        cache_dir=tmp_path / ".c",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
    )
    b1 = StoryboardBeat(
        beat_id="beat_1",
        narration="The brass alarm bell rang across the town square.",
        scene_type=SceneType.HOOK_CARD,
        setting="town_square",
        action="point",
        story_objects=["town_square"],
    )
    b2 = StoryboardBeat(
        beat_id="beat_2",
        narration="Crowds gathered around the plaza.",
        scene_type=SceneType.TIMELINE_CARD,
        setting="town_square",
        action="point",
        story_objects=["plaza"],
    )
    b3 = StoryboardBeat(
        beat_id="beat_3",
        narration="Nobody ever found who rang it.",
        scene_type=SceneType.OUTRO_LOOP,
        setting="town_square",
        action="point",
        story_objects=["town_square"],
    )
    script = VideoScript(
        topic="Town Square Mystery",
        title_candidates=["Mystery"],
        description="d",
        hook_summary="h",
        beats=[b1, b2, b3],
    )
    aligned = [
        AlignedBeat(
            beat_id="beat_1",
            start_sec=0.0,
            end_sec=3.0,
            duration_sec=3.0,
            audio_path="a.wav",
            subtitle_text=b1.narration,
            words=[WordTimestamp(word="alarm", start=0.5, end=0.9)],
        ),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path="b.wav", subtitle_text=b2.narration),
        AlignedBeat(beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path="c.wav", subtitle_text=b3.narration),
    ]
    renderer = RicksV11Renderer(settings=cfg)
    ep_dir = renderer.kit_dir / "episodes" / "unit_repair_prop"
    try:
        (ep_dir / "sets").mkdir(parents=True, exist_ok=True)
        (ep_dir / "sets" / "town_square.js").write_text("export function build() { return { anchors: {} }; }\n", encoding="utf-8")
        (ep_dir / "film.json").write_text(
            '{"places": {"town_square": {"set": "town_square"}}, "takes": []}',
            encoding="utf-8",
        )

        repaired = renderer.repair_sets_from_critique(
            script,
            aligned,
            {
                "critique": "Missing brass alarm bell mentioned in narration.",
                "flagged_beats": [
                    {
                        "beat_id": "beat_1",
                        "issue": "Missing alarm bell prop",
                        "recommended_objects": ["brass_alarm_bell"],
                    }
                ],
            },
            job_name="unit_repair_prop",
        )
        assert "town_square" in repaired
        assert "brass_alarm_bell" in (script.beats[0].story_objects or [])
        assert script.beats[0].custom_props, "Missing noun from Vision critique should synthesize dynamic custom_props"
        assert "sculpt.fromParts" in repaired["town_square"]
    finally:
        import shutil
        shutil.rmtree(ep_dir, ignore_errors=True)








