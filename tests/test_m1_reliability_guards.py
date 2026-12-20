from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from creatoros.aligner import AudioAligner
from creatoros.config import Settings
from creatoros.models import AlignedBeat, AspectRatio, ResearchDossier, SFXType, SceneType, StoryboardBeat, VideoScript
from creatoros.qa import evaluate_animation_motion_qa
from creatoros.visual_router import VisualRouter


def test_aligner_rebalances_when_whisper_drifts(tmp_path: Path) -> None:
    import numpy as np
    import soundfile as sf

    wav = tmp_path / "narr.wav"
    sr = 16000
    sf.write(str(wav), np.zeros(sr * 12, dtype=np.float32), sr)

    beats = [
        StoryboardBeat(beat_id=f"beat_{i}", narration="one two three four five six", scene_type=SceneType.STAT_CALLOUT, sfx=SFXType.NONE)
        for i in range(1, 5)
    ]

    # Simulate severe Whisper drift: beat_1 gets ~9s, beats 2..4 collapse to <1s each
    fake_words = []
    for idx in range(24):
        if idx < 6:
            st, en = idx * 1.4, idx * 1.4 + 1.2
        else:
            st, en = 9.0 + (idx - 6) * 0.12, 9.0 + (idx - 6) * 0.12 + 0.10
        fake_words.append(MagicMock(word=f"w{idx}", start=st, end=en))
    fake_seg = MagicMock(words=fake_words)

    aligner = AudioAligner("small")
    with patch.object(aligner, "_load_audio_16k", return_value=np.zeros(16000, dtype=np.float32)):
        with patch.object(aligner, "_transcribe_16k", return_value=[fake_seg]):
            out = aligner.align_continuous_narration(beats, wav, use_whisper=True, language="en")

    assert len(out) == 4
    durs = [ab.duration_sec for ab in out]
    assert all(2.0 <= d <= 4.0 for d in durs), f"Expected balanced durations, got {durs}"
    assert abs(out[-1].end_sec - 12.0) < 0.05


def test_visual_router_blocks_topic_wide_blender_hijacking(tmp_path: Path) -> None:
    beats = [
        StoryboardBeat(beat_id="beat_1", narration="An asteroid hits the Moon!", scene_type=SceneType.HOOK_CARD, visual_medium="blender_3d", visual_objective="Asteroid hook"),
        StoryboardBeat(beat_id="beat_2", narration="Compare crater width vs Moon mass", scene_type=SceneType.STAT_CALLOUT, visual_medium="motion_gfx", motion_template="scientific_comparison", visual_objective="Scale chart"),
        StoryboardBeat(beat_id="beat_3", narration="Orbital debris spreads in space", scene_type=SceneType.ARCHIVAL_MEDIA, visual_medium="blender_3d", visual_objective="Debris spread"),
        StoryboardBeat(beat_id="beat_4", narration="Tidal shift impacts Earth", scene_type=SceneType.STAT_CALLOUT, visual_medium="blender_3d", visual_objective="Tidal shift"),
        StoryboardBeat(beat_id="beat_5", narration="New moonlet forms in orbit", scene_type=SceneType.OUTRO_LOOP, visual_medium="blender_3d", visual_objective="Moonlet payoff"),
    ]
    script = VideoScript(
        topic="What Would Happen If an Asteroid Struck the Moon?",
        title_candidates=["Moon Asteroid"],
        description="desc",
        hashtags=["#space"],
        hook_summary="hook",
        beats=beats,
    )
    dossier = ResearchDossier(topic=script.topic, canonical_title=script.topic, summary="Moon asteroid summary", facts=[], media_candidates=[])
    router = VisualRouter(Settings())
    with patch("creatoros.blender_bridge.find_blender_executable", return_value=(tmp_path / "blender.exe", "5.3.1")):
        with patch("creatoros.blender_bridge.resolve_or_fetch_3d_asset", return_value=tmp_path / "moon_crater.glb"):
            (tmp_path / "moon_crater.glb").write_bytes(b"x" * 100_000)
            manifest = router.route_script(
                script,
                dossier,
                tmp_path,
                aspect_ratio=AspectRatio.SHORTS,
                gpu_runner=lambda tasks, **kw: {"ok": True, "images_generated": 0, "depths_generated": 0},
            )

    by_id = {a["beat_id"]: a for a in manifest["assets"]}
    assert by_id["beat_2"]["chosen_medium"] == "motion_gfx", "motion_gfx beat must NOT be hijacked by Blender"
    b3d_count = sum(1 for a in manifest["assets"] if a["chosen_medium"] == "blender_3d")
    assert b3d_count <= 2, f"Non-organ Blender stage should be capped <=2 beats, got {b3d_count}"


def test_gate4_flags_repeated_blender_asset(tmp_path: Path) -> None:
    clip = tmp_path / "beat.mp4"
    clip.write_bytes(b"0" * 4096)
    records = [
        {"beat_id": f"beat_{i}", "blender_asset": "space_cosmos", "clip_path": str(clip), "expected_duration_sec": 3.0, "actual_duration_sec": 3.0}
        for i in range(1, 5)
    ]
    aligned = [
        AlignedBeat(beat_id=f"beat_{i}", start_sec=(i - 1) * 3.0, end_sec=i * 3.0, duration_sec=3.0, audio_path="", sfx=SFXType.NONE)
        for i in range(1, 5)
    ]
    with patch("creatoros.config.Settings.resolve_ffmpeg") as mock_ff:
        # Ensure we test repetition logic without needing real frames for dummy bytes
        dummy = tmp_path / "ffmpeg_stub"
        dummy.write_bytes(b"")
        mock_ff.return_value = dummy
        res = evaluate_animation_motion_qa(records, aligned, settings=Settings())
        # Stub exits early by design; verify non-stub path with real ffmpeg missing frame tolerance
        assert "note" in res

    with patch("creatoros.qa.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1)
        res_real = evaluate_animation_motion_qa(records, aligned, settings=Settings())
        assert not res_real["passed"]
        assert any("repeated_visual_asset (space_cosmos)" in x for x in res_real["issues"])


def test_blender_stage_frame_cap_allows_long_beats() -> None:
    src = Path("src/creatoros/blender_stages.py").read_text(encoding="utf-8")
    assert "min(96, max(24, target_f))" in src
    assert "render_fps = max(6.0, total_f / max(0.35, duration_sec))" in src


def test_motion_stage_scientific_notation_and_neutral_timeline() -> None:
    html = Path("ricksclips-v11-kit/templates/motion_gfx/motion_stage.html").read_text(encoding="utf-8")
    assert "(?:[eE][+-]?\\d+)?" in html
    assert "Darkness & Gravity Snap" not in html
