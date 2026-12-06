"""Phase S0 Visual & Pacing Audit Tool for CreatorOS rendered videos.

Scans existing rendered videos (output directory + SQLite job records), measures visual framing,
camera cadence, blank held props, caption safe-zone placement, and builds per-genre summary tables
plus optional contact sheets (1 frame every 3 seconds).
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import re
from statistics import mean
import subprocess
import sys
import tempfile
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from creatoros.config import Settings
from creatoros.db import JobStore
from creatoros.llm import classify_story_mode
from creatoros.models import AlignedBeat, VideoScript

# Held props in cartoon_visuals.py that render plain white/unlabeled surfaces unless text/content is supplied
_PRINTABLE_HELD_PROPS = {"document", "blueprint", "book", "swatch_card", "newspaper", "sign_board"}


def _probe_duration_sec(video_path: Path, ffprobe_bin: Path | None) -> float:
    if ffprobe_bin is None:
        return 0.0
    try:
        res = subprocess.run(
            [
                str(ffprobe_bin),
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode == 0 and res.stdout.strip():
            return round(float(res.stdout.strip()), 2)
    except Exception:
        pass
    return 0.0


def _measure_camera_cadence(script: VideoScript | None, aligned: list[AlignedBeat]) -> tuple[int, float]:
    """Count distinct sequential camera changes and longest held shot duration across beats + cues."""
    if not aligned:
        return 0, 0.0
    beat_map = {b.beat_id: b for b in script.beats} if script else {}
    events: list[tuple[float, str]] = []
    for ab in aligned:
        sb = beat_map.get(ab.beat_id)
        base_cam = sb.camera if sb else "two_shot"
        events.append((ab.start_sec, base_cam))
        for cue in getattr(ab, "cues", None) or []:
            if cue.camera:
                events.append((round(ab.start_sec + cue.t_offset_sec, 3), cue.camera))
    events.sort(key=lambda x: x[0])

    changes = 0
    prev_cam: str | None = None
    change_times: list[float] = []
    for t, cam in events:
        if prev_cam is None:
            prev_cam = cam
            change_times.append(t)
        elif cam != prev_cam:
            changes += 1
            prev_cam = cam
            change_times.append(t)

    total_end = aligned[-1].end_sec if aligned else 0.0
    boundaries = change_times + [total_end]
    longest = max((boundaries[i + 1] - boundaries[i] for i in range(len(boundaries) - 1)), default=0.0)
    return changes, round(longest, 2)


def _count_blank_held_props(script: VideoScript | None) -> int:
    """Count beats with held card/book/document props that carry no explicit text or texture content."""
    if script is None:
        return 0
    blank = 0
    for b in script.beats:
        held_objs = {str(b.prop or "none").lower()} | {str(o).lower() for o in (b.story_objects or [])}
        printable = held_objs & _PRINTABLE_HELD_PROPS
        if not printable:
            continue
        custom_labels = [
            str(cp.label or "").strip()
            for cp in (b.custom_props or [])
            if str(cp.shape or "").lower() in {"document", "book", "blueprint", "swatch_card", "sign", "phone", "tablet"}
        ]
        # Note: makePropMesh renders held document/book/blueprint text from `prop_text` (or custom_prop label), NOT beat.headline
        has_text = bool((b.prop_text or "").strip() or any(custom_labels))
        if "book" in printable or not has_text:
            blank += 1
    return blank


def _parse_caption_position(ass_path: Path) -> tuple[int | None, float | None]:
    """Return (MarginV, bottom_y_percent) from ASS subtitle style."""
    if not ass_path.is_file():
        return None, None
    raw = ass_path.read_text(encoding="utf-8", errors="replace")
    res_y = 1920
    my = re.search(r"^PlayResY:\s*(\d+)", raw, flags=re.MULTILINE)
    if my:
        res_y = max(1, int(my.group(1)))
    m_st = re.search(r"^Style:\s*Default,(.+)$", raw, flags=re.MULTILINE)
    if m_st:
        cols = [c.strip() for c in m_st.group(1).split(",")]
        if len(cols) >= 22:
            try:
                margin_v = int(cols[-2])
                y_pct = round(100.0 * max(0, res_y - margin_v) / res_y, 1)
                return margin_v, y_pct
            except ValueError:
                pass
    return None, None


def _is_top_edge_head_crop(img: Image.Image) -> tuple[bool, float]:
    """Documented S0 head-crop heuristic:

    Inspects the top 3% of rows across the center 50% width (`x` in [25%, 75%]) for horizontal
    cel-outline / hat / hair edges (`max_channel(|px[x+2] - px[x]|) > 22.0`), combined with
    verifying skin-tone continuity immediately below in rows 3%..14% (`x` in [30%, 70%]) so pure
    sky gradients, room ceilings, walls, and sunbeams never false-positive as cropped heads.
    Flags a frame if > 2.0% of the top 3% center strip hits cel foreground edges alongside upper-frame skin.
    """
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    h, w, _ = arr.shape
    top_rows = max(4, int(round(h * 0.03)))
    x0, x1 = int(round(w * 0.25)), int(round(w * 0.75))
    strip = arr[:top_rows, x0:x1, :]
    hgrad = np.max(np.abs(strip[:, 2:, :] - strip[:, :-2, :]), axis=2)
    edge_ratio = float(np.mean(hgrad > 22.0))

    fb = arr[top_rows : max(top_rows + 6, int(round(h * 0.14))), int(round(w * 0.30)) : int(round(w * 0.70)), :]
    r, g, b = fb[:, :, 0], fb[:, :, 1], fb[:, :, 2]
    sat = (r - b) / np.maximum(1.0, r)
    skin = (r > 138) & (r > g) & (g > b) & ((r - g) <= 68) & (sat >= 0.08) & (sat <= 0.65)
    skin_ratio = float(np.mean(skin))

    flagged = (edge_ratio > 0.02) and (skin_ratio > 0.04)
    return flagged, round(edge_ratio * 100.0, 2)


def _sample_video_frames(
    video_path: Path,
    ffmpeg_bin: Path,
    *,
    interval_sec: float = 1.0,
    max_width: int = 360,
) -> tuple[float, int, list[float], list[tuple[float, Image.Image]]]:
    """Extract frames at interval_sec, returning (frame0_luma, crop_count, crop_times, sampled_images)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        f0_path = tmp_dir / "frame0.jpg"
        subprocess.run(
            [str(ffmpeg_bin), "-y", "-i", str(video_path), "-vframes", "1", "-vf", f"scale={max_width}:-1", str(f0_path)],
            capture_output=True,
            timeout=30,
        )
        f0_luma = 0.0
        if f0_path.is_file():
            with Image.open(f0_path) as im0:
                arr0 = np.asarray(im0.convert("L"), dtype=np.float32)
                f0_luma = round(float(np.mean(arr0)), 1)

        pattern = tmp_dir / "sample_%04d.jpg"
        subprocess.run(
            [
                str(ffmpeg_bin),
                "-y",
                "-i",
                str(video_path),
                "-vf",
                f"fps=1/{interval_sec:.3f},scale={max_width}:-1",
                "-q:v",
                "4",
                str(pattern),
            ],
            capture_output=True,
            timeout=45,
        )
        samples: list[tuple[float, Image.Image]] = []
        crop_times: list[float] = []
        for idx, p in enumerate(sorted(tmp_dir.glob("sample_*.jpg"))):
            t_sec = round(idx * interval_sec, 1)
            with Image.open(p) as im:
                cp = im.copy()
            flagged, _ = _is_top_edge_head_crop(cp)
            if flagged:
                crop_times.append(t_sec)
            samples.append((t_sec, cp))
        return f0_luma, len(crop_times), crop_times, samples


