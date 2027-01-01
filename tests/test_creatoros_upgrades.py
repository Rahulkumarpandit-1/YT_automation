from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

import pytest

from creatoros.disk_guard import find_safe_intermediates, inspect_disk_space, prune_safe_intermediates
from creatoros.episode_registry import check_script_tag_warnings, has_binary_cta
from creatoros.models import VideoScript
from creatoros.studio_import import import_studio_csv
from creatoros.teaser_clipper import build_teaser_ffmpeg_cmd


def test_binary_cta_detection() -> None:
    assert has_binary_cta("REAL ya SIMULATION? Comment karo!") is True
    assert has_binary_cta("Try kiya? HAAN ya NA?") is True
    assert has_binary_cta("Acha laga toh comment karo") is False
    assert has_binary_cta("") is False


def test_youtube_text_sanitizer_strips_angle_brackets() -> None:
    from creatoros.youtube_publisher import sanitize_youtube_text
    cleaned = sanitize_youtube_text("PCB -> Tower -> <1s> USA\x00test")
    assert "<" not in cleaned and ">" not in cleaned
    assert "→" in cleaned and "\x00" not in cleaned


def test_script_tag_warnings_catch_defaults() -> None:
    data = {
        "topic": "Test",
        "title_candidates": ["Test"],
        "description": "Desc",
        "hook_summary": "Hook line",
        "pinned_comment": "Comment below",
        "beats": [
            {"beat_id": f"b{i}", "narration": f"Line {i}", "scene_type": "diagram_split", "sfx": "none"}
            for i in range(4)
        ],
    }
    sc = VideoScript.model_validate(data)
    warns = check_script_tag_warnings(sc)
    assert "all_beats_default_setting:office_desk" in warns
    assert "all_beats_default_action:talk" in warns
    assert "pinned_comment_lacks_binary_choice_cta" in warns


def test_teaser_cmd_validation_and_bt709_tags(tmp_path: Path) -> None:
    cmd = build_teaser_ffmpeg_cmd(Path("ffmpeg"), tmp_path / "in.mp4", tmp_path / "out.mp4", start_sec=5.0, duration_sec=24.0)
    assert "bt709" in cmd
    assert "+faststart" in cmd
    with pytest.raises(ValueError):
        build_teaser_ffmpeg_cmd(Path("ffmpeg"), tmp_path / "in.mp4", tmp_path / "out.mp4", start_sec=0.0, duration_sec=75.0)


def test_studio_csv_importer_sets_actual_studio_provenance(tmp_path: Path) -> None:
    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        """CREATE TABLE video_performance (
            youtube_video_id TEXT PRIMARY KEY,
            viewed_vs_swiped_away_rate REAL,
            viewed_vs_swiped_away_source TEXT,
            impressions INTEGER,
            ctr REAL
        )"""
    )
    conn.execute(
        """CREATE TABLE hook_telemetry (
            youtube_video_id TEXT PRIMARY KEY,
            viewed_vs_swiped_away_rate REAL,
            viewed_vs_swiped_away_source TEXT
        )"""
    )
    conn.execute("INSERT INTO video_performance VALUES ('vid123', NULL, 'unavailable', NULL, NULL)")
    conn.execute("INSERT INTO hook_telemetry VALUES ('vid123', NULL, 'unavailable')")
    conn.commit()
    conn.close()

    csv_p = tmp_path / "studio.csv"
    with csv_p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Content", "Viewed (vs. swiped away)", "Impressions", "Impressions click-through rate (%)"])
        w.writerow(["vid123", "74.5%", "12,340", "6.2%"])
        w.writerow(["Total", "70%", "99999", "5%"])

    res = import_studio_csv(csv_p, db)
    assert res["updated"] == 1
    assert res["provenance"] == "actual_studio"

    conn = sqlite3.connect(str(db))
    row = conn.execute("SELECT viewed_vs_swiped_away_rate, viewed_vs_swiped_away_source, impressions, ctr FROM video_performance WHERE youtube_video_id='vid123'").fetchone()
    conn.close()
    assert row == (0.745, "actual_studio", 12340, 0.062)


def test_disk_guard_dry_run_never_deletes_protected(tmp_path: Path) -> None:
    ep = tmp_path / "ep1"
    ep.mkdir()
    (ep / "final_video.mp4").write_bytes(b"video")
    (ep / "thumbnail.png").write_bytes(b"thumb")
    (ep / "audio_mix_raw.wav").write_bytes(b"x" * 1024)
    (ep / "verify_tmp").mkdir()
    (ep / "verify_tmp" / "f.jpg").write_bytes(b"y" * 512)

    found = find_safe_intermediates(tmp_path)
    assert len(found) == 2

    dry = prune_safe_intermediates(tmp_path, apply=False)
    assert dry["removed"] == 0
    assert (ep / "audio_mix_raw.wav").exists()

    applied = prune_safe_intermediates(tmp_path, apply=True)
    assert applied["removed"] == 2
    assert (ep / "final_video.mp4").exists()
    assert (ep / "thumbnail.png").exists()
    assert not (ep / "audio_mix_raw.wav").exists()
    assert not (ep / "verify_tmp").exists()
    assert inspect_disk_space(("C:\\",))["C:\\"]["total_gb"] > 0
