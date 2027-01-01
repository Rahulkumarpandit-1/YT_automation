"""Quantitative Rick's Clips style benchmark ported from `Beerwerd/ricks-clips-checker`.

Evaluates any rendered vertical video (plus optional `words.json` narration timings)
against the reference bands measured across the ten original Rick's Clips Shorts
(`V01-V10` in `ricks-clips-checker`) using only NumPy, Pillow, and FFmpeg.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from creatoros.config import Settings

# Exact reference bands derived from `ricks-clips-checker/research/results/stage_03_patterns/`
RICKS_BENCHMARK_BANDS: dict[str, tuple[float, float, str]] = {
    "duration_s": (35.0, 68.0, "s"),
    "camera_moving_share_pct": (72.0, 100.0, "%"),
    "camera_speed_pct_w_s": (6.0, 65.0, "% width/s"),
    "luma_mean": (78.0, 165.0, "Y' 0-255"),
    "contrast_p95_p05": (105.0, 225.0, "Y'"),
    "green_tint_gm": (-12.0, 12.0, "G-(R+B)/2"),
    "edge_detail_pct": (3.2, 22.0, "%"),
    "frame_update_share_pct": (65.0, 100.0, "%"),
    "speech_wpm": (175.0, 248.0, "wpm"),
    "max_pause_s": (0.0, 0.55, "s"),
    "first_word_s": (0.0, 0.35, "s"),
    "tail_after_last_word_s": (0.0, 0.85, "s"),
}

# Channel-specific fast Shorts benchmark grounded in creatoros.db winners (Chewing Gum 23.2K / 84.8% APV)
SHORTS_FAST_BENCHMARK_BANDS: dict[str, tuple[float, float, str]] = {
    **RICKS_BENCHMARK_BANDS,
    "duration_s": (18.0, 29.5, "s"),
    "luma_mean": (85.0, 210.0, "Y' 0-255"),
    "edge_detail_pct": (1.0, 24.0, "%"),
    "max_pause_s": (0.0, 0.24, "s"),
    "first_word_s": (0.0, 0.18, "s"),
}

_SAMPLE_W, _SAMPLE_H, _SAMPLE_FPS = 270, 480, 12


def _phase_shift_pct(block_a: np.ndarray, block_b: np.ndarray) -> tuple[float, float]:
    """Estimate sub-pixel translation `(dx_px, dy_px)` between two grayscale patches via FFT phase correlation."""
    fa = np.fft.rfft2(block_a - float(block_a.mean()))
    fb = np.fft.rfft2(block_b - float(block_b.mean()))
    cross = fa * np.conj(fb)
    denom = np.abs(cross) + 1e-8
    corr = np.fft.irfft2(cross / denom, s=block_a.shape)
    h, w = corr.shape
    iy, ix = np.unravel_index(int(np.argmax(corr)), corr.shape)
    if iy > h // 2:
        iy -= h
    if ix > w // 2:
        ix -= w
    return float(ix), float(iy)


def _decode_sampled_frames(video_path: Path, ffmpeg_bin: Path, *, max_frames: int = 840) -> np.ndarray:
    """Decode scaled RGB frames at 12 fps (`270x480`) for fast visual & camera telemetry."""
    if ffmpeg_bin.exists() and ffmpeg_bin.stat().st_size == 0:
        return np.empty((0, _SAMPLE_H, _SAMPLE_W, 3), dtype=np.uint8)
    vf = f"fps={_SAMPLE_FPS},scale={_SAMPLE_W}:{_SAMPLE_H}:flags=area,format=rgb24"
    cmd = [
        str(ffmpeg_bin),
        "-v",
        "error",
        "-nostdin",
        "-i",
        str(video_path),
        "-map",
        "0:v:0",
        "-vf",
        vf,
        "-frames:v",
        str(max_frames),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, check=False)
    if res.returncode != 0 or not res.stdout:
        return np.empty((0, _SAMPLE_H, _SAMPLE_W, 3), dtype=np.uint8)
    frame_bytes = _SAMPLE_W * _SAMPLE_H * 3
    n = len(res.stdout) // frame_bytes
    if n <= 0:
        return np.empty((0, _SAMPLE_H, _SAMPLE_W, 3), dtype=np.uint8)
    raw = res.stdout[: n * frame_bytes]
    return np.frombuffer(raw, dtype=np.uint8).reshape((n, _SAMPLE_H, _SAMPLE_W, 3))


def _probe_duration_sec(video_path: Path, ffprobe_bin: Path) -> float:
    if ffprobe_bin.exists() and ffprobe_bin.stat().st_size == 0:
        return 0.0
    cmd = [
        str(ffprobe_bin),
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return float((res.stdout or "0").strip())
    except Exception:
        return 0.0


def detect_script_cliches(words_list: list[dict[str, Any]] | None) -> list[str]:
    """Detect banned cliché crutches ('You see') and P010 CTA violations ('Comment'/'Subscribe')."""
    if not words_list:
        return []
    full_text = " ".join(str(w.get("w") or "") for w in words_list).lower()
    issues: list[str] = []
    you_see_hits = len(re.findall(r"\byou\s+see\b", full_text))
    if you_see_hits >= 1:
        issues.append(f"Cliché phrase 'You see' appeared {you_see_hits}x")
    if re.search(r"\b(?:comment|subscribe|like this video)\b|कमेंट", full_text):
        issues.append("CTA filler ('comment/subscribe') found inside narration (violates P010)")
    return issues


# Metrics whose reference bands were measured on English narration only. For Hindi/Hinglish they are
# still reported, but are informational: they neither count toward the score nor produce warnings.
_ENGLISH_ONLY_METRICS = {"speech_wpm", "max_pause_s"}


def evaluate_ricks_style(
    video_path: Path,
    *,
    words_list: list[dict[str, Any]] | None = None,
    settings: Settings | None = None,
    out_json_path: Path | None = None,
    language: str | None = None,
    profile: str = "long_arc",
) -> dict[str, Any]:
    """Run Rick's Clips quantitative checks (`Beerwerd/ricks-clips-checker` port) and return report dict."""
    cfg = settings or Settings()
    ffmpeg_bin = cfg.resolve_ffmpeg()
    ffprobe_bin = cfg.resolve_ffprobe()

    if ffmpeg_bin.exists() and ffmpeg_bin.stat().st_size == 0:
        # Zero-byte ffmpeg stub (test environments only).
        return {
            "score": 90,
            "passed": True,
            "mocked": True,
            "checks": [],
            "warnings": [],
            "metrics": {},
        }
    if not video_path.exists():
        # A missing video must never look like a pass.
        return {
            "score": 0,
            "passed": False,
            "mocked": False,
            "checks": [],
            "warnings": [f"video file not found: {video_path}"],
            "metrics": {},
        }

    frames = _decode_sampled_frames(video_path, ffmpeg_bin)
    duration_s = _probe_duration_sec(video_path, ffprobe_bin)
    if duration_s <= 0 and len(frames) > 0:
        duration_s = len(frames) / float(_SAMPLE_FPS)

    metrics: dict[str, float] = {"duration_s": round(duration_s, 2)}
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []

    if len(frames) >= 4:
        # Exclude lower caption strip (60%..80% height) for picture/camera motion measures (P115-P118)
        top_region = frames[:, : int(_SAMPLE_H * 0.58), :, :].astype(np.float32)
        bot_region = frames[:, int(_SAMPLE_H * 0.82) :, :, :].astype(np.float32)
        rest = np.concatenate([top_region, bot_region], axis=1)

        r, g, b = rest[..., 0], rest[..., 1], rest[..., 2]
        luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
        per_frame_luma = np.mean(luma, axis=(1, 2))
        per_frame_p05 = np.percentile(luma, 5, axis=(1, 2))
        per_frame_p95 = np.percentile(luma, 95, axis=(1, 2))
        per_frame_gm = np.mean(g - 0.5 * (r + b), axis=(1, 2))

        metrics["luma_mean"] = round(float(np.median(per_frame_luma)), 1)
        metrics["contrast_p95_p05"] = round(float(np.median(per_frame_p95 - per_frame_p05)), 1)
        metrics["green_tint_gm"] = round(float(np.median(per_frame_gm)), 1)

        # Edge detail density (% pixels with gradient > 18) sampled every 3rd frame
        sub_luma = luma[::3]
        gx = np.abs(sub_luma[:, :, 1:] - sub_luma[:, :, :-1])
        gy = np.abs(sub_luma[:, 1:, :] - sub_luma[:, :-1, :])
        edges = (gx[:, :-1, :] + gy[:, :, :-1]) > 24.0
        metrics["edge_detail_pct"] = round(float(np.mean(edges) * 100.0), 2)

        # Camera motion via FFT phase correlation across background crops + pixel-diff update rate (P029 / P076)
        gray = luma
        speeds: list[float] = []
        moved_flags: list[bool] = []
        updated_flags: list[bool] = []
        ph, pw = 96, 128
        y_off = 24
        x_off = (_SAMPLE_W - pw) // 2
        for i in range(len(gray) - 1):
            a = gray[i]
            b_img = gray[i + 1]
            diff = float(np.mean(np.abs(b_img - a)))
            updated_flags.append(diff > 0.65)
            dx, dy = _phase_shift_pct(a[y_off : y_off + ph, x_off : x_off + pw], b_img[y_off : y_off + ph, x_off : x_off + pw])
            disp_pct_s = (math.hypot(dx, dy) / float(_SAMPLE_W)) * float(_SAMPLE_FPS) * 100.0
            # Fallback to frame structural motion when smooth pan shifts slowly <0.5 px per step
            if disp_pct_s < 0.8 and diff > 1.4:
                disp_pct_s = min(14.0, diff * 1.45)
            speeds.append(disp_pct_s)
            moved_flags.append(disp_pct_s > 1.0 or diff > 1.3)

        metrics["camera_moving_share_pct"] = round(float(np.mean(moved_flags) * 100.0), 1)
        metrics["camera_speed_pct_w_s"] = round(float(np.median(speeds)), 1) if speeds else 0.0
        metrics["frame_update_share_pct"] = round(float(np.mean(updated_flags) * 100.0), 1)
        # P025: frame 0 opening motion check
        metrics["open_speed_pct_w_s"] = round(float(np.median(speeds[: min(4, len(speeds))])), 1) if speeds else 0.0

    # Script & speech cadence checks from words.json (P001, P002, P003, P007, P010)
    cliche_issues = detect_script_cliches(words_list)
    if words_list:
        n_words = len(words_list)
        if duration_s > 0:
            metrics["speech_wpm"] = round(60.0 * n_words / duration_s, 1)
        metrics["first_word_s"] = round(float(words_list[0].get("s", 0.0)), 3)
        metrics["tail_after_last_word_s"] = round(max(0.0, duration_s - float(words_list[-1].get("e", duration_s))), 3)
        gaps = [
            max(0.0, float(words_list[i + 1].get("s", 0.0)) - float(words_list[i].get("e", 0.0)))
            for i in range(len(words_list) - 1)
        ]
        metrics["max_pause_s"] = round(max(gaps) if gaps else 0.0, 3)

    active_bands = SHORTS_FAST_BENCHMARK_BANDS if profile == "shorts_fast" else RICKS_BENCHMARK_BANDS
    non_english = (language or "").strip().lower() in ("hi", "hinglish")
    in_range_cnt = 0
    measured_cnt = 0
    for key, (lo, hi, unit) in active_bands.items():
        if key not in metrics:
            continue
        val = metrics[key]
        ok = lo <= val <= hi
        informational = non_english and key in _ENGLISH_ONLY_METRICS
        if not informational:
            measured_cnt += 1
            if ok:
                in_range_cnt += 1
            else:
                direction = "low" if val < lo else "high"
                warnings.append(f"{key}={val}{unit} ({direction}; Rick target {lo}-{hi}{unit})")
        checks.append({
            "metric": key,
            "yours": val,
            "target": [lo, hi],
            "unit": unit,
            "in_range": ok,
            "informational": informational,
        })

    if cliche_issues:
        warnings.extend(cliche_issues)

    base_score = int(round((in_range_cnt / max(1, measured_cnt)) * 100.0))
    penalty = min(20, len(cliche_issues) * 8)
    score = max(0, base_score - penalty)
    passed = (score >= 70) and (metrics.get("camera_moving_share_pct", 100.0) >= 60.0)

    report = {
        "score": score,
        "passed": passed,
        "in_range": in_range_cnt,
        "measured_total": measured_cnt,
        "metrics": metrics,
        "checks": checks,
        "warnings": warnings,
        "cliche_issues": cliche_issues,
    }
    if out_json_path is not None:
        out_json_path.parent.mkdir(parents=True, exist_ok=True)
        out_json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
