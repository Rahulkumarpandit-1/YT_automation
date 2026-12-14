"""Tests ensuring changing voice swaps narration + captions without re-rendering 3D/Cartoon video."""
from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest

from creatoros.config import Settings
from creatoros.db import JobStore
from creatoros.ffmpeg_utils import probe_media_duration
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    JobStatus,
    SceneType,
    StoryboardBeat,
    VideoScript,
    WordTimestamp,
)
from creatoros.pipeline import VideoFactoryPipeline


def _write_tone_wav(path: Path, dur_sec: float = 2.4, freq: float = 330.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sr = 24000
    n = int(sr * dur_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = int(12000 * math.sin(2.0 * math.pi * freq * i / sr))
            frames.extend(struct.pack("<h", v))
        wf.writeframes(bytes(frames))
    return path


def _make_tiny_mp4(path: Path, dur_sec: float = 1.6) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=270x480:rate=15",
            "-t",
            str(dur_sec),
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
    )
    return path


def test_replace_voice_only_keeps_raw_video_and_fits_duration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")

    cfg = Settings(
        db_path=tmp_path / "v.db",
        cache_dir=tmp_path / ".cache",
        output_dir=tmp_path / "out",
        sfx_dir=tmp_path / ".cache" / "sfx",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
    )
    job_dir = cfg.output_dir / "airplane-hole"
    (job_dir / "audio").mkdir(parents=True, exist_ok=True)
    JobStore(cfg.db_path).create_job("airplane-hole", "Why airplane windows have a hole", job_dir, aspect_ratio=AspectRatio.SHORTS)

    script = VideoScript(
        topic="Why airplane windows have a hole",
        title_candidates=["Why airplane windows have a tiny hole"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Why does cabin glass have a hole?", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="beat_2", narration="Three panes balance outside pressure.", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="beat_3", narration="The outer pane takes full load.", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    (job_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
    (job_dir / "job_meta.json").write_text(
        json.dumps({"voice": "Puck", "language": "en", "visual_style": "ricks_v11", "story_mode": "auto"}),
        encoding="utf-8",
    )

    raw_mp4 = _make_tiny_mp4(job_dir / "ricks_v11_raw.mp4", dur_sec=1.5)
    raw_mtime_before = raw_mp4.stat().st_mtime_ns
    _make_tiny_mp4(job_dir / "final_video.mp4", dur_sec=1.5)

    def _forbid_v11(*a, **kw):  # noqa: ANN001
        raise AssertionError("3D V1.1 renderer MUST NOT be called on voice swap!")

    monkeypatch.setattr("creatoros.ricks_v11_renderer.RicksV11Renderer.render_video", _forbid_v11)
    monkeypatch.setattr("creatoros.ricks_v11_renderer.RicksV11Renderer.render_keyframes_preview", _forbid_v11)

    def _fake_synth(self, script_obj, audio_dir, *, language="en", voice="Puck", story_mode="auto"):  # noqa: ANN001
        wav = _write_tone_wav(audio_dir / "narration.wav", dur_sec=2.6, freq=440.0)
        return wav, f"fake:{voice}"

    def _fake_align(self, beats, wav_path, *, language="en"):  # noqa: ANN001
        return [
            AlignedBeat(
                beat_id=b.beat_id,
                start_sec=i * 0.85,
                end_sec=(i + 1) * 0.85,
                duration_sec=0.85,
                audio_path=str(wav_path),
                sfx=b.sfx,
                words=[WordTimestamp(word="hello", start=i * 0.85, end=i * 0.85 + 0.3)],
            )
            for i, b in enumerate(beats)
        ]

    monkeypatch.setattr("creatoros.pipeline.ExpressiveVoiceEngine.synthesize_continuous", _fake_synth)
    monkeypatch.setattr("creatoros.pipeline.AudioAligner.align_continuous_narration", _fake_align)

    pipe = VideoFactoryPipeline(cfg)
    job, qa = pipe.replace_voice_only(job_id="airplane-hole", voice="Madhur", language="hi")

    assert raw_mp4.stat().st_mtime_ns == raw_mtime_before
    assert job.status in (JobStatus.QA_PASSED, JobStatus.QA_FAILED)
    meta = json.loads((job_dir / "job_meta.json").read_text(encoding="utf-8"))
    assert meta["voice"] == "Madhur"
    assert meta["voice_engine"] == "fake:Madhur"

    # Duration expanded via setpts so the 2.6s new voice was NOT chopped at 1.5s!
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        dur_out = probe_media_duration(Path(ffprobe), job_dir / "final_video.mp4")
        assert dur_out is not None and dur_out >= 2.35


def test_replace_voice_only_works_with_final_video_only_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")

    cfg = Settings(
        db_path=tmp_path / "v2.db",
        cache_dir=tmp_path / ".cache",
        output_dir=tmp_path / "out",
        sfx_dir=tmp_path / ".cache" / "sfx",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
    )
    job_dir = cfg.output_dir / "legacy-final-only"
    (job_dir / "audio").mkdir(parents=True, exist_ok=True)
    JobStore(cfg.db_path).create_job("legacy-final-only", "Legacy Final Only", job_dir, aspect_ratio=AspectRatio.SHORTS)

    script = VideoScript(
        topic="Legacy Final Only",
        title_candidates=["Legacy Final Only Video"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="One", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="beat_2", narration="Two", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="beat_3", narration="Three", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    (job_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")
    (job_dir / "job_meta.json").write_text(
        json.dumps({"voice": "Puck", "language": "en", "visual_style": "ricks_v11", "story_mode": "auto"}),
        encoding="utf-8",
    )
    _make_tiny_mp4(job_dir / "final_video.mp4", dur_sec=2.0)

    def _forbid_v11(*a, **kw):  # noqa: ANN001
        raise AssertionError("Renderer must NOT run on voice swap!")

    monkeypatch.setattr("creatoros.ricks_v11_renderer.RicksV11Renderer.render_video", _forbid_v11)
    monkeypatch.setattr(
        "creatoros.pipeline.ExpressiveVoiceEngine.synthesize_continuous",
        lambda self, s, audio_dir, **kw: (_write_tone_wav(audio_dir / "narration.wav", dur_sec=2.0, freq=520.0), "fake:Zephyr"),
    )
    monkeypatch.setattr(
        "creatoros.pipeline.AudioAligner.align_continuous_narration",
        lambda self, beats, wav_path, **kw: [
            AlignedBeat(
                beat_id=b.beat_id,
                start_sec=i * 0.65,
                end_sec=(i + 1) * 0.65,
                duration_sec=0.65,
                audio_path=str(wav_path),
                sfx=b.sfx,
                words=[WordTimestamp(word="word", start=i * 0.65, end=i * 0.65 + 0.2)],
            )
            for i, b in enumerate(beats)
        ],
    )

    job, _ = VideoFactoryPipeline(cfg).replace_voice_only(job_id="legacy-final-only", voice="Zephyr", language="en")
    assert job.status in (JobStatus.QA_PASSED, JobStatus.QA_FAILED)
    assert (job_dir / "final_video.mp4").exists()
    assert not (job_dir / "final_video.voice_src.mp4").exists()
