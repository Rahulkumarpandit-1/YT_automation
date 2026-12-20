"""Phase 3: Expressive Vector2D Character Overlay Bridge (for 2.5D & Hybrid beats)."""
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
RENDER_ACTOR_MJS = (
    REPO_ROOT / "ricksclips-v11-kit" / "templates" / "vector2d_characters" / "code" / "render_actor_clip.mjs"
)

_NARRATION_TO_ACTOR = [
    (("doctor", "heart", "brain", "patient", "medical", "hospital", "dil", "dimag"), "scientist"),
    (("pilot", "plane", "airplane", "flight", "cockpit", "sky"), "pilot"),
    (("space", "astronaut", "sun", "moon", "planet", "rocket"), "astronaut"),
    (("court", "law", "judge", "crime", "police", "prison"), "judge"),
    (("money", "bank", "rich", "billion", "market", "business", "shop"), "business"),
]
_MOOD_TO_MEME = {
    "shocked": "jawdrop",
    "panic": "terrified",
    "scream": "scream",
    "worried": "confused",
    "deadpan": "bruh",
    "smug": "troll",
    "angry": "rage",
    "curious": "starstruck",
    "confident": "proud",
    "scheming": "evil",
    "skeptical": "sus",
}


def pick_actor_for_beat(narration: str, mood: str = "shocked", action: str = "talk_pulse") -> dict[str, Any]:
    """Select an expressive verified cast character, meme face, and bounce motion."""
    low = (narration or "").lower()
    actor = "programmer"
    for kws, name in _NARRATION_TO_ACTOR:
        if any(k in low for k in kws):
            actor = name
            break
    m_low = (mood or "shocked").lower()
    face = _MOOD_TO_MEME.get(m_low, "jawdrop" if any(k in low for k in ("khatam", "destroy", "break", "tod", "shock", "explode", "implod")) else "confused")
    act = "shock_recoil" if face in ("jawdrop", "scream") else ("panic_shake" if face == "terrified" else (action or "talk_pulse"))
    return {"actorName": actor, "face": face, "action": act}


def composite_actor_over_clip(
    *,
    base_mp4: Path,
    actor_cfg: dict[str, Any],
    out_mp4: Path,
    duration_sec: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    settings: Settings | None = None,
) -> Path:
    """Render transparent expressive 2.5D puppet frames and composite onto `base_mp4`."""
    cfg = settings or Settings()
    node_bin = shutil.which("node") or "node"
    ffmpeg_bin = cfg.resolve_ffmpeg()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="creatoros_actor2d_") as td:
        tmp = Path(td)
        frames_dir = tmp / "frames"
        cfg_json = tmp / "actor.json"
        payload = {
            "actorName": actor_cfg.get("actorName", "programmer"),
            "face": actor_cfg.get("face", "jawdrop"),
            "action": actor_cfg.get("action", "talk_pulse"),
            "view": actor_cfg.get("view", "3/4"),
            "anchorX": actor_cfg.get("anchorX", int(width * 0.28)),
            "anchorY": actor_cfg.get("anchorY", int(height * 0.78)),
            "scale": float(actor_cfg.get("scale", 0.76)),
            "flip": bool(actor_cfg.get("flip", False)),
            "width": int(width),
            "height": int(height),
            "fps": int(fps),
            "duration": float(max(0.5, duration_sec)),
        }
        cfg_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        res = subprocess.run(
            [node_bin, str(RENDER_ACTOR_MJS), str(cfg_json), str(frames_dir)],
            cwd=str(RENDER_ACTOR_MJS.parent),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"render_actor_clip.mjs failed: {(res.stderr or res.stdout)[-400:]}")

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
            f"[1:v]scale={int(width)}:{int(height)}:flags=lanczos[ch];"
            f"[bg][ch]overlay=0:0:shortest=1[v]",
            "-map",
            "[v]",
            *h264_encoder_args(ffmpeg_bin, cq=12),
            "-r",
            str(fps),
            str(out_mp4),
        ]
        ff = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=180, check=False)
        if ff.returncode != 0 or not out_mp4.exists():
            raise RuntimeError(f"Actor overlay compose failed: {ff.stderr[-400:]}")
    return out_mp4
