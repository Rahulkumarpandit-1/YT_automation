"""Real (non-stubbed) FFmpeg defect-injection tests for CreatorOS multi-agent QA verifier."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from creatoros.config import Settings
from creatoros.multi_agent_qa import (
    BackgroundSoundAndVoiceAgent,
    CameraAndEditingAgent,
    MultiAgentVideoAuditor,
    SubtitleAndHudAgent,
    VisualAnd3DCompositionAgent,
    compare_audits,
)


def _ffmpeg() -> Path:
    return Settings().resolve_ffmpeg()


def _write_healthy_wav(path: Path, duration: float = 3.0, sr: int = 48000) -> Path:
    """Synthesize a lively, non-pausing speech-like signal over a quiet ambience bed.

    Targets:
      - LUFS around -14 LUFS
      - LRA <= 2.2 LU
      - True peak <= -0.5 dBTP
      - Zero pauses >= 250 ms below -35 dB
      - 0.0-0.5s RMS >= -19.5 dB
      - Voice-vs-bed SNR cleanly inside [6, 38] dB (floor > -58 dB)
    """
    n = int(round(duration * sr))
    t = np.arange(n, dtype=np.float32) / float(sr)

    # Syllable-like amplitude modulation (5 Hz bursts, soft floor so no dead silence gaps)
    syll = 0.5 + 0.5 * np.sin(2.0 * np.pi * 5.0 * t)
    env = 0.07 + 0.45 * (syll ** 1.4)

    # Speech-like harmonic stack (rich mid-band energy)
    voice = env * (
        0.55 * np.sin(2.0 * np.pi * 190.0 * t)
        + 0.30 * np.sin(2.0 * np.pi * 380.0 * t)
        + 0.15 * np.sin(2.0 * np.pi * 760.0 * t)
    )

    # Gentle steady bed so floor RMS is around -29 dB (neither sterile silence nor drowned out)
    rng = np.random.default_rng(42)
    bed = rng.normal(0.0, 0.025, size=n).astype(np.float32)
    sig = voice + bed

    # Scale so RMS ~ 0.19 (-14.4 dBFS) and peak stays cleanly under -1.0 dBFS
    cur_rms = float(np.sqrt(np.mean(sig ** 2)))
    if cur_rms > 0:
        sig = sig * (0.20 / cur_rms)
    peak = float(np.max(np.abs(sig)))
    if peak > 0.78:
        sig = sig * (0.78 / peak)

    stereo = np.stack([sig, sig], axis=1)
    sf.write(str(path), stereo, sr, subtype="PCM_16")
    return path


def _encode_h264_flags(*, bt709: bool = True, faststart: bool = True) -> list[str]:
    flags = [
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "20",
        "-profile:v", "high",
        "-level:v", "4.1",
        "-pix_fmt", "yuv420p",
    ]
    if bt709:
        flags.extend([
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
            "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709:fullrange=off",
        ])
    if faststart:
        flags.extend(["-movflags", "+faststart"])
    return flags


def _make_moving_mp4(
    out_mp4: Path,
    wav_path: Path,
    *,
    duration: float = 3.0,
    width: int = 540,
    height: int = 960,
    bt709: bool = True,
    faststart: bool = True,
) -> Path:
    """Create a bright, high-motion, sharp synthetic H.264 clip with strong 0->3s pixel change."""
    ff = _ffmpeg()
    # Continuous full-frame hue shift + fast moving foreground blocks so d0->3s > 45 & ctr_luma ~ 130
    vf_parts = [
        f"scale={width}:{height}",
        "hue=h='t*55':s=1.2",
        "drawbox=x='mod(t*480,iw-120)':y=180:w=220:h=260:color=yellow@0.95:t=fill",
        "drawbox=x='iw-220-mod(t*420,iw-200)':y=500:w=220:h=260:color=cyan@0.95:t=fill",
        "eq=brightness=0.08:contrast=1.15",
    ]
    if bt709:
        vf_parts.append("setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv")
    vf = ",".join(vf_parts)
    cmd = [
        str(ff), "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=30:duration={duration:.3f}",
        "-i", str(wav_path),
        "-vf", vf,
        *_encode_h264_flags(bt709=bt709, faststart=faststart),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-shortest",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True)
    return out_mp4


def _build_healthy_metadata(duration: float = 22.0) -> tuple[dict, dict, list[dict], dict]:
    cameras = ["close_up", "wide_shot", "macro_detail", "side_orbit", "top_down"]
    shot_types = ["hero_prop", "establishing", "cutaway", "character_scene", "diagram"]
    lines = [
        "Phone battery dies fast — NOT from apps!",
        "Heat cooks lithium in 60 seconds!",
        "Fast charging grows tiny metal spikes.",
        "Spikes pierce the thin plastic shield.",
        "Energy leaks out as wasted heat.",
        "Cold mornings freeze that exact flow.",
        "So 40% suddenly drops to zero.",
        "Keep charge 20 to 80 percent.",
        "Feel charger heat tonight — notice it?",
        "Now you know why it dies fast!",
    ]
    n = len(lines)
    step = duration / float(n)
    script_beats = []
    timings_beats = []
    words = []
    for i, text in enumerate(lines):
        st = round(i * step, 3)
        en = round((i + 1) * step, 3)
        bid = f"shot_{i + 1}"
        script_beats.append({
            "beat_id": bid,
            "narration": text,
            "camera": cameras[i % len(cameras)],
            "shot_type": shot_types[i % len(shot_types)],
            "scene_type": "explainer",
        })
        timings_beats.append({
            "id": bid,
            "text": text,
            "start": st,
            "end": en,
            "camera": cameras[i % len(cameras)],
            "shot_type": shot_types[i % len(shot_types)],
        })
        toks = [t for t in text.split() if any(ch.isalnum() for ch in t)]
        w_step = (en - st) / float(len(toks))
        for j, tok in enumerate(toks):
            words.append({
                "word": tok,
                "start": round(st + j * w_step, 3),
                "end": round(st + (j + 1) * w_step, 3),
            })

    script_data = {
        "topic": "Why Your Phone Battery Dies Faster",
        "hook_summary": lines[0],
        "loop_bridge": "Connects back to opening battery heat claim.",
        "beats": script_beats,
    }
    timings_data = {
        "duration_sec": duration,
        "whisper_aligned": True,
        "beats": timings_beats,
        "words": words,
    }
    hud_cards = [
        {"id": "top_badge", "y": 0.08, "height": 0.08, "start_sec": 0.5, "end_sec": 4.0},
    ]
    ndc_report = {
        "shots": [
            {"shot_id": "shot_1", "hero": True, "clippedEdges": []},
            {"shot_id": "shot_2", "hero": True, "clippedEdges": []},
        ]
    }
    return script_data, timings_data, hud_cards, ndc_report


def test_black_opening_frame_fails_visual(tmp_path: Path) -> None:
    wav = _write_healthy_wav(tmp_path / "ok.wav", duration=3.0)
    black_mp4 = tmp_path / "black_open.mp4"
    ff = _ffmpeg()
    subprocess.run(
        [
            str(ff), "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=540x960:r=30:d=0.4",
            "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2.6",
            "-i", str(wav),
            "-filter_complex", "[0:v]format=yuv420p[v0];[1:v]format=yuv420p[v1];[v0][v1]concat=n=2:v=1:a=0[v]",
            "-map", "[v]", "-map", "2:a",
            *_encode_h264_flags(bt709=True, faststart=True),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-shortest",
            str(black_mp4),
        ],
        check=True,
    )
    verdict = VisualAnd3DCompositionAgent().audit(black_mp4)
    assert verdict.passed is False, f"Expected FAIL on black opener, got {verdict.to_dict()}"
    assert any("black_frames_detected" in i for i in verdict.issues)
    assert verdict.verified_mode == "measured"


def test_frozen_clip_fails_camera_and_visual(tmp_path: Path) -> None:
    wav = _write_healthy_wav(tmp_path / "ok.wav", duration=3.0)
    frozen_mp4 = tmp_path / "frozen.mp4"
    ff = _ffmpeg()
    # Grab a single frame of testsrc2 and hold it completely still for 3 seconds
    still = tmp_path / "still.png"
    subprocess.run(
        [str(ff), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=0.1", "-frames:v", "1", str(still)],
        check=True,
    )
    subprocess.run(
        [
            str(ff), "-y", "-v", "error",
            "-loop", "1", "-t", "3.0", "-r", "30", "-i", str(still),
            "-i", str(wav),
            *_encode_h264_flags(bt709=True, faststart=True),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-shortest",
            str(frozen_mp4),
        ],
        check=True,
    )
    cam_v = CameraAndEditingAgent().audit(frozen_mp4)
    vis_v = VisualAnd3DCompositionAgent().audit(frozen_mp4)
    assert cam_v.passed is False, f"Expected Camera FAIL on frozen clip, got {cam_v.to_dict()}"
    assert vis_v.passed is False, f"Expected Visual FAIL on frozen clip, got {vis_v.to_dict()}"
    assert any("frozen_segments_detected" in i for i in vis_v.issues)


def test_dead_silence_and_huge_lra_fails_audio(tmp_path: Path) -> None:
    sr = 48000
    n = int(3.0 * sr)
    t = np.arange(n, dtype=np.float32) / float(sr)
    sig = np.zeros(n, dtype=np.float32)
    # 0.0 - 0.55s: dead silence
    # 0.55 - 1.8s: very quiet tone (-32 dBFS)
    q_mask = (t >= 0.55) & (t < 1.8)
    sig[q_mask] = 0.025 * np.sin(2.0 * np.pi * 240.0 * t[q_mask])
    # 1.8 - 3.0s: loud burst (-1 dBFS) -> huge LRA!
    l_mask = t >= 1.8
    sig[l_mask] = 0.89 * np.sin(2.0 * np.pi * 440.0 * t[l_mask])
    wav = tmp_path / "bad_audio.wav"
    sf.write(str(wav), np.stack([sig, sig], axis=1), sr, subtype="PCM_16")

    mp4 = _make_moving_mp4(tmp_path / "bad_audio.mp4", wav, duration=3.0)
    verdict = BackgroundSoundAndVoiceAgent().audit(mp4)
    assert verdict.passed is False, f"Expected Audio FAIL, got {verdict.to_dict()}"
    assert verdict.metrics["pauses_ge250ms"] >= 1
    assert verdict.metrics["lra_lu"] > 2.2
    assert any("dead_pauses_detected" in i for i in verdict.issues)
    assert any("lra_too_wide" in i for i in verdict.issues)


def test_missing_bt709_tag_fails_visual(tmp_path: Path) -> None:
    wav = _write_healthy_wav(tmp_path / "ok.wav", duration=3.0)
    mp4 = _make_moving_mp4(tmp_path / "no_bt709.mp4", wav, duration=3.0, bt709=False, faststart=True)
    verdict = VisualAnd3DCompositionAgent().audit(mp4)
    assert verdict.passed is False, f"Expected Visual FAIL without bt709, got {verdict.to_dict()}"
    assert any("bt709" in i for i in verdict.issues)


def test_offscreen_hero_prop_fails_visual(tmp_path: Path) -> None:
    wav = _write_healthy_wav(tmp_path / "ok.wav", duration=3.0)
    mp4 = _make_moving_mp4(tmp_path / "clipped_prop.mp4", wav, duration=3.0, bt709=True, faststart=True)
    ndc_path = tmp_path / "ndc_bounds_report.json"
    ndc_report = {
        "shots": [
            {"shot_id": "shot_hero_tank", "hero": True, "start_sec": 0.0, "end_sec": 1.5, "clippedEdges": ["right", "top"]},
            {"shot_id": "shot_bg_tree", "hero": False, "clippedEdges": ["left"]},
        ]
    }
    ndc_path.write_text(json.dumps(ndc_report), encoding="utf-8")

    verdict = VisualAnd3DCompositionAgent().audit(mp4, ndc_bounds_report=ndc_report)
    assert verdict.passed is False, f"Expected Visual FAIL on clipped hero prop, got {verdict.to_dict()}"
    assert any("offscreen_hero_prop_clipped" in i for i in verdict.issues)
    assert any(r.get("detail", "").find("shot_hero_tank") >= 0 for r in verdict.repair_actions)


def test_single_long_shot_fails_camera(tmp_path: Path) -> None:
    wav = _write_healthy_wav(tmp_path / "ok55.wav", duration=5.5)
    mp4 = _make_moving_mp4(tmp_path / "long_shot.mp4", wav, duration=5.5, bt709=True, faststart=True)
    timings = {
        "duration_sec": 5.5,
        "beats": [
            {"id": "only_shot", "text": "One huge dragging shot.", "start": 0.0, "end": 5.5, "camera": "wide_shot", "shot_type": "establishing"},
        ],
    }
    verdict = CameraAndEditingAgent().audit(mp4, timings_data=timings)
    assert verdict.passed is False, f"Expected Camera FAIL on 5.5s shot, got {verdict.to_dict()}"
    assert verdict.metrics["max_shot_duration_sec"] == 5.5
    assert any("shot_too_long" in i for i in verdict.issues)


def test_subtitle_defects_fail(tmp_path: Path) -> None:
    bad_timings = {
        "whisper_aligned": False,
        "beats": [
            {"id": "b1", "text": "This line has way too many characters packed inside half a second!", "start": 0.0, "end": 0.6},
        ],
        "words": [
            {"word": "Hello", "start": 0.0, "end": 0.4},
            {"word": "—", "start": 0.35, "end": 0.5},  # overlap + punctuation-only
            {"word": "bad", "start": 0.8, "end": 0.6},  # negative interval
        ],
    }
    hud_cards = [{"id": "low_banner", "y": 0.78, "height": 0.10, "start_sec": 0.0, "end_sec": 1.0}]
    verdict = SubtitleAndHudAgent().audit(timings_data=bad_timings, hud_cards=hud_cards, duration_sec=1.0)
    assert verdict.passed is False
    assert any("invalid_or_negative_word_intervals" in i for i in verdict.issues)
    assert any("overlapping_word_intervals" in i for i in verdict.issues)
    assert any("punctuation_only_tokens" in i for i in verdict.issues)
    assert any("reading_speed_cps_gt_26" in i for i in verdict.issues)
    assert any("hud_subtitle_safezone_collision" in i for i in verdict.issues)


def test_compare_audits_rejects_regression() -> None:
    before = {
        "overall_score": 90.0,
        "all_passed": True,
        "agents": {
            "visual_and_3d_composition": {"passed": True, "score": 95.0, "verified_mode": "measured", "metrics": {"ctr_luma": 135.0}},
            "background_sound_and_voice": {"passed": True, "score": 88.0, "verified_mode": "measured", "metrics": {"lra_lu": 1.5}},
        },
    }
    regressed_after = {
        "overall_score": 91.5,
        "all_passed": False,
        "agents": {
            "visual_and_3d_composition": {"passed": False, "score": 80.0, "verified_mode": "measured", "metrics": {"ctr_luma": 65.0}},
            "background_sound_and_voice": {"passed": True, "score": 98.0, "verified_mode": "measured", "metrics": {"lra_lu": 1.2}},
        },
    }
    cmp_bad = compare_audits(before, regressed_after)
    assert cmp_bad["keep_after"] is False
    assert cmp_bad["improved"] is False
    assert len(cmp_bad["regressions"]) >= 2

    better_after = {
        "overall_score": 95.0,
        "all_passed": True,
        "agents": {
            "visual_and_3d_composition": {"passed": True, "score": 97.0, "verified_mode": "measured", "metrics": {"ctr_luma": 140.0}},
            "background_sound_and_voice": {"passed": True, "score": 93.0, "verified_mode": "measured", "metrics": {"lra_lu": 1.3}},
        },
    }
    cmp_good = compare_audits(before, better_after)
    assert cmp_good["keep_after"] is True
    assert cmp_good["improved"] is True
    assert cmp_good["regressions"] == []


def test_healthy_synthetic_clip_passes_all_agents(tmp_path: Path) -> None:
    duration = 22.0
    wav = _write_healthy_wav(tmp_path / "healthy.wav", duration=duration)
    mp4 = _make_moving_mp4(tmp_path / "final_video.mp4", wav, duration=duration, bt709=True, faststart=True)
    script_data, timings_data, hud_cards, ndc_report = _build_healthy_metadata(duration=duration)

    (tmp_path / "script.json").write_text(json.dumps(script_data, indent=2), encoding="utf-8")
    (tmp_path / "timings.json").write_text(json.dumps(timings_data, indent=2), encoding="utf-8")
    (tmp_path / "hud_cards.json").write_text(json.dumps(hud_cards, indent=2), encoding="utf-8")
    (tmp_path / "ndc_bounds_report.json").write_text(json.dumps(ndc_report, indent=2), encoding="utf-8")

    audit = MultiAgentVideoAuditor().audit(mp4, run_dir=tmp_path)
    assert (tmp_path / "multi_agent_audit.json").exists()
    assert audit["all_passed"] is True, f"Healthy clip unexpectedly failed: {json.dumps(audit, indent=2)}"
    for name, verdict in audit["agents"].items():
        assert verdict["passed"] is True, f"Agent {name} failed: {verdict}"
        assert verdict["verified_mode"] == "measured"
    assert audit["overall_score"] >= 80.0


def test_new_v3_checks_catch_air_gap_caption_ui_and_sentence_split(tmp_path: Path) -> None:
    wav = _write_healthy_wav(tmp_path / "ok.wav", duration=3.0)
    mp4 = _make_moving_mp4(tmp_path / "gap.mp4", wav, duration=3.0, bt709=True, faststart=True)
    vis = VisualAnd3DCompositionAgent().audit(
        mp4,
        ndc_bounds_report={
            "shots": [{"shot_id": "s04_palm_slap", "hero": True, "clippedEdges": []}],
            "contact_checks": [{"shot_id": "s04_palm_slap", "label": "middle_tip_to_palm", "distance": 0.92, "max_distance": 0.35}],
        },
    )
    assert vis.passed is False
    assert any("3d_contact_air_gap" in i for i in vis.issues)

    sub = SubtitleAndHudAgent().audit(
        timings_data={
            "whisper_aligned": True,
            "caption_bottom_pct": 86.7,
            "caption_chunks": ["nahi aati! Ek", "guna tez! Friction"],
            "words": [
                {"word": "nahi", "start": 0.0, "end": 0.3},
                {"word": "aati!", "start": 0.3, "end": 0.6},
                {"word": "Ek", "start": 0.6, "end": 0.9},
            ],
        },
        duration_sec=1.0,
    )
    assert sub.passed is False
    assert any("caption_in_shorts_ui_zone" in i for i in sub.issues)
    assert any("caption_crosses_sentence_boundary" in i for i in sub.issues)


def test_intentional_pre_impact_silence_allowed(tmp_path: Path) -> None:
    sr = 48000
    n = int(3.0 * sr)
    t = np.arange(n, dtype=np.float32) / float(sr)
    sig = 0.22 * np.sin(2.0 * np.pi * 220.0 * t)
    # 0.38s dramatic silence right before crack at 1.8s (realistic normalized impact burst)
    sig[(t >= 1.40) & (t < 1.78)] = 0.0
    sig[(t >= 1.78) & (t < 1.92)] = 0.42 * np.sin(2.0 * np.pi * 1200.0 * t[(t >= 1.78) & (t < 1.92)])
    wav = tmp_path / "impact.wav"
    sf.write(str(wav), np.stack([sig, sig], axis=1), sr, subtype="PCM_16")
    mp4 = _make_moving_mp4(tmp_path / "impact.mp4", wav, duration=3.0)

    v_strict = BackgroundSoundAndVoiceAgent().audit(mp4)
    assert v_strict.passed is False
    assert v_strict.metrics["pauses_ge250ms"] >= 1

    v_drama = BackgroundSoundAndVoiceAgent().audit(
        mp4,
        timings_data={"intentional_silence_windows": [{"start": 1.40, "end": 1.78}]},
    )
    assert v_drama.metrics["pauses_ge250ms"] == 0
    assert not any("dead_pauses_detected" in i for i in v_drama.issues)

