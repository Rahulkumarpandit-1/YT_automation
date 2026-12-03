"""Unit tests for SFX synthesis, TTS normalization, ASS captions, and filter escaping."""

from pathlib import Path

from creatoros.aligner import AudioAligner, write_kinetic_ass_subtitles
from creatoros.ffmpeg_utils import escape_ffmpeg_filter_path
from creatoros.models import AlignedBeat, AspectRatio, SFXType, SceneType, StoryboardBeat, WordTimestamp
from creatoros.sfx import ensure_sfx_pack
from creatoros.tts import normalize_for_tts


def test_normalize_for_tts() -> None:
    assert normalize_for_tts("**42%** of ships & planes") == "42 percent of ships and planes"


def test_ensure_sfx_pack_creates_and_preserves_custom(tmp_path: Path) -> None:
    sfx_dir = tmp_path / "sfx"
    custom = sfx_dir / "whoosh.wav"
    sfx_dir.mkdir(parents=True)
    custom.write_bytes(b"custom-wav-bytes")

    paths = ensure_sfx_pack(sfx_dir)
    assert custom.read_bytes() == b"custom-wav-bytes"
    assert paths[SFXType.POP].exists()
    assert (sfx_dir / "ambient_pad.wav").exists()


def test_proportional_alignment_fallback_and_ass_escaping(tmp_path: Path) -> None:
    sb = StoryboardBeat(
        beat_id="b1",
        narration="One tiny bolt failed.",
        scene_type=SceneType.HOOK_CARD,
    )
    aligner = AudioAligner()
    ab = aligner.align_beat_audio(sb, tmp_path / "missing.wav", 0.0, 2.0, use_whisper=False)
    assert len(ab.words) == 4
    assert ab.words[0].start == 0.0
    assert ab.words[-1].end <= 2.0

    ass_file = write_kinetic_ass_subtitles([ab], tmp_path / "subs.ass", aspect_ratio=AspectRatio.SHORTS)
    text = ass_file.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in text
    assert "PlayResY: 1920" in text
    assert "Dialogue: 0," in text
    assert r"\c&H003CE6FF&" in text

    escaped = escape_ffmpeg_filter_path(ass_file)
    assert "\\" not in escaped.replace(r"\:", "")
