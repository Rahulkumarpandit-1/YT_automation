"""Tests for Phase 3 Documentary Style Bible, VisualRouter & Gate 3 Asset QA."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from creatoros.config import Settings
from creatoros.fallbacks import begin_collection, current_events
from creatoros.models import AspectRatio, ResearchDossier, SceneType, StoryboardBeat, VideoScript
from creatoros.visual_router import (
    STYLE_BIBLES,
    VisualRouter,
    anchor_sdxl_prompt,
    inspect_still_asset_pixels,
    is_safe_blend_match,
    select_style_bible,
)


def _offline_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        db_path=tmp_path / "test.db",
        output_dir=tmp_path / "output",
        cache_dir=tmp_path / "cache",
        gemini_api_key="",
        groq_api_key="",
        openrouter_api_key="",
    )


def _paint_rich_image(path: Path, size: tuple[int, int] = (1080, 1920), seed: int = 1) -> None:
    rng = np.random.default_rng(seed)
    w, h = size
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    r = np.clip((40 + 180 * np.sin(x * 6 + seed) * y + rng.normal(0, 14, (h, w))), 0, 255).astype(np.uint8)
    g = np.clip((50 + 160 * np.cos(y * 5 + seed) + rng.normal(0, 12, (h, w))), 0, 255).astype(np.uint8)
    b = np.clip((90 + 140 * x + rng.normal(0, 12, (h, w))), 0, 255).astype(np.uint8)
    rgb = np.stack([r, g, b], axis=-1)
    Image.fromarray(rgb, mode="RGB").save(path, "PNG")


def _paint_depth_map(path: Path, size: tuple[int, int] = (1080, 1920)) -> None:
    w, h = size
    grad = np.tile(np.linspace(15, 240, h, dtype=np.uint8)[:, None], (1, w))
    Image.fromarray(grad, mode="L").save(path, "PNG")


def test_style_bible_and_prompt_sanitization() -> None:
    script = VideoScript(
        topic="What would happen if the Sun suddenly disappeared?",
        title_candidates=["Sun Vanishes"],
        description="Space documentary test",
        hook_summary="What if the Sun vanished?",
        music_mood="space_ambient",
        beats=[
            StoryboardBeat(beat_id="b1", narration="Line 1 here.", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="b2", narration="Line 2 here.", scene_type=SceneType.STAT_CALLOUT),
            StoryboardBeat(beat_id="b3", narration="Line 3 here.", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    bible = select_style_bible(script)
    assert bible.name == "dark_cosmos_slate"

    dirty_beat = StoryboardBeat(
        beat_id="b1",
        narration="Think about light.",
        scene_type=SceneType.HOOK_CARD,
        foreground_elements=["terrified astronaut"],
        background_elements=["extinguishing starfield"],
        lighting="cold cyan rim",
    )
    cleaned = anchor_sdxl_prompt(
        "A close-up of hands holding a speech bubble with Hindi text 'Comment karo!'",
        dirty_beat,
        bible,
    )
    assert "speech bubble" not in cleaned.lower()
    assert "close-up of hands" not in cleaned.lower()
    assert "terrified astronaut" in cleaned
    assert len(cleaned.split()) <= 50
    assert STYLE_BIBLES["dark_cosmos_slate"].accent_hex == "#38BDF8"


def test_gate3_pixel_qa_catches_black_and_duplicate_frames(tmp_path: Path) -> None:
    black_p = tmp_path / "black.png"
    Image.new("RGB", (1080, 1920), (0, 0, 0)).save(black_p, "PNG")
    res_b, sig_b = inspect_still_asset_pixels(black_p, min_width=720, min_height=1280)
    assert res_b["passed"] is False
    assert any("near_black_frame" in i for i in res_b["issues"])
    assert sig_b is not None

    rich_p = tmp_path / "rich.png"
    _paint_rich_image(rich_p, seed=7)
    res_r, sig_r = inspect_still_asset_pixels(rich_p, min_width=720, min_height=1280)
    assert res_r["passed"] is True, res_r

    dup_p = tmp_path / "dup.png"
    _paint_rich_image(dup_p, seed=7)
    res_d, _ = inspect_still_asset_pixels(dup_p, min_width=720, min_height=1280, prev_signature=sig_r)
    assert res_d["passed"] is False
    assert any("duplicate_composition" in i for i in res_d["issues"])


def test_visual_router_selective_retry_and_fallback_hygiene(tmp_path: Path) -> None:
    begin_collection()
    cfg = _offline_settings(tmp_path)
    router = VisualRouter(cfg)
    dossier = ResearchDossier(topic="Sun vanishes", canonical_title="Sun Vanishes", summary="Orbital physics summary.")
    script = VideoScript(
        topic="Sun vanishes",
        title_candidates=["What if Sun Vanishes?"],
        description="Test routing",
        hook_summary="No light left.",
        music_mood="space_ambient",
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narration="Morning turns black.",
                scene_type=SceneType.HOOK_CARD,
                visual_medium="ai_25d",
                visual_objective="Pitch black dawn skyline",
                image_prompt="Dark city horizon without sun",
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narration="Earth flies off orbit.",
                scene_type=SceneType.STAT_CALLOUT,
                visual_medium="motion_gfx",
                motion_template="orbital_mechanics",
                stat_value="30 km/s",
                visual_objective="Tangent velocity vector",
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narration="Strange wormhole ripples.",
                scene_type=SceneType.OUTRO_LOOP,
                visual_medium="blender_3d",
                visual_query="zzz_missing_mesh_asset_999",
                visual_objective="Rippling spacetime horizon",
            ),
        ],
    )

    calls: list[list[str]] = []

    def fake_gpu_runner(tasks: list[dict[str, Any]], *, skip_existing: bool = True) -> dict[str, Any]:
        calls.append([t["beat_id"] for t in tasks])
        for t in tasks:
            img_p = Path(t["out_image"])
            dep_p = Path(t["out_depth"])
            # First call for beat_1 writes a pure black bad frame; selective retry succeeds!
            if t["beat_id"] == "beat_1" and len(calls) == 1:
                Image.new("RGB", (1080, 1920), (1, 1, 1)).save(img_p, "PNG")
            else:
                _paint_rich_image(img_p, seed=int(t.get("seed", 1)))
            _paint_depth_map(dep_p)
        return {"device": "mock_cuda", "generated": len(tasks)}

    assets_dir = tmp_path / "assets"
    manifest = router.route_script(
        script,
        dossier,
        assets_dir,
        aspect_ratio=AspectRatio.SHORTS,
        use_vision_qa=False,
        max_retries=2,
        gpu_runner=fake_gpu_runner,
    )

    assert manifest["gate3_passed"] is True, manifest
    assert (assets_dir / "assets_manifest.json").exists()
    # Batch call #1 had beat_1 + beat_3 (beat_3 downgraded cleanly from blender_3d -> ai_25d)
    assert calls[0] == ["beat_1", "beat_3"]
    # Retry call #2 repaired ONLY beat_1!
    assert calls[1] == ["beat_1"]
    b1 = next(a for a in manifest["assets"] if a["beat_id"] == "beat_1")
    assert b1["retries"] == 1
    assert b1["qa_passed"] is True
    b2 = next(a for a in manifest["assets"] if a["beat_id"] == "beat_2")
    assert b2["chosen_medium"] == "motion_gfx"
    assert b2["motion_params"]["style_bible"]["name"] == "dark_cosmos_slate"
    b3 = next(a for a in manifest["assets"] if a["beat_id"] == "beat_3")
    assert b3["chosen_medium"] == "ai_25d"
    assert any("no_verified_blend_asset" in e.reason for e in current_events())


def test_blender_rig_exclusion_and_hook_framing() -> None:
    assert is_safe_blend_match(Path("blue-alien-rigged_2K_abc.blend"), "blue earth frozen planet") is False
    assert is_safe_blend_match(Path("sun-solar-sphere.blend"), "sun extinguishing star") is True

    hook_beat = StoryboardBeat(beat_id="beat_1", narrative_stage="hook", narration="Kya hoga?", scene_type=SceneType.HOOK_CARD)
    prompt = anchor_sdxl_prompt("Sun suddenly flickering above Earth", hook_beat, STYLE_BIBLES["dark_cosmos_slate"])
    assert "pitch-dark" in prompt.lower()
    assert len(prompt.split()) <= 50

    from creatoros.blender_bridge import find_matching_local_3d_asset
    from creatoros.blender_doc_scenes import pick_procedural_preset
    glb_sub = find_matching_local_3d_asset("planet earth globe")
    assert glb_sub is not None and glb_sub.name == "globe.glb"
    assert pick_procedural_preset("deep ocean submarine implosion hull") == "ocean_submarine"
    assert pick_procedural_preset("airplane cabin pinhole decompression") == "procedural_pressure_cutaway"
    assert pick_procedural_preset("power grid blackout city skyline") == "procedural_city_blackout"
    assert pick_procedural_preset("surface frost freezing earth ice") == "procedural_earth_freeze"
