"""Tests for Hybrid 3D Simulation + 2.5D Depth-Parallax Cinema Engine."""
from __future__ import annotations

from pathlib import Path

from creatoros.blender_cinema import _build_blender_batch_script, _parse_shot_bpy_blocks, _render_hud_png
from creatoros.config import Settings
from creatoros.depth_parallax_renderer import CAMERA_PRESETS, RENDER_DEPTH_MJS
from creatoros.hybrid_director import build_hybrid_shot_plan
from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript, VisualStyle


def test_visual_style_has_hybrid_cinema() -> None:
    assert VisualStyle.HYBRID_CINEMA.value == "hybrid_cinema"
    assert VisualStyle("hybrid_cinema") is VisualStyle.HYBRID_CINEMA


def test_hybrid_director_plans_deep_ocean_and_freeze_shots(tmp_path: Path) -> None:
    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="What if everyone on Earth suddenly froze in the rain for 10 seconds?",
            setting="city_street",
            story_objects=["rain", "car"],
            scene_type=SceneType.TIMELINE_CARD,
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration="At 11,000 meters down in the Mariana Trench, crushing water pressure hits 1,100 ATM.",
            setting="xray_cutaway",
            story_objects=["submarine", "pressure_hull"],
            scene_type=SceneType.TIMELINE_CARD,
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration="Deep ocean submersibles explore glowing hydrothermal vents in total darkness.",
            setting="deep_ocean",
            story_objects=["submersible"],
            scene_type=SceneType.TIMELINE_CARD,
        ),
    ]
    script = VideoScript(
        topic="Extreme Physics",
        title_candidates=["Extreme Physics"],
        description="Test",
        hook_summary="Freeze",
        beats=beats,
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="a.wav"),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.5, duration_sec=3.5, audio_path="a.wav"),
        AlignedBeat(beat_id="beat_3", start_sec=6.5, end_sec=10.0, duration_sec=3.5, audio_path="a.wav"),
    ]
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="")
    plan = build_hybrid_shot_plan(script, aligned, cfg, max_shot_sec=2.6)
    shots = plan["shots"]
    # 3 beats > 2.6s each subdivide into crisp <= 2.6s sub-shots for dynamic pacing
    assert len(shots) == 6
    assert all(s["duration"] <= 2.6 for s in shots)
    assert shots[0]["particles"] == "rain"
    assert shots[0]["freeze_particles"] is True
    assert any(s["env_preset"] == "xray_cutaway" and s["mode"] == "blender_cg" for s in shots if s["beat_id"] == "beat_2")
    assert any(s["env_preset"] == "deep_ocean" and s["particles"] == "bubbles" for s in shots if s["beat_id"] == "beat_3")


def test_hud_png_and_blender_batch_compile(tmp_path: Path) -> None:
    blocks = _parse_shot_bpy_blocks(
        "=== SHOT shot_01 ===\n```python\nm = mk_mat('Blue', base=(0.1, 0.4, 0.9))\nadd_box(mat=m)\n```\n=== END SHOT ===\n"
        "=== SHOT shot_02 ===\nadd_text('10 SEC')\n=== END SHOT ==="
    )
    assert set(blocks.keys()) == {"shot_01", "shot_02"}
    assert "```" not in blocks["shot_01"]
    hud = _render_hud_png("11,000M DEEP", "#00e5ff", 540, 960, tmp_path / "hud.png")
    assert hud.exists() and hud.stat().st_size > 500
    shots = [
        {
            "shot_id": "shot_01",
            "mode": "blender_cg",
            "env_preset": "deep_ocean",
            "duration": 2.0,
            "accent_color": "#00d4ff",
            "glb_paths": [],
        },
        {
            "shot_id": "shot_02",
            "mode": "depth_parallax",
            "env_preset": "xray_cutaway",
            "duration": 2.0,
            "accent_color": "#ff3344",
            "glb_paths": [],
        },
    ]
    code = _build_blender_batch_script(shots, tmp_path / "assets", width=540, height=960)
    compile(code, "<blender_batch>", "exec")
    assert RENDER_DEPTH_MJS.exists()
    assert "dolly_zoom_tension" in CAMERA_PRESETS