def build_contact_sheet(
    video_path: Path,
    out_image_path: Path,
    ffmpeg_bin: Path,
    *,
    step_sec: float = 3.0,
) -> Path | None:
    """Render a 1-frame-every-N-seconds labeled contact sheet image for visual inspection."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        pat = tmp_dir / "cs_%04d.jpg"
        subprocess.run(
            [
                str(ffmpeg_bin),
                "-y",
                "-i",
                str(video_path),
                "-vf",
                f"fps=1/{step_sec:.3f},scale=270:480",
                "-q:v",
                "3",
                str(pat),
            ],
            capture_output=True,
            timeout=45,
        )
        files = sorted(tmp_dir.glob("cs_*.jpg"))
        if not files:
            return None
        cols = min(5, len(files))
        rows = (len(files) + cols - 1) // cols
        tile_w, tile_h = 270, 480
        pad = 8
        sheet = Image.new("RGB", (cols * (tile_w + pad) + pad, rows * (tile_h + pad) + pad), (15, 23, 42))
        draw = ImageDraw.Draw(sheet)
        for i, fp in enumerate(files):
            r_idx, c_idx = divmod(i, cols)
            x = pad + c_idx * (tile_w + pad)
            y = pad + r_idx * (tile_h + pad)
            with Image.open(fp) as tile:
                sheet.paste(tile.convert("RGB"), (x, y))
            ts_label = f"t={i * step_sec:.1f}s"
            draw.rectangle([x + 6, y + 6, x + 98, y + 28], fill=(0, 0, 0))
            draw.text((x + 12, y + 10), ts_label, fill=(250, 204, 21))
        out_image_path.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_image_path, format="JPEG", quality=90)
        return out_image_path


def audit_single_video(
    *,
    job_id: str,
    topic: str,
    video_path: Path,
    work_dir: Path,
    ffmpeg_bin: Path,
    ffprobe_bin: Path | None,
    sample_interval_sec: float = 1.0,
) -> dict[str, Any]:
    """Audit one rendered CreatorOS video directory + MP4 and return structured metrics."""
    meta_path = work_dir / "job_meta.json"
    script_path = work_dir / "script.json"
    aligned_path = work_dir / "aligned_beats.json"
    ass_path = work_dir / "subtitles.ass"

    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

    script: VideoScript | None = None
    if script_path.is_file():
        try:
            script = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        except Exception:
            script = None

    aligned: list[AlignedBeat] = []
    if aligned_path.is_file():
        try:
            aligned = [AlignedBeat.model_validate(item) for item in json.loads(aligned_path.read_text(encoding="utf-8"))]
        except Exception:
            aligned = []

    raw_mode = str(meta.get("story_mode") or "auto").strip().lower()
    genre = classify_story_mode(topic or (script.topic if script else ""), raw_mode)
    language = str(meta.get("language") or "").strip().lower()
    if not language and script and script.beats:
        sample_txt = " ".join(b.narration for b in script.beats[:2])
        has_dev = bool(re.search(r"[\u0900-\u097f]", sample_txt))
        cap_txt = " ".join(b.caption or "" for b in script.beats[:2])
        cap_has_dev = bool(re.search(r"[\u0900-\u097f]", cap_txt))
        language = "hi" if (has_dev and cap_has_dev) else ("hinglish" if has_dev else "en")
    language = language or "en"

    chosen_opener = ""
    if script:
        chosen_opener = (script.chosen_opener or (script.beats[0].narration if script.beats else "")).strip()

    duration_sec = _probe_duration_sec(video_path, ffprobe_bin)
    if duration_sec <= 0.0 and aligned:
        duration_sec = round(aligned[-1].end_sec, 2)

    cam_changes, longest_held = _measure_camera_cadence(script, aligned)
    f0_luma, crop_count, crop_times, _ = _sample_video_frames(
        video_path,
        ffmpeg_bin,
        interval_sec=sample_interval_sec,
    )
    blank_props = _count_blank_held_props(script)
    margin_v, cap_y_pct = _parse_caption_position(ass_path)

    return {
        "job_id": job_id,
        "topic": topic or (script.topic if script else job_id),
        "genre": genre,
        "language": language,
        "chosen_opener": chosen_opener,
        "duration_sec": duration_sec,
        "camera_changes": cam_changes,
        "longest_held_shot_sec": longest_held,
        "first_frame_luma": f0_luma,
        "head_crop_frames": crop_count,
        "head_crop_timestamps": ",".join(str(t) for t in crop_times),
        "blank_held_props": blank_props,
        "caption_margin_v": margin_v if margin_v is not None else "",
        "caption_bottom_pct": cap_y_pct if cap_y_pct is not None else "",
        "video_path": str(video_path),
    }


def summarize_by_genre(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate audit metrics per genre cleanly."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        grouped[str(r.get("genre") or "unknown")].append(r)

    summary: list[dict[str, Any]] = []
    for genre in sorted(grouped.keys()):
        items = grouped[genre]
        cap_vals = [float(x["caption_bottom_pct"]) for x in items if x["caption_bottom_pct"] != ""]
        summary.append(
            {
                "genre": genre,
                "videos": len(items),
                "avg_duration_sec": round(mean(float(x["duration_sec"]) for x in items), 2),
                "avg_camera_changes": round(mean(float(x["camera_changes"]) for x in items), 1),
                "avg_longest_held_sec": round(mean(float(x["longest_held_shot_sec"]) for x in items), 2),
                "max_longest_held_sec": round(max(float(x["longest_held_shot_sec"]) for x in items), 2),
                "avg_first_frame_luma": round(mean(float(x["first_frame_luma"]) for x in items), 1),
                "videos_with_head_crop": sum(1 for x in items if int(x["head_crop_frames"]) > 0),
                "total_head_crop_frames": sum(int(x["head_crop_frames"]) for x in items),
                "total_blank_held_props": sum(int(x["blank_held_props"]) for x in items),
                "avg_caption_bottom_pct": round(mean(cap_vals), 1) if cap_vals else None,
            }
        )
    return summary


def collect_videos_and_audit(
    *,
    output_dir: Path,
    db_path: Path,
    csv_out: Path,
    contact_sheets_dir: Path | None = None,
    sample_interval_sec: float = 1.0,
    contact_interval_sec: float = 3.0,
    limit: int = 200,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scan DB jobs + output_dir, audit every video, write CSV, and return (rows, genre_summary)."""
    cfg = Settings()
    ffmpeg_bin = cfg.resolve_ffmpeg()
    try:
        ffprobe_bin = cfg.resolve_ffprobe()
    except Exception:
        ffprobe_bin = None

    candidates: list[tuple[str, str, Path, Path]] = []
    seen_dirs: set[Path] = set()

    if db_path.is_file():
        for j in JobStore(db_path).list_jobs(limit=limit):
            if not j.output_video_path:
                continue
            vp = Path(j.output_video_path)
            wd = Path(j.work_dir)
            if vp.is_file() and wd.resolve() not in seen_dirs:
                seen_dirs.add(wd.resolve())
                candidates.append((j.job_id, j.topic, vp, wd))

    if output_dir.is_dir():
        for mp4 in sorted(output_dir.glob("*/final_video.mp4")):
            wd = mp4.parent
            if wd.resolve() in seen_dirs:
                continue
            seen_dirs.add(wd.resolve())
            topic_guess = wd.name
            sp = wd / "script.json"
            if sp.is_file():
                try:
                    topic_guess = json.loads(sp.read_text(encoding="utf-8")).get("topic") or topic_guess
                except Exception:
                    pass
            candidates.append((wd.name, str(topic_guess), mp4, wd))

    rows: list[dict[str, Any]] = []
    for jid, topic, vp, wd in candidates[:limit]:
        row = audit_single_video(
            job_id=jid,
            topic=topic,
            video_path=vp,
            work_dir=wd,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            sample_interval_sec=sample_interval_sec,
        )
        rows.append(row)
        if contact_sheets_dir is not None:
            build_contact_sheet(
                vp,
                contact_sheets_dir / f"{jid}.jpg",
                ffmpeg_bin,
                step_sec=contact_interval_sec,
            )

    csv_out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "job_id",
        "topic",
        "genre",
        "language",
        "chosen_opener",
        "duration_sec",
        "camera_changes",
        "longest_held_shot_sec",
        "first_frame_luma",
        "head_crop_frames",
        "head_crop_timestamps",
        "blank_held_props",
        "caption_margin_v",
        "caption_bottom_pct",
        "video_path",
    ]
    with csv_out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    summary = summarize_by_genre(rows)
    return rows, summary


