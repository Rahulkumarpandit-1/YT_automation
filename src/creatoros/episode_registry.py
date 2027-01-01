"""Unified episode registration & honest QA finalizer for CreatorOS.

Works identically for pipeline renders AND custom Three.js builds:
- Validates `script.json` (`VideoScript`) and flags silent default tags (`office_desk`/`talk`)
- Auto-detects `aspect_ratio` (`16:9` vs `9:16`) from real `ffprobe` dimensions
- Runs `MultiAgentVideoAuditor` with matching pacing rules
- Writes `qa_report.json` (`QAReport`) and cleans `job_meta.json` (`thumbnail.png < 2 MB` check)
- Upserts `creatoros.db` `jobs` using ONLY valid `JobStatus` enums (`QA_PASSED` / `QA_FAILED`)
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from creatoros.config import Settings
from creatoros.db import JobStore
from creatoros.models import QACheck, QAReport, VideoScript
from creatoros.multi_agent_qa import MultiAgentVideoAuditor

_BINARY_CHOICE_RE = re.compile(
    r"(\b(haan|ha|yes)\b.{0,18}\b(na|nahi|no)\b|\b(real|sach)\b.{0,18}\b(simulation|fake|code|nakli)\b|\bor\b|\bya\b|\bvs\b|\b1\b.{0,12}\b2\b|\ba\b.{0,12}\bb\b)",
    re.IGNORECASE,
)


def has_binary_cta(text: str | None) -> bool:
    """Return True if a pinned comment / CTA offers a quick binary choice."""
    if not text:
        return False
    return bool(_BINARY_CHOICE_RE.search(text.strip()))


def detect_video_dimensions(ffprobe: Path, mp4_path: Path) -> tuple[int, int, float]:
    """Return `(width, height, duration_sec)` using `ffprobe`."""
    raw = subprocess.check_output(
        [
            str(ffprobe),
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-show_entries", "format=duration",
            "-of", "json",
            str(mp4_path),
        ],
        text=True,
    )
    data = json.loads(raw)
    st = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    return int(st.get("width") or 0), int(st.get("height") or 0), float(fmt.get("duration") or 0.0)


def check_script_tag_warnings(script: VideoScript) -> list[str]:
    """Warn when multi-beat scripts accidentally keep silent Pydantic defaults."""
    warnings: list[str] = []
    beats = script.beats or []
    if len(beats) >= 4:
        settings = {getattr(b, "setting", "office_desk") for b in beats}
        actions = {getattr(b, "action", "talk") for b in beats}
        if settings == {"office_desk"}:
            warnings.append("all_beats_default_setting:office_desk")
        if actions == {"talk"}:
            warnings.append("all_beats_default_action:talk")
    if not has_binary_cta(script.pinned_comment):
        warnings.append("pinned_comment_lacks_binary_choice_cta")
    return warnings


def register_episode(
    ep_dir: Path | str,
    *,
    job_id: str | None = None,
    settings: Settings | None = None,
    mp4_name: str = "final_video.mp4",
    voice: str = "Puck",
    voice_engine: str = "gemini-3.1-flash-tts-preview · 1.00x",
    use_llm: bool | None = None,
    shorts_duration_range: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Validate, audit, write `qa_report.json`/`job_meta.json`, and upsert `creatoros.db`."""
    cfg = settings or Settings()
    ep = Path(ep_dir).resolve()
    jid = job_id or ep.name
    mp4 = ep / mp4_name
    if not mp4.is_file():
        raise FileNotFoundError(f"Rendered MP4 not found: {mp4}")

    script_path = ep / "script.json"
    if not script_path.is_file():
        raise FileNotFoundError(f"script.json not found: {script_path}")

    script = VideoScript.model_validate(json.loads(script_path.read_text(encoding="utf-8")))
    warnings = check_script_tag_warnings(script)

    ffprobe = cfg.resolve_ffprobe()
    width, height, duration_sec = detect_video_dimensions(ffprobe, mp4)
    is_landscape = width > height
    aspect_ratio = "16:9" if is_landscape else "9:16"
    dur_range = shorts_duration_range if shorts_duration_range is not None else (
        (45.0, 300.0) if is_landscape else (18.0, 29.5)
    )

    timings_path = ep / "timings.json"
    timings_data = json.loads(timings_path.read_text(encoding="utf-8")) if timings_path.is_file() else None
    ndc_path = ep / "ndc_bounds_report.json"
    ndc_data = json.loads(ndc_path.read_text(encoding="utf-8")) if ndc_path.is_file() else None
    hud_path = ep / "hud_cards.json"
    hud_cards = json.loads(hud_path.read_text(encoding="utf-8")) if hud_path.is_file() else []

    effective_use_llm = bool(cfg.gemini_api_key) if use_llm is None else bool(use_llm)
    auditor = MultiAgentVideoAuditor(settings=cfg)
    rep = auditor.audit(
        mp4,
        run_dir=ep,
        script_data=script.model_dump(mode="json"),
        timings_data=timings_data,
        hud_cards=hud_cards if isinstance(hud_cards, list) else [],
        ndc_bounds_report=ndc_data,
        output_json=ep / "multi_agent_audit.json",
        save_report=True,
        use_llm=effective_use_llm,
        save_debug_sheets=True,
        shorts_duration_range=dur_range,
    )

    audio_m = rep["agents"]["background_sound_and_voice"]["metrics"]
    qa_report = QAReport(
        passed=bool(rep["all_passed"]),
        video_path=str(mp4),
        duration_sec=float(duration_sec),
        width=int(width),
        height=int(height),
        integrated_lufs=float(audio_m["lufs"]) if audio_m.get("lufs") is not None else None,
        true_peak_db=float(audio_m["true_peak_dbtp"]) if audio_m.get("true_peak_dbtp") is not None else None,
        checks=[
            QACheck(
                name=name,
                passed=bool(v["passed"]),
                detail=f"score={v['score']}/100" + (f" ({', '.join(v['issues'])})" if v["issues"] else ""),
            )
            for name, v in rep["agents"].items()
        ],
    )
    (ep / "qa_report.json").write_text(
        json.dumps(qa_report.model_dump(mode="json"), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    thumb_png = ep / "thumbnail.png"
    thumb_info: dict[str, Any] = {}
    if thumb_png.is_file():
        sz = thumb_png.stat().st_size
        with Image.open(thumb_png) as im:
            tw, th = im.size
        thumb_info = {
            "thumbnail": str(thumb_png),
            "thumbnail_size": f"{tw}x{th}",
            "thumbnail_bytes": sz,
            "thumbnail_yt_ok": sz < 2 * 1024 * 1024,
        }
        if not thumb_info["thumbnail_yt_ok"]:
            warnings.append(f"thumbnail_exceeds_2mb:{sz}")

    status = "QA_PASSED" if rep["all_passed"] else "QA_FAILED"
    now = datetime.now(timezone.utc).isoformat()
    job_meta = {
        "job_id": jid,
        "topic": script.topic,
        "aspect_ratio": aspect_ratio,
        "resolution": f"{width}x{height}",
        "duration_sec": round(duration_sec, 3),
        "voice": voice,
        "voice_engine": voice_engine,
        "qa_score": rep["overall_score"],
        "qa_status": status,
        "warnings": warnings,
        "updated_at": now,
        **thumb_info,
    }
    (ep / "job_meta.json").write_text(json.dumps(job_meta, indent=2, ensure_ascii=False), encoding="utf-8")

    # Upsert cleanly using ONLY valid JobStatus enums
    JobStore(cfg.db_path)  # ensures schema exists
    conn = sqlite3.connect(str(cfg.db_path))
    try:
        exists = conn.execute("SELECT job_id FROM jobs WHERE job_id = ?", (jid,)).fetchone()
        err_msg = None if status == "QA_PASSED" else "; ".join(
            f"{k}:{','.join(v['issues'])}" for k, v in rep["agents"].items() if not v["passed"]
        )[:500]
        if exists:
            conn.execute(
                "UPDATE jobs SET topic=?, aspect_ratio=?, status=?, work_dir=?, output_video_path=?, error_message=?, updated_at=? WHERE job_id=?",
                (script.topic, aspect_ratio, status, str(ep), str(mp4), err_msg, now, jid),
            )
        else:
            conn.execute(
                "INSERT INTO jobs (job_id, topic, aspect_ratio, status, work_dir, output_video_path, error_message, retry_count, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (jid, script.topic, aspect_ratio, status, str(ep), str(mp4), err_msg, 0, now, now),
            )
        conn.commit()
    finally:
        conn.close()

    return {"job_id": jid, "status": status, "overall_score": rep["overall_score"], "warnings": warnings, "job_meta": job_meta}
