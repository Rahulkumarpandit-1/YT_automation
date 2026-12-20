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


def test_hindi_continuous_alignment_preserves_whisper_pauses_and_falls_back(tmp_path: Path, monkeypatch) -> None:
    import types
    import numpy as np
    import soundfile as sf

    wav_path = tmp_path / "hi_narration.wav"
    sf.write(str(wav_path), np.zeros(16000 * 6, dtype=np.float32), 16000)

    beats = [
        StoryboardBeat(beat_id="beat_1", narration="अरे भाई! फ्रिज के अंदर", scene_type=SceneType.HOOK_CARD),
        StoryboardBeat(beat_id="beat_2", narration="ये क्या है", scene_type=SceneType.TIMELINE_CARD),
    ]

    # Case 1: Good Whisper Hindi timing with a real 1.2s dramatic pause after "भाई!" and a merged "फ्रिज्के"
    mock_words = [
        ("आरे", 0.00, 0.30),
        ("भाई,", 0.30, 0.65),
        # 1.25s dramatic pause here (0.65 -> 1.90)
        ("फ्रिज्के", 1.90, 2.50),
        ("अंदर", 2.50, 2.90),
        ("ये", 3.40, 3.70),
        ("क्या", 3.70, 4.10),
        ("है", 4.10, 4.60),
    ]
    fake_seg = types.SimpleNamespace(
        words=[types.SimpleNamespace(word=w, start=s, end=e) for w, s, e in mock_words]
    )

    aligner = AudioAligner("small")
    monkeypatch.setattr(aligner, "_transcribe_16k", lambda *a, **kw: [fake_seg])
    aligned = aligner.align_continuous_narration(beats, wav_path, language="hinglish", use_whisper=True)

    all_w = [w for ab in aligned for w in ab.words]
    assert [w.word for w in all_w] == ["अरे", "भाई!", "फ्रिज", "के", "अंदर", "ये", "क्या", "है"]
    # Clean script words kept and 1.25s pause preserved (no flat-spread drift into the pause!)
    assert all_w[1].end == 0.65
    assert all_w[2].start >= 1.90
    assert all_w[3].end <= 2.50
    assert all_w[4].start == 2.50
    assert all_w[5].start == 3.40

    # Case 2: Non-Devanagari/non-Latin hallucinated garbage falls back cleanly to proportional timing
    garbled_seg = types.SimpleNamespace(
        words=[types.SimpleNamespace(word=tok, start=float(i) * 0.7, end=float(i) * 0.7 + 0.5) for i, tok in enumerate(["ا", "ب", "ت", "ث", "ج", "ح", "خ"])]
    )
    monkeypatch.setattr(aligner, "_transcribe_16k", lambda *a, **kw: [garbled_seg])
    aligned_fb = aligner.align_continuous_narration(beats, wav_path, language="hi", use_whisper=True)
    fb_words = [w for ab in aligned_fb for w in ab.words]
    assert [w.word for w in fb_words] == ["अरे", "भाई!", "फ्रिज", "के", "अंदर", "ये", "क्या", "है"]
    # Proportional fallback does not leave the 1.25s gap at word index 2
    assert fb_words[2].start < 1.85


def test_hinglish_kinetic_ass_subtitles_are_1to1_roman(tmp_path: Path) -> None:
    import re

    ass_out = tmp_path / "hinglish_subtitles.ass"
    beats = [
        AlignedBeat(
            beat_id="beat_1",
            narration="12,500 फीट नीचे बाहر का प्रेशर कितना कुचलता है",
            scene_type=SceneType.HOOK_CARD,
            audio_path="",
            start_sec=0.0,
            end_sec=2.4,
            duration_sec=2.4,
            words=[
                WordTimestamp(word=w, start=round(i * 0.25, 2), end=round((i + 1) * 0.25, 2))
                for i, w in enumerate(["12,500", "फीट", "नीचे", "बाहر", "का", "प्रेशर", "कितना", "कुचलता", "है"])
            ],
        )
    ]
    write_kinetic_ass_subtitles(
        beats,
        ass_out,
        width=1080,
        height=1920,
        aspect_ratio=AspectRatio.SHORTS,
        words_per_chunk=3,
        language="hinglish",
    )
    ass_txt = ass_out.read_text(encoding="utf-8")
    dlg_lines = [ln for ln in ass_txt.splitlines() if ln.startswith("Dialogue:")]
    assert dlg_lines
    joined_clean = " ".join(re.sub(r"\{[^}]*\}", "", ln.split(",,", 3)[-1]) for ln in dlg_lines).lower()
    assert not re.search(r"[\u0900-\u097f\u0600-\u06ff]", joined_clean)
    for tok in ("12,500", "feet", "neeche", "baahar", "pressure", "kitna", "kuchalta", "hai"):
        assert tok in joined_clean

