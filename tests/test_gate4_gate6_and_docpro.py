"""Tests for Gate 4 Animation Motion QA, Gate 6 Final MP4 QA & Documentary Pro web API."""
from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from creatoros.config import Settings
from creatoros.models import AlignedBeat
from creatoros.motion_graphics import render_motion_graphics_shot
from creatoros.qa import evaluate_animation_motion_qa, evaluate_final_video_gate6
from creatoros.visual_router import STYLE_BIBLES
from creatoros.web import create_app


def test_gate4_detects_frozen_vs_moving_clip(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None)
    ff = str(cfg.resolve_ffmpeg())
    bible = STYLE_BIBLES["dark_cosmos_slate"].to_dict()

    # 1. Real animated clip -> PASS
    moving_mp4 = tmp_path / "moving.mp4"
    render_motion_graphics_shot(
        template="orbital_mechanics",
        motion_params={"stat_value": "8 MIN 20 SEC"},
        style_bible=bible,
        out_mp4=moving_mp4,
        duration_sec=1.5,
        width=720,
        height=1280,
        fps=30,
        settings=cfg,
    )
    # 2. Pure static/frozen dark blue clip -> FAIL frozen_animation
    frozen_mp4 = tmp_path / "frozen.mp4"
    subprocess.run(
        [
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x102030:s=720x1280:r=30:d=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(frozen_mp4),
        ],
        check=True,
    )

    beats = [
        AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=1.5, duration_sec=1.5, audio_path=str(tmp_path / "a1.wav")),
        AlignedBeat(beat_id="b2", start_sec=1.5, end_sec=3.0, duration_sec=1.5, audio_path=str(tmp_path / "a2.wav")),
    ]
    g4 = evaluate_animation_motion_qa(
        [
            {"beat_id": "b1", "clip_path": str(moving_mp4), "expected_duration_sec": 1.5, "actual_duration_sec": 1.5},
            {"beat_id": "b2", "clip_path": str(frozen_mp4), "expected_duration_sec": 1.5, "actual_duration_sec": 1.5},
        ],
        beats,
        settings=cfg,
    )
    assert g4["passed"] is False
    b1_row = next(r for r in g4["per_clip"] if r["beat_id"] == "b1")
    b2_row = next(r for r in g4["per_clip"] if r["beat_id"] == "b2")
    assert b1_row["passed"] is True
    assert b1_row["motion_delta"] >= 0.35
    assert b2_row["passed"] is False
    assert any("frozen_animation" in i for i in b2_row["issues"])


def test_gate6_final_video_checks_av_sync_subs_and_audio(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None)
    ff = str(cfg.resolve_ffmpeg())
    bible = STYLE_BIBLES["dark_cosmos_slate"].to_dict()

    vid_only = tmp_path / "v.mp4"
    render_motion_graphics_shot(
        template="scale_zoom",
        motion_params={"exp_start": 1, "exp_end": 9},
        style_bible=bible,
        out_mp4=vid_only,
        duration_sec=1.5,
        width=720,
        height=1280,
        fps=30,
        settings=cfg,
    )
    final_mp4 = tmp_path / "final.mp4"
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-i", str(vid_only),
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100:duration=1.5",
            "-af", "volume=0.25",
            "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", "-shortest", str(final_mp4),
        ],
        check=True,
    )
    ass_p = tmp_path / "subs.ass"
    ass_p.write_text("[Script Info]\nPlayResX: 720\nPlayResY: 1280\n[Events]\nDialogue: 0,0:00:00.00,0:00:01.40,Default,,0,0,0,,Sun fades\n", encoding="utf-8")

    beats = [AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=1.5, duration_sec=1.5, audio_path=str(tmp_path / "a.wav"))]
    rep = evaluate_final_video_gate6(final_mp4, beats, ass_p, settings=cfg)
    assert rep["passed"] is True, rep
    assert rep["metrics"]["sync_drift_sec"] < 0.3


def test_web_ui_lists_documentary_pro_and_retention_route(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, db_path=tmp_path / "web.db", output_dir=tmp_path / "out", cache_dir=tmp_path / "cache")
    app = create_app(cfg)
    client = TestClient(app)
    html = client.get("/").text
    assert 'value="documentary_pro"' in html
    assert 'id="duration-input"' in html
    resp = client.post("/api/jobs/nonexistent_id/retention-feedback", json={"avg_view_duration_sec": 30.0, "video_duration_sec": 55.0})
    assert resp.status_code == 404


def test_documentary_production_review_avoids_cartoon_blockers(tmp_path: Path) -> None:
    import json
    from creatoros.models import SceneType, StoryboardBeat, VideoScript
    from creatoros.qa import evaluate_documentary_production_review

    wd = tmp_path / "doc_job"
    (wd / "assets_pro").mkdir(parents=True)
    (wd / "script_qa.json").write_text(json.dumps({"passed": True, "structural_score": 96, "issues": []}), encoding="utf-8")
    (wd / "assets_pro" / "assets_manifest.json").write_text(
        json.dumps({
            "gate3_passed": True,
            "failed_beats": [],
            "assets": [
                {"beat_id": "beat_1", "chosen_medium": "blender_3d", "motion_template": "", "qa_score": 100, "qa_passed": True, "qa_notes": []},
                {"beat_id": "beat_2", "chosen_medium": "motion_gfx", "motion_template": "physics_diagram", "qa_score": 100, "qa_passed": True, "qa_notes": []},
            ],
        }),
        encoding="utf-8",
    )
    (wd / "gate4_animation_qa.json").write_text(json.dumps({"passed": True, "score": 100, "per_clip": [{"beat_id": "beat_1", "passed": True}, {"beat_id": "beat_2", "passed": True}], "issues": []}), encoding="utf-8")
    (wd / "gate6_final_qa.json").write_text(json.dumps({"passed": True, "issues": []}), encoding="utf-8")

    sc = VideoScript(
        topic="Test physics",
        title_candidates=["क्या होगा?"],
        description="desc",
        hook_summary="hook",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Sochiye agar aisa ho?", scene_type=SceneType.HOOK_CARD, visual_medium="blender_3d"),
            StoryboardBeat(beat_id="beat_2", narration="Physics explain karta hai.", scene_type=SceneType.STAT_CALLOUT, visual_medium="motion_gfx"),
            StoryboardBeat(beat_id="beat_3", narration="Yahi asli science hai.", scene_type=SceneType.OUTRO_LOOP, visual_medium="ai_25d"),
        ],
    )
    rev = evaluate_documentary_production_review(sc, None, wd)
    assert rev.approved_for_publish is True
    assert rev.overall_score >= 90
    assert not any("office_desk" in b for b in rev.blockers)
