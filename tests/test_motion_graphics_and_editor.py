"""Tests & real MP4 render verification for Phase 4 MotionGraphicsEngine & EditingEngine."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from creatoros.animation_editor import _format_hud_badge, build_edit_plan, render_and_assemble_scenes
from creatoros.config import Settings
from creatoros.ffmpeg_utils import probe_media_duration
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    SceneType,
    StoryboardBeat,
    VideoScript,
    WordTimestamp,
)
from creatoros.motion_graphics import render_motion_graphics_shot
from creatoros.story_architect import MOTION_TEMPLATES
from creatoros.visual_router import STYLE_BIBLES


def _paint_test_plate(plate_p: Path, depth_p: Path) -> None:
    w, h = 720, 1280
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    r = np.broadcast_to(np.clip(20 + 180 * np.exp(-((x - 0.5) ** 2 + (y - 0.35) ** 2) * 14), 0, 255), (h, w)).astype(np.uint8)
    g = np.broadcast_to(np.clip(30 + 140 * y, 0, 255), (h, w)).astype(np.uint8)
    b = np.broadcast_to(np.clip(70 + 130 * (1 - y), 0, 255), (h, w)).astype(np.uint8)
    Image.fromarray(np.stack([r, g, b], axis=-1), mode="RGB").save(plate_p, "PNG")
    dep = np.tile(np.linspace(20, 235, h, dtype=np.uint8)[:, None], (1, w))
    Image.fromarray(dep, mode="L").save(depth_p, "PNG")


def test_render_orbital_and_physics_and_hybrid_assembly(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None)
    bible = STYLE_BIBLES["dark_cosmos_slate"].to_dict()
    assert len(MOTION_TEMPLATES) == 7

    # 1. Real 30fps MP4 render of orbital_mechanics
    orb_mp4 = tmp_path / "orbital.mp4"
    render_motion_graphics_shot(
        template="orbital_mechanics",
        motion_params={"stat_label": "LIGHT & GRAVITY DELAY", "stat_value": "8 MIN 20 SEC", "vanish_at": 0.32, "gravity_snap_at": 0.62},
        style_bible=bible,
        out_mp4=orb_mp4,
        duration_sec=2.0,
        width=720,
        height=1280,
        fps=30,
        settings=cfg,
    )
    assert orb_mp4.exists() and orb_mp4.stat().st_size > 25_000
    assert abs(probe_media_duration(cfg.resolve_ffprobe(), orb_mp4) - 2.0) < 0.2

    # 2. Full EditingEngine assembly with motion_gfx + hybrid (depth parallax + transparent canvas overlay)
    plate_p = tmp_path / "plate.png"
    depth_p = tmp_path / "depth.png"
    _paint_test_plate(plate_p, depth_p)

    script = VideoScript(
        topic="What if the Sun vanished?",
        title_candidates=["Sun Vanishes"],
        description="Orbital timing test",
        hook_summary="No sun left.",
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narration="Earth flies off at 30 km/s.",
                scene_type=SceneType.STAT_CALLOUT,
                visual_medium="motion_gfx",
                motion_template="orbital_mechanics",
                stat_label="ORBITAL ESCAPE",
                stat_value="30 KM/S",
                camera="dolly_push",
                transition="match_cut",
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narration="Temperature plunges down.",
                scene_type=SceneType.STAT_CALLOUT,
                visual_medium="hybrid",
                motion_template="scientific_comparison",
                motion_params={"left_label": "SUN", "left_value": 15, "right_label": "1 YR", "right_value": -73, "unit": "°C"},
                camera="dolly_push",  # deliberately same as beat_1 to verify anti-repeat rotation!
                transition="whip_pan",
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narration="Cosmic scale zooms outward.",
                scene_type=SceneType.OUTRO_LOOP,
                visual_medium="motion_gfx",
                motion_template="scale_zoom",
                motion_params={"exp_start": 3, "exp_end": 11, "scale_caption": "ORBITAL RADIUS"},
                camera="dolly_pull",
                transition="cross_dissolve",
            ),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=1.5, duration_sec=1.5, audio_path=str(tmp_path / "a1.wav"), words=[WordTimestamp(word="30", start=0.4, end=0.7)]),
        AlignedBeat(beat_id="beat_2", start_sec=1.5, end_sec=3.0, duration_sec=1.5, audio_path=str(tmp_path / "a2.wav")),
        AlignedBeat(beat_id="beat_3", start_sec=3.0, end_sec=4.5, duration_sec=1.5, audio_path=str(tmp_path / "a3.wav")),
    ]
    manifest = {
        "style_bible": bible,
        "assets": [
            {"beat_id": "beat_1", "chosen_medium": "motion_gfx", "motion_template": "orbital_mechanics", "motion_params": {"stat_value": "30 KM/S"}},
            {"beat_id": "beat_2", "chosen_medium": "hybrid", "motion_template": "scientific_comparison", "image_path": str(plate_p), "depth_path": str(depth_p), "motion_params": script.beats[1].motion_params},
            {"beat_id": "beat_3", "chosen_medium": "motion_gfx", "motion_template": "scale_zoom", "motion_params": script.beats[2].motion_params},
        ],
    }

    plan = build_edit_plan(script, aligned, manifest)
    assert plan[1]["camera"] != plan[0]["camera"]  # anti-repeat camera rotation works!
    assert plan[0]["emphasis_tokens"] == ["30"]

    stitched, records = render_and_assemble_scenes(
        script,
        aligned,
        manifest,
        tmp_path,
        aspect_ratio=AspectRatio.SHORTS,
        settings=cfg,
        xfade_sec=0.18,
    )
    assert stitched.exists()
    total_dur = probe_media_duration(cfg.resolve_ffprobe(), stitched)
    assert abs(total_dur - 4.5) < 0.25, f"Expected ~4.50s exact sync duration, got {total_dur}"
    assert len(records) == 3


def test_scientific_comparison_string_values_and_hud_badge(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None)
    bible = STYLE_BIBLES["dark_cosmos_slate"].to_dict()
    assert _format_hud_badge(StoryboardBeat(beat_id="b1", narration="Line test here.", scene_type=SceneType.STAT_CALLOUT, stat_value="0%")) == ""
    assert _format_hud_badge(StoryboardBeat(beat_id="b1", narration="Line test here.", scene_type=SceneType.STAT_CALLOUT, stat_label="PHOTOSYNTHESIS", stat_value="0%")) == "PHOTOSYNTHESIS: 0%"

    comp_mp4 = tmp_path / "comp_str.mp4"
    render_motion_graphics_shot(
        template="scientific_comparison",
        motion_params={
            "left_label": "SUNLIGHT",
            "left_value": "8 min 20 sec",
            "right_label": "GRAVITY",
            "right_value": "8 min 20 sec",
            "unit": "",
        },
        style_bible=bible,
        out_mp4=comp_mp4,
        duration_sec=1.2,
        width=540,
        height=960,
        fps=24,
        settings=cfg,
    )
    assert comp_mp4.exists() and comp_mp4.stat().st_size > 15_000
    import subprocess
    png = tmp_path / "bar_check.png"
    subprocess.run(
        [str(cfg.resolve_ffmpeg()), "-y", "-ss", "0.9", "-i", str(comp_mp4), "-frames:v", "1", str(png)],
        capture_output=True,
        check=True,
    )
    arr = np.asarray(Image.open(png).convert("RGB"), dtype=np.float32)
    # Bar zone roughly y in [34%..57%], left bar center x ~ 32%
    bar_zone = arr[int(arr.shape[0] * 0.36) : int(arr.shape[0] * 0.56), int(arr.shape[1] * 0.22) : int(arr.shape[1] * 0.42)]
    assert float(np.mean(bar_zone)) > 45.0, "Expected visible comparison bar (NaN guard regression)"
