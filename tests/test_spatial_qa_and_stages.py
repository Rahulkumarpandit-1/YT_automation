"""Unit tests for Phase 2-4 Blender stage routing, word-trigger sync, and spatial QA."""
from __future__ import annotations

from creatoros import blender_stages
from creatoros.models import AlignedBeat, SceneType, WordTimestamp
from creatoros.spatial_qa import attach_word_sync_to_manifest, compute_word_trigger_u, evaluate_spatial_telemetry


def test_stage_routing_and_word_trigger_sync() -> None:
    st_anat, _ = blender_stages.pick_stage_for_topic("What happens to your heart during fear?")
    assert st_anat == "anatomy_cutaway"

    st_town, _ = blender_stages.pick_stage_for_topic(
        "City power blackout",
        "Traffic signal fails at intersection while underground grid cable overloads",
    )
    assert st_town == "town_street_stage"

    st_air, hero_air = blender_stages.pick_stage_for_topic("Why airplane windows have a tiny pinhole?")
    assert st_air == "engineering_machine"
    assert hero_air is None  # uses rich swept-wing beveled aircraft rig instead of 9KB primitive

    ab = AlignedBeat(
        beat_id="beat_5",
        narration="20 मिलीसेकंड में सबमरीन इम्प्लोड हो जाती है",
        scene_type=SceneType.STAT_CALLOUT,
        audio_path="",
        start_sec=10.0,
        end_sec=14.0,
        duration_sec=4.0,
        words=[
            WordTimestamp(word="20", start=10.1, end=10.5),
            WordTimestamp(word="millisecond", start=10.5, end=11.1),
            WordTimestamp(word="mein", start=11.1, end=11.3),
            WordTimestamp(word="implode", start=12.6, end=13.2),
        ],
    )
    u, kw = compute_word_trigger_u(ab)
    assert kw == "20"
    assert 0.16 <= u <= 0.84

    manifest = {"assets": [{"beat_id": "beat_5", "motion_params": {"shot_role": "implosion_climax"}}]}
    attach_word_sync_to_manifest(manifest, [ab])
    assert manifest["assets"][0]["motion_params"]["impact_u"] == u


def test_spatial_telemetry_validation() -> None:
    ok, issues = evaluate_spatial_telemetry({"visible_meshes": 5, "points_in_front": 20, "hero_screen_coverage": 0.42, "lights": 3})
    assert ok is True and issues == []

    bad, b_issues = evaluate_spatial_telemetry({"visible_meshes": 0, "points_in_front": 0, "hero_screen_coverage": 0.01, "lights": 0})
    assert bad is False
    assert len(b_issues) == 4


def test_space_cosmos_stage_and_media_cleanup(tmp_path) -> None:
    from creatoros.config import Settings
    from creatoros.youtube_publisher import cleanup_job_media

    st_space, _ = blender_stages.pick_stage_for_topic("What if an asteroid hit the Moon?")
    assert st_space == "space_cosmos"
    plan = blender_stages.stage_shot_plan("space_cosmos", 0, 6, "Asteroid strikes Moon", "Impact crater")
    assert plan["stage_name"] == "space_cosmos"
    assert plan["hud_left_label"] == "VELOCITY"

    cfg = Settings(workspace_dir=tmp_path, output_dir=tmp_path / "output", db_path=tmp_path / "t.db")
    jdir = cfg.output_dir / "demo-job-1"
    (jdir / "clips_pro").mkdir(parents=True, exist_ok=True)
    (jdir / "clips_pro" / "b1.mp4").write_bytes(b"12345")
    (jdir / "final_video.mp4").write_bytes(b"1234567890")
    (jdir / "script.json").write_text("{}", encoding="utf-8")
    (jdir / "thumbnail.png").write_bytes(b"png")

    freed_up = cleanup_job_media("demo-job-1", jdir, settings=cfg, keep_meta=True)
    assert freed_up >= 15
    assert not (jdir / "final_video.mp4").exists()
    assert not (jdir / "clips_pro").exists()
    assert (jdir / "script.json").exists()
    assert (jdir / "thumbnail.png").exists()

    cleanup_job_media("demo-job-1", jdir, settings=cfg, keep_meta=False)
    assert not jdir.exists()
