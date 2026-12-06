"""Unit tests for SQLite JobStore state machine."""

from pathlib import Path

import pytest

from creatoros.db import JobStore
from creatoros.models import AspectRatio, JobStatus


def test_job_lifecycle(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "test.db")
    work_dir = tmp_path / "job1"

    rec = store.create_job("job-1", "Tacoma Narrows Bridge", work_dir, AspectRatio.SHORTS)
    assert rec.status == JobStatus.TOPIC_CREATED
    assert rec.retry_count == 0

    rec = store.update_status("job-1", JobStatus.RESEARCHED)
    assert rec.status == JobStatus.RESEARCHED

    rec = store.update_status("job-1", JobStatus.FAILED, error_message="boom", increment_retry=True)
    assert rec.status == JobStatus.FAILED
    assert rec.retry_count == 1
    assert rec.error_message == "boom"

    rec = store.update_status(
        "job-1",
        JobStatus.QA_PASSED,
        output_video_path=str(work_dir / "final.mp4"),
        error_message=None,
    )
    assert rec.status == JobStatus.QA_PASSED
    assert rec.output_video_path == str(work_dir / "final.mp4")
    assert len(store.list_jobs()) == 1


def test_update_unknown_job_raises(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "test.db")
    with pytest.raises(KeyError):
        store.update_status("missing", JobStatus.RESEARCHED)


def test_hook_telemetry_persistence_and_swipe_rate(tmp_path: Path) -> None:
    from creatoros.models import HookCandidate, HookTelemetryRecord

    store = JobStore(tmp_path / "hooks.db")
    cands = [
        HookCandidate(
            opener=f"Test oddity number {i}?",
            visual_element="glowing mug",
            curiosity=8,
            curiosity_reason="gap",
            specificity=7,
            specificity_reason="number",
            clarity=9,
            clarity_reason="direct",
            emotional_pull=8,
            emotional_pull_reason="shock",
            total_score=32.0,
        )
        for i in range(5)
    ]
    rec = HookTelemetryRecord(
        job_id="job-hook-1",
        topic="Test Hook",
        genre="comedy_skit",
        length_sec=24.5,
        chosen_opener=cands[0].opener,
        hook_candidates=cands,
    )
    store.upsert_hook_telemetry(rec)
    store.update_hook_swipe_rate("job-hook-1", 68.4)
    rows = store.list_hook_telemetry(limit=10)
    assert len(rows) == 1
    assert rows[0].chosen_opener == "Test oddity number 0?"
    assert len(rows[0].hook_candidates) == 5
    assert rows[0].genre == "comedy_skit"
    assert rows[0].length_sec == 24.5
    assert rows[0].viewed_vs_swiped_away_rate == 68.4

