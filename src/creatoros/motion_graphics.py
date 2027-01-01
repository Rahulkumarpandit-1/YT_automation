"""Phase 4: Reusable 30fps Documentary MotionGraphicsEngine (HTML5 Canvas + Playwright)."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from creatoros.config import Settings
from creatoros.ffmpeg_utils import h264_encoder_args

REPO_ROOT = Path(__file__).resolve().parents[2]
RENDER_MOTION_MJS = REPO_ROOT / "ricksclips-v11-kit" / "templates" / "motion_gfx" / "render_motion.mjs"


def render_motion_graphics_shot(
    *,
    template: str,
    motion_params: dict[str, Any] | None = None,
    style_bible: dict[str, Any] | None = None,
    out_mp4: Path,
    duration_sec: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    visual_objective: str = "",
    settings: Settings | None = None,
) -> Path:
    """Render one of the 7 coordinated documentary motion templates to a 30fps H.264 MP4."""
    cfg = settings or Settings()
    node_bin = shutil.which("node") or "node"
    ffmpeg_bin = cfg.resolve_ffmpeg()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    render_w, render_h = width, height

    with tempfile.TemporaryDirectory(prefix="creatoros_mgfx_") as tmp_str:
        tmp_dir = Path(tmp_str)
        frames_dir = tmp_dir / "frames"
        shot_json = tmp_dir / "shot.json"
        payload = {
            "template": template or "physics_diagram",
            "motionParams": motion_params or {},
            "styleBible": style_bible or {},
            "visualObjective": visual_objective,
            "width": int(width),
            "height": int(height),
            "renderWidth": int(render_w),
            "renderHeight": int(render_h),
            "fps": int(fps),
            "duration": float(max(0.5, duration_sec)),
            "transparent": False,
        }
        shot_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

        res = subprocess.run(
            [node_bin, str(RENDER_MOTION_MJS), str(shot_json), str(frames_dir)],
            cwd=str(RENDER_MOTION_MJS.parent),
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"render_motion.mjs failed (rc={res.returncode}): {(res.stderr or res.stdout)[-500:]}")

        ff_cmd = [
            str(ffmpeg_bin),
            "-y",
            "-v",
            "error",
            "-framerate",
            str(fps),
            "-i",
            str(frames_dir / "f_%05d.jpg"),
            "-vf",
            f"scale={int(width)}:{int(height)}:in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos,"
            "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv,format=yuv420p",
            *h264_encoder_args(ffmpeg_bin, cq=12, bt709=True),
            "-r",
            str(fps),
            str(out_mp4),
        ]
        ff_res = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=120, check=False)
        if ff_res.returncode != 0 or not out_mp4.exists():
            raise RuntimeError(f"ffmpeg encode failed for motion_gfx shot: {ff_res.stderr[-500:]}")
    return out_mp4


def composite_hybrid_shot(
    *,
    base_mp4: Path,
    template: str,
    motion_params: dict[str, Any] | None = None,
    style_bible: dict[str, Any] | None = None,
    out_mp4: Path,
    duration_sec: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    visual_objective: str = "",
    settings: Settings | None = None,
) -> Path:
    """Layer a transparent animated MotionGraphics overlay onto a 2.5D parallax or real footage clip."""
    cfg = settings or Settings()
    node_bin = shutil.which("node") or "node"
    ffmpeg_bin = cfg.resolve_ffmpeg()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    render_w, render_h = width, height

    with tempfile.TemporaryDirectory(prefix="creatoros_hybrid_") as tmp_str:
        tmp_dir = Path(tmp_str)
        frames_dir = tmp_dir / "frames"
        shot_json = tmp_dir / "shot.json"
        payload = {
            "template": template or "physics_diagram",
            "motionParams": motion_params or {},
            "styleBible": style_bible or {},
            "visualObjective": visual_objective,
            "width": int(width),
            "height": int(height),
            "renderWidth": int(render_w),
            "renderHeight": int(render_h),
            "fps": int(fps),
            "duration": float(max(0.5, duration_sec)),
            "transparent": True,
        }
        shot_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

        res = subprocess.run(
            [node_bin, str(RENDER_MOTION_MJS), str(shot_json), str(frames_dir)],
            cwd=str(RENDER_MOTION_MJS.parent),
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"render_motion.mjs (transparent) failed: {(res.stderr or res.stdout)[-500:]}")

        ff_cmd = [
            str(ffmpeg_bin),
            "-y",
            "-v",
            "error",
            "-i",
            str(base_mp4),
            "-framerate",
            str(fps),
            "-i",
            str(frames_dir / "f_%05d.png"),
            "-filter_complex",
            f"[0:v]scale={int(width)}:{int(height)}:flags=lanczos[bg];"
            f"[1:v]scale={int(width)}:{int(height)}:flags=lanczos[ov];"
            "[bg][ov]overlay=0:0:shortest=1,"
            "scale=out_range=tv:out_color_matrix=bt709,"
            "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv,format=yuv420p[v]",
            "-map",
            "[v]",
            *h264_encoder_args(ffmpeg_bin, cq=12, bt709=True),
            "-r",
            str(fps),
            str(out_mp4),
        ]
        ff_res = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=180, check=False)
        if ff_res.returncode != 0 or not out_mp4.exists():
            raise RuntimeError(f"ffmpeg hybrid composite failed: {ff_res.stderr[-500:]}")
    return out_mp4
