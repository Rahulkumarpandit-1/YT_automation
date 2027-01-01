from __future__ import annotations

from pathlib import Path

import pytest

from creatoros.analytics_intelligence import (
    classify_checkpoint,
    compare_at_matched_age,
    record_snapshot,
)
from creatoros.experiment_tracker import list_experiments, seed_six_body_mystery_experiments
from creatoros.models import VideoScript
from creatoros.script_intelligence import evaluate_script, gate_script_or_raise


def _make_script(beats: list[dict], *, fact_notes: list[str] | None = None) -> VideoScript:
    return VideoScript.model_validate(
        {
            "topic": "Test Mystery",
            "title_candidates": ["Test Mystery"],
            "description": "Test desc",
            "hook_summary": beats[0]["narration"] if beats else "Hook",
            "fact_check_notes": fact_notes if fact_notes is not None else ["Verified anatomy source."],
            "beats": beats,
        }
    )


def test_tight_22s_good_script_passes_without_bloat() -> None:
    sc = _make_script([
        {"beat_id": "b1", "narration": "Paani mein ungliyan sikud kyun jaati hain?", "scene_type": "hook_card", "setting": "hand_macro", "camera": "macro_palm", "action": "submerge", "prop": "wrinkled_hand"},
        {"beat_id": "b2", "narration": "Sabko lagta hai skin paani peekar phoolti hai — par ye galat hai!", "scene_type": "diagram_split", "setting": "skin_cutaway", "camera": "cross_section", "action": "zoom", "prop": "epidermis"},
        {"beat_id": "b3", "narration": "Actually aapka nervous system blood vessels ko shrink karta hai.", "scene_type": "diagram_split", "setting": "nerve_cutaway", "camera": "track_in", "action": "pulse", "prop": "blood_vessel"},
        {"beat_id": "b4", "narration": "Bilkul tyre treads ki tarah, 5 minute mein grip tez karne ke liye!", "scene_type": "outro_loop", "setting": "hand_macro", "camera": "pull_back", "action": "grip", "prop": "wet_glass"},
    ])
    res = evaluate_script(sc, format_mode="shorts")
    assert res["passed"] is True
    assert res["overall_score"] >= 82.0
    assert res["failed_reasons"] == []
    assert res["total_words"] < 60  # never forced to stretch!


def test_bad_script_catches_cliche_spoiler_repetition_and_overclaim() -> None:
    sc = _make_script(
        [
            {"beat_id": "b1", "narration": "Hello everyone today we explain why wrinkles happen because skin nerves shrink fast in water", "scene_type": "hook_card"},
            {"beat_id": "b2", "narration": "Wrinkles happen because skin nerves shrink fast in water today", "scene_type": "diagram_split"},
            {"beat_id": "b3", "narration": "This is 100% proven miracle. Thanks for watching, like and subscribe!", "scene_type": "outro_loop"},
        ],
        fact_notes=[],
    )
    res = evaluate_script(sc, format_mode="shorts")
    assert res["passed"] is False
    joined = " | ".join(res["failed_reasons"])
    assert "opening_cliche_found" in joined
    assert "opening_hook_too_long" in joined
    assert "hook_visual_unconfigured" in joined
    assert "curiosity_gap_spoiled_in_hook" in joined
    assert "repetitive_beat" in joined
    assert "scientific_overclaim" in joined
    assert "generic_outro_filler" in joined
    with pytest.raises(ValueError):
        gate_script_or_raise(sc, format_mode="shorts")


def test_matched_age_cohorts_and_studio_provenance_preserved(tmp_path: Path) -> None:
    db = tmp_path / "intel.db"
    assert classify_checkpoint(4.3) == "latest"
    assert classify_checkpoint(24.0) == "24h"
    assert classify_checkpoint(32.0) == "24h"
    assert classify_checkpoint(70.0) == "72h"
    assert classify_checkpoint(168.0) == "7d"

    # Real API snapshot at 24h (Studio fields NULL)
    record_snapshot(
        db,
        youtube_video_id="vidA",
        checkpoint_label="24h",
        data_source="api_v3",
        title="Video A",
        age_hours=24.5,
        duration_sec=22.0,
        views=20000,
        likes=50,
        comments=1,
    )
    # Real Studio CSV overlay at 24h
    record_snapshot(
        db,
        youtube_video_id="vidA",
        checkpoint_label="24h",
        data_source="actual_studio",
        engaged_views=14200,
        viewed_vs_swiped_away_rate=0.83,
        avg_view_pct=100.0,
        shares=120,
        subscribers_gained=18,
    )
    # Re-run API snapshot with NULL Studio fields — MUST NOT erase Studio values!
    record_snapshot(
        db,
        youtube_video_id="vidA",
        checkpoint_label="24h",
        data_source="api_v3",
        views=21437,
        likes=49,
        comments=1,
    )
    # Different age (latest = 4h) must NOT pollute 24h comparison!
    record_snapshot(
        db,
        youtube_video_id="vidB",
        checkpoint_label="latest",
        data_source="api_v3",
        age_hours=4.3,
        views=1060,
        likes=6,
    )

    cohort_24 = compare_at_matched_age(db, "24h")
    assert len(cohort_24) == 1
    a = cohort_24[0]
    assert a["views"] == 21437
    assert a["viewed_vs_swiped_away_rate"] == 0.83
    assert a["engaged_views"] == 14200
    assert a["normalized"]["engaged_view_ratio"] == round(14200 / 21437, 3)
    assert a["normalized"]["shares_per_1k"] == round(120 / 21437 * 1000, 2)
    assert a["diagnosis"]["data_completeness"] == "complete"


def test_six_body_mystery_experiments_seed_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "exp.db"
    n1 = seed_six_body_mystery_experiments(db)
    n2 = seed_six_body_mystery_experiments(db)
    assert n1 == 6
    assert n2 == 0
    rows = list_experiments(db)
    assert len(rows) == 6
    assert all(r["pillar"] == "human_body_mysteries" for r in rows)
    assert [r["target_duration_band"] for r in rows] == ["22-28s", "22-28s", "22-28s", "22-28s", "30-36s", "30-36s"]
