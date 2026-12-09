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
