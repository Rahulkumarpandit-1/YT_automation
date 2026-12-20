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


def test_sound_cues_openrouter_model_and_cutaway_critique_fix(monkeypatch, tmp_path: Path) -> None:
    import json
    from creatoros.ricks_v11_architect import _compile_sound_cues

    monkeypatch.setenv("OPENROUTER_MODEL", "nvidia/nemotron-test:free")
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")
    assert cfg.openrouter_model == "nvidia/nemotron-test:free"

    cues = _compile_sound_cues(
        [{"at": {"s": 1.25}, "amp": 0.7}],
        [{"who": "actor_0", "f0": 60, "f1": 80}],
        [{"at": {"s": 2.9}, "kind": "glint"}],
        [{"at": {"s": 4.1}, "kind": "steam"}],
        [{"id": "t1", "stations": [{"at": 0}]}, {"id": "t2", "stations": [{"at": {"s": 5.2}}]}],
        7.0,
    )
    sfx_kinds = {c["name"] for c in cues}
    assert cues[0]["at"] == {"s": 0.0} and cues[0]["name"] == "pop"
    assert {"impact", "tick", "ding", "whoosh"} <= sfx_kinds

    script, aligned = _airplane_script()
    renderer = RicksV11Renderer(settings=cfg)
    ep_dir = renderer.prepare_project(script, aligned, job_name="pytest_cutaway_fix_unit")
    try:
        changes = renderer.apply_critique_fixes_to_film_json(
            ep_dir,
            script,
            aligned,
            {"flagged_beats": [{"beat_id": "beat_1", "issue": "Actor standing in front of mechanism blocking cutaway"}]},
        )
        assert any("cleared_actor_for_cutaway" in c for c in changes)
        updated = json.loads((ep_dir / "film.json").read_text(encoding="utf-8"))
        b1_acts = [a for a in updated["acts"] if (a.get("at") == 0 or (isinstance(a.get("at"), dict) and a["at"]["s"] <= aligned[0].end_sec))]
        assert any(a.get("visible") is False for a in b1_acts)
    finally:
        shutil.rmtree(ep_dir, ignore_errors=True)


def test_auto_story_glbs_multi_model_render_smoke(tmp_path: Path) -> None:
    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="Inside the bank vault, a rocket and robot drone sit beside a fountain.",
            caption="MULTI GLB!",
            scene_type=SceneType.HOOK_CARD,
            action="point",
            mood="curious",
            speak_mode="narrator",
            setting="city_avenue",
            story_objects=["vault safe", "rocket", "robot drone", "fountain"],
            cast=[CharacterSpec(char_id="hero", name="Aarav", role="scientist", shirt_style="casual", hat="none")],
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration="He checked the helicopter and camera rig on the avenue.",
            caption="HELI CHECK",
            scene_type=SceneType.TIMELINE_CARD,
            action="inspect",
            mood="focused",
            speak_mode="narrator",
            setting="city_avenue",
            story_objects=["helicopter", "camera rig"],
            cast=[CharacterSpec(char_id="hero", name="Aarav", role="scientist", shirt_style="casual", hat="none")],
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration="Then the rocket lifted off cleanly past the drone.",
            caption="LIFTOFF!",
            scene_type=SceneType.OUTRO_LOOP,
            action="celebrate",
            mood="happy",
            speak_mode="narrator",
            setting="city_avenue",
            story_objects=["rocket", "robot drone"],
            cast=[CharacterSpec(char_id="hero", name="Aarav", role="scientist", shirt_style="casual", hat="none")],
        ),
    ]
    script = VideoScript(
        topic="Rocket drone and vault safe",
        title_candidates=["Rocket Drone Vault"],
        description="Multi-GLB test.",
        hook_summary="Multi GLB",
        beats=beats,
    )
    aligned = [
        AlignedBeat(
            beat_id="beat_1",
            start_sec=0.0,
            end_sec=2.4,
            duration_sec=2.4,
            subtitle_text=beats[0].narration,
            words=[WordTimestamp(word=w, start=round(i * 0.18, 3), end=round(i * 0.18 + 0.16, 3)) for i, w in enumerate(beats[0].narration.split())],
            audio_path="narration.wav",
        ),
        AlignedBeat(
            beat_id="beat_2",
            start_sec=2.4,
            end_sec=4.8,
            duration_sec=2.4,
            subtitle_text=beats[1].narration,
            words=[WordTimestamp(word=w, start=round(2.4 + i * 0.18, 3), end=round(2.4 + i * 0.18 + 0.16, 3)) for i, w in enumerate(beats[1].narration.split())],
            audio_path="narration.wav",
        ),
        AlignedBeat(
            beat_id="beat_3",
            start_sec=4.8,
            end_sec=7.2,
            duration_sec=2.4,
            subtitle_text=beats[2].narration,
            words=[WordTimestamp(word=w, start=round(4.8 + i * 0.18, 3), end=round(4.8 + i * 0.18 + 0.16, 3)) for i, w in enumerate(beats[2].narration.split())],
            audio_path="narration.wav",
        ),
    ]
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")
    film_dict, set_modules, _ = build_v11_film_package(script, aligned, settings=None)
    assert {"rocket", "robot_drone", "vault_safe"} <= set(film_dict["preload_glbs"])
    assert any("autoStoryGlbs" in js for js in set_modules.values())
    assert film_dict["sound"] and film_dict["sound"][0]["name"] == "pop"

    renderer = RicksV11Renderer(settings=cfg)
    ep_dir = renderer.prepare_project(script, aligned, job_name="pytest_multi_glb_smoke")
    try:
        renderer.run_plan_gates(ep_dir)
        vis_dir = tmp_path / "vis_multi_glb"
        prev = renderer.render_keyframes_preview(script, aligned, vis_dir, job_name="pytest_multi_glb_smoke", reuse_sets=True)
        assert len(prev["rendered_keyframes"]) == 3
        for bid in ("beat_1", "beat_2", "beat_3"):
            assert (vis_dir / f"{bid}_keyframe.jpg").stat().st_size > 5000
    finally:
        shutil.rmtree(ep_dir, ignore_errors=True)


