"""End-to-end regression tests for RicksClips visual fidelity, prop builders, HUD hygiene, and cast diversity."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from creatoros.config import Settings
from creatoros.models import (
    AlignedBeat,
    CharacterSpec,
    PropPrimitive,
    SceneType,
    StoryboardBeat,
    VideoScript,
)
from creatoros.qa import evaluate_final_video_frames
from creatoros.ricks_v11_architect import (
    _build_story_hud_events,
    _resolve_dynamic_sheet_cast,
    _sanitize_v11_puppet,
    build_deterministic_set_js,
    resolve_v11_puppet,
)
from creatoros.ricks_v11_renderer import RicksV11Renderer


def _make_grid_script() -> tuple[VideoScript, list[AlignedBeat]]:
    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="Teen second ka blackout, phir har traffic signal laal ho gaya!",
            caption="Har signal laal!",
            scene_type=SceneType.HOOK_CARD,
            setting="city_avenue",
            biome="town_street",
            action="recoil",
            mood="shocked",
            story_objects=["traffic_light", "car"],
            custom_props=[
                PropPrimitive(shape="sphere", label="Driver Head", color="#ffccaa", x=1.0, y=1.2, z=-1.0),
                PropPrimitive(shape="cylinder", label="TRAFFIC POLE", color="#334155", x=0.5, y=1.0, z=-1.0),
            ],
            cast=[CharacterSpec(name="Driver", role="driver"), CharacterSpec(name="Mechanic", role="electrician")],
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration="Mechanical clockwork relay box ke andar ek chhota timer ghoom raha hai.",
            caption="Relay timer gear!",
            scene_type=SceneType.DIAGRAM_SPLIT,
            setting="xray_cutaway",
            biome="town_street",  # stale biome tag must NOT override xray_cutaway
            action="inspect",
            mood="curious",
            story_objects=["gear_box", "clock"],
            cast=[],
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration="Driver ne car ke paas khade hokar signal box band kiya aur sab theek ho gaya.",
            caption="Problem solved!",
            scene_type=SceneType.OUTRO_LOOP,
            setting="city_avenue",
            biome="town_street",
            action="point",
            mood="happy",
            story_objects=["traffic_light", "car"],
            cast=[CharacterSpec(name="Driver", role="driver")],
        ),
    ]
    script = VideoScript(
        topic="Jab city ki power grid 3 sec ke liye blackout ho, traffic lights kaise react karte?",
        title_candidates=["Power grid blackout aur traffic lights ka secret!"],
        description="Grid blackout mystery",
        hook_summary="3 sec blackout!",
        beats=beats,
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="b1.wav", subtitle_text="Har signal laal!"),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.2, duration_sec=3.2, audio_path="b2.wav", subtitle_text="Relay timer gear!"),
        AlignedBeat(beat_id="beat_3", start_sec=6.2, end_sec=9.0, duration_sec=2.8, audio_path="b3.wav", subtitle_text="Problem solved!"),
    ]
    return script, aligned


def test_traffic_light_story_no_wall_clock_no_fun_time_hud() -> None:
    script, aligned = _make_grid_script()
    js_street = build_deterministic_set_js(
        "city_street",
        {"kind": "street", "light": "day", "biome": "town_street"},
        script,
        [script.beats[0]],
    )
    assert "sculpt.trafficSignal" in js_street
    assert "anchors.traffic_light" in js_street
    assert "anchors.driver_door" in js_street
    assert "sculpt.wallClock" not in js_street
    assert "Driver Head" not in js_street

    huds = _build_story_hud_events(script, aligned)
    assert not any(h.get("kind") == "clock_compare" or h.get("left_label") == "FUN TIME" for h in huds)


def test_xray_cutaway_never_drops_into_town_street_or_airplane_window() -> None:
    script, _ = _make_grid_script()
    js_cut = build_deterministic_set_js(
        "xray_cutaway",
        {"kind": "xray_cutaway", "light": "studio_dark", "biome": "town_street"},
        script,
        [script.beats[1]],
    )
    assert 'zone: "xray_cutaway"' in js_cut
    assert "sculpt.mechanismCutaway" in js_cut
    assert "sculpt.layeredWindowCutaway" not in js_cut


def test_sheet_puppet_diversity_accepts_full_roster() -> None:
    assert _resolve_dynamic_sheet_cast("dj") is True
    assert _resolve_dynamic_sheet_cast("philosopher") is True
    assert _sanitize_v11_puppet("cast:dj", name="DJ", topic="music festival") == "cast:dj"
    assert _sanitize_v11_puppet("cast:khoddeder2", name="Random", topic="office") != "cast:khoddeder2"
    assert _sanitize_v11_puppet("cast:programmer", name="Commuter", topic="subway doors") == "form:standard"
    p_drv, _ = resolve_v11_puppet("Truck Driver", role="driver", topic="highway")
    assert p_drv == "cast:railway"
    p_elec, _ = resolve_v11_puppet("Grid Tech", role="electrician", topic="grid blackout")
    assert p_elec == "cast:construction"


def test_critique_repair_strips_false_clock_hud_instead_of_adding_fun_time(tmp_path: Path) -> None:
    script, aligned = _make_grid_script()
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c")
    renderer = RicksV11Renderer(settings=cfg)
    ep_dir = tmp_path / "ep"
    (ep_dir / "sets").mkdir(parents=True, exist_ok=True)
    film = {
        "fps": 30,
        "end": {"s": 6.5},
        "places": {"city_street": {"set": "city_street", "light": "day", "sky_kind": "clear-day"}},
        "takes": [{"id": "t1", "place": "city_street", "stations": [{"at": 0, "pos": [0, -3, 1.3], "aim": [0, 1, 1], "lens": 22}]}],
        "acts": [{"who": "actor_0", "at": 0, "pos": [-0.5, 0.8, 0.0], "pose": "point_out", "face": "k:standard", "visible": True}],
        "hud_events": [{"kind": "clock_compare", "s": 0.0, "until": 3.0, "left_label": "FUN TIME", "right_label": "WAITING"}],
    }
    (ep_dir / "film.json").write_text(json.dumps(film), encoding="utf-8")
    (ep_dir / "sets" / "city_street.js").write_text("// stub", encoding="utf-8")

    # Skip heavy node/playwright plan gates & frame checks in this unit test
    renderer.run_plan_gates = lambda *a, **kw: {"passed": True, "fails": 0}  # type: ignore[method-assign]
    renderer.run_frame_checks = lambda *a, **kw: {"summary": {"fail": 0, "pass": 1}}  # type: ignore[method-assign]

    crit = {
        "flagged_beats": [
            {
                "beat_id": "beat_1",
                "issue": "Characters are static and react to a clock instead of a proper traffic light as narrated.",
                "recommended_objects": ["traffic_light"],
            }
        ]
    }
    changes = renderer.apply_critique_fixes_to_film_json(ep_dir, script, aligned, crit)
    updated_film = json.loads((ep_dir / "film.json").read_text(encoding="utf-8"))
    assert "beat_1:removed_wrong_clock_hud" in changes
    assert not any(h.get("left_label") == "FUN TIME" for h in (updated_film.get("hud_events") or []))


def test_frame_audit_fails_when_two_beats_flagged(tmp_path: Path) -> None:
    from PIL import Image

    vis_dir = tmp_path / "visuals"
    ff_dir = vis_dir / "final_frames"
    ff_dir.mkdir(parents=True, exist_ok=True)
    for bid in ("beat_1", "beat_2"):
        Image.new("RGB", (64, 64), (10, 10, 10)).save(ff_dir / f"{bid}.jpg")
    script, aligned = _make_grid_script()
    fake_mp4 = tmp_path / "final.mp4"
    fake_mp4.write_bytes(b"mp4")
    rep = evaluate_final_video_frames(script, aligned, fake_mp4, vis_dir, use_vision=False)
    assert rep["passed"] is False and len(rep["flagged_beats"]) == 2


def test_sculpt3d_and_zones3d_esm_syntax() -> None:
    for p in (
        "ricksclips-v11-kit/templates/threejs_film/sculpt3d.mjs",
        "ricksclips-v11-kit/templates/threejs_film/zones3d.mjs",
        "ricksclips-v11-kit/templates/threejs_film/film.js",
        "ricksclips-v11-kit/templates/threejs_film/look3d.mjs",
    ):
        res = subprocess.run(["node", "--check", p], capture_output=True, text=True, check=False)
        assert res.returncode == 0, res.stderr


def test_control_room_place_never_leaks_town_street() -> None:
    from creatoros.ricks_v11_architect import build_deterministic_set_js

    script, _ = _make_grid_script()
    js_ctrl = build_deterministic_set_js(
        "place_control",
        {"kind": "control_room", "light": "interior", "set_brief": "city grid control room"},
        script,
        script.beats,
    )
    assert "'control_room'" in js_ctrl or '"control_room"' in js_ctrl
    assert "'town_street'" not in js_ctrl and '"town_street"' not in js_ctrl


def test_film_post_dof_and_celyxi_lighting_calibrated() -> None:
    from creatoros.ricks_v11_architect import _push_actor_clear_of_props, build_v11_film_package

    script, aligned = _make_grid_script()
    film_dict, _, _ = build_v11_film_package(script, aligned, settings=None)
    assert film_dict["post"]["dof"] >= 1.0
    st0 = film_dict["takes"][0]["stations"][0]
    assert st0["hold"] <= 0.12
    # Standing actor never lands inside front sightline of a room chair
    pushed = _push_actor_clear_of_props([0.10, 0.20, 0.0], {"chair_seat": [0.08, 0.92, 0.46]}, {}, is_seated=False)
    assert abs(pushed[0] - 0.08) >= 0.78
    film_js = Path("ricksclips-v11-kit/templates/threejs_film/film.js").read_text(encoding="utf-8")
    assert "dir: [4, 8, 6]" in film_js
    assert "m.isShaderMaterial" in film_js
    assert "st.tilt_x" in film_js and "st.submerge" in film_js
    sculpt_js = Path("ricksclips-v11-kit/templates/threejs_film/sculpt3d.mjs").read_text(encoding="utf-8")
    assert "Array.isArray(rows)" in sculpt_js


def test_expanded_glb_manifest_has_37_models() -> None:
    mf = json.loads(Path("assets/models/manifest.json").read_text(encoding="utf-8"))
    models = mf["models"]
    assert len(models) >= 37
    for req in ("train", "bridge", "suv", "motorcycle", "street_traffic_light", "gear_assembly"):
        assert req in models
        assert Path("assets/models", models[req]["file"]).exists()


def test_fake_physics_topics_blocked_and_sculpted_mountains_present() -> None:
    from creatoros.llm import is_coherent_topic_premise

    ok, _ = is_coherent_topic_premise("Ek truck driver tire pe chalk lagata, friction kam, fuel consumption aadha, kaise?")
    assert ok is False
    zones_js = Path("ricksclips-v11-kit/templates/threejs_film/zones3d.mjs").read_text(encoding="utf-8")
    assert "addMountainRange(" in zones_js
    assert "new THREE.ConeGeometry" not in zones_js
    sculpt_js = Path("ricksclips-v11-kit/templates/threejs_film/sculpt3d.mjs").read_text(encoding="utf-8")
    assert "bystander|pedestrian|mechanic" in sculpt_js
