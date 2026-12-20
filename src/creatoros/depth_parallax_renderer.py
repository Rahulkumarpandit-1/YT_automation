"""2.5D WebGL2 Depth-Parallax + Particle shot renderer (powered by depthshot.js shader)."""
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
RENDER_DEPTH_MJS = REPO_ROOT / "ricksclips-v11-kit" / "templates" / "depth_parallax" / "render_depth.mjs"

# Named camera motion presets aligned with shot-director / depth-renderer.md safe ranges
CAMERA_PRESETS: dict[str, dict[str, Any]] = {
    "dolly_push": {
        "camStart": {"vx": 0.50, "vy": 0.50, "lz": 0.04, "pz": 0.14, "px": -0.020, "py": 0.00, "roll": 0.0},
        "camEnd":   {"vx": 0.50, "vy": 0.49, "lz": 0.30, "pz": 0.38, "px":  0.020, "py": 0.00, "roll": 0.0},
    },
    "dolly_pull": {
        "camStart": {"vx": 0.50, "vy": 0.49, "lz": 0.30, "pz": 0.36, "px":  0.020, "py": 0.00, "roll": 0.0},
        "camEnd":   {"vx": 0.50, "vy": 0.50, "lz": 0.04, "pz": 0.14, "px": -0.020, "py": 0.00, "roll": 0.0},
    },
    "truck_right": {
        "camStart": {"vx": 0.47, "vy": 0.50, "lz": 0.08, "pz": 0.18, "px": -0.030, "py": 0.00, "roll": -0.8},
        "camEnd":   {"vx": 0.53, "vy": 0.50, "lz": 0.18, "pz": 0.26, "px":  0.030, "py": 0.00, "roll":  0.8},
    },
    "dolly_zoom_tension": {
        "camStart": {"vx": 0.50, "vy": 0.50, "lz": 0.10, "pz": 0.08, "px":  0.00,  "py": 0.00, "roll": 0.0},
        "camEnd":   {"vx": 0.50, "vy": 0.50, "lz": 0.14, "pz": 0.45, "px":  0.00,  "py": 0.00, "roll": -1.6},
    },
    "crane_dive": {
        "camStart": {"vx": 0.50, "vy": 0.45, "lz": 0.06, "pz": 0.14, "px":  0.00,  "py": -0.026, "roll": 0.0},
        "camEnd":   {"vx": 0.50, "vy": 0.54, "lz": 0.24, "pz": 0.32, "px":  0.00,  "py":  0.022, "roll": 0.0},
    },
}


def render_depth_parallax_shot(
    *,
    plate_path: Path,
    depth_path: Path,
    out_mp4: Path,
    duration_sec: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    camera_move: str = "dolly_push",
    particles: str = "dust",
    freeze_particles: bool = False,
    water_amt: float = 0.0,
    glow_amt: float = 0.18,
    hud_badge: str = "",
    accent_color: str = "#00e5ff",
    dref: float = 0.50,
    sub_frames: int = 1,
    settings: Settings | None = None,
) -> Path:
    """Render a 2.5D depth-parallax shot from a still plate + depth map into a 30fps H.264 MP4."""
    cfg_settings = settings or Settings()
    node_bin = shutil.which("node") or "node"
    ffmpeg_bin = str(cfg_settings.resolve_ffmpeg())
    preset = CAMERA_PRESETS.get(camera_move, CAMERA_PRESETS["dolly_push"])

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="creatoros_depth_") as tmp_str:
        tmp_dir = Path(tmp_str)
        frames_dir = tmp_dir / "frames"
        shot_json = tmp_dir / "shot.json"
        shot_payload = {
            "plate": str(plate_path.resolve()),
            "depth": str(depth_path.resolve()),
            "width": int(width),
            "height": int(height),
            "renderWidth": min(int(width), 720),
            "renderHeight": min(int(height), 1280),
            "fps": int(fps),
            "duration": float(max(0.5, duration_sec)),
            "dref": float(dref),
            "sub": int(max(1, sub_frames)),
            "shutter": 1.0 / max(24, fps * 2),
            "particles": particles,
            "freezeParticles": bool(freeze_particles),
            "waterAmt": float(water_amt),
            "glowAmt": float(glow_amt),
            "hudBadge": str(hud_badge or "").strip()[:32],
            "accentColor": str(accent_color or "#00e5ff"),
            "camStart": preset["camStart"],
            "camEnd": preset["camEnd"],
        }
        shot_json.write_text(json.dumps(shot_payload, indent=2), encoding="utf-8")

        res = subprocess.run(
            [node_bin, str(RENDER_DEPTH_MJS), str(shot_json), str(frames_dir)],
            cwd=str(RENDER_DEPTH_MJS.parent),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(
                f"render_depth.mjs failed (rc={res.returncode}): {(res.stderr or res.stdout)[-600:]}"
            )

        ff_res = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-framerate",
                str(fps),
                "-i",
                str(frames_dir / "f_%05d.jpg"),
                "-vf",
                f"scale={int(width)}:{int(height)}:flags=lanczos",
                *h264_encoder_args(Path(ffmpeg_bin), cq=12),
                "-r",
                str(fps),
                str(out_mp4),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if ff_res.returncode != 0 or not out_mp4.exists():
            raise RuntimeError(f"ffmpeg encode failed for depth shot: {ff_res.stderr[-500:]}")
    return out_mp4