def test_blenderkit_exporter_specs_and_manifest_roundtrip(tmp_path: Path) -> None:
    import json
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import export_blenderkit_glbs as ex

    car_spec = ex.slug_to_model_spec(Path("lamborghini-revuelto-super-car_2K_7ab7abe8.blend"))
    grass_spec = ex.slug_to_model_spec(Path("wild-grass-with-clover_2K_9000.blend"))
    assert car_spec is not None and car_spec[0] == "car_super"
    assert grass_spec is None

    mp = tmp_path / "manifest.json"
    ex.register_glb_in_manifest(mp, key="car_super", glb_filename="car_super.glb", target_height=1.35, aliases=["supercar"])
    loaded = json.loads(mp.read_text(encoding="utf-8"))
    assert loaded["models"]["car_super"]["file"] == "car_super.glb"


def test_preview_only_ui_and_finalize_endpoint(tmp_path: Path, monkeypatch) -> None:
    from fastapi.testclient import TestClient
    import creatoros.web as web_mod
    from creatoros.db import JobStore
    from creatoros.models import JobStatus

    assert 'id="preview-only-input"' in web_mod.STUDIO_HTML
    assert "/finalize-video" in web_mod.STUDIO_HTML

    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "web.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    store = JobStore(cfg.db_path)
    jdir = tmp_path / "out" / "prev-job"
    jdir.mkdir(parents=True, exist_ok=True)
    store.create_job("prev-job", "Preview test", jdir)
    store.update_status("prev-job", JobStatus.ASSETS_READY)
    (jdir / "job_meta.json").write_text('{"story_mode":"auto","language":"hinglish","voice":"Puck","visual_style":"ricks_v11"}', encoding="utf-8")
    (jdir / "final_video.mp4").write_bytes(b"stale")

    calls: list[tuple] = []

    class _FakeExecutor:
        def submit(self, fn, *args, **kwargs):
            calls.append(args)
            return None

    monkeypatch.setattr(web_mod, "ThreadPoolExecutor", lambda *a, **kw: _FakeExecutor())

    app = web_mod.create_app(cfg)
    client = TestClient(app)
    r_prev = client.post("/api/jobs", json={"topic": "Airplane pinhole test", "preview_only": True})
    assert r_prev.status_code == 200 and r_prev.json()["queued"] is True
    assert calls[0][-1] is True  # preview_only=True queued

    resp = client.post("/api/jobs/prev-job/finalize-video")
    assert resp.status_code == 200
    assert resp.json()["queued"] is True
    assert not (jdir / "final_video.mp4").exists()
    assert calls[1][-1] is False  # preview_only=False on finalize!
