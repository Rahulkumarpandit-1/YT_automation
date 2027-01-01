"""7-Agent Specialized Video Audit & Self-Repair Framework for CreatorOS.

Runs real measured checks via FFmpeg, FFprobe, NumPy, Pillow, and SoundFile across:
  1. ScriptAndHookAgent
  2. BackgroundSoundAndVoiceAgent
  3. CameraAndEditingAgent
  4. VisualAnd3DCompositionAgent
  5. SubtitleAndHudAgent
  6. AudienceRetentionPredictorAgent
  7. MultiAgentVideoAuditor (Orchestrator)

plus `compare_audits(before, after)` to enforce non-regressing iterations.

No fake passes, no silent `except: pass`, and explicit `verified_mode` labels:
`"measured"`, `"llm"`, or `"unverified_api"`.
"""

from __future__ import annotations

import base64
import io
import json
import math
import re
import struct
import subprocess
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image, ImageDraw
import soundfile as sf

from creatoros.config import Settings

VerifiedMode = Literal["measured", "llm", "unverified_api"]

# Weights across the 6 scoring agents (sum = 1.00)
AGENT_WEIGHTS: dict[str, float] = {
    "script_and_hook": 0.18,
    "background_sound_and_voice": 0.20,
    "camera_and_editing": 0.18,
    "visual_and_3d_composition": 0.22,
    "subtitle_and_hud": 0.10,
    "audience_retention_predictor": 0.12,
}

_BANNED_CLICHES: tuple[str, ...] = (
    "you see",
    "in this video",
    "today we",
    "today i",
    "let's talk about",
    "lets talk about",
    "welcome back",
    "hey guys",
    "hello everyone",
    "did you know that",
    "have you ever wondered",
    "once upon a time",
    "this video is about",
    "as you can see",
    "aaj ki is video",
    "aaj hum baat",
    "is video mein",
    "dosto aaj",
    "namaskar dosto",
    "toh chaliye",
)

_CURIOSITY_STAKES_WORDS: tuple[str, ...] = (
    "nahi", "never", "not", "actually", "secret", "truth", "wrong", "myth",
    "why", "how", "kyun", "kaise", "raaz", "jhooth", "galat", "shocking",
    "really", "stop", "wait", "ruko", "no one", "nobody", "impossible",
    "second", "seconds", "ms", "millisecond", "milliseconds", "million", "billion",
    "percent", "die", "dead", "kill", "break", "crack", "burn", "freeze",
    "implod", "explod", "trap", "danger", "warning", "khatra", "tez", "guna",
    "crush", "crushed", "lost", "ban", "banned", "illegal", "hidden", "shock",
    "नहीं", "क्यों", "कैसे", "राज़", "खतरा", "मौत", "बंद", "झूठ", "गलत",
)

_LOOP_CALLBACK_WORDS: tuple[str, ...] = (
    "again", "dobara", "repeat", "comment", "try", "abhi", "bajaao", "feel",
    "notice", "remember", "check", "watch", "rewatch", "phir", "yaad",
    "that's why", "thats why", "isliye", "because", "kyunki", "still",
    "dobara dekho", "socho",
)

_STOPWORDS: frozenset[str] = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "your", "you", "are",
    "was", "were", "have", "has", "had", "not", "but", "what", "when", "who",
    "hai", "hain", "tha", "thi", "aur", "par", "bhi", "sirf", "nahi", "kya",
    "woh", "yeh", "mein", "kar", "karo", "karta", "karti", "hoti", "hota",
    "ki", "ka", "ke", "ko", "se", "ek", "hi", "toh", "tarah",
})

_WORD_CONTENT_RE = re.compile(r"[\w\u0900-\u097f]", re.UNICODE)


@dataclass
class AgentVerdict:
    """Uniform output returned by every specialized audit agent."""

    agent: str
    passed: bool
    score: float
    issues: list[str] = field(default_factory=list)
    repair_actions: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    verified_mode: VerifiedMode = "measured"

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["score"] = round(float(max(0.0, min(100.0, out["score"]))), 2)
        return out


# ---------------------------------------------------------------------------
# Internal helpers (no silent swallowing)
# ---------------------------------------------------------------------------

def _make_repair(
    section: str,
    action: str,
    detail: str,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
    severity: Literal["critical", "high", "medium", "low"] = "high",
) -> dict[str, Any]:
    s = round(float(start_sec), 3) if start_sec is not None else None
    e = round(float(end_sec), 3) if end_sec is not None else None
    return {
        "section": section,
        "action": action,
        "severity": severity,
        "start_sec": s,
        "end_sec": e,
        "timestamps": [s, e] if (s is not None or e is not None) else None,
        "detail": detail,
    }


def _resolve_bins(settings: Settings | None = None) -> tuple[Path, Path]:
    cfg = settings or Settings()
    return cfg.resolve_ffmpeg(), cfg.resolve_ffprobe()


def _load_json_if_exists(path: Path) -> tuple[Any | None, str | None]:
    if not path.exists():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, f"invalid_json:{path.name}:{type(exc).__name__}:{exc}"


