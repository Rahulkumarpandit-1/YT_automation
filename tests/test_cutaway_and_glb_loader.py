"""Tests for CC0 GLB asset preloading, aircraft_cabin / xray_cutaway biomes, and characterless mechanism cutaways."""
from __future__ import annotations

import shutil
from pathlib import Path

from creatoros.config import Settings
from creatoros.models import AlignedBeat, CharacterSpec, SceneType, StoryboardBeat, VideoScript, WordTimestamp
from creatoros.ricks_v11_architect import (
    _compile_blueprint_to_film_package,
    _load_glb_manifest_models,
    _preload_glbs_for_story,
    _words_from_aligned,
    build_v11_film_package,
    classify_v11_place,
)
from creatoros.ricks_v11_renderer import RicksV11Renderer


def _airplane_script() -> tuple[VideoScript, list[AlignedBeat]]:
    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="Why does every passenger airplane window have a tiny pin-sized hole at the bottom?",
            caption="TINY PINHOLE!",
            scene_type=SceneType.HOOK_CARD,
            action="point",
            mood="curious",
            speak_mode="narrator",
            setting="aircraft_cabin",
            story_objects=["airplane window", "cabin seat"],
            cast=[CharacterSpec(char_id="hero", name="Riya", role="passenger", shirt_style="hoodie", hat="none")],
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration="Inside the three panes, this tiny bleed hole equalizes cabin pressure so the outer acrylic pane takes the force.",
            caption="3-PANE CUTAWAY",
            scene_type=SceneType.DIAGRAM_SPLIT,
            action="explain",
            mood="focused",
            speak_mode="narrator",
            setting="xray_cutaway",
            story_objects=["layered window", "bleed hole", "cabin pressure"],
            cast=[CharacterSpec(char_id="hero", name="Riya", role="passenger", shirt_style="hoodie", hat="none")],
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration="While the airliner flies high outside, that tiny hole keeps the inner cabin safe and frosted glass clear.",
            caption="SAFE FLIGHT!",
            scene_type=SceneType.TIMELINE_CARD,
            action="celebrate",
            mood="happy",
            speak_mode="narrator",
            setting="airport_terminal",
            story_objects=["airplane", "cabin window"],
            cast=[CharacterSpec(char_id="hero", name="Riya", role="passenger", shirt_style="hoodie", hat="none")],
        ),
    ]
    script = VideoScript(
        topic="Why airplane windows have a tiny pin-sized hole",
        title_candidates=["Why Airplane Windows Have a Tiny Hole"],
        description="Cabin pressure science inside an airplane window.",
        hook_summary="Tiny pinhole in an airplane window",
        beats=beats,
    )
    aligned: list[AlignedBeat] = []
    cur = 0.0
    for b in beats:
        toks = b.narration.split()
        words: list[WordTimestamp] = []
        t0 = cur
        for tok in toks:
            words.append(WordTimestamp(word=tok, start=round(t0, 3), end=round(t0 + 0.18, 3)))
            t0 += 0.19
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


def test_classify_aircraft_cabin_and_xray_cutaway() -> None:
    sb_cabin = StoryboardBeat(
        beat_id="b1",
        narration="You look out the airplane window from your window seat at 35,000 feet.",
        scene_type=SceneType.HOOK_CARD,
        story_objects=["cabin seat"],
    )
    sb_cut = StoryboardBeat(
        beat_id="b2",
        narration="Inside the three panes, a tiny bleed hole equalizes cabin pressure safely.",
        scene_type=SceneType.DIAGRAM_SPLIT,
        story_objects=["layered window"],
    )
    cls_cabin = classify_v11_place(sb_cabin, "Airplane window secret")
    cls_cut = classify_v11_place(sb_cut, "Airplane window secret")
    assert cls_cabin["biome"] == "aircraft_cabin" and cls_cabin["light"] == "interior"
    assert cls_cut["biome"] == "xray_cutaway" and cls_cut["light"] == "studio_dark"


def test_preload_glbs_for_story_matches_manifest_keys() -> None:
    script, _ = _airplane_script()
    manifest = _load_glb_manifest_models()
    assert "airplane" in manifest
    pre = _preload_glbs_for_story(script)
    assert "airplane" in pre
    assert all(k in manifest for k in pre)


