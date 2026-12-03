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