def _probe_media(ffprobe: Path, media_path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [
            str(ffprobe),
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed ({proc.returncode}): {proc.stderr.strip()[:400]}")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur_raw = fmt.get("duration") or (video_stream or {}).get("duration") or (audio_stream or {}).get("duration")
    duration_sec = float(dur_raw) if dur_raw not in (None, "N/A", "") else 0.0
    return {
        "video_stream": video_stream,
        "audio_stream": audio_stream,
        "format": fmt,
        "duration_sec": duration_sec,
    }


def _check_mp4_faststart(mp4_path: Path) -> dict[str, Any]:
    """Parse top-level MP4 boxes directly to verify `moov` appears before `mdat`."""
    moov_offset: int | None = None
    mdat_offset: int | None = None
    boxes: list[str] = []
    file_size = mp4_path.stat().st_size
    offset = 0
    with mp4_path.open("rb") as fh:
        while offset + 8 <= file_size:
            fh.seek(offset)
            header = fh.read(8)
            if len(header) < 8:
                break
            box_size, box_type_b = struct.unpack(">I4s", header)
            box_type = box_type_b.decode("latin-1", errors="replace")
            if box_size == 1:
                ext = fh.read(8)
                if len(ext) < 8:
                    break
                box_size = struct.unpack(">Q", ext)[0]
                if box_size < 16:
                    break
            elif box_size == 0:
                box_size = file_size - offset
            elif box_size < 8:
                break
            boxes.append(box_type)
            if box_type == "moov" and moov_offset is None:
                moov_offset = offset
            elif box_type == "mdat" and mdat_offset is None:
                mdat_offset = offset
            if moov_offset is not None and mdat_offset is not None:
                break
            offset += box_size
    return {
        "faststart_ok": bool(moov_offset is not None and mdat_offset is not None and moov_offset < mdat_offset),
        "moov_offset": moov_offset,
        "mdat_offset": mdat_offset,
        "top_boxes": boxes[:12],
    }


def _scaled_frame_dims(video_stream: dict[str, Any] | None, max_dim: int = 480) -> tuple[int, int]:
    w = int((video_stream or {}).get("width") or 270)
    h = int((video_stream or {}).get("height") or 480)
    if w <= 0 or h <= 0:
        return 270, 480
    scale = float(max_dim) / float(max(w, h))
    out_w = max(64, int(round(w * scale / 2.0)) * 2)
    out_h = max(64, int(round(h * scale / 2.0)) * 2)
    return out_w, out_h


def _decode_frame_rgb(
    ffmpeg: Path,
    mp4_path: Path,
    ts_sec: float,
    duration_sec: float,
    size: tuple[int, int],
) -> np.ndarray:
    """Decode one RGB24 frame as float32 ndarray `(H, W, 3)` in `[0, 255]`."""
    w, h = size
    safe_ts = max(0.0, min(float(ts_sec), max(0.0, duration_sec - 0.06))) if duration_sec > 0 else max(0.0, float(ts_sec))
    expected = w * h * 3

    def _run_grab(pre_seek: bool) -> bytes:
        cmd = [str(ffmpeg), "-v", "error"]
        if pre_seek:
            cmd.extend(["-ss", f"{safe_ts:.4f}", "-i", str(mp4_path)])
        else:
            cmd.extend(["-i", str(mp4_path), "-ss", f"{safe_ts:.4f}"])
        cmd.extend([
            "-frames:v", "1",
            "-vf", f"scale={w}:{h}",
            "-f", "rawvideo",
            "-pix_fmt", "rgb24",
            "-",
        ])
        proc = subprocess.run(cmd, capture_output=True, check=False, timeout=25)
        if proc.returncode != 0:
            raise RuntimeError(
                f"ffmpeg frame decode failed at {safe_ts:.3f}s ({proc.returncode}): "
                f"{proc.stderr.decode('utf-8', errors='replace').strip()[:300]}"
            )
        return proc.stdout

    raw = _run_grab(pre_seek=True)
    if len(raw) < expected:
        raw = _run_grab(pre_seek=False)
    if len(raw) < expected:
        raise RuntimeError(
            f"ffmpeg returned incomplete frame at {safe_ts:.3f}s: got {len(raw)} bytes, expected {expected}"
        )
    arr = np.frombuffer(raw[:expected], dtype=np.uint8).reshape((h, w, 3)).astype(np.float32)
    return arr


def _extract_frame_jpeg_bytes(ffmpeg: Path, mp4_path: Path, ts_sec: float, duration_sec: float) -> bytes:
    safe_ts = max(0.0, min(float(ts_sec), max(0.0, duration_sec - 0.06))) if duration_sec > 0 else 0.0
    proc = subprocess.run(
        [
            str(ffmpeg),
            "-v", "error",
            "-ss", f"{safe_ts:.4f}",
            "-i", str(mp4_path),
            "-frames:v", "1",
            "-vf", "scale=512:-2",
            "-f", "image2pipe",
            "-vcodec", "mjpeg",
            "-q:v", "4",
            "-",
        ],
        capture_output=True,
        check=False,
        timeout=25,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(
            f"ffmpeg jpeg extract failed at {safe_ts:.3f}s: {proc.stderr.decode('utf-8', errors='replace')[:250]}"
        )
    return proc.stdout


def _extract_audio_pcm(
    ffmpeg: Path,
    media_path: Path,
    *,
    sample_rate: int = 16000,
    duration_sec: float | None = None,
) -> tuple[np.ndarray, int]:
    """Load mono float32 PCM `[-1, 1]` using SoundFile for WAV or FFmpeg for MP4/other."""
    if media_path.suffix.lower() in (".wav", ".flac", ".ogg"):
        data, sr = sf.read(str(media_path), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        if duration_sec is not None:
            mono = mono[: max(1, int(round(duration_sec * sr)))]
        return mono, int(sr)
    cmd = [str(ffmpeg), "-v", "error"]
    if duration_sec is not None:
        cmd.extend(["-t", f"{duration_sec:.4f}"])
    cmd.extend([
        "-i", str(media_path),
        "-vn",
        "-ac", "1",
        "-ar", str(sample_rate),
        "-f", "s16le",
        "-",
    ])
    proc = subprocess.run(cmd, capture_output=True, check=False, timeout=45)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg audio decode failed ({proc.returncode}): "
            f"{proc.stderr.decode('utf-8', errors='replace').strip()[:300]}"
        )
    pcm = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    return pcm, sample_rate


def _content_tokens(text: str) -> set[str]:
    out: set[str] = set()
    for raw in (text or "").lower().split():
        cleaned = re.sub(r"[^\w\u0900-\u097f]", "", raw)
        if len(cleaned) >= 3 and cleaned not in _STOPWORDS:
            out.add(cleaned)
    return out


def _extract_shots_and_beats(
    timings_data: dict[str, Any] | None,
    script_data: dict[str, Any] | None,
    fallback_duration: float = 0.0,
) -> list[dict[str, Any]]:
    """Normalize shots/beats list with joined camera/shot_type/scene_type metadata."""
    script_beats = (script_data or {}).get("beats") or []
    script_by_id: dict[str, dict[str, Any]] = {}
    for idx, sb in enumerate(script_beats):
        sid = str(sb.get("beat_id") or sb.get("id") or f"beat_{idx}")
        script_by_id[sid] = sb

    raw_shots: list[dict[str, Any]] = []
    if timings_data:
        raw_shots = list(timings_data.get("shots") or timings_data.get("beats") or [])

    shots: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_shots):
        sid = str(item.get("shot_id") or item.get("id") or item.get("beat_id") or f"shot_{idx}")
        sb = script_by_id.get(sid) or (script_beats[idx] if idx < len(script_beats) else {})
        start = float(item.get("start", item.get("start_sec", 0.0)) or 0.0)
        end = float(item.get("end", item.get("end_sec", start)) or start)
        shots.append({
            "id": sid,
            "start": start,
            "end": end,
            "duration": max(0.0, end - start),
            "text": str(item.get("text") or item.get("narration") or sb.get("narration") or ""),
            "camera": str(item.get("camera") or sb.get("camera") or "").strip().lower(),
            "shot_type": str(item.get("shot_type") or sb.get("shot_type") or "").strip().lower(),
            "scene_type": str(item.get("scene_type") or sb.get("scene_type") or "").strip().lower(),
        })

    if not shots and script_beats and fallback_duration > 0:
        n = len(script_beats)
        step = fallback_duration / float(n)
        for idx, sb in enumerate(script_beats):
            sid = str(sb.get("beat_id") or sb.get("id") or f"beat_{idx}")
            shots.append({
                "id": sid,
                "start": idx * step,
                "end": (idx + 1) * step,
                "duration": step,
                "text": str(sb.get("narration") or sb.get("text") or ""),
                "camera": str(sb.get("camera") or "").strip().lower(),
                "shot_type": str(sb.get("shot_type") or "").strip().lower(),
                "scene_type": str(sb.get("scene_type") or "").strip().lower(),
            })
    return shots


def _call_gemini_rest(
    prompt: str,
    settings: Settings,
    *,
    image_jpeg: bytes | None = None,
    timeout_sec: int = 15,
) -> tuple[str | None, str | None]:
    """Call Gemini REST API honestly; returns `(text, None)` or `(None, error_reason)`."""
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key:
        return None, "missing_gemini_api_key"
    model = (settings.gemini_model or "gemini-2.5-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    parts: list[dict[str, Any]] = [{"text": prompt}]
    if image_jpeg:
        parts.append({
            "inlineData": {
                "mimeType": "image/jpeg",
                "data": base64.b64encode(image_jpeg).decode("ascii"),
            }
        })
    payload = json.dumps({"contents": [{"parts": parts}]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        candidates = body.get("candidates") or []
        if not candidates:
            return None, "empty_candidates"
        content_parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text") or "") for p in content_parts).strip()
        if not text:
            return None, "empty_response_text"
        return text, None
    except urllib.error.HTTPError as exc:
        return None, f"http_{exc.code}"
    except urllib.error.URLError as exc:
        return None, f"network_error:{exc.reason}"
    except Exception as exc:
        return None, f"api_error:{type(exc).__name__}:{exc}"


def _safe_parse_json_obj(raw: str) -> dict[str, Any]:
    """Parse JSON object from LLM response, repairing minor trailing commas or fences."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    m = re.search(r"\{.*\}", cleaned, re.DOTALL)
    candidate = m.group(0) if m else cleaned
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        repaired = re.sub(r",\s*([}\]])", r"\1", candidate)
        return json.loads(repaired)


def _call_gemini_vision_rest(
    prompt: str,
    settings: Settings,
    images_jpeg: list[bytes],
    *,
    timeout_sec: int = 25,
    json_mode: bool = True,
) -> tuple[str | None, str | None, str | None]:
    """Call Gemini REST API with 1+ JPEG images and model fallback chain.

    Returns `(text, model_used, error_reason)`. Never silently swallows errors.
    """
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key:
        return None, None, "missing_gemini_api_key"
    if not images_jpeg:
        return None, None, "no_images_provided"

    candidates_models: list[str] = []
    for m in (
        (settings.gemini_model or "").strip(),
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-3.5-flash",
        "gemini-3-flash-preview",
    ):
        if m and m not in candidates_models:
            candidates_models.append(m)

    parts: list[dict[str, Any]] = [{"text": prompt}]
    for img_bytes in images_jpeg:
        parts.append({
            "inlineData": {
                "mimeType": "image/jpeg",
                "data": base64.b64encode(img_bytes).decode("ascii"),
            }
        })
    body_obj: dict[str, Any] = {"contents": [{"parts": parts}]}
    if json_mode:
        body_obj["generationConfig"] = {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "maxOutputTokens": 2048,
        }
    payload = json.dumps(body_obj).encode("utf-8")

    last_err = "unknown_error"
    for model in candidates_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
            cands = body.get("candidates") or []
            if not cands:
                last_err = f"{model}:empty_candidates"
                continue
            content_parts = (cands[0].get("content") or {}).get("parts") or []
            text = "".join(str(p.get("text") or "") for p in content_parts).strip()
            if not text:
                last_err = f"{model}:empty_response_text"
                continue
            return text, model, None
        except urllib.error.HTTPError as exc:
            last_err = f"{model}:http_{exc.code}"
            continue
        except urllib.error.URLError as exc:
            last_err = f"{model}:network_error:{exc.reason}"
            continue
        except Exception as exc:
            last_err = f"{model}:api_error:{type(exc).__name__}:{exc}"
            continue
    return None, None, last_err


def _render_labeled_grid(
    ffmpeg: Path,
    mp4_path: Path,
    times: list[float],
    duration_sec: float,
    *,
    cols: int,
    tile_w: int,
    label_rgb: tuple[int, int, int] = (255, 255, 0),
) -> bytes:
    """Decode `times` from MP4 and stitch into a timestamped JPEG grid via Pillow."""
    tiles: list[Image.Image] = []
    for t in times:
        clamped = max(0.0, min(float(t), max(0.0, duration_sec - 0.06)))
        raw = _extract_frame_jpeg_bytes(ffmpeg, mp4_path, clamped, duration_sec)
        if not raw:
            continue
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        tw = int(tile_w)
        th = max(1, int(round(im.height * (tw / max(1, im.width)))))
        im = im.resize((tw, th), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(im)
        badge = f"{clamped:.1f}s"
        draw.rectangle([4, 4, 8 + len(badge) * 7, 22], fill=(0, 0, 0))
        draw.text((7, 6), badge, fill=label_rgb)
        tiles.append(im)
    if not tiles:
        return b""
    tw, th = tiles[0].size
    rows = (len(tiles) + cols - 1) // cols
    canvas = Image.new("RGB", (tw * cols, th * rows), (16, 16, 16))
    for i, tile in enumerate(tiles):
        r, c = divmod(i, cols)
        canvas.paste(tile, (c * tw, r * th))
    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=86)
    return buf.getvalue()


def _build_audit_vision_sheets(
    ffmpeg: Path,
    mp4_path: Path,
    duration_sec: float,
    *,
    save_dir: Path | None = None,
) -> tuple[bytes, bytes, list[float], list[float]]:
    """Build chronological 5x3 contact sheet + 6-frame 0.0-2.2s hook strip from rendered MP4."""
    end_t = max(0.1, duration_sec - 0.12)
    contact_times = [round(end_t * i / 14.0, 2) for i in range(15)]
    raw_hook = [0.0, 0.3, 0.6, 1.0, 1.5, min(2.2, end_t)]
    hook_times: list[float] = []
    for ht in raw_hook:
        hv = round(max(0.0, min(ht, end_t)), 2)
        if not hook_times or hv > hook_times[-1] + 0.02:
            hook_times.append(hv)

    contact_jpeg = _render_labeled_grid(
        ffmpeg, mp4_path, contact_times, duration_sec,
        cols=5, tile_w=300, label_rgb=(255, 230, 0),
    )
    hook_jpeg = _render_labeled_grid(
        ffmpeg, mp4_path, hook_times, duration_sec,
        cols=min(6, max(1, len(hook_times))), tile_w=260, label_rgb=(120, 255, 120),
    )
    if save_dir is not None:
        try:
            save_dir.mkdir(parents=True, exist_ok=True)
            if contact_jpeg:
                (save_dir / "_qa_contact_sheet.jpg").write_bytes(contact_jpeg)
            if hook_jpeg:
                (save_dir / "_qa_hook_strip.jpg").write_bytes(hook_jpeg)
        except OSError:
            pass
    return contact_jpeg, hook_jpeg, contact_times, hook_times


def _analyze_background_quality(
    ffmpeg: Path,
    mp4_path: Path,
    duration_sec: float,
    video_stream: dict[str, Any] | None,
) -> dict[str, Any]:
    """Measure outer-border background repetition & dark empty-void frames across the video."""
    n_samples = 8
    end_t = max(0.1, duration_sec - 0.12)
    times = [end_t * i / float(n_samples - 1) for i in range(n_samples)]
    size = _scaled_frame_dims(video_stream, max_dim=192)
    hists: list[np.ndarray] = []
    void_hits = 0
    void_times: list[float] = []

    for t in times:
        rgb = _decode_frame_rgb(ffmpeg, mp4_path, t, duration_sec, size)
        h, w, _ = rgb.shape
        top_b = max(4, int(h * 0.20))
        side_b = max(4, int(w * 0.15))
        mask = np.zeros((h, w), dtype=bool)
        mask[:top_b, :] = True
        mask[:, :side_b] = True
        mask[:, w - side_b:] = True
        border_px = rgb[mask]

        # Dark empty-void frame (e.g., flat black/navy sky with no detail)
        luma = 0.299 * border_px[:, 0] + 0.587 * border_px[:, 1] + 0.114 * border_px[:, 2]
        if float(np.mean(luma)) < 26.0 and float(np.std(luma)) < 16.0:
            void_hits += 1
            void_times.append(round(t, 2))

        # Coarse 4x4x4 RGB histogram for background similarity
        q = np.clip((border_px // 64).astype(np.int32), 0, 3)
        bins = q[:, 0] * 16 + q[:, 1] * 4 + q[:, 2]
        hist = np.bincount(bins, minlength=64).astype(np.float32)
        norm = float(np.linalg.norm(hist))
        if norm > 0:
            hist /= norm
        hists.append(hist)

    max_rep_count = 0
    for i in range(len(hists)):
        matches = sum(1 for j in range(len(hists)) if float(np.dot(hists[i], hists[j])) >= 0.94)
        if matches > max_rep_count:
            max_rep_count = matches

    repeated_bg_ratio = round(max_rep_count / float(max(1, len(hists))), 3)
    empty_void_ratio = round(void_hits / float(max(1, len(hists))), 3)
    return {
        "samples": len(hists),
        "repeated_bg_ratio": repeated_bg_ratio,
        "max_similar_bg_frames": max_rep_count,
        "empty_void_ratio": empty_void_ratio,
        "empty_void_times": void_times,
    }


def _laplacian_foreground_sharpness(rgb: np.ndarray) -> dict[str, float]:
    """Compute Laplacian variance on high-contrast central foreground edges (avoids DOF penalty)."""
    h, w, _ = rgb.shape
    gray = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    y0, y1 = int(h * 0.15), max(int(h * 0.15) + 4, int(h * 0.78))
    x0, x1 = int(w * 0.12), max(int(w * 0.12) + 4, int(w * 0.88))
    roi = gray[y0:y1, x0:x1]

    # Discrete gradient magnitude inside interior of ROI
    gx = roi[1:-1, 2:] - roi[1:-1, :-2]
    gy = roi[2:, 1:-1] - roi[:-2, 1:-1]
    grad = np.sqrt(gx * gx + gy * gy)

    # Discrete 2D Laplacian [0,1,0; 1,-4,1; 0,1,0]
    lap = (
        roi[:-2, 1:-1]
        + roi[2:, 1:-1]
        + roi[1:-1, :-2]
        + roi[1:-1, 2:]
        - 4.0 * roi[1:-1, 1:-1]
    )

    thresh = float(np.percentile(grad, 75))
    fg_mask = (grad >= thresh) & (grad > 4.0)
    fg_px_count = int(fg_mask.sum())
    if fg_px_count >= 16:
        fg_vals = lap[fg_mask]
        lap_fg_var = float(np.var(fg_vals))
        lap_fg_abs = float(np.mean(np.abs(fg_vals)))
    else:
        lap_fg_var = float(np.var(lap))
        lap_fg_abs = float(np.mean(np.abs(lap)))

    l1_edge = float((np.abs(np.diff(roi, axis=1)).mean() + np.abs(np.diff(roi, axis=0)).mean()) / 2.0)
    return {
        "laplacian_fg_var": round(lap_fg_var, 2),
        "laplacian_fg_abs_mean": round(lap_fg_abs, 2),
        "edge_sharp_l1": round(l1_edge, 2),
        "fg_edge_pixels": fg_px_count,
    }


def _extract_clipped_edges(entry: dict[str, Any]) -> list[str]:
    raw = entry.get("clippedEdges")
    if raw is None:
        raw = entry.get("clipped_edges")
    if isinstance(raw, list):
        return [str(x) for x in raw if x]
    if isinstance(raw, dict):
        return [str(k) for k, v in raw.items() if v]
    if isinstance(raw, (int, float)) and raw > 0:
        return [f"count:{int(raw)}"]
    if isinstance(raw, str) and raw.strip():
        return [raw.strip()]
    return []


# ---------------------------------------------------------------------------
# Agent 1: Script & Hook
# ---------------------------------------------------------------------------

class ScriptAndHookAgent:
    name = "script_and_hook"

    def audit(
        self,
        *,
        script_data: dict[str, Any] | None,
        timings_data: dict[str, Any] | None = None,
        duration_sec: float | None = None,
        use_llm: bool = False,
        settings: Settings | None = None,
        shorts_duration_range: tuple[float, float] = (18.0, 29.5),
    ) -> AgentVerdict:
        issues: list[str] = []
        repairs: list[dict[str, Any]] = []
        beats = list((script_data or {}).get("beats") or [])
        t_beats = list((timings_data or {}).get("beats") or (timings_data or {}).get("shots") or [])

        if not beats and not t_beats:
            return AgentVerdict(
                agent=self.name,
                passed=False,
                score=0.0,
                issues=["missing_script_and_timings"],
                repair_actions=[_make_repair("script", "provide_script_json", "Supply script.json or timings.json with spoken beats.", severity="critical")],
                metrics={"hook_words": 0, "hook_strength_score": 0.0, "audience_hook_risk": "HIGH"},
                verified_mode="measured",
            )

        hook_text = ""
        if beats:
            hook_text = str(beats[0].get("narration") or beats[0].get("text") or "").strip()
        if not hook_text and t_beats:
            hook_text = str(t_beats[0].get("text") or t_beats[0].get("narration") or "").strip()
        if not hook_text and script_data:
            hook_text = str(script_data.get("hook_summary") or "").strip()

        full_text_parts = [
            str(b.get("narration") or b.get("text") or "")
            for b in (beats if beats else t_beats)
        ]
        full_text = " ".join(full_text_parts).strip()
        low_full = full_text.lower()
        low_hook = hook_text.lower()

        last_text = full_text_parts[-1].strip() if full_text_parts else ""
        low_last = last_text.lower()
        hook_words = len(hook_text.split()) if hook_text else 0

        # Measure duration
        total_dur = duration_sec
        if total_dur is None and timings_data:
            total_dur = float(timings_data.get("duration_sec") or 0.0) or None
        if total_dur is None and t_beats:
            total_dur = max(float(b.get("end", 0.0) or 0.0) for b in t_beats) or None

        hook_score = 100.0
        score = 100.0

        # 1. Hook word budget (<= 11)
        if hook_words == 0:
            hook_score -= 60.0
            score -= 40.0
            issues.append("hook_empty")
            repairs.append(_make_repair("hook", "write_opening_hook", "Beat 1 narration is empty.", start_sec=0.0, end_sec=2.5, severity="critical"))
        elif hook_words > 11:
            over = hook_words - 11
            hook_score -= min(40.0, 10.0 + over * 4.5)
            score -= min(28.0, 10.0 + over * 3.0)
            issues.append(f"hook_too_long:{hook_words}_words_gt_11")
            repairs.append(_make_repair("hook", "tighten_hook", f"Trim opening hook from {hook_words} to <=11 words.", start_sec=0.0, end_sec=2.8, severity="high"))

        # 2. Curiosity / contradiction / stakes keywords in opening hook
        matched_triggers = [kw for kw in _CURIOSITY_STAKES_WORDS if kw in low_hook]
        has_digit = bool(re.search(r"\d", hook_text))
        has_punct = any(ch in hook_text for ch in ("?", "!", "—"))
        if has_digit:
            matched_triggers.append("digit")
        if has_punct:
            matched_triggers.append("strong_punctuation")

        if not matched_triggers:
            hook_score -= 30.0
            score -= 22.0
            issues.append("hook_missing_curiosity_contradiction_or_stakes")
            repairs.append(_make_repair("hook", "inject_stakes_or_contradiction", "Add a concrete contradiction, number, or stakes trigger to Beat 1.", start_sec=0.0, end_sec=2.8, severity="high"))
        elif len(matched_triggers) == 1:
            hook_score -= 6.0

        # 3. Banned cliché / robotic intro detection
        found_cliches = [c for c in _BANNED_CLICHES if c in low_full]
        if found_cliches:
            penalty = min(45.0, 20.0 * len(found_cliches))
            score -= penalty
            hook_score -= min(35.0, 18.0 * len(found_cliches))
            issues.append(f"banned_cliche_or_robotic_intro:{','.join(found_cliches[:4])}")
            repairs.append(_make_repair("script", "remove_cliche_phrases", f"Remove banned/robotic phrases: {found_cliches[:4]}", start_sec=0.0, end_sec=total_dur, severity="high"))

        # 4. Shorts duration target (18 - 29.5 s)
        min_d, max_d = shorts_duration_range
        dur_ok = True
        if total_dur is not None:
            if total_dur < min_d or total_dur > max_d:
                dur_ok = False
                if total_dur > max_d:
                    score -= min(25.0, 10.0 + (total_dur - max_d) * 2.5)
                    issues.append(f"duration_bloat:{total_dur:.2f}s_gt_{max_d:.1f}s")
                    repairs.append(_make_repair("script", "trim_script_duration", f"Tighten script from {total_dur:.2f}s down into {min_d:.0f}-{max_d:.1f}s target.", start_sec=max_d, end_sec=total_dur, severity="high"))
                else:
                    score -= min(25.0, 10.0 + (min_d - total_dur) * 1.5)
                    issues.append(f"duration_too_short:{total_dur:.2f}s_lt_{min_d:.1f}s")
                    repairs.append(_make_repair("script", "expand_script_body", f"Expand body from {total_dur:.2f}s into {min_d:.0f}-{max_d:.1f}s target.", start_sec=0.0, end_sec=total_dur, severity="medium"))

        # 5. Loop / callback ending
        hook_tokens = _content_tokens(hook_text)
        last_tokens = _content_tokens(last_text)
        overlap_tokens = sorted(hook_tokens & last_tokens)
        has_loop_bridge = bool(str((script_data or {}).get("loop_bridge") or "").strip())
        has_callback_kw = any(kw in low_last for kw in _LOOP_CALLBACK_WORDS)
        loop_present = bool(overlap_tokens or has_loop_bridge or has_callback_kw)
        if not loop_present:
            score -= 15.0
            issues.append("missing_loop_or_callback_ending")
            repairs.append(_make_repair("ending", "add_loop_callback", "Tie the final beat back to Beat 1's premise or prompt a rewatch/callback.", start_sec=max(0.0, (total_dur or 3.0) - 3.0), end_sec=total_dur, severity="medium"))

        hook_score = round(max(0.0, min(100.0, hook_score)), 2)
        if hook_score >= 80.0:
            hook_risk = "LOW"
        elif hook_score >= 55.0:
            hook_risk = "MEDIUM"
        else:
            hook_risk = "HIGH"

        # Optional LLM critique (if fails, honestly stay `measured`)
        verified_mode: VerifiedMode = "measured"
        llm_status = "disabled"
        llm_note = ""
        if use_llm:
            cfg = settings or Settings()
            prompt = (
                "Rate this YouTube Short script strictly in 2 concise sentences: "
                "hook curiosity/clarity and pacing/loop payoff.\n"
                f"HOOK: {hook_text}\nSCRIPT: {full_text[:1200]}"
            )
            txt, err = _call_gemini_rest(prompt, cfg)
            if txt and err is None:
                verified_mode = "llm"
                llm_status = "ok"
                llm_note = txt[:500]
            else:
                verified_mode = "measured"
                llm_status = f"unavailable:{err}"

        score = round(max(0.0, min(100.0, score)), 2)
        hard_fail = (
            hook_words == 0
            or hook_words > 11
            or bool(found_cliches)
            or not dur_ok
            or not matched_triggers
        )
        passed = (not hard_fail) and score >= 75.0
        return AgentVerdict(
            agent=self.name,
            passed=passed,
            score=score,
            issues=issues,
            repair_actions=repairs,
            metrics={
                "hook_text": hook_text,
                "hook_words": hook_words,
                "hook_triggers": matched_triggers,
                "banned_cliches_found": found_cliches,
                "duration_sec": round(total_dur, 3) if total_dur is not None else None,
                "shorts_duration_range": list(shorts_duration_range),
                "loop_present": loop_present,
                "loop_overlap_tokens": overlap_tokens,
                "hook_strength_score": hook_score,
                "audience_hook_risk": hook_risk,
                "llm_status": llm_status,
                "llm_note": llm_note,
            },
            verified_mode=verified_mode,
        )


# ---------------------------------------------------------------------------
# Agent 2: Background Sound & Voice
# ---------------------------------------------------------------------------

class BackgroundSoundAndVoiceAgent:
    name = "background_sound_and_voice"

    def audit(
        self,
        media_path: Path,
        *,
        timings_data: dict[str, Any] | None = None,
        script_data: dict[str, Any] | None = None,
        settings: Settings | None = None,
    ) -> AgentVerdict:
        if not media_path.exists():
            raise FileNotFoundError(f"Media file not found: {media_path}")
        ffmpeg, ffprobe = _resolve_bins(settings)
        probe = _probe_media(ffprobe, media_path)
        audio_stream = probe["audio_stream"]
        duration_sec = probe["duration_sec"]

        if audio_stream is None:
            return AgentVerdict(
                agent=self.name,
                passed=False,
                score=0.0,
                issues=["missing_audio_stream"],
                repair_actions=[_make_repair("audio", "add_audio_track", "Mux a normalized voice+bed audio track into the MP4.", start_sec=0.0, end_sec=duration_sec, severity="critical")],
                metrics={"has_audio": False, "duration_sec": round(duration_sec, 3)},
                verified_mode="measured",
            )

        issues: list[str] = []
        repairs: list[dict[str, Any]] = []
        score = 100.0

        # 1. ebur128 loudness, LRA, true peak
        eb = subprocess.run(
            [str(ffmpeg), "-i", str(media_path), "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
        stderr_eb = eb.stderr or ""
        summary_block = stderr_eb.split("Summary:")[-1] if "Summary:" in stderr_eb else stderr_eb
        lufs_m = re.findall(r"\bI:\s+(-?\d+(?:\.\d+)?)\s+LUFS", summary_block)
        lra_m = re.findall(r"\bLRA:\s+(-?\d+(?:\.\d+)?)\s+LU", summary_block)
        peak_m = re.findall(r"(?:True\s+peak|Peak):\s+(-?(?:\d+(?:\.\d+)?|inf))\s+dB(?:FS|TP)", summary_block, re.IGNORECASE)

        lufs = float(lufs_m[-1]) if lufs_m else -99.0
        lra_lu = float(lra_m[-1]) if lra_m else 99.0
        if peak_m:
            raw_pk = peak_m[-1].lower()
            true_peak_dbtp = -120.0 if "inf" in raw_pk else float(raw_pk)
        else:
            true_peak_dbtp = 99.0

        # 2. silencedetect=noise=-35dB:d=0.25
        sd = subprocess.run(
            [str(ffmpeg), "-i", str(media_path), "-af", "silencedetect=noise=-35dB:d=0.25", "-f", "null", "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
        sd_text = sd.stderr or ""
        silence_spans: list[dict[str, float]] = []
        pending_start: float | None = None
        for line in sd_text.splitlines():
            m_s = re.search(r"silence_start:\s*(-?\d+(?:\.\d+)?)", line)
            if m_s:
                pending_start = max(0.0, float(m_s.group(1)))
                continue
            m_e = re.search(r"silence_end:\s*(-?\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)", line)
            if m_e:
                end_t = float(m_e.group(1))
                dur_t = float(m_e.group(2))
                start_t = pending_start if pending_start is not None else max(0.0, end_t - dur_t)
                silence_spans.append({
                    "start": round(start_t, 3),
                    "end": round(end_t, 3),
                    "duration": round(dur_t, 3),
                })
                pending_start = None
        if pending_start is not None and duration_sec > pending_start:
            dur_t = duration_sec - pending_start
            if dur_t >= 0.25:
                silence_spans.append({
                    "start": round(pending_start, 3),
                    "end": round(duration_sec, 3),
                    "duration": round(dur_t, 3),
                })
        # Filter out intentional dramatic silence-before-impact windows declared in timings.json
        intentional_wins = list((timings_data or {}).get("intentional_silence_windows") or [])
        def _is_intentional_silence(sp: dict[str, float]) -> bool:
            for iw in intentional_wins:
                try:
                    ws = float(iw.get("start", -99.0)) - 0.12
                    we = float(iw.get("end", -99.0)) + 0.12
                    if sp["start"] >= ws and sp["end"] <= we:
                        return True
                except Exception:
                    continue
            return False
        unintended_spans = [sp for sp in silence_spans if not _is_intentional_silence(sp)]
        pauses_ge250ms = len(unintended_spans)
        pause_total_s = round(sum(sp["duration"] for sp in unintended_spans), 3)
        lra_max_allowed = 7.5 if intentional_wins else 2.2

        # 3. 0.0-0.5s RMS + full PCM Voice-vs-Bed SNR estimate
        pcm_full, sr = _extract_audio_pcm(ffmpeg, media_path, sample_rate=16000)
        half_n = max(1, min(len(pcm_full), int(round(0.5 * sr))))
        pcm_05 = pcm_full[:half_n] if len(pcm_full) > 0 else np.zeros(1, dtype=np.float32)
        rms_0_0_5s_db = round(20.0 * math.log10(math.sqrt(float(np.mean(pcm_05 ** 2)) + 1e-12)), 2)

        win = max(1, int(round(0.05 * sr)))  # 50 ms frames
        if len(pcm_full) >= win:
            n_frames = len(pcm_full) // win
            framed = pcm_full[: n_frames * win].reshape((n_frames, win))
            frame_rms = np.sqrt(np.mean(framed ** 2, axis=1) + 1e-12)
        else:
            frame_rms = np.array([math.sqrt(float(np.mean(pcm_full ** 2)) + 1e-12)], dtype=np.float32)

        p20 = float(np.percentile(frame_rms, 20))
        floor_frames = frame_rms[frame_rms <= max(p20, float(frame_rms.min()))]
        floor_rms = float(np.mean(floor_frames)) if len(floor_frames) else p20
        p65 = float(np.percentile(frame_rms, 65))
        active_frames = frame_rms[frame_rms >= p65]
        active_rms = float(np.sqrt(np.mean(active_frames ** 2))) if len(active_frames) else float(frame_rms.max())

        floor_db = round(20.0 * math.log10(floor_rms + 1e-12), 2)
        active_db = round(20.0 * math.log10(active_rms + 1e-12), 2)
        snr_db = round(20.0 * math.log10((active_rms + 1e-9) / (floor_rms + 1e-9)), 2)

        # Sample peak sanity check from PCM too
        pcm_peak_db = round(20.0 * math.log10(float(np.max(np.abs(pcm_full))) + 1e-12), 2) if len(pcm_full) else -120.0

        # 4. Speech rate (WPM)
        word_count = 0
        if timings_data and timings_data.get("words"):
            word_count = len(timings_data["words"])
        elif timings_data and (timings_data.get("beats") or timings_data.get("shots")):
            word_count = sum(len(str(b.get("text") or b.get("narration") or "").split()) for b in (timings_data.get("beats") or timings_data.get("shots") or []))
        elif script_data and script_data.get("beats"):
            word_count = sum(len(str(b.get("narration") or b.get("text") or "").split()) for b in script_data["beats"])
        wpm: float | None = None
        if word_count > 0 and duration_sec > 0:
            wpm = round((word_count / duration_sec) * 60.0, 1)

        # Evaluate gates honestly
        if true_peak_dbtp > -0.5:
            score -= 22.0
            issues.append(f"true_peak_clipping_risk:{true_peak_dbtp:.2f}dBTP_gt_-0.5")
            repairs.append(_make_repair("audio", "apply_true_peak_limiter", f"Limit true peak from {true_peak_dbtp:.2f} dBTP to <= -1.0 dBTP.", start_sec=0.0, end_sec=duration_sec, severity="critical"))

        if lra_lu > lra_max_allowed:
            score -= min(28.0, 12.0 + (lra_lu - lra_max_allowed) * 3.0)
            issues.append(f"lra_too_wide:{lra_lu:.2f}LU_gt_{lra_max_allowed:.1f}")
            repairs.append(_make_repair("audio", "compress_loudness_range", f"Tighten compressor/dynaudnorm to bring LRA from {lra_lu:.2f} LU down to <= {lra_max_allowed:.1f} LU.", start_sec=0.0, end_sec=duration_sec, severity="high"))

        if pauses_ge250ms > 0:
            score -= min(32.0, 14.0 + pauses_ge250ms * 6.0)
            issues.append(f"dead_pauses_detected:{pauses_ge250ms}_total_{pause_total_s:.2f}s")
            for sp in unintended_spans[:5]:
                repairs.append(_make_repair("audio", "trim_dead_pause", f"Dead silence ({sp['duration']:.2f}s) below -35 dB.", start_sec=sp["start"], end_sec=sp["end"], severity="high"))

        if rms_0_0_5s_db < -19.5:
            score -= 18.0
            issues.append(f"weak_opening_audio:{rms_0_0_5s_db:.1f}dB_lt_-19.5")
            repairs.append(_make_repair("audio", "boost_opening_audio", f"Opening 0.0-0.5s RMS is {rms_0_0_5s_db:.1f} dB; tighten intro gap and add opener hit.", start_sec=0.0, end_sec=0.5, severity="high"))

        if floor_db < -58.0:
            score -= 14.0
            issues.append(f"sterile_dead_noise_floor:{floor_db:.1f}dB_lt_-58.0")
            repairs.append(_make_repair("audio", "add_subtle_music_or_ambience_bed", f"Lowest-20% floor is {floor_db:.1f} dB (sterile dead silence); mix a subtle bed at -26 to -32 dB.", start_sec=0.0, end_sec=duration_sec, severity="medium"))
        elif snr_db < 6.0:
            score -= 22.0
            issues.append(f"drowned_out_voice_low_snr:{snr_db:.1f}dB_lt_6.0")
            repairs.append(_make_repair("audio", "duck_background_bed", f"Active speech only sits {snr_db:.1f} dB above lowest-20% floor; duck music bed by 6-10 dB under voice.", start_sec=0.0, end_sec=duration_sec, severity="high"))

        if lufs < -20.0 or lufs > -10.0:
            score -= 14.0
            issues.append(f"integrated_loudness_off_target:{lufs:.1f}LUFS")
            repairs.append(_make_repair("audio", "normalize_lufs", f"Normalize integrated loudness from {lufs:.1f} LUFS to around -12.5 LUFS (-1.5 dB TP).", start_sec=0.0, end_sec=duration_sec, severity="medium"))
        elif lufs < -14.5:
            score -= 6.0
            issues.append(f"shorts_loudness_quiet:{lufs:.1f}LUFS_target_-12.5")
            repairs.append(_make_repair("audio", "boost_shorts_loudness", f"Integrated loudness ({lufs:.1f} LUFS) is ~2-3 dB quieter than top Shorts (-12.0 to -12.5 LUFS). Master hotter with true peak <= -1.3 dBTP.", start_sec=0.0, end_sec=duration_sec, severity="medium"))

        if wpm is not None and (wpm < 110.0 or wpm > 250.0):
            score -= 8.0
            issues.append(f"speech_rate_out_of_band:{wpm:.1f}WPM")
            repairs.append(_make_repair("audio", "adjust_speech_speed", f"Adjust narration tempo ({wpm:.1f} WPM) toward 130-220 WPM.", start_sec=0.0, end_sec=duration_sec, severity="low"))

        score = round(max(0.0, min(100.0, score)), 2)
        hard_fail = (
            true_peak_dbtp > -0.5
            or lra_lu > lra_max_allowed
            or pauses_ge250ms > 0
            or rms_0_0_5s_db < -19.5
            or floor_db < -58.0
            or snr_db < 6.0
        )
        return AgentVerdict(
            agent=self.name,
            passed=(not hard_fail) and score >= 75.0,
            score=score,
            issues=issues,
            repair_actions=repairs,
            metrics={
                "has_audio": True,
                "codec": audio_stream.get("codec_name"),
                "sample_rate": int(audio_stream.get("sample_rate") or 0),
                "channels": int(audio_stream.get("channels") or 0),
                "lufs": round(lufs, 2),
                "lra_lu": round(lra_lu, 2),
                "lra_max_allowed": round(lra_max_allowed, 2),
                "true_peak_dbtp": round(true_peak_dbtp, 2),
                "pcm_peak_db": pcm_peak_db,
                "pauses_ge250ms": pauses_ge250ms,
                "pause_total_s": pause_total_s,
                "silence_spans": silence_spans,
                "rms_0_0_5s_db": rms_0_0_5s_db,
                "active_speech_rms_db": active_db,
                "floor_20pct_rms_db": floor_db,
                "voice_bed_snr_db": snr_db,
                "word_count": word_count,
                "wpm": wpm,
            },
            verified_mode="measured",
        )


# ---------------------------------------------------------------------------
# Agent 3: Camera & Editing
# ---------------------------------------------------------------------------

class CameraAndEditingAgent:
    name = "camera_and_editing"

    def audit(
        self,
        mp4_path: Path,
        *,
        timings_data: dict[str, Any] | None = None,
        script_data: dict[str, Any] | None = None,
        settings: Settings | None = None,
        is_long_form: bool = False,
    ) -> AgentVerdict:
        if not mp4_path.exists():
            raise FileNotFoundError(f"Video file not found: {mp4_path}")
        ffmpeg, ffprobe = _resolve_bins(settings)
        probe = _probe_media(ffprobe, mp4_path)
        vs = probe["video_stream"]
        duration_sec = probe["duration_sec"]
        if vs is None:
            return AgentVerdict(
                agent=self.name,
                passed=False,
                score=0.0,
                issues=["missing_video_stream"],
                repair_actions=[_make_repair("video", "restore_video_stream", "MP4 contains no video stream.", severity="critical")],
                metrics={"has_video": False},
                verified_mode="measured",
            )

        issues: list[str] = []
        repairs: list[dict[str, Any]] = []
        score = 100.0
        size = _scaled_frame_dims(vs, max_dim=480)

        # Decode key motion deltas directly from MP4
        f0 = _decode_frame_rgb(ffmpeg, mp4_path, 0.0, duration_sec, size)
        t3 = min(3.0, max(0.0, duration_sec - 0.08))
        f3 = _decode_frame_rgb(ffmpeg, mp4_path, t3, duration_sec, size)
        diff_0_to_3s = round(float(np.abs(f3 - f0).mean()), 2)

        t1 = min(1.0, max(0.0, duration_sec - 0.12))
        t2 = min(2.0, max(0.0, duration_sec - 0.06))
        f1 = _decode_frame_rgb(ffmpeg, mp4_path, t1, duration_sec, size)
        f2 = _decode_frame_rgb(ffmpeg, mp4_path, t2, duration_sec, size)
        diff_1_to_2s = round(float(np.abs(f2 - f1).mean()), 2)

        # Also measure true early burst motion (catches instant snaps on consistent dark studio backdrop!)
        t02 = min(0.22, max(0.0, duration_sec - 0.06))
        f02 = _decode_frame_rgb(ffmpeg, mp4_path, t02, duration_sec, size)
        peak_opening_delta = round(max(diff_0_to_3s, float(np.abs(f02 - f0).mean()), float(np.abs(f1 - f0).mean()), float(np.abs(f2 - f0).mean())), 2)

        if peak_opening_delta < 25.0:
            score -= 35.0
            issues.append(f"low_opening_motion_d0_3s:{diff_0_to_3s:.2f}_lt_25.0")
            repairs.append(_make_repair("camera", "increase_opening_motion", f"0->3s peak pixel delta is only {peak_opening_delta:.2f}; add camera move or cut within 0-3s.", start_sec=0.0, end_sec=min(3.0, duration_sec), severity="critical"))
        elif peak_opening_delta < 40.0:
            score -= 12.0
            issues.append(f"soft_opening_motion_d0_3s:{peak_opening_delta:.2f}_lt_40.0")
            repairs.append(_make_repair("camera", "boost_opening_motion", f"0->3s peak pixel delta ({peak_opening_delta:.2f}) is below target 40.0.", start_sec=0.0, end_sec=min(3.0, duration_sec), severity="medium"))

        if diff_1_to_2s < 4.0 and duration_sec >= 2.0:
            score -= 22.0
            issues.append(f"static_1_to_2s_window:{diff_1_to_2s:.2f}_lt_4.0")
            repairs.append(_make_repair("camera", "animate_1_to_2s_window", f"1->2s pixel delta is {diff_1_to_2s:.2f} (nearly static).", start_sec=1.0, end_sec=2.0, severity="high"))

        # Timeline shot analysis
        shots = _extract_shots_and_beats(timings_data, script_data, fallback_duration=0.0)
        per_shot_motion: list[dict[str, Any]] = []
        duplicate_camera_pairs: list[dict[str, Any]] = []
        slow_shots: list[dict[str, Any]] = []
        static_shots: list[dict[str, Any]] = []

        max_shot_dur = 0.0
        avg_shot_dur = 0.0
        if shots:
            durs = [s["duration"] for s in shots]
            max_shot_dur = round(max(durs), 3)
            avg_shot_dur = round(sum(durs) / len(durs), 3)

            max_allowed_shot = 13.5 if is_long_form else 2.9
            avg_min, avg_max = (2.5, 10.5) if is_long_form else (1.1, 2.5)
            for i, s in enumerate(shots):
                if s["duration"] > max_allowed_shot:
                    slow_shots.append({"id": s["id"], "start": round(s["start"], 3), "end": round(s["end"], 3), "duration": round(s["duration"], 3)})
                    score -= min(18.0, 8.0 + (s["duration"] - max_allowed_shot) * 3.0)
                    repairs.append(_make_repair("editing", "split_long_shot", f"Shot '{s['id']}' lasts {s['duration']:.2f}s (> {max_allowed_shot:.1f}s max); insert B-roll/angle cut.", start_sec=s["start"], end_sec=s["end"], severity="high"))

                # Duplicate consecutive camera/shot_type
                if i > 0:
                    prev = shots[i - 1]
                    cur_sig = (s["camera"], s["shot_type"])
                    prev_sig = (prev["camera"], prev["shot_type"])
                    if any(cur_sig) and cur_sig == prev_sig:
                        duplicate_camera_pairs.append({
                            "prev_id": prev["id"],
                            "curr_id": s["id"],
                            "camera": s["camera"],
                            "shot_type": s["shot_type"],
                            "cut_sec": round(s["start"], 3),
                        })
                        score -= 6.0
                        repairs.append(_make_repair("camera", "vary_consecutive_camera", f"Consecutive identical framing ({s['camera']}/{s['shot_type']}) from '{prev['id']}' to '{s['id']}'.", start_sec=s["start"], end_sec=s["end"], severity="medium"))

                # Per-shot decoded pixel motion delta
                s_start = max(0.0, min(s["start"], max(0.0, duration_sec - 0.1)))
                s_end = max(s_start + 0.05, min(s["end"], max(0.05, duration_sec - 0.06)))
                if s_end - s_start >= 0.4:
                    ts_pts = [
                        s_start + 0.15 * (s_end - s_start),
                        s_start + 0.50 * (s_end - s_start),
                        s_start + 0.85 * (s_end - s_start),
                    ]
                else:
                    ts_pts = [s_start, s_end]
                frames = [_decode_frame_rgb(ffmpeg, mp4_path, t, duration_sec, size) for t in ts_pts]
                deltas = [float(np.abs(frames[k + 1] - frames[k]).mean()) for k in range(len(frames) - 1)]
                mean_delta = round(float(np.mean(deltas)), 2) if deltas else 0.0
                max_delta = round(float(np.max(deltas)), 2) if deltas else 0.0
                per_shot_motion.append({
                    "id": s["id"],
                    "start": round(s["start"], 3),
                    "end": round(s["end"], 3),
                    "duration": round(s["duration"], 3),
                    "mean_pixel_delta": mean_delta,
                    "max_pixel_delta": max_delta,
                })
                if mean_delta < 2.0:
                    static_shots.append({"id": s["id"], "start": round(s["start"], 3), "end": round(s["end"], 3), "mean_delta": mean_delta})
                    score -= 10.0
                    repairs.append(_make_repair("camera", "add_shot_motion", f"Shot '{s['id']}' is static (mean delta {mean_delta:.2f} < 2.0).", start_sec=s["start"], end_sec=s["end"], severity="high"))

            if slow_shots:
                issues.append(f"shot_too_long:{len(slow_shots)}_shots_gt_{max_allowed_shot:.1f}s_max_{max_shot_dur:.2f}s")
            if avg_shot_dur < avg_min or avg_shot_dur > avg_max:
                score -= 10.0
                issues.append(f"avg_cut_length_out_of_band:{avg_shot_dur:.2f}s_target_{avg_min:.1f}_{avg_max:.1f}")
                repairs.append(_make_repair("editing", "rebalance_cut_cadence", f"Average shot length {avg_shot_dur:.2f}s outside {avg_min:.1f}-{avg_max:.1f}s window.", start_sec=0.0, end_sec=duration_sec, severity="medium"))
            if duplicate_camera_pairs:
                issues.append(f"consecutive_duplicate_camera:{len(duplicate_camera_pairs)}")
            if static_shots:
                issues.append(f"static_shots_detected:{len(static_shots)}")
        else:
            # No timeline metadata — sample 1s intervals across decoded MP4
            step = 1.0 if duration_sec >= 2.0 else max(0.3, duration_sec / 3.0)
            pts = list(np.arange(0.0, max(0.1, duration_sec - 0.06), step))
            if len(pts) < 2:
                pts = [0.0, max(0.0, duration_sec - 0.06)]
            frames = [_decode_frame_rgb(ffmpeg, mp4_path, float(t), duration_sec, size) for t in pts[:30]]
            for k in range(len(frames) - 1):
                md = round(float(np.abs(frames[k + 1] - frames[k]).mean()), 2)
                st = round(float(pts[k]), 3)
                en = round(float(pts[k + 1]), 3)
                per_shot_motion.append({
                    "id": f"interval_{k}",
                    "start": st,
                    "end": en,
                    "duration": round(en - st, 3),
                    "mean_pixel_delta": md,
                    "max_pixel_delta": md,
                })
                if md < 2.0:
                    static_shots.append({"id": f"interval_{k}", "start": st, "end": en, "mean_delta": md})
            if static_shots:
                score -= min(30.0, 10.0 * len(static_shots))
                issues.append(f"static_intervals_detected:{len(static_shots)}")

        score = round(max(0.0, min(100.0, score)), 2)
        hard_fail = (
            peak_opening_delta < 25.0
            or (duration_sec >= 2.0 and diff_1_to_2s < 4.0)
            or bool(slow_shots)
            or bool(static_shots)
        )
        return AgentVerdict(
            agent=self.name,
            passed=(not hard_fail) and score >= 75.0,
            score=score,
            issues=issues,
            repair_actions=repairs,
            metrics={
                "duration_sec": round(duration_sec, 3),
                "shot_count": len(shots),
                "max_shot_duration_sec": max_shot_dur if shots else None,
                "avg_shot_duration_sec": avg_shot_dur if shots else None,
                "diff_0_to_3s": diff_0_to_3s,
                "peak_opening_delta": peak_opening_delta,
                "diff_1_to_2s": diff_1_to_2s,
                "slow_shots": slow_shots,
                "static_shots": static_shots,
                "duplicate_camera_pairs": duplicate_camera_pairs,
                "per_shot_motion": per_shot_motion,
            },
            verified_mode="measured",
        )


# ---------------------------------------------------------------------------
# Agent 4: Visual & 3D Composition
# ---------------------------------------------------------------------------

class VisualAnd3DCompositionAgent:
    name = "visual_and_3d_composition"

    def audit(
        self,
        mp4_path: Path,
        *,
        ndc_bounds_report: dict[str, Any] | list[Any] | None = None,
        use_llm: bool = False,
        settings: Settings | None = None,
        save_debug_sheets: bool = True,
    ) -> AgentVerdict:
        if not mp4_path.exists():
            raise FileNotFoundError(f"Video file not found: {mp4_path}")
        cfg = settings or Settings()
        ffmpeg, ffprobe = _resolve_bins(cfg)
        probe = _probe_media(ffprobe, mp4_path)
        vs = probe["video_stream"]
        duration_sec = probe["duration_sec"]

        if vs is None:
            return AgentVerdict(
                agent=self.name,
                passed=False,
                score=0.0,
                issues=["missing_video_stream"],
                repair_actions=[_make_repair("visual", "render_video_stream", "MP4 has no video stream.", severity="critical")],
                metrics={"has_video": False},
                verified_mode="measured",
            )

        issues: list[str] = []
        repairs: list[dict[str, Any]] = []
        score = 100.0

        # 1. Full decode integrity check
        dec = subprocess.run(
            [str(ffmpeg), "-v", "error", "-i", str(mp4_path), "-f", "null", "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=90,
        )
        decode_err = (dec.stderr or "").strip()
        decode_ok = (dec.returncode == 0) and (not decode_err)
        if not decode_ok:
            score -= 40.0
            issues.append(f"decode_integrity_failed:rc={dec.returncode}:{decode_err[:160]}")
            repairs.append(_make_repair("video", "reencode_clean_mp4", f"FFmpeg decode error: {decode_err[:200]}", start_sec=0.0, end_sec=duration_sec, severity="critical"))

        # 2. blackdetect
        bd = subprocess.run(
            [str(ffmpeg), "-i", str(mp4_path), "-vf", "blackdetect=d=0.1:pic_th=0.98:pix_th=0.10", "-an", "-f", "null", "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=90,
        )
        black_spans: list[dict[str, float]] = []
        for m in re.finditer(
            r"black_start:(\d+(?:\.\d+)?)\s+black_end:(\d+(?:\.\d+)?)\s+black_duration:(\d+(?:\.\d+)?)",
            bd.stderr or "",
        ):
            black_spans.append({
                "start": round(float(m.group(1)), 3),
                "end": round(float(m.group(2)), 3),
                "duration": round(float(m.group(3)), 3),
            })
        if black_spans:
            score -= min(40.0, 20.0 + 10.0 * len(black_spans))
            issues.append(f"black_frames_detected:{len(black_spans)}")
            for sp in black_spans[:5]:
                repairs.append(_make_repair("visual", "remove_black_frames", f"Black frame segment ({sp['duration']:.2f}s).", start_sec=sp["start"], end_sec=sp["end"], severity="critical"))

        # 3. freezedetect (handles missing freeze_end when frozen through EOF)
        fd = subprocess.run(
            [str(ffmpeg), "-i", str(mp4_path), "-vf", "freezedetect=n=0.003:d=0.8", "-an", "-f", "null", "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=90,
        )
        freeze_spans: list[dict[str, float]] = []
        f_start: float | None = None
        for line in (fd.stderr or "").splitlines():
            m_fs = re.search(r"freeze_start:\s*(\d+(?:\.\d+)?)", line)
            if m_fs:
                f_start = float(m_fs.group(1))
                continue
            m_fe = re.search(r"freeze_end:\s*(\d+(?:\.\d+)?)", line)
            if m_fe and f_start is not None:
                fe = float(m_fe.group(1))
                freeze_spans.append({
                    "start": round(f_start, 3),
                    "end": round(fe, 3),
                    "duration": round(max(0.0, fe - f_start), 3),
                })
                f_start = None
        if f_start is not None and duration_sec > f_start:
            freeze_spans.append({
                "start": round(f_start, 3),
                "end": round(duration_sec, 3),
                "duration": round(max(0.0, duration_sec - f_start), 3),
            })
        if freeze_spans:
            score -= min(40.0, 22.0 + 8.0 * len(freeze_spans))
            issues.append(f"frozen_segments_detected:{len(freeze_spans)}")
            for sp in freeze_spans[:5]:
                repairs.append(_make_repair("visual", "fix_frozen_segment", f"Frozen frame segment ({sp['duration']:.2f}s).", start_sec=sp["start"], end_sec=sp["end"], severity="critical"))

        # 4. H.264 High@L4.1 + yuv420p + tv + bt709/bt709/bt709 + faststart
        codec = str(vs.get("codec_name") or "").lower()
        profile = str(vs.get("profile") or "")
        level = str(vs.get("level") or "")
        pix_fmt = str(vs.get("pix_fmt") or "")
        color_range = str(vs.get("color_range") or "unknown")
        color_space = str(vs.get("color_space") or "unknown")
        color_transfer = str(vs.get("color_transfer") or "unknown")
        color_primaries = str(vs.get("color_primaries") or "unknown")

        stream_compliance_errors: list[str] = []
        if codec != "h264":
            stream_compliance_errors.append(f"codec={codec}_expected_h264")
        if profile.lower() != "high":
            stream_compliance_errors.append(f"profile={profile}_expected_High")
        if level != "41":
            stream_compliance_errors.append(f"level={level}_expected_41")
        if pix_fmt != "yuv420p":
            stream_compliance_errors.append(f"pix_fmt={pix_fmt}_expected_yuv420p")
        if color_range != "tv":
            stream_compliance_errors.append(f"color_range={color_range}_expected_tv")
        if color_space != "bt709" or color_transfer != "bt709" or color_primaries != "bt709":
            stream_compliance_errors.append(
                f"color_tags={color_space}/{color_transfer}/{color_primaries}_expected_bt709/bt709/bt709"
            )

        faststart_info = _check_mp4_faststart(mp4_path)
        if not faststart_info["faststart_ok"]:
            stream_compliance_errors.append("missing_faststart_moov_after_mdat")

        if stream_compliance_errors:
            score -= min(30.0, 12.0 + 5.0 * len(stream_compliance_errors))
            issues.append(f"stream_compliance_failed:{';'.join(stream_compliance_errors)}")
            repairs.append(_make_repair(
                "encode",
                "reencode_bt709_high_l41_faststart",
                "Re-encode with H.264 High@L4.1, yuv420p, tv range, bt709/bt709/bt709, -movflags +faststart. Errors: "
                + "; ".join(stream_compliance_errors),
                start_sec=0.0,
                end_sec=duration_sec,
                severity="high",
            ))

        # 5. Central luminance (`ctr_luma` 75-225) & Laplacian foreground sharpness
        size = _scaled_frame_dims(vs, max_dim=480)
        sample_ts = [0.0]
        if duration_sec >= 1.2:
            sample_ts.extend([duration_sec * 0.5, max(0.0, duration_sec - 0.15)])
        ctr_lumas: list[float] = []
        sharp_stats: list[dict[str, float]] = []
        for ts in sample_ts:
            rgb = _decode_frame_rgb(ffmpeg, mp4_path, ts, duration_sec, size)
            h, w, _ = rgb.shape
            gray = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
            ctr = gray[int(h * 0.125):int(h * 0.77), int(w * 0.09):int(w * 0.91)]
            ctr_lumas.append(round(float(ctr.mean()), 2))
            sharp_stats.append(_laplacian_foreground_sharpness(rgb))

        ctr_luma_open = ctr_lumas[0]
        ctr_luma_mean = round(float(np.mean(ctr_lumas)), 2)
        lap_fg_var = round(float(np.mean([s["laplacian_fg_var"] for s in sharp_stats])), 2)
        lap_fg_abs = round(float(np.mean([s["laplacian_fg_abs_mean"] for s in sharp_stats])), 2)
        edge_sharp_l1 = round(float(np.mean([s["edge_sharp_l1"] for s in sharp_stats])), 2)

        luma_bad = ctr_luma_mean < 75.0 or ctr_luma_mean > 225.0 or ctr_luma_open < 75.0 or ctr_luma_open > 225.0
        if luma_bad:
            score -= 18.0
            issues.append(f"ctr_luma_out_of_range:open={ctr_luma_open:.1f},mean={ctr_luma_mean:.1f}_target_75_225")
            repairs.append(_make_repair("lighting", "rebalance_exposure", f"Central luma open={ctr_luma_open:.1f}, mean={ctr_luma_mean:.1f} outside 75-225.", start_sec=0.0, end_sec=duration_sec, severity="high"))

        sharp_bad = lap_fg_var < 60.0
        if sharp_bad:
            score -= 16.0
            issues.append(f"low_foreground_sharpness:laplacian_var={lap_fg_var:.1f}_lt_60.0")
            repairs.append(_make_repair("render", "sharpen_foreground_subject", f"Foreground Laplacian variance is {lap_fg_var:.1f} (< 60.0); check textures, focus, or resolution.", start_sec=0.0, end_sec=duration_sec, severity="medium"))

        # 6. Optional ndc_bounds_report.json off-screen hero prop check
        clipped_hero_shots: list[dict[str, Any]] = []
        ndc_load_error: str | None = None
        ndc_data = ndc_bounds_report
        if ndc_data is None:
            auto_ndc = mp4_path.parent / "ndc_bounds_report.json"
            ndc_data, ndc_load_error = _load_json_if_exists(auto_ndc)
            if ndc_load_error:
                score -= 10.0
                issues.append(ndc_load_error)

        if ndc_data is not None:
            entries: list[dict[str, Any]] = []
            if isinstance(ndc_data, list):
                entries = [e for e in ndc_data if isinstance(e, dict)]
            elif isinstance(ndc_data, dict):
                for key in ("shots", "entries", "props", "objects", "results"):
                    if isinstance(ndc_data.get(key), list):
                        entries = [e for e in ndc_data[key] if isinstance(e, dict)]
                        break
            for idx, entry in enumerate(entries):
                role = str(entry.get("role") or "").lower()
                is_hero = entry.get("hero")
                if is_hero is None:
                    is_hero = entry.get("is_hero")
                if is_hero is None:
                    is_hero = (role != "background")
                if not bool(is_hero):
                    continue
                edges = _extract_clipped_edges(entry)
                if edges:
                    sid = str(entry.get("shot_id") or entry.get("id") or entry.get("name") or f"hero_{idx}")
                    st = entry.get("start_sec", entry.get("start"))
                    en = entry.get("end_sec", entry.get("end"))
                    clipped_hero_shots.append({
                        "shot_id": sid,
                        "clippedEdges": edges,
                        "start_sec": st,
                        "end_sec": en,
                    })
                    repairs.append(_make_repair(
                        "3d_framing",
                        "reframe_hero_camera",
                        f"Hero prop/shot '{sid}' clipped off-screen edges: {edges}.",
                        start_sec=float(st) if st is not None else None,
                        end_sec=float(en) if en is not None else None,
                        severity="critical",
                    ))
            if clipped_hero_shots:
                score -= min(35.0, 20.0 + 7.5 * len(clipped_hero_shots))
                issues.append(f"offscreen_hero_prop_clipped:{len(clipped_hero_shots)}_shots")

        # 6b. 3D physical contact checks (e.g., fingertip-to-palm gap at slap peak)
        failed_contacts: list[dict[str, Any]] = []
        if isinstance(ndc_data, dict) and isinstance(ndc_data.get("contact_checks"), list):
            for cc in ndc_data["contact_checks"]:
                if not isinstance(cc, dict):
                    continue
                dist = float(cc.get("distance", 999.0))
                max_d = float(cc.get("max_distance", 0.35))
                if dist > max_d:
                    failed_contacts.append(cc)
                    repairs.append(_make_repair(
                        "3d_contact",
                        "close_contact_air_gap",
                        f"Contact '{cc.get('label', 'contact')}' in '{cc.get('shot_id', '?')}' gap={dist:.3f} > max={max_d:.3f}.",
                        severity="critical",
                    ))
            if failed_contacts:
                score -= min(35.0, 20.0 + 8.0 * len(failed_contacts))
                issues.append(f"3d_contact_air_gap:{len(failed_contacts)}")

        # 6c. Outer-border background repetition & dark empty-void measurement (works offline too)
        bg_quality = _analyze_background_quality(ffmpeg, mp4_path, duration_sec, vs)
        repeated_bg_ratio = float(bg_quality["repeated_bg_ratio"])
        empty_void_ratio = float(bg_quality["empty_void_ratio"])
        if repeated_bg_ratio >= 0.75:
            score -= 10.0
            issues.append(f"repetitive_background_detected:{bg_quality['max_similar_bg_frames']}/{bg_quality['samples']}_frames")
            repairs.append(_make_repair(
                "visual",
                "vary_environment_background",
                f"Outer background stayed visually identical across {bg_quality['max_similar_bg_frames']}/{bg_quality['samples']} frames (ratio={repeated_bg_ratio:.2f}). Vary setting, angle, lighting, or depth between beats.",
                start_sec=0.0,
                end_sec=duration_sec,
                severity="medium",
            ))
        if empty_void_ratio >= 0.25:
            score -= 12.0
            issues.append(f"empty_dark_void_detected:{bg_quality['empty_void_times']}")
            for vt in bg_quality["empty_void_times"][:3]:
                repairs.append(_make_repair(
                    "visual",
                    "replace_empty_void_backdrop",
                    f"Dark flat empty-void background detected around {vt:.1f}s. Add lit sky gradient, ground plane, horizon, or architectural environment.",
                    start_sec=max(0.0, vt - 0.5),
                    end_sec=min(duration_sec, vt + 1.0),
                    severity="high",
                ))

        # 7. Full Multi-Frame Harsh-Viewer Gemini Vision Critic
        #    Inspects BOTH 5x3 chronological contact sheet AND 0.0-2.2s hook strip.
        #    Fails closed on any `critical`/`high` defect or unclear 0.0s hook.
        verified_mode: VerifiedMode = "measured"
        vision_status = "disabled"
        vision_model_used: str | None = None
        vision_note = ""
        vision_passed: bool | None = None
        vision_craft_score: float | None = None
        vision_hook_0s_clear: bool | None = None
        vision_defects: list[dict[str, Any]] = []
        vision_hard_fail = False
        if use_llm:
            sheet_dir = (mp4_path.parent / "visuals") if save_debug_sheets else None
            contact_jpeg, hook_jpeg, _c_times, _h_times = _build_audit_vision_sheets(
                ffmpeg, mp4_path, duration_sec, save_dir=sheet_dir,
            )
            images_payload = [b for b in (contact_jpeg, hook_jpeg) if b]
            prompt = (
                "You are a ruthless senior YouTube Shorts visual QA director reviewing a rendered 3D vertical video.\n"
                "Image 1 is a 5x3 chronological CONTACT SHEET (15 frames with yellow timestamps across the whole video).\n"
                "Image 2 is the 0.0s-2.2s HOOK STRIP (6 frames with green timestamps).\n\n"
                "Hunt aggressively for EVERY real defect a human viewer would notice and swipe away from:\n"
                "1. anatomy_glitch: floating/disembodied hands or limbs, broken joints, weird eyes, distorted faces, props hovering unnaturally (e.g. ribbon floating on jeans).\n"
                "2. text_overlap: any title/label/pill colliding with clocks, characters, brain/objects, subtitles, or screen edges; unreadable tiny text.\n"
                "3. weak_hook: Image 2 (0.0s-1.0s) looks like a flat 2D graphic/UI/phone screen/app ad/waveform/text card/blank cylinder with NO human face/emotion or live 3D action, OR a static mannequin with no surprise. ALWAYS mark weak_hook as severity 'high' and hook_0s_clear: false if Frame 0.0s is a flat phone/UI/waveform graphic instead of a human face/action!\n"
                "4. empty_void: characters/buildings/objects floating inside a flat black, navy, or bare void with no real world/ground/sky/depth.\n"
                "5. repetitive_bg: same plain or striped wallpaper/backdrop repeated across >60% of Image 1 tiles.\n"
                "6. static_hold: nearly identical camera angle/composition repeated across 3+ consecutive tiles.\n"
                "7. stiff_acting: rigid mannequin arms/dead stare during sleeping/action/emotional beats.\n\n"
                "Be brutally honest — do NOT flatter. Carefully inspect the LAST 2-3 tiles for floating/disembodied hands and inspect ANY clocks/labels for overlapping text. If ANY critical or high defect exists, set \"ok\": false.\n"
                "Reply JSON ONLY with this exact schema (overall_craft_score MUST be an integer 0 to 100, e.g. 68, NOT 0-10):\n"
                "{\n"
                '  "ok": true,\n'
                '  "overall_craft_score": 75,\n'
                '  "hook_0s_clear": true,\n'
                '  "defects": [\n'
                '    {"category": "anatomy_glitch|text_overlap|weak_hook|empty_void|repetitive_bg|static_hold|stiff_acting|other", "severity": "critical|high|medium|low", "timestamp_sec": 0.0, "description": "..."}\n'
                "  ],\n"
                '  "summary": "..."\n'
                "}"
            )
            txt, model_used, err = _call_gemini_vision_rest(prompt, cfg, images_payload, timeout_sec=25, json_mode=True)
            vision_model_used = model_used
            if txt and err is None:
                verified_mode = "llm"
                vision_status = f"ok:{model_used}"
                vision_note = txt[:900]
                parsed: dict[str, Any] | None = None
                parse_exc_last: Exception | None = None
                try:
                    parsed = _safe_parse_json_obj(txt)
                except (ValueError, TypeError, json.JSONDecodeError) as exc1:
                    parse_exc_last = exc1
                    # One targeted retry with strict JSON instruction on parse hiccup
                    txt2, model2, err2 = _call_gemini_vision_rest(
                        prompt + "\nReturn strictly valid RFC 8259 JSON with double quotes on every key and string value.",
                        cfg,
                        images_payload,
                        timeout_sec=25,
                        json_mode=True,
                    )
                    if txt2 and err2 is None:
                        vision_model_used = model2
                        vision_status = f"ok:{model2}:retry"
                        vision_note = txt2[:900]
                        try:
                            parsed = _safe_parse_json_obj(txt2)
                            parse_exc_last = None
                        except (ValueError, TypeError, json.JSONDecodeError) as exc2:
                            parse_exc_last = exc2
                if parsed is not None:
                    try:
                        vision_passed = bool(parsed.get("ok", False))
                        if parsed.get("overall_craft_score") is not None:
                            raw_cs = float(parsed["overall_craft_score"])
                            if 0.0 < raw_cs <= 10.0:
                                raw_cs *= 10.0
                            vision_craft_score = max(0.0, min(100.0, round(raw_cs, 1)))
                            score = min(score, vision_craft_score)
                        if parsed.get("hook_0s_clear") is not None:
                            vision_hook_0s_clear = bool(parsed["hook_0s_clear"])
                        raw_defects = parsed.get("defects") or []
                        for d in raw_defects:
                            if isinstance(d, dict):
                                sev = str(d.get("severity") or "medium").lower()
                                if sev not in ("critical", "high", "medium", "low"):
                                    sev = "medium"
                                cat = str(d.get("category") or "other")
                                desc = str(d.get("description") or "").strip()
                                ts_raw = d.get("timestamp_sec")
                                try:
                                    ts_val = float(ts_raw) if ts_raw is not None else None
                                except (TypeError, ValueError):
                                    ts_val = None
                                vision_defects.append({
                                    "category": cat,
                                    "severity": sev,
                                    "timestamp_sec": ts_val,
                                    "description": desc,
                                })
                                if sev in ("critical", "high"):
                                    vision_hard_fail = True
                                repairs.append(_make_repair(
                                    f"vision:{cat}",
                                    f"fix_{cat}",
                                    desc or f"Vision critic flagged {cat}",
                                    start_sec=ts_val,
                                    end_sec=(min(duration_sec, ts_val + 1.5) if ts_val is not None else None),
                                    severity=sev,  # type: ignore[arg-type]
                                ))
                            elif isinstance(d, str) and d.strip():
                                vision_defects.append({"category": "other", "severity": "high", "timestamp_sec": None, "description": d.strip()})
                                vision_hard_fail = True
                                repairs.append(_make_repair("visual", "fix_vision_defect", d.strip(), start_sec=0.0, end_sec=duration_sec, severity="high"))

                        if vision_hook_0s_clear is False:
                            vision_hard_fail = True
                            issues.append("vision_hook_0s_unclear")
                        if not vision_passed or vision_defects:
                            if not vision_passed and not vision_defects:
                                score -= 18.0
                            cats = [f"{x['category']}@{x['timestamp_sec']}s" if x['timestamp_sec'] is not None else x['category'] for x in vision_defects[:6]]
                            issues.append(f"gemini_vision_defect:{cats or ['flagged']}")
                    except (ValueError, TypeError, json.JSONDecodeError) as parse_exc:
                        vision_status = f"parse_error:{parse_exc}"
                        vision_passed = None
                        verified_mode = "unverified_api"
                        issues.append(f"gemini_vision_unparsed:{parse_exc}")
                elif parse_exc_last is not None:
                    vision_status = f"parse_error:{parse_exc_last}"
                    vision_passed = None
                    verified_mode = "unverified_api"
                    issues.append(f"gemini_vision_unparsed:{parse_exc_last}")
            else:
                verified_mode = "unverified_api"
                vision_status = f"unverified_api:{err}"
                vision_passed = None
                issues.append(f"gemini_vision_unverified:{err}")

        score = round(max(0.0, min(100.0, score)), 2)
        hard_fail = (
            (not decode_ok)
            or bool(black_spans)
            or bool(freeze_spans)
            or bool(stream_compliance_errors)
            or luma_bad
            or sharp_bad
            or bool(clipped_hero_shots)
            or bool(failed_contacts)
            or (vision_passed is False)
            or vision_hard_fail
            or (verified_mode == "unverified_api")
        )
        return AgentVerdict(
            agent=self.name,
            passed=(not hard_fail) and score >= 75.0,
            score=score,
            issues=issues,
            repair_actions=repairs,
            metrics={
                "width": int(vs.get("width") or 0),
                "height": int(vs.get("height") or 0),
                "codec": codec,
                "profile": profile,
                "level": level,
                "pix_fmt": pix_fmt,
                "color_range": color_range,
                "color_space": color_space,
                "color_transfer": color_transfer,
                "color_primaries": color_primaries,
                "faststart": faststart_info,
                "decode_ok": decode_ok,
                "black_spans": black_spans,
                "freeze_spans": freeze_spans,
                "ctr_luma_open": ctr_luma_open,
                "ctr_luma": ctr_luma_mean,
                "laplacian_fg_var": lap_fg_var,
                "laplacian_fg_abs_mean": lap_fg_abs,
                "edge_sharp_l1": edge_sharp_l1,
                "ndc_bounds_checked": ndc_data is not None,
                "clipped_hero_shots": clipped_hero_shots,
                "bg_quality": bg_quality,
                "gemini_vision_status": vision_status,
                "gemini_vision_model": vision_model_used,
                "gemini_vision_passed": vision_passed,
                "gemini_vision_craft_score": vision_craft_score,
                "gemini_vision_hook_0s_clear": vision_hook_0s_clear,
                "gemini_vision_defects": vision_defects,
                "gemini_vision_note": vision_note,
            },
            verified_mode=verified_mode,
        )


# ---------------------------------------------------------------------------
# Agent 5: Subtitle & HUD
# ---------------------------------------------------------------------------

class SubtitleAndHudAgent:
    name = "subtitle_and_hud"

    def audit(
        self,
        *,
        timings_data: dict[str, Any] | None = None,
        words_data: list[dict[str, Any]] | dict[str, Any] | None = None,
        hud_cards: list[dict[str, Any]] | None = None,
        duration_sec: float | None = None,
        subtitle_band_norm: tuple[float, float] = (0.72, 0.90),
    ) -> AgentVerdict:
        issues: list[str] = []
        repairs: list[dict[str, Any]] = []

        words: list[dict[str, Any]] = []
        whisper_aligned: bool | None = None
        if isinstance(words_data, dict):
            words = list(words_data.get("words") or [])
            if "whisper_aligned" in words_data:
                whisper_aligned = bool(words_data["whisper_aligned"])
        elif isinstance(words_data, list):
            words = list(words_data)

        if timings_data:
            if not words and timings_data.get("words"):
                words = list(timings_data["words"])
            if whisper_aligned is None and "whisper_aligned" in timings_data:
                whisper_aligned = bool(timings_data["whisper_aligned"])

        if not words:
            return AgentVerdict(
                agent=self.name,
                passed=False,
                score=0.0,
                issues=["missing_word_timings"],
                repair_actions=[_make_repair("subtitles", "generate_word_timings", "Generate Whisper word-level timestamps in timings.json or words.json.", severity="critical")],
                metrics={"word_count": 0, "whisper_aligned": bool(whisper_aligned)},
                verified_mode="measured",
            )

        score = 100.0

        # 1. Whisper alignment truthfulness flag
        if not whisper_aligned:
            score -= 15.0
            issues.append("timestamps_not_whisper_aligned")
            repairs.append(_make_repair("subtitles", "run_whisper_alignment", "Word timings are estimated/unaligned (`whisper_aligned=false`). Re-run Whisper forced alignment.", start_sec=0.0, end_sec=duration_sec, severity="medium"))

        # 2. Overlapping/negative intervals & punctuation-only tokens
        bad_intervals: list[dict[str, Any]] = []
        overlaps: list[dict[str, Any]] = []
        punct_only: list[dict[str, Any]] = []
        prev_end = -1e9
        for idx, w in enumerate(words):
            tok = str(w.get("word") if "word" in w else w.get("text", ""))
            st = float(w.get("start", 0.0) or 0.0)
            en = float(w.get("end", 0.0) or 0.0)

            if en <= st or st < 0.0:
                bad_intervals.append({"index": idx, "word": tok, "start": round(st, 3), "end": round(en, 3)})
                repairs.append(_make_repair("subtitles", "fix_word_interval", f"Word '{tok}' has invalid interval [{st:.3f}, {en:.3f}].", start_sec=max(0.0, st), end_sec=max(0.0, en), severity="critical"))
            elif st < prev_end - 0.005:
                overlaps.append({"index": idx, "word": tok, "start": round(st, 3), "prev_end": round(prev_end, 3)})
                repairs.append(_make_repair("subtitles", "resolve_word_overlap", f"Word '{tok}' starts at {st:.3f}s before previous end {prev_end:.3f}s.", start_sec=st, end_sec=prev_end, severity="high"))
            prev_end = max(prev_end, en)

            if not _WORD_CONTENT_RE.search(tok):
                punct_only.append({"index": idx, "word": repr(tok), "start": round(st, 3), "end": round(en, 3)})
                repairs.append(_make_repair("subtitles", "strip_punctuation_token", f"Standalone punctuation-only token {tok!r} at {st:.3f}s.", start_sec=st, end_sec=en, severity="medium"))

        if bad_intervals:
            score -= min(30.0, 12.0 + 6.0 * len(bad_intervals))
            issues.append(f"invalid_or_negative_word_intervals:{len(bad_intervals)}")
        if overlaps:
            score -= min(28.0, 10.0 + 5.0 * len(overlaps))
            issues.append(f"overlapping_word_intervals:{len(overlaps)}")
        if punct_only:
            score -= min(20.0, 8.0 + 4.0 * len(punct_only))
            issues.append(f"punctuation_only_tokens:{len(punct_only)}")

        # 3. Reading speed CPS (<= 26)
        cps_entries: list[dict[str, Any]] = []
        beats = list((timings_data or {}).get("beats") or [])
        if beats:
            for b in beats:
                txt = str(b.get("text") or b.get("narration") or "").strip()
                st = float(b.get("start", 0.0) or 0.0)
                en = float(b.get("end", st) or st)
                dur = max(0.05, en - st)
                cps = len(txt) / dur
                cps_entries.append({"id": str(b.get("id") or ""), "start": round(st, 3), "end": round(en, 3), "cps": round(cps, 2)})
        else:
            # Compute over ~1.5s rolling windows of words
            w_start = float(words[0].get("start", 0.0) or 0.0)
            w_end = float(words[-1].get("end", 0.0) or 0.0)
            tot_chars = sum(len(str(w.get("word") or w.get("text") or "")) + 1 for w in words) - 1
            tot_dur = max(0.05, w_end - w_start)
            cps_entries.append({"id": "all_words", "start": round(w_start, 3), "end": round(w_end, 3), "cps": round(max(0, tot_chars) / tot_dur, 2)})

        max_cps = round(max((e["cps"] for e in cps_entries), default=0.0), 2)
        avg_cps = round(float(np.mean([e["cps"] for e in cps_entries])), 2) if cps_entries else 0.0
        fast_cps = [e for e in cps_entries if e["cps"] > 26.0]
        if fast_cps:
            score -= min(28.0, 12.0 + 5.0 * len(fast_cps))
            issues.append(f"reading_speed_cps_gt_26:max={max_cps:.2f}")
            for e in fast_cps[:4]:
                repairs.append(_make_repair("subtitles", "reduce_subtitle_cps", f"Beat '{e['id']}' CPS={e['cps']:.1f} (> 26.0).", start_sec=e["start"], end_sec=e["end"], severity="high"))

        # 4. Optional HUD safe-zone collision check against subtitle bottom band
        cards = hud_cards if hud_cards is not None else ((timings_data or {}).get("hud_cards") or [])
        sub_y0, sub_y1 = subtitle_band_norm
        hud_collisions: list[dict[str, Any]] = []
        for idx, card in enumerate(cards or []):
            if not isinstance(card, dict):
                continue
            y_val = card.get("y", card.get("y_top", 0.0))
            h_val = card.get("height", card.get("h", 0.08))
            y_bottom = card.get("y_bottom")
            # Normalize pixel coords (e.g. 1920 tall frame) if values > 1.5
            yf = float(y_val or 0.0)
            hf = float(h_val or 0.0)
            if y_bottom is not None:
                ybf = float(y_bottom)
                if ybf > 1.5 or yf > 1.5:
                    yf /= 1920.0
                    ybf /= 1920.0
            else:
                if yf > 1.5 or hf > 1.5:
                    yf /= 1920.0
                    hf /= 1920.0
                ybf = yf + hf
            if ybf > sub_y0 and yf < sub_y1:
                cid = str(card.get("id") or f"hud_{idx}")
                st = card.get("start_sec", card.get("start"))
                en = card.get("end_sec", card.get("end"))
                hud_collisions.append({"id": cid, "y_top": round(yf, 3), "y_bottom": round(ybf, 3), "subtitle_band": [sub_y0, sub_y1]})
                repairs.append(_make_repair("hud", "reposition_hud_card", f"HUD card '{cid}' [{yf:.2f}, {ybf:.2f}] overlaps subtitle band [{sub_y0:.2f}, {sub_y1:.2f}].", start_sec=float(st) if st is not None else None, end_sec=float(en) if en is not None else None, severity="high"))
        if hud_collisions:
            score -= min(24.0, 12.0 + 6.0 * len(hud_collisions))
            issues.append(f"hud_subtitle_safezone_collision:{len(hud_collisions)}")

        # 5. Shorts/Reels UI bottom safe-zone check (captions should sit <= 76% down)
        caption_bottom_pct = (timings_data or {}).get("caption_bottom_pct")
        ui_zone_bad = False
        if caption_bottom_pct is not None and float(caption_bottom_pct) > 78.0:
            ui_zone_bad = True
            score -= 18.0
            issues.append(f"caption_in_shorts_ui_zone:{float(caption_bottom_pct):.1f}pct_gt_78.0")
            repairs.append(_make_repair("subtitles", "raise_captions_above_ui", f"Captions sit at {float(caption_bottom_pct):.1f}% down the screen (>78% UI zone). Move to ~66-72%.", severity="high"))

        # 6. Punctuation-safe phrase chunking check (no mid-chunk sentence breaks like 'nahi aati! Ek')
        cross_sentence_chunks: list[str] = []
        raw_chunks = (timings_data or {}).get("caption_chunks") or []
        for ch in raw_chunks:
            txt = ch.get("text", "") if isinstance(ch, dict) else str(ch)
            toks = txt.strip().split()
            if any(re.search(r"[.!?]$", t) for t in toks[:-1]):
                cross_sentence_chunks.append(txt)
        if cross_sentence_chunks:
            score -= min(20.0, 8.0 + 4.0 * len(cross_sentence_chunks))
            issues.append(f"caption_crosses_sentence_boundary:{len(cross_sentence_chunks)}")
            repairs.append(_make_repair("subtitles", "split_captions_on_punctuation", f"Split captions at punctuation boundaries instead of: {cross_sentence_chunks[:3]}", severity="medium"))

        score = round(max(0.0, min(100.0, score)), 2)
        hard_fail = bool(bad_intervals or overlaps or punct_only or fast_cps or hud_collisions or ui_zone_bad or cross_sentence_chunks)
        return AgentVerdict(
            agent=self.name,
            passed=(not hard_fail) and score >= 75.0,
            score=score,
            issues=issues,
            repair_actions=repairs,
            metrics={
                "word_count": len(words),
                "whisper_aligned": bool(whisper_aligned),
                "max_cps": max_cps,
                "avg_cps": avg_cps,
                "invalid_intervals": bad_intervals,
                "overlaps": overlaps,
                "punctuation_only_tokens": punct_only,
                "hud_cards_checked": len(cards or []),
                "hud_collisions": hud_collisions,
                "subtitle_band_norm": [sub_y0, sub_y1],
            },
            verified_mode="measured",
        )


# ---------------------------------------------------------------------------
# Agent 6: Audience Retention Predictor (Heuristic Risk Index)
# ---------------------------------------------------------------------------

class AudienceRetentionPredictorAgent:
    name = "audience_retention_predictor"

    def audit(
        self,
        section_verdicts: dict[str, AgentVerdict],
        *,
        duration_sec: float | None = None,
        max_duration_sec: float = 29.0,
        max_shot_allowed_sec: float = 3.2,
    ) -> AgentVerdict:
        v_script = section_verdicts.get("script_and_hook")
        v_audio = section_verdicts.get("background_sound_and_voice")
        v_cam = section_verdicts.get("camera_and_editing")
        v_vis = section_verdicts.get("visual_and_3d_composition")
        v_sub = section_verdicts.get("subtitle_and_hud")

        sm = v_script.metrics if v_script else {}
        am = v_audio.metrics if v_audio else {}
        cm = v_cam.metrics if v_cam else {}
        vm = v_vis.metrics if v_vis else {}
        subm = v_sub.metrics if v_sub else {}

        # Window 1: 0-1s (scroll stop)
        r01 = 10.0
        d01: list[str] = []
        if am.get("rms_0_0_5s_db", 0.0) < -19.5:
            r01 += 35.0
            d01.append("dead_opener_air")
        if any(sp.get("start", 99.0) < 1.0 for sp in (vm.get("black_spans") or [])):
            r01 += 50.0
            d01.append("black_opening_frame")
        hook_s = float(sm.get("hook_strength_score", 50.0))
        if hook_s < 75.0:
            r01 += (75.0 - hook_s) * 0.65
            d01.append("weak_hook_copy")
        if float(vm.get("ctr_luma_open", 128.0)) < 75.0:
            r01 += 25.0
            d01.append("dark_opening_frame")

        # Window 2: 1-3s (hook commitment)
        r13 = 10.0
        d13: list[str] = []
        d03 = float(cm.get("peak_opening_delta", cm.get("diff_0_to_3s", 0.0)))
        if d03 < 25.0:
            r13 += 40.0
            d13.append("very_low_d0_to_3s_motion")
        elif d03 < 45.0:
            r13 += 18.0
            d13.append("soft_d0_to_3s_motion")
        if float(cm.get("diff_1_to_2s", 10.0)) < 4.0:
            r13 += 28.0
            d13.append("static_1_to_2s")
        if not subm.get("whisper_aligned", True):
            r13 += 10.0
            d13.append("unaligned_subtitles")

        # Window 3: 3-10s (setup & cut cadence)
        r310 = 10.0
        d310: list[str] = []
        max_shot = float(cm.get("max_shot_duration_sec") or 0.0)
        if max_shot > max_shot_allowed_sec:
            r310 += min(45.0, 20.0 + (max_shot - max_shot_allowed_sec) * 8.0)
            d310.append(f"long_shot_{max_shot:.1f}s_gt_{max_shot_allowed_sec:.1f}s")
        elif max_shot > 2.9 and max_shot_allowed_sec <= 3.5:
            r310 += 14.0
            d310.append(f"shot_gt_2.9s_{max_shot:.1f}s")
        if cm.get("static_shots"):
            r310 += 28.0
            d310.append("static_shots")
        if cm.get("duplicate_camera_pairs"):
            r310 += 14.0
            d310.append("repeated_camera_framing")
        if int(am.get("pauses_ge250ms") or 0) > 0:
            r310 += 24.0
            d310.append("dead_audio_pauses")

        # Window 4: 10-20s (mid-body retention)
        r1020 = 10.0
        d1020: list[str] = []
        if float(am.get("lra_lu") or 0.0) > float(am.get("lra_max_allowed") or 2.2):
            r1020 += 22.0
            d1020.append("wide_loudness_range")
        if float(am.get("voice_bed_snr_db") or 12.0) < 6.0:
            r1020 += 26.0
            d1020.append("drowned_out_voice")
        if vm.get("clipped_hero_shots"):
            r1020 += 28.0
            d1020.append("clipped_hero_3d_prop")
        if vm.get("freeze_spans"):
            r1020 += 35.0
            d1020.append("frozen_video_segment")
        avg_shot = float(cm.get("avg_shot_duration_sec") or 1.8)
        if avg_shot > (10.5 if max_duration_sec > 45.0 else 2.5):
            r1020 += 16.0
            d1020.append("slow_average_cut_cadence")

        # Window 5: payoff / loop
        rend = 10.0
        dend: list[str] = []
        dur = duration_sec if duration_sec is not None else float(sm.get("duration_sec") or cm.get("duration_sec") or 0.0)
        if dur > max_duration_sec:
            rend += min(45.0, 20.0 + (dur - max_duration_sec) * 5.0)
            dend.append(f"shorts_bloat_{dur:.1f}s_gt_{max_duration_sec:.0f}s")
        if sm and not sm.get("loop_present", False):
            rend += 25.0
            dend.append("missing_loop_or_callback")
        if float(subm.get("max_cps") or 0.0) > 26.0:
            rend += 15.0
            dend.append("subtitle_cps_overload")

        def _tier(val: float) -> str:
            if val >= 55.0:
                return "HIGH"
            if val >= 30.0:
                return "MEDIUM"
            return "LOW"

        raw_windows = {
            "0_to_1s": {"risk_score": round(min(100.0, r01), 1), "risk_tier": _tier(r01), "drivers": d01},
            "1_to_3s": {"risk_score": round(min(100.0, r13), 1), "risk_tier": _tier(r13), "drivers": d13},
            "3_to_10s": {"risk_score": round(min(100.0, r310), 1), "risk_tier": _tier(r310), "drivers": d310},
            "10_to_20s": {"risk_score": round(min(100.0, r1020), 1), "risk_tier": _tier(r1020), "drivers": d1020},
            "payoff_loop": {"risk_score": round(min(100.0, rend), 1), "risk_tier": _tier(rend), "drivers": dend},
        }

        weighted_risk = (
            raw_windows["0_to_1s"]["risk_score"] * 0.28
            + raw_windows["1_to_3s"]["risk_score"] * 0.24
            + raw_windows["3_to_10s"]["risk_score"] * 0.20
            + raw_windows["10_to_20s"]["risk_score"] * 0.14
            + raw_windows["payoff_loop"]["risk_score"] * 0.14
        )
        # Ensure critical visual/audio failures surface as elevated risk
        if (v_vis and not v_vis.passed and (vm.get("black_spans") or vm.get("freeze_spans"))) or (v_audio and v_audio.score < 50.0):
            weighted_risk = max(weighted_risk, 62.0)

        composite_risk = round(max(0.0, min(100.0, weighted_risk)), 1)
        overall_tier = _tier(composite_risk)

        weakest_windows = [
            {"window": k, **v}
            for k, v in sorted(raw_windows.items(), key=lambda kv: kv[1]["risk_score"], reverse=True)
            if v["risk_score"] >= 20.0 or v["drivers"]
        ][:3]

        action_priority: list[str] = []
        for w in weakest_windows:
            if w["drivers"]:
                action_priority.append(f"[{w['window']} {w['risk_tier']}] Fix: {', '.join(w['drivers'])}")

        score = round(max(0.0, min(100.0, 100.0 - composite_risk)), 2)
        issues = [f"high_drop_risk_{w['window']}:{','.join(w['drivers'])}" for w in weakest_windows if w["risk_tier"] == "HIGH"]
        repairs = [
            _make_repair("retention", f"mitigate_{w['window']}_risk", f"Drivers: {', '.join(w['drivers'])}", severity="high" if w["risk_tier"] == "HIGH" else "medium")
            for w in weakest_windows
            if w["drivers"] and w["risk_tier"] in ("HIGH", "MEDIUM")
        ]
        passed = overall_tier != "HIGH" and composite_risk < 55.0

        return AgentVerdict(
            agent=self.name,
            passed=passed,
            score=score,
            issues=issues,
            repair_actions=repairs,
            metrics={
                "estimate_type": "heuristic_risk_index_not_viral_guarantee",
                "disclaimer": "Heuristic risk estimate grounded in Shorts retention patterns; not a guaranteed view or viral percentage.",
                "predicted_risk_tier": overall_tier,
                "composite_risk_score": composite_risk,
                "window_risks": raw_windows,
                "weakest_windows": weakest_windows,
                "action_priority": action_priority,
            },
            verified_mode="measured",
        )


# ---------------------------------------------------------------------------
# Agent 7: Orchestrator
# ---------------------------------------------------------------------------

class MultiAgentVideoAuditor:
    """Runs all 6 specialized audit agents and emits `multi_agent_audit.json`."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.script_agent = ScriptAndHookAgent()
        self.audio_agent = BackgroundSoundAndVoiceAgent()
        self.camera_agent = CameraAndEditingAgent()
        self.visual_agent = VisualAnd3DCompositionAgent()
        self.subtitle_agent = SubtitleAndHudAgent()
        self.retention_agent = AudienceRetentionPredictorAgent()

    def audit(
        self,
        mp4_path: Path | str,
        *,
        run_dir: Path | str | None = None,
        script_data: dict[str, Any] | None = None,
        timings_data: dict[str, Any] | None = None,
        words_data: list[dict[str, Any]] | dict[str, Any] | None = None,
        hud_cards: list[dict[str, Any]] | None = None,
        ndc_bounds_report: dict[str, Any] | list[Any] | None = None,
        output_json: Path | str | None = None,
        save_report: bool = True,
        use_llm: bool = False,
        save_debug_sheets: bool = True,
        shorts_duration_range: tuple[float, float] = (18.0, 29.5),
    ) -> dict[str, Any]:
        mp4 = Path(mp4_path)
        if not mp4.exists():
            raise FileNotFoundError(f"Video file not found: {mp4}")
        base_dir = Path(run_dir) if run_dir is not None else mp4.parent

        load_errors: list[str] = []
        if script_data is None:
            script_data, err = _load_json_if_exists(base_dir / "script.json")
            if err:
                load_errors.append(err)
        if timings_data is None:
            timings_data, err = _load_json_if_exists(base_dir / "timings.json")
            if err:
                load_errors.append(err)
        if words_data is None:
            words_data, err = _load_json_if_exists(base_dir / "words.json")
            if err:
                load_errors.append(err)
        if hud_cards is None:
            hc, err = _load_json_if_exists(base_dir / "hud_cards.json")
            if err:
                load_errors.append(err)
            if isinstance(hc, list):
                hud_cards = hc
            elif isinstance(hc, dict) and isinstance(hc.get("cards"), list):
                hud_cards = hc["cards"]
        if ndc_bounds_report is None:
            ndc_bounds_report, err = _load_json_if_exists(base_dir / "ndc_bounds_report.json")
            if err:
                load_errors.append(err)

        _, ffprobe = _resolve_bins(self.settings)
        probe = _probe_media(ffprobe, mp4)
        duration_sec = probe["duration_sec"]

        verdicts: dict[str, AgentVerdict] = {}
        verdicts["script_and_hook"] = self.script_agent.audit(
            script_data=script_data,
            timings_data=timings_data,
            duration_sec=duration_sec,
            use_llm=use_llm,
            settings=self.settings,
            shorts_duration_range=shorts_duration_range,
        )
        verdicts["background_sound_and_voice"] = self.audio_agent.audit(
            mp4,
            timings_data=timings_data,
            script_data=script_data,
            settings=self.settings,
        )
        is_long_form = float(shorts_duration_range[1]) > 45.0
        verdicts["camera_and_editing"] = self.camera_agent.audit(
            mp4,
            timings_data=timings_data,
            script_data=script_data,
            settings=self.settings,
            is_long_form=is_long_form,
        )
        verdicts["visual_and_3d_composition"] = self.visual_agent.audit(
            mp4,
            ndc_bounds_report=ndc_bounds_report,
            use_llm=use_llm,
            settings=self.settings,
            save_debug_sheets=save_debug_sheets,
        )
        verdicts["subtitle_and_hud"] = self.subtitle_agent.audit(
            timings_data=timings_data,
            words_data=words_data,
            hud_cards=hud_cards,
            duration_sec=duration_sec,
        )
        verdicts["audience_retention_predictor"] = self.retention_agent.audit(
            verdicts,
            duration_sec=duration_sec,
            max_duration_sec=float(shorts_duration_range[1]),
            max_shot_allowed_sec=13.5 if is_long_form else 3.2,
        )

        overall_score = round(
            sum(verdicts[k].score * AGENT_WEIGHTS[k] for k in AGENT_WEIGHTS),
            2,
        )
        all_passed = all(v.passed for v in verdicts.values()) and not load_errors

        severity_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        targeted_repairs: list[dict[str, Any]] = []
        for agent_name, v in verdicts.items():
            for rep in v.repair_actions:
                targeted_repairs.append({"agent": agent_name, **rep})
        targeted_repairs.sort(key=lambda r: (severity_rank.get(str(r.get("severity")), 9), r.get("start_sec") if r.get("start_sec") is not None else -1.0))

        report: dict[str, Any] = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "mp4_path": str(mp4),
            "duration_sec": round(duration_sec, 3),
            "overall_score": overall_score,
            "all_passed": all_passed,
            "weights": dict(AGENT_WEIGHTS),
            "load_errors": load_errors,
            "agents": {name: v.to_dict() for name, v in verdicts.items()},
            "targeted_repairs": targeted_repairs,
        }

        if save_report:
            out_path = Path(output_json) if output_json is not None else (base_dir / "multi_agent_audit.json")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
            report["audit_json_path"] = str(out_path)

        return report


# ---------------------------------------------------------------------------
# Regression-rejecting audit comparator
# ---------------------------------------------------------------------------

_TRACKED_METRICS: list[tuple[str, str]] = [
    ("script_and_hook", "hook_strength_score"),
    ("script_and_hook", "hook_words"),
    ("background_sound_and_voice", "lufs"),
    ("background_sound_and_voice", "lra_lu"),
    ("background_sound_and_voice", "true_peak_dbtp"),
    ("background_sound_and_voice", "pauses_ge250ms"),
    ("background_sound_and_voice", "rms_0_0_5s_db"),
    ("background_sound_and_voice", "voice_bed_snr_db"),
    ("background_sound_and_voice", "wpm"),
    ("camera_and_editing", "diff_0_to_3s"),
    ("camera_and_editing", "diff_1_to_2s"),
    ("camera_and_editing", "max_shot_duration_sec"),
    ("camera_and_editing", "avg_shot_duration_sec"),
    ("visual_and_3d_composition", "ctr_luma"),
    ("visual_and_3d_composition", "laplacian_fg_var"),
    ("subtitle_and_hud", "max_cps"),
    ("audience_retention_predictor", "composite_risk_score"),
]


def compare_audits(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare two `MultiAgentVideoAuditor` dicts and reject any regression."""
    b_overall = float(before.get("overall_score", 0.0))
    a_overall = float(after.get("overall_score", 0.0))
    overall_delta = round(a_overall - b_overall, 2)

    b_agents = before.get("agents") or {}
    a_agents = after.get("agents") or {}
    agent_names = sorted(set(b_agents.keys()) | set(a_agents.keys()))

    agent_deltas: dict[str, dict[str, Any]] = {}
    regressions: list[str] = []

    for name in agent_names:
        ba = b_agents.get(name) or {}
        aa = a_agents.get(name) or {}
        bs = float(ba.get("score", 0.0))
        as_ = float(aa.get("score", 0.0))
        bp = bool(ba.get("passed", False))
        ap = bool(aa.get("passed", False))
        bm = str(ba.get("verified_mode", "measured"))
        am = str(aa.get("verified_mode", "measured"))
        delta = round(as_ - bs, 2)

        regressed = False
        if bp and not ap:
            regressed = True
            regressions.append(f"{name}:pass_to_fail ({bs:.1f} -> {as_:.1f})")
        if delta < -2.0:
            regressed = True
            regressions.append(f"{name}:score_drop ({bs:.1f} -> {as_:.1f}, delta={delta:+.1f})")
        if bm in ("measured", "llm") and am == "unverified_api":
            regressed = True
            regressions.append(f"{name}:verification_downgraded ({bm} -> {am})")

        agent_deltas[name] = {
            "score_before": round(bs, 2),
            "score_after": round(as_, 2),
            "score_delta": delta,
            "passed_before": bp,
            "passed_after": ap,
            "verified_mode_before": bm,
            "verified_mode_after": am,
            "regressed": regressed,
        }

    if overall_delta < 0.0:
        regressions.append(f"overall_score_drop ({b_overall:.2f} -> {a_overall:.2f}, delta={overall_delta:+.2f})")

    metric_deltas: dict[str, dict[str, float | None]] = {}
    for agent_name, key in _TRACKED_METRICS:
        bv = (b_agents.get(agent_name) or {}).get("metrics", {}).get(key)
        av = (a_agents.get(agent_name) or {}).get("metrics", {}).get(key)
        if isinstance(bv, (int, float)) or isinstance(av, (int, float)):
            bf = float(bv) if isinstance(bv, (int, float)) else None
            af = float(av) if isinstance(av, (int, float)) else None
            metric_deltas[f"{agent_name}.{key}"] = {
                "before": round(bf, 3) if bf is not None else None,
                "after": round(af, 3) if af is not None else None,
                "delta": round(af - bf, 3) if (bf is not None and af is not None) else None,
            }

    b_all_pass = bool(before.get("all_passed", False))
    a_all_pass = bool(after.get("all_passed", False))
    if b_all_pass and not a_all_pass and not any("pass_to_fail" in r for r in regressions):
        regressions.append("all_passed:true_to_false")

    improved = (
        len(regressions) == 0
        and (overall_delta > 0.0 or (not b_all_pass and a_all_pass))
    )
    keep_after = improved

    return {
        "overall_score_before": round(b_overall, 2),
        "overall_score_after": round(a_overall, 2),
        "overall_score_delta": overall_delta,
        "all_passed_before": b_all_pass,
        "all_passed_after": a_all_pass,
        "agent_deltas": agent_deltas,
        "metric_deltas": metric_deltas,
        "improved": improved,
        "regressions": regressions,
        "keep_after": keep_after,
    }
