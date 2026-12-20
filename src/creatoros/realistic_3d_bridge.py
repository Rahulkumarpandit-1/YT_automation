"""Reusable bridge to the local Three.js GPU `realistic-3d-explainers` engine."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "realistic-3d-explainers"
ENGINE_DIR = SKILL_ROOT / "engine"
SCRIPTS_DIR = SKILL_ROOT / "scripts"
DEFAULT_PROJECTS_DIR = Path(r"D:\AIStudio\r3d_projects")

AVAILABLE_TEMPLATES = ("starter", "microwave", "wifi")


def is_realistic_3d_ready() -> dict[str, Any]:
    """Check whether the Three.js GPU explainer engine is installed and ready."""
    three_ok = (ENGINE_DIR / "node_modules" / "three").exists()
    render_ok = (ENGINE_DIR / "render.mjs").is_file()
    audio_ok = (ENGINE_DIR / "audio.mjs").is_file()
    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    browser = str(edge) if edge.exists() else (str(chrome) if chrome.exists() else "")
    return {
        "ready": bool(three_ok and render_ok and audio_ok and browser),
        "three_installed": three_ok,
        "render_mjs": render_ok,
        "audio_mjs": audio_ok,
        "browser": browser,
        "templates": list(AVAILABLE_TEMPLATES),
    }


def list_realistic_3d_templates() -> list[str]:
    """Return available verified `shot.html` starter/example templates."""
    return [t for t in AVAILABLE_TEMPLATES if (
        (SKILL_ROOT / "templates" / "starter.html").exists() if t == "starter"
        else (SKILL_ROOT / "examples" / t / "shot.html").exists()
    )]


def create_realistic_3d_project(
    dest: Path,
    *,
    title: str,
    template: str = "starter",
    vertical: bool = True,
    force: bool = False,
) -> Path:
    """Scaffold a new `realistic-3d-explainers` project folder with `shot.html`, `script.txt`, and `build/`."""
    if template not in AVAILABLE_TEMPLATES:
        raise ValueError(f"Unknown template '{template}'. Choose one of {AVAILABLE_TEMPLATES}")
    if vertical and template != "starter":
        # Examples are framed for 16:9; only starter supports --vertical directly.
        vertical = False
    cmd = [
        sys.executable,
        str(SCRIPTS_DIR / "new_project.py"),
        str(dest),
        "--from",
        template,
        "--title",
        title,
    ]
    if vertical:
        cmd.append("--vertical")
    if force:
        cmd.append("--force")
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"new_project.py failed: {(res.stderr or res.stdout)[-400:]}")
    return dest.resolve()


def synthesize_synced_voice(
    project_dir: Path,
    script_lines: list[str],
    *,
    voice: str = "en-US-AndrewNeural",
    rate: str = "+5%",
) -> Path:
    """Write `script.txt` and generate `build/voice.mp3` + exact word-level `build/words.json` via Edge TTS."""
    clean_lines = [ln.strip() for ln in script_lines if ln.strip()]
    if not clean_lines:
        raise ValueError("script_lines must contain at least one non-empty line")
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "script.txt").write_text("\n".join(clean_lines) + "\n", encoding="utf-8")
    res = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "free_voice.py"),
            str(project_dir),
            "--voice",
            voice,
            "--rate",
            rate,
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if res.returncode != 0:
        raise RuntimeError(f"free_voice.py failed: {(res.stderr or res.stdout)[-400:]}")
    words_json = project_dir / "build" / "words.json"
    if not words_json.exists():
        raise RuntimeError("free_voice.py finished without writing build/words.json")
    return words_json


def render_stills_sheet(
    project_dir: Path,
    times: list[float],
    *,
    scale: float = 0.5,
    tag: str = "a_",
) -> Path:
    """Render preview stills at specific word/shot timestamps and assemble a contact sheet JPG."""
    if not times:
        raise ValueError("times must be non-empty")
    ts_arg = ",".join(f"{float(t):.2f}" for t in times)
    r1 = subprocess.run(
        ["node", str(ENGINE_DIR / "render.mjs"), str(project_dir), "--scale", str(scale), "--stills", ts_arg, "--tag", tag],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    if r1.returncode != 0:
        raise RuntimeError(f"render.mjs stills failed: {(r1.stderr or r1.stdout)[-500:]}")
    r2 = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "sheet.py"), str(project_dir), "--tag", tag],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if r2.returncode != 0:
        raise RuntimeError(f"sheet.py failed: {(r2.stderr or r2.stdout)[-400:]}")
    sheet_name = f"sheet_{tag.rstrip('_')}.jpg"
    return project_dir / "build" / sheet_name


def render_and_deliver_realistic_3d(
    project_dir: Path,
    *,
    scale: float = 1.0,
    timeout_sec: int = 900,
) -> dict[str, Any]:
    """Render full video -> mix procedural SFX/music (-14 LUFS) -> run deliver.py QA."""
    r1 = subprocess.run(
        ["node", str(ENGINE_DIR / "render.mjs"), str(project_dir), "--scale", str(scale)],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_sec,
    )
    if r1.returncode != 0:
        raise RuntimeError(f"render.mjs failed: {(r1.stderr or r1.stdout)[-500:]}")
    r2 = subprocess.run(
        ["node", str(ENGINE_DIR / "audio.mjs"), str(project_dir)],
        capture_output=True,
        text=True,
        check=False,
        timeout=240,
    )
    if r2.returncode != 0:
        raise RuntimeError(f"audio.mjs failed: {(r2.stderr or r2.stdout)[-500:]}")
    r3 = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "deliver.py"), str(project_dir)],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    if r3.returncode != 0:
        raise RuntimeError(f"deliver.py failed: {(r3.stderr or r3.stdout)[-500:]}")
    final_mp4 = project_dir / "final.mp4"
    small_mp4 = project_dir / "final_small.mp4"
    sheet = project_dir / "build" / "sheet_final.jpg"
    return {
        "ok": final_mp4.exists(),
        "final_mp4": str(final_mp4),
        "small_mp4": str(small_mp4) if small_mp4.exists() else "",
        "sheet_final": str(sheet) if sheet.exists() else "",
        "deliver_log": (r3.stdout or "").strip(),
    }


def read_project_summary(project_dir: Path) -> dict[str, Any]:
    """Load concise metadata for a realistic-3d-explainers project directory."""
    words_p = project_dir / "build" / "words.json"
    info: dict[str, Any] = {
        "project_dir": str(project_dir),
        "has_shot_html": (project_dir / "shot.html").exists(),
        "has_final_mp4": (project_dir / "final.mp4").exists(),
        "lines": 0,
    }
    if words_p.exists():
        data = json.loads(words_p.read_text(encoding="utf-8"))
        info["lines"] = len(data.get("lines") or [])
    return info
