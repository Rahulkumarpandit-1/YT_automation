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


def h264_encoder_args(ffmpeg: Path, *, cq: int = 20) -> list[str]:
    """Return NVENC arguments when usable at runtime, otherwise safe libx264 args."""
    if supports_nvenc(ffmpeg):
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", str(cq), "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "fast", "-crf", str(cq), "-pix_fmt", "yuv420p"]
