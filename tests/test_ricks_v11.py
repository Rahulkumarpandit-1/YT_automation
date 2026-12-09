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
