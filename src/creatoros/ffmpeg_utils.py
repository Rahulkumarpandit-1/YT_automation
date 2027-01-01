"""Shared FFmpeg utilities including runtime NVENC capability probing."""

from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape path safely for FFmpeg filter arguments (including Windows drive colons)."""
    posix = path.resolve().as_posix()
    return posix.replace(":", r"\:").replace("'", r"\'")


@lru_cache(maxsize=4)
def supports_nvenc(ffmpeg: Path) -> bool:
    """Verify at runtime whether `h264_nvenc` actually initializes on this machine."""
    probe = subprocess.run(
        [
            str(ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=256x256:d=0.1",
            "-frames:v",
            "1",
            "-c:v",
            "h264_nvenc",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return probe.returncode == 0


def h264_encoder_args(
    ffmpeg: Path,
    *,
    cq: int = 20,
    target_bitrate: str | None = None,
    maxrate: str | None = None,
    bt709: bool = False,
) -> list[str]:
    """Return NVENC arguments when usable at runtime, otherwise safe libx264 args."""
    color_flags = (
        [
            "-profile:v", "high",
            "-level:v", "4.1",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
        ]
        if bt709
        else []
    )
    if supports_nvenc(ffmpeg):
        args = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", str(cq)]
        if target_bitrate:
            args.extend(["-rc", "vbr", "-b:v", str(target_bitrate), "-spatial-aq", "1", "-temporal-aq", "1"])
        if maxrate:
            args.extend(["-maxrate", str(maxrate), "-bufsize", "32M"])
        return [*args, "-pix_fmt", "yuv420p", *color_flags]
    args = ["-c:v", "libx264", "-preset", "medium" if bt709 else "fast", "-crf", str(cq)]
    if maxrate:
        args.extend(["-maxrate", str(maxrate), "-bufsize", "32M"])
    return [*args, "-pix_fmt", "yuv420p", *color_flags]


def probe_media_duration(ffprobe: Path, media_path: Path) -> float | None:
    """Return media duration in seconds via ffprobe or WAV header fallback."""
    if not media_path.exists():
        return None
    if ffprobe.exists() and ffprobe.stat().st_size > 0:
        try:
            res = subprocess.run(
                [
                    str(ffprobe),
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(media_path),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
            if res.returncode == 0 and res.stdout.strip():
                val = float(res.stdout.strip())
                if val > 0:
                    return val
        except Exception:
            pass
    if media_path.suffix.lower() == ".wav":
        import wave

        try:
            with wave.open(str(media_path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate() or 1
                return frames / float(rate)
        except Exception:
            pass
    return None