def _print_summary_table(summary: list[dict[str, Any]]) -> None:
    header = (
        f"{'Genre':<14} {'N':>3} {'Dur(s)':>7} {'Cams':>6} {'HoldAvg':>8} "
        f"{'HoldMax':>8} {'F0Luma':>7} {'HeadCropVids(Frms)':>19} {'BlankProps':>11} {'CapY%':>6}"
    )
    print(header)
    print("-" * len(header))
    for s in summary:
        hc = f"{s['videos_with_head_crop']}({s['total_head_crop_frames']})"
        cap = f"{s['avg_caption_bottom_pct']:.1f}" if s["avg_caption_bottom_pct"] is not None else "n/a"
        print(
            f"{s['genre']:<14} {s['videos']:>3} {s['avg_duration_sec']:>7.2f} {s['avg_camera_changes']:>6.1f} "
            f"{s['avg_longest_held_sec']:>8.2f} {s['max_longest_held_sec']:>8.2f} "
            f"{s['avg_first_frame_luma']:>7.1f} {hc:>19} {s['total_blank_held_props']:>11} {cap:>6}"
        )


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cfg = Settings()
    ap = argparse.ArgumentParser(description="Audit rendered CreatorOS videos per genre.")
    ap.add_argument("--output-dir", type=Path, default=cfg.output_dir)
    ap.add_argument("--db", type=Path, default=cfg.db_path)
    ap.add_argument("--csv", type=Path, default=Path("audit_baseline.csv"))
    ap.add_argument("--contact-sheets-dir", type=Path, default=None)
    ap.add_argument("--sample-interval", type=float, default=1.0)
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args()

    rows, summary = collect_videos_and_audit(
        output_dir=args.output_dir,
        db_path=args.db,
        csv_out=args.csv,
        contact_sheets_dir=args.contact_sheets_dir,
        sample_interval_sec=args.sample_interval,
        limit=args.limit,
    )
    print(f"Audited {len(rows)} videos -> CSV written to {args.csv}\n")
    _print_summary_table(summary)


if __name__ == "__main__":
    main()
