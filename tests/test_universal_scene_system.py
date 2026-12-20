"""Tests for Universal 4-Agent Scene Engine: Blender bridge, Poly Haven/Meshy GLBs, Visual Mode & Vision Repair."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from creatoros import asset_library as al
from creatoros import blender_bridge as bb
from creatoros.config import Settings
from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript
from creatoros.ricks_v11_architect import (
    _compile_blueprint_to_film_package,
    classify_v11_place,
    generate_v11_set_js,
)


def _deep_ocean_script() -> tuple[VideoScript, list[AlignedBeat]]:
    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="Why is 80% of Earth's deep ocean still unexplored?",
            setting="deep_ocean",
            action="hover",
            story_objects=["submersible", "ocean_trench"],
            scene_type=SceneType.TIMELINE_CARD,
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration="At 11,000 meters down in the Mariana Trench, crushing water pressure reaches 1,100 atmospheres.",
            setting="xray_cutaway",
            action="inspect",
            story_objects=["pressure_hull", "depth_gauge"],
            scene_type=SceneType.TIMELINE_CARD,
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration="Inside the lab, a scientist points at a glowing deep sea ocean tank model.",
            setting="office_interior",
            action="point",
            story_objects=["laptop", "tank"],
            scene_type=SceneType.TIMELINE_CARD,
        ),
    ]
    script = VideoScript(
        topic="Why is most of the deep ocean still unexplored?",
        title_candidates=["Why Deep Ocean Remains Unexplored"],
        description="Deep ocean exploration physics.",
        hook_summary="Why is 80% of Earth's deep ocean still unexplored?",
        beats=beats,
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", subtitle_text=beats[0].narration, start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="a.wav"),
        AlignedBeat(beat_id="beat_2", subtitle_text=beats[1].narration, start_sec=3.0, end_sec=7.0, duration_sec=4.0, audio_path="a.wav"),
        AlignedBeat(beat_id="beat_3", subtitle_text=beats[2].narration, start_sec=7.0, end_sec=11.0, duration_sec=4.0, audio_path="a.wav"),
    ]
    return script, aligned


def test_classify_place_recognizes_deep_ocean_and_space() -> None:
    b_ocean = StoryboardBeat(beat_id="b1", narration="A submersible dives into the Mariana Trench deep ocean abyss.", setting="deep_ocean", scene_type=SceneType.TIMELINE_CARD)
    spec_o = classify_v11_place(b_ocean, "Why is most of the deep ocean still unexplored?")
    assert spec_o["biome"] == "deep_ocean"

    b_space = StoryboardBeat(beat_id="b2", narration="A probe orbits near a massive black hole in deep space.", setting="space_cosmos", scene_type=SceneType.TIMELINE_CARD)
    spec_s = classify_v11_place(b_space, "Black hole physics")
    assert spec_s["biome"] == "space_cosmos"


def test_deep_ocean_set_spawns_submersible_and_creature() -> None:
    script, _ = _deep_ocean_script()
    js = generate_v11_set_js(
        "abyss_trench",
        {"kind": "deep_ocean", "biome": "deep_ocean", "light": "day", "sky_kind": "clear-day"},
        script,
        [script.beats[0]],
        settings=None,
    )
    assert "deep_ocean" in js
    assert "sculpt.submersible" in js
    assert "sculpt.seaCreature" in js


def test_hostile_world_hides_unsuited_humans_and_lab_ocean_word_does_not_submerge(tmp_path: Path) -> None:
    script, aligned = _deep_ocean_script()
    bp = {
        "camera_idea": {"name": "Dive", "why": "descend", "signature": "dive"},
        "actors": [{"who": "actor_0", "name": "Scientist", "puppet": "scientist", "height": 1.76}],
        "places": {
            "abyss_trench": {"biome": "deep_ocean", "light": "day", "sky_kind": "clear-day", "props": [{"name": "submersible", "pos": [0.0, 2.3, 0.4], "desc": "Yellow research submarine"}]},
            "lab_room": {"biome": "office_interior", "light": "interior", "sky_kind": "clear-day", "props": [{"name": "laptop", "pos": [0.88, 1.52, 0.78], "desc": "Ocean telemetry laptop"}]},
        },
        "shots": [
            {
                "place": "abyss_trench",
                "t_start": 0.0,
                "t_end": 5.0,
                "framing": "W",
                "visual_mode": "world_only",
                "no_actors": True,
                "cam_start": {"pos": [-1.2, -3.2, 1.4], "aim": [0.0, 2.3, 0.9], "lens": 22, "hold": 0.04},
                "cam_end": {"pos": [1.0, -2.9, 1.3], "aim": [0.0, 2.3, 0.9], "lens": 22, "travel": 0.4},
                "acts": [{"who": "actor_0", "at_s": 0.0, "pos": [0.0, 0.6, 0.0], "pose": "stand", "face": "k:standard"}],
            },
            {
                "place": "lab_room",
                "t_start": 5.0,
                "t_end": 11.0,
                "framing": "M",
                "cam_start": {"pos": [-0.9, -2.2, 1.2], "aim": [0.0, 1.0, 1.0], "lens": 24, "hold": 0.5},
                "cam_end": {"pos": [0.6, -2.1, 1.2], "aim": [0.2, 1.0, 1.0], "lens": 24, "travel": 0.4},
                "acts": [{"who": "actor_0", "at_s": 5.0, "pos": [-0.4, 0.7, 0.0], "pose": "point_out", "face": "k:open"}],
            },
        ],
    }
    words = [{"w": w, "s": i * 0.4, "e": i * 0.4 + 0.35} for i, w in enumerate("Why is 80% of deep ocean unexplored inside ocean lab".split())]
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "t.db", cache_dir=tmp_path / ".c")
    compiled = _compile_blueprint_to_film_package(bp, script, aligned, words, 11.0, cfg)
    assert compiled is not None
    film_dict, _, _ = compiled
    acts = film_dict["acts"]
    # First shot in abyss_trench MUST hide unsuited actor_0 (visible: False), NOT stand barefoot on seafloor
    first_act = acts[0]
    assert first_act["visible"] is False
    # Lab shot mentioning "ocean" must NOT sink actor_0 knees by 0.42m!
    lab_acts = [a for a in acts if a.get("visible") is True]
    assert lab_acts and all("submerge" not in a for a in lab_acts)


def test_register_glb_ignores_temp_dirs(tmp_path: Path) -> None:
    fake_glb = tmp_path / "temp_test_prop.glb"
    fake_glb.write_bytes(b"glTF" + b"\x00" * 300)
    before = json.loads((al.ASSETS_MODELS_DIR / "manifest.json").read_text("utf-8"))["models"]
    al.register_glb_in_manifest("temp_test_prop", fake_glb)
    after = json.loads((al.ASSETS_MODELS_DIR / "manifest.json").read_text("utf-8"))["models"]
    assert "temp_test_prop" not in after
    assert set(before.keys()) == set(after.keys())


def test_vision_set_repair_passes_images_and_prev_js(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import creatoros.ricks_v11_architect as arch

    img = tmp_path / "beat_1_strip.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
    seen: dict[str, object] = {}

    class _FakeRouter:
        def __init__(self, settings) -> None:  # noqa: ANN001
            pass

        def complete_text_with_images(self, system: str, prompt: str, image_paths):  # noqa: ANN001, ANN201
            seen["prompt"] = prompt
            seen["images"] = [p.name for p in (image_paths or [])]
            return (
                "export function build(THREE, scene, film, ctx) { const { B2T, zones } = ctx; const zoneRes = zones.build({ zone: 'deep_ocean' }); return { anchors: zoneRes.anchors, update: (f,t) => zoneRes.update(f,t) }; }",
                "gemini-vision:test",
            )

        def close(self) -> None:
            pass

    monkeypatch.setattr(arch, "LLMRouter", _FakeRouter)
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "t.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="fake_key")
    script, _ = _deep_ocean_script()
    out_js = generate_v11_set_js(
        "abyss_trench",
        {"kind": "deep_ocean", "biome": "deep_ocean", "light": "day", "sky_kind": "clear-day"},
        script,
        [script.beats[0]],
        settings=cfg,
        prev_js="// OLD BROKEN SET",
        error_feedback="Submersible missing from trench floor",
        critique_image_paths=[img],
    )
    assert "deep_ocean" in out_js
    assert seen["images"] == ["beat_1_strip.jpg"]
    assert "// OLD BROKEN SET" in str(seen["prompt"])
    assert "Submersible missing from trench floor" in str(seen["prompt"])


def test_blender_bridge_detection_does_not_crash() -> None:
    exe, is_store = bb.find_blender_executable()
    assert isinstance(is_store, bool)
    assert exe is None or exe.exists()


def test_deep_ocean_no_candy_jar_no_tv_screen_and_has_submersible_cockpit() -> None:
    from creatoros.llm import _sanitize_storyboard_payload
    from creatoros.ricks_v11_architect import _preload_glbs_for_story

    payload = {
        "topic": "Why is most of the deep ocean still unexplored?",
        "beats": [
            {
                "beat_id": "beat_1",
                "narration": "तीन हजार मीटर गहराई में पनडुब्बी के बाहर कोई मॉनिटर नहीं बल्कि अंधेरा है।",
                "setting": "submersible_cockpit",
                "biome": "submersible_cockpit",
                "story_objects": [],
                "supporting_fact": "3000 meters deep",
            }
        ],
    }
    _sanitize_storyboard_payload(
        payload,
        valid_facts={"3000 meters deep"},
        valid_media=[],
        visual_style="ricks_v11",
        is_creative=True,
    )
    objs = payload["beats"][0].get("story_objects") or []
    assert "candy_jar" not in objs

    script, _ = _deep_ocean_script()
    script.beats[0].narration = "Watch the monitor screen inside the deep ocean submersible trench."
    preloaded = _preload_glbs_for_story(
        script,
        places={"abyss_trench": {}},
        place_specs={"abyss_trench": {"biome": "deep_ocean"}},
    )
    assert "tv_screen" not in preloaded

    cockpit_js = generate_v11_set_js(
        "submersible_cockpit",
        {"kind": "submersible_cockpit", "biome": "submersible_cockpit", "light": "interior", "sky_kind": "clear-day"},
        script,
        [script.beats[0]],
        settings=None,
    )
    assert "submersible_cockpit" in cockpit_js
