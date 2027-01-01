"""Extract crisp 9:16 vertical teaser Shorts (1080x1920, BT.709, +faststart) from 16:9 videos.

Uses a blurred ambient full-bleed background with the sharp 16:9 frame centered,
so zero hero text, HUD badges, or subtitles are cropped off on mobile!
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from creatoros.config import Settings


def build_teaser_ffmpeg_cmd(
    ffmpeg: Path,
    src_mp4: Path,
    out_mp4: Path,
    *,
    start_sec: float,
    duration_sec: float = 24.0,
    width: int = 1080,
    height: int = 1920,
    crf: int = 21,
    cta_banner: str | None = None,
) -> list[str]:
    """Build FFmpeg args for a blurred-canvas 9:16 teaser Short."""
    if duration_sec <= 1.0 or duration_sec > 59.5:
        raise ValueError(f"Teaser duration must be between 1.0s and 59.5s (got {duration_sec})")
    if start_sec < 0.0:
        raise ValueError(f"start_sec must be >= 0 (got {start_sec})")

    fg_h = int(round(width * 9 / 16))
    vf = (
        f"[0:v]split=2[bg][fg];"
        f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur=24:6,eq=brightness=-0.20:saturation=1.18[bgb];"
        f"[fg]scale={width}:{fg_h}:force_original_aspect_ratio=decrease[fgs];"
        f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,"
        f"scale=in_range=tv:out_range=tv:out_color_matrix=bt709,"
        f"setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv,"
        f"format=yuv420p[v]"
    )
    return [
        str(ffmpeg), "-y", "-v", "error",
        "-ss", f"{start_sec:.3f}",
        "-t", f"{duration_sec:.3f}",
        "-i", str(src_mp4),
        "-filter_complex", vf,
        "-map", "[v]", "-map", "0:a:0",
        "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-level:v", "4.1",
        "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-crf", str(crf), "-maxrate", "8M", "-bufsize", "16M",
        "-af", "afade=t=in:st=0:d=0.06,afade=t=out:st=" + f"{max(0.1, duration_sec - 0.35):.3f}:d=0.35,loudnorm=I=-14:TP=-1.2:LRA=7",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        str(out_mp4),
    ]


def clip_vertical_teaser(
    src_mp4: Path | str,
    out_mp4: Path | str,
    *,
    start_sec: float,
    duration_sec: float = 24.0,
    crf: int = 21,
    settings: Settings | None = None,
) -> Path:
    """Render a vertical 1080x1920 Short teaser from a horizontal 16:9 video."""
    cfg = settings or Settings()
    ffmpeg = cfg.resolve_ffmpeg()
    src = Path(src_mp4).resolve()
    dst = Path(out_mp4).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source MP4 not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_teaser_ffmpeg_cmd(ffmpeg, src, dst, start_sec=start_sec, duration_sec=duration_sec, crf=crf)
    subprocess.run(cmd, check=True)
    return dst