def test_blueprint_compiler_role_cast_and_cutaway_no_actors(tmp_path: Path) -> None:
    script, aligned = _airplane_script()
    words = _words_from_aligned(aligned)
    total_end = round(aligned[-1].end_sec + 0.35, 3)
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")

    bp = {
        "camera_idea": {"name": "Cabin & X-ray Explainer", "why": "Cabin hook then unobstructed cutaway", "signature": "cutaway"},
        "actors": [{"who": "actor_0", "name": "Riya", "puppet": "khoddeder2", "height": 1.72}],
        "places": {
            "aircraft_cabin": {
                "biome": "aircraft_cabin",
                "light": "interior",
                "sky_kind": "clear-day",
                "set_brief": "Curved passenger airplane cabin interior with glowing oval windows",
                "props": [{"name": "cabin_window", "pos": [0.85, 1.4, 1.15], "desc": "Oval aircraft window"}],
            },
            "xray_cutaway": {
                "biome": "xray_cutaway",
                "light": "studio_dark",
                "sky_kind": "night-storm",
                "set_brief": "Dark studio cutaway stage with exploded 3-pane window, bleed hole, and pressure arrows",
                "props": [{"name": "layered_window", "pos": [0.0, 1.35, 1.05], "desc": "3-pane exploded cutaway"}],
            },
        },
        "shots": [
            {
                "place": "aircraft_cabin",
                "t_start": aligned[0].start_sec,
                "t_end": aligned[0].end_sec,
                "framing": "W",
                "target_prop": "cabin_window",
                "subject": "actor_0",
                "acts": [{"who": "actor_0", "at_s": aligned[0].start_sec, "pos": [-0.35, 0.72, 0.0], "pose": "point_out", "face": "k:curious", "say": False}],
            },
            {
                "place": "xray_cutaway",
                "no_actors": True,
                "t_start": aligned[1].start_sec,
                "t_end": aligned[1].end_sec,
                "framing": "O",
                "target_prop": "layered_window",
                "subject": "actor_0",
                "acts": [{"who": "actor_0", "at_s": aligned[1].start_sec, "pos": [0.0, 0.7, 0.0], "pose": "stand"}],
            },
            {
                "place": "aircraft_cabin",
                "t_start": aligned[2].start_sec,
                "t_end": total_end,
                "framing": "W",
                "target_prop": "cabin_window",
                "subject": "actor_0",
                "acts": [{"who": "actor_0", "at_s": aligned[2].start_sec, "pos": [-0.3, 0.75, 0.0], "pose": "cheer", "face": "k:happy"}],
            },
        ],
    }

    compiled = _compile_blueprint_to_film_package(bp, script, aligned, words, total_end, cfg)
    assert compiled is not None
    film_dict, set_modules, _ = compiled

    assert "airplane" in film_dict["preload_glbs"]
    assert len(film_dict["cast"]) >= 3  # role-based cabin co-passengers/crew auto-added
    assert film_dict["places"]["xray_cutaway"]["light"] == "studio_dark"
    assert "xray_cutaway" in set_modules and "aircraft_cabin" in set_modules

    t_cut0 = aligned[1].start_sec
    t_cut1 = aligned[1].end_sec
    cut_acts = [a for a in film_dict["acts"] if isinstance(a.get("at"), dict) and (t_cut0 - 0.15) <= float(a["at"]["s"]) < (t_cut1 - 0.15)]
    assert cut_acts and all(a.get("visible") is False for a in cut_acts)

    cut_stations = [
        st
        for tk in film_dict["takes"]
        if tk["place"] == "xray_cutaway"
        for st in tk["stations"]
    ]
    assert cut_stations and all(st["framing"] == "O" and st["shows"] == [] for st in cut_stations)


def test_real_airplane_cutaway_and_glb_render_smoke(tmp_path: Path) -> None:
    script, aligned = _airplane_script()
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")
    film_dict, set_modules, _ = build_v11_film_package(script, aligned, settings=None)

    assert "airplane" in film_dict["preload_glbs"]
    assert any(pl.get("light") == "studio_dark" for pl in film_dict["places"].values())
    assert any("layeredWindowCutaway" in js for js in set_modules.values())

    renderer = RicksV11Renderer(settings=cfg)
    ep_dir = renderer.prepare_project(script, aligned, job_name="pytest_cutaway_glb_smoke")
    try:
        gate_res = renderer.run_plan_gates(ep_dir)
        assert (ep_dir / "out" / "plan" / "camera_baked.json").exists()
        assert gate_res["total_gates"] >= 10

        vis_dir = tmp_path / "vis_cutaway"
        prev = renderer.render_keyframes_preview(script, aligned, vis_dir, job_name="pytest_cutaway_glb_smoke", reuse_sets=True)
        assert len(prev["rendered_keyframes"]) == 3
        for bid in ("beat_1", "beat_2", "beat_3"):
            kf = vis_dir / f"{bid}_keyframe.jpg"
            assert kf.exists() and kf.stat().st_size > 5000
    finally:
        shutil.rmtree(ep_dir, ignore_errors=True)
