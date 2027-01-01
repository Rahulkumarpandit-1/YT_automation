"""Phase 4: Narrative & Pacing-Aware Documentary EditingEngine."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from creatoros import blender_bridge, blender_doc_scenes
from creatoros.config import Settings
from creatoros.depth_parallax_renderer import render_depth_parallax_shot
from creatoros.fallbacks import MAJOR, MINOR, record_fallback
from creatoros.ffmpeg_utils import h264_encoder_args, probe_media_duration
from creatoros.models import AlignedBeat, AspectRatio, StoryboardBeat, VideoScript
from creatoros.motion_graphics import composite_hybrid_shot, render_motion_graphics_shot

_XFADE_MAP: dict[str, str] = {
    "match_cut": "cut",
    "whip_pan": "wipeleft",
    "zoom_through": "smoothleft",
    "cross_dissolve": "dissolve",
    "wipe_reveal": "wiperight",
    "hard_cut": "cut",
}

_CAMERA_ROTATION = ("dolly_push", "truck_right", "crane_dive", "dolly_pull", "dolly_zoom_tension")


def extract_emphasis_words(aligned_beat: AlignedBeat) -> list[str]:
    """Identify high-signal numeric or key scientific emphasis tokens synced to beat words."""
    hits: list[str] = []
    for w in aligned_beat.words or []:
        tok = (w.word or "").strip()
        if not tok:
            continue
        if re.search(r"\d", tok) or tok.lower().strip(".,!?") in (
            "gravity", "light", "zero", "freeze", "orbit", "instant", "never", "vanish", "forever",
        ):
            hits.append(tok)
    return hits[:4]


def build_edit_plan(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build pacing-aware per-beat timeline & camera/transition assignments."""
    asset_map = {a["beat_id"]: a for a in manifest.get("assets", [])}
    beat_map = {b.beat_id: b for b in script.beats}
    plan: list[dict[str, Any]] = []
    prev_cam = ""

    for idx, ab in enumerate(aligned_beats):
        beat = beat_map.get(ab.beat_id)
        asset = dict(asset_map.get(ab.beat_id) or {})
        cam = (beat.camera if beat else "") or "dolly_push"
        if cam == prev_cam:
            cam = _CAMERA_ROTATION[(idx + 1) % len(_CAMERA_ROTATION)]
        prev_cam = cam

        trans_raw = (beat.transition if beat else "") or "match_cut"
        xfade = _XFADE_MAP.get(trans_raw, "fade")
        plan.append(
            {
                "beat_id": ab.beat_id,
                "index": idx,
                "start_sec": float(ab.start_sec),
                "end_sec": float(ab.end_sec),
                "duration_sec": float(max(0.5, ab.duration_sec)),
                "camera": cam,
                "transition": trans_raw,
                "xfade": xfade,
                "emphasis_tokens": extract_emphasis_words(ab),
                "asset": asset,
                "beat": beat,
            }
        )
    return plan


def _render_footage_clip(
    src_path: Path,
    out_mp4: Path,
    duration_sec: float,
    width: int,
    height: int,
    fps: int,
    ffmpeg_bin: Path,
) -> Path:
    """Scale, color-grade, and smoothly pan/zoom real video or archival photo footage."""
    ext = src_path.suffix.lower()
    if ext in (".mp4", ".mov", ".webm", ".mkv"):
        # Loop cleanly if stock video is shorter than beat, trim exact duration
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},eq=contrast=1.06:saturation=1.08,fps={fps}"
        )
        cmd = [
            str(ffmpeg_bin), "-y", "-v", "error",
            "-stream_loop", "-1", "-i", str(src_path),
            "-t", f"{duration_sec:.3f}",
            "-vf", vf,
            *h264_encoder_args(ffmpeg_bin, cq=18),
            "-an", str(out_mp4),
        ]
    else:
        # Archival image -> center-crop to target aspect ratio BEFORE zoompan (prevents horizontal squashing!)
        total_f = max(15, int(round(duration_sec * fps)))
        cw = int(width * 1.15)
        ch = int(height * 1.15)
        vf = (
            f"scale={cw}:{ch}:force_original_aspect_ratio=increase,"
            f"crop={cw}:{ch},"
            f"zoompan=z='min(zoom+0.0012,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={total_f}:s={width}x{height}:fps={fps},"
            f"eq=contrast=1.06:saturation=1.06"
        )
        cmd = [
            str(ffmpeg_bin), "-y", "-v", "error",
            "-loop", "1", "-i", str(src_path),
            "-t", f"{duration_sec:.3f}",
            "-vf", vf,
            *h264_encoder_args(ffmpeg_bin, cq=18),
            str(out_mp4),
        ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if res.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"footage render failed for {src_path}: {res.stderr[-400:]}")
    return out_mp4


def _format_hud_badge(beat: StoryboardBeat | None) -> str:
    """Return a meaningful corner telemetry badge or '' when stat_value is bare/uninformative (e.g. '0%')."""
    if not beat:
        return ""
    val = str(getattr(beat, "stat_value", "") or "").strip()
    lbl = str(getattr(beat, "stat_label", "") or "").strip()
    low = val.lower()
    if not val or low in {"none", "n/a", "null", "0", "0%", "0.0"}:
        if lbl and low in {"0", "0%"}:
            return f"{lbl}: {val}"[:28]
        return ""
    if lbl and len(val) <= 8 and (not any(c.isalpha() for c in val) or "°" in val):
        return f"{lbl}: {val}"[:28]
    return val[:28]


def _render_single_clip(
    entry: dict[str, Any],
    clip_dur: float,
    out_mp4: Path,
    bible: dict[str, Any],
    width: int,
    height: int,
    fps: int,
    settings: Settings,
) -> Path:
    asset = entry["asset"]
    beat: StoryboardBeat | None = entry.get("beat")
    med = asset.get("chosen_medium", "motion_gfx")
    raw_tmpl = str(asset.get("motion_template") or "").strip()
    tmpl = raw_tmpl or "physics_diagram"
    m_params = dict(asset.get("motion_params") or {})
    if entry.get("emphasis_tokens"):
        m_params.setdefault("emphasis", entry["emphasis_tokens"][0])

    plate_p = Path(asset["image_path"]) if asset.get("image_path") else None
    depth_p = Path(asset["depth_path"]) if asset.get("depth_path") else None
    foot_p = Path(asset["footage_path"]) if asset.get("footage_path") else None
    obj = asset.get("visual_objective") or ""

    if med == "ai_25d" and plate_p and plate_p.exists() and depth_p and depth_p.exists():
        actor_cfg = m_params.get("actor_2d")
        if isinstance(actor_cfg, dict) and actor_cfg.get("actorName"):
            bg_mp4 = out_mp4.with_name(f"{out_mp4.stem}_bg25d.mp4")
            render_depth_parallax_shot(
                plate_path=plate_p,
                depth_path=depth_p,
                out_mp4=bg_mp4,
                duration_sec=clip_dur,
                width=width,
                height=height,
                fps=fps,
                camera_move=entry["camera"],
                particles=bible.get("default_particles", "dust"),
                hud_badge=_format_hud_badge(beat),
                accent_color=bible.get("accent_hex", "#38BDF8"),
                settings=settings,
            )
            try:
                from creatoros.char2d_bridge import composite_actor_over_clip

                return composite_actor_over_clip(
                    base_mp4=bg_mp4,
                    actor_cfg=actor_cfg,
                    out_mp4=out_mp4,
                    duration_sec=clip_dur,
                    width=width,
                    height=height,
                    fps=fps,
                    settings=settings,
                )
            except Exception as exc:
                record_fallback("editing_engine", f"actor2d_overlay_skipped ({entry['beat_id']})", severity=MINOR, detail=str(exc)[:140])
                bg_mp4.replace(out_mp4)
                return out_mp4
            finally:
                bg_mp4.unlink(missing_ok=True)
        return render_depth_parallax_shot(
            plate_path=plate_p,
            depth_path=depth_p,
            out_mp4=out_mp4,
            duration_sec=clip_dur,
            width=width,
            height=height,
            fps=fps,
            camera_move=entry["camera"],
            particles=bible.get("default_particles", "dust"),
            hud_badge=_format_hud_badge(beat),
            accent_color=bible.get("accent_hex", "#38BDF8"),
            settings=settings,
        )

    if med == "hybrid":
        if plate_p and plate_p.exists() and depth_p and depth_p.exists():
            if not raw_tmpl:
                return render_depth_parallax_shot(
                    plate_path=plate_p,
                    depth_path=depth_p,
                    out_mp4=out_mp4,
                    duration_sec=clip_dur,
                    width=width,
                    height=height,
                    fps=fps,
                    camera_move=entry["camera"],
                    particles=bible.get("default_particles", "dust"),
                    hud_badge=_format_hud_badge(beat),
                    accent_color=bible.get("accent_hex", "#38BDF8"),
                    settings=settings,
                )
            base_mp4 = out_mp4.with_name(f"{out_mp4.stem}_base.mp4")
            render_depth_parallax_shot(
                plate_path=plate_p,
                depth_path=depth_p,
                out_mp4=base_mp4,
                duration_sec=clip_dur,
                width=width,
                height=height,
                fps=fps,
                camera_move=entry["camera"],
                particles=bible.get("default_particles", "dust"),
                settings=settings,
            )
            try:
                return composite_hybrid_shot(
                    base_mp4=base_mp4,
                    template=tmpl,
                    motion_params=m_params,
                    style_bible=bible,
                    out_mp4=out_mp4,
                    duration_sec=clip_dur,
                    width=width,
                    height=height,
                    fps=fps,
                    visual_objective=obj,
                    settings=settings,
                )
            finally:
                base_mp4.unlink(missing_ok=True)

    if med == "real_footage" and foot_p and foot_p.exists():
        if foot_p.suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv"):
            record_fallback("editing_engine", f"still_image_zoompan ({entry['beat_id']})", severity=MINOR, detail=f"No moving video clip for {entry['beat_id']}; used archival still zoompan.")
        return _render_footage_clip(foot_p, out_mp4, clip_dur, width, height, fps, settings.resolve_ffmpeg())

    if med == "blender_3d" and asset.get("blender_asset"):
        b_spec = str(asset["blender_asset"])
        if blender_bridge.find_blender_executable()[0] is not None:
            from creatoros import blender_stages

            if b_spec == "ocean_submarine" or b_spec in blender_stages.MULTI_ROLE_STAGES:
                try:
                    raw_3d = out_mp4.with_name(f"{out_mp4.stem}_raw3d.mp4")
                    if b_spec == "ocean_submarine":
                        blender_doc_scenes.render_ocean_submarine_shot(
                            shot_params=m_params,
                            out_mp4=raw_3d,
                            duration_sec=clip_dur,
                            width=width,
                            height=height,
                            fps=fps,
                            ffmpeg_bin=settings.resolve_ffmpeg(),
                        )
                    else:
                        blender_stages.render_stage_shot(
                            stage_name=b_spec,
                            shot_params=m_params,
                            out_mp4=raw_3d,
                            duration_sec=clip_dur,
                            width=width,
                            height=height,
                            fps=fps,
                            ffmpeg_bin=settings.resolve_ffmpeg(),
                            settings=settings,
                        )
                    if tmpl:
                        try:
                            return composite_hybrid_shot(
                                base_mp4=raw_3d,
                                template=tmpl,
                                motion_params=m_params,
                                style_bible=bible,
                                out_mp4=out_mp4,
                                duration_sec=clip_dur,
                                width=width,
                                height=height,
                                fps=fps,
                                visual_objective=obj,
                                settings=settings,
                            )
                        finally:
                            raw_3d.unlink(missing_ok=True)
                    raw_3d.replace(out_mp4)
                    return out_mp4
                except Exception as exc:
                    record_fallback("editing_engine", f"blender_stage_failed ({b_spec}:{entry['beat_id']})", detail=str(exc)[:180])
            elif b_spec in blender_doc_scenes.PROCEDURAL_3D_PRESETS:
                try:
                    return blender_doc_scenes.render_procedural_doc_clip(
                        preset=b_spec,
                        out_mp4=out_mp4,
                        duration_sec=clip_dur,
                        width=width,
                        height=height,
                        fps=fps,
                        bg_hex=str(bible.get("bg_hex", "#060A14")),
                        accent_hex=str(bible.get("accent_hex", "#38BDF8")),
                        ffmpeg_bin=settings.resolve_ffmpeg(),
                    )
                except Exception as exc:
                    record_fallback("editing_engine", f"blender_procedural_failed ({entry['beat_id']})", detail=str(exc)[:180])
            else:
                asset_p = Path(b_spec)
                if asset_p.exists():
                    try:
                        return blender_doc_scenes.render_model_asset_clip(
                            asset_path=asset_p,
                            out_mp4=out_mp4,
                            duration_sec=clip_dur,
                            width=width,
                            height=height,
                            fps=fps,
                            bg_hex=str(bible.get("bg_hex", "#060A14")),
                            accent_hex=str(bible.get("accent_hex", "#38BDF8")),
                            ffmpeg_bin=settings.resolve_ffmpeg(),
                        )
                    except Exception as exc:
                        record_fallback("editing_engine", f"blender_blend_render_failed ({entry['beat_id']})", detail=str(exc)[:180])

    if med not in ("motion_gfx", "blender_3d"):
        record_fallback(
            "editing_engine",
            f"clip_rendered_via_motion_gfx ({entry['beat_id']})",
            severity=MAJOR if med == "blender_3d" else MINOR,
            detail=f"Primary assets for medium '{med}' unavailable; rendered via MotionGraphicsEngine '{tmpl}'.",
        )
    elif med == "blender_3d":
        record_fallback(
            "editing_engine",
            f"blender_3d_downgraded_to_2d ({entry['beat_id']})",
            severity=MAJOR,
            detail=f"Requested 3D shot '{entry.get('asset', {}).get('blender_asset')}' fell back to 2D motion_gfx '{tmpl}'.",
        )

    return render_motion_graphics_shot(
        template=(tmpl or "orbital_mechanics") if med == "blender_3d" else tmpl,
        motion_params=m_params,
        style_bible=bible,
        out_mp4=out_mp4,
        duration_sec=clip_dur,
        width=width,
        height=height,
        fps=fps,
        visual_objective=obj,
        settings=settings,
    )


def render_and_assemble_scenes(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    manifest: dict[str, Any],
    work_dir: Path,
    *,
    aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    settings: Settings | None = None,
    xfade_sec: float = 0.12,
    reuse_existing: bool = False,
    on_progress: Callable[[str, int, str], None] | None = None,
) -> tuple[Path, list[dict[str, Any]]]:
    """Render per-beat documentary clips and assemble with audio-sync-preserving xfade transitions."""
    cfg = settings or Settings()
    ffmpeg_bin = cfg.resolve_ffmpeg()
    ffprobe_bin = cfg.resolve_ffprobe()
    width, height = (1080, 1920) if aspect_ratio == AspectRatio.SHORTS else (1920, 1080)
    fps = int(cfg.default_fps or 30)
    bible = dict(manifest.get("style_bible") or {})
    clips_dir = work_dir / "clips_pro"
    clips_dir.mkdir(parents=True, exist_ok=True)

    plan = build_edit_plan(script, aligned_beats, manifest)
    if not plan:
        raise ValueError("Edit plan has 0 beats")

    n = len(plan)
    rendered_clips: list[Path] = []
    clip_records: list[dict[str, Any]] = []

    for idx, entry in enumerate(plan):
        step_handle = 0.03 if entry["xfade"] == "cut" else xfade_sec
        handle = step_handle if (n > 1 and idx < n - 1) else 0.0
        target_dur = round(entry["duration_sec"] + handle, 3)
        clip_p = clips_dir / f"{entry['beat_id']}.mp4"
        if reuse_existing and clip_p.exists() and clip_p.stat().st_size > 4096:
            if on_progress:
                on_progress("render", 45 + int(40 * idx / max(1, n)), f"Reusing {entry['beat_id']} ({entry['asset'].get('chosen_medium', 'motion_gfx')})")
        else:
            if on_progress:
                on_progress("render", 45 + int(40 * idx / max(1, n)), f"Rendering {entry['beat_id']} ({entry['asset'].get('chosen_medium', 'motion_gfx')})")
            _render_single_clip(entry, target_dur, clip_p, bible, width, height, fps, cfg)
        rendered_clips.append(clip_p)
        clip_records.append(
            {
                "beat_id": entry["beat_id"],
                "medium": entry["asset"].get("chosen_medium", "motion_gfx"),
                "blender_asset": entry["asset"].get("blender_asset", ""),
                "stage_name": (entry["asset"].get("motion_params") or {}).get("stage_name", ""),
                "camera": entry["camera"],
                "transition": entry["transition"],
                "clip_path": str(clip_p),
                "expected_duration_sec": target_dur,
                "actual_duration_sec": probe_media_duration(ffprobe_bin, clip_p),
            }
        )

    stitched_out = work_dir / "stitched_pro.mp4"
    if len(rendered_clips) == 1:
        stitched_out.write_bytes(rendered_clips[0].read_bytes())
        return stitched_out, clip_records

    # Assemble via xfade using ACTUAL rendered clip durations so short clips never truncate trailing beats!
    # Cap per-input H.264 decoder threads to avoid Windows memory/pagefile exhaustion across 9+ 1080x1920 streams.
    inputs: list[str] = []
    for cp in rendered_clips:
        inputs.extend(["-threads", "1", "-i", str(cp)])

    filter_parts: list[str] = [
        f"[{i}:v]format=yuv420p,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv,settb=AVTB,fps={fps}[n{i}]"
        for i in range(len(rendered_clips))
    ]
    prev_tag = "[n0]"
    running_dur = float(clip_records[0].get("actual_duration_sec") or plan[0]["duration_sec"] or 1.0)
    for idx in range(len(rendered_clips) - 1):
        next_dur = float(clip_records[idx + 1].get("actual_duration_sec") or plan[idx + 1]["duration_sec"] or 1.0)
        eff_xfade = min(xfade_sec, max(0.05, min(running_dur, next_dur) * 0.4))
        trans = plan[idx]["xfade"]
        if trans == "cut":
            eff_xfade = 0.03
            trans = "fade"
        offset = max(0.05, running_dur - eff_xfade)
        out_tag = "[v]" if idx == len(rendered_clips) - 2 else f"[x{idx}]"
        filter_parts.append(
            f"{prev_tag}[n{idx + 1}]xfade=transition={trans}:duration={eff_xfade:.3f}:offset={offset:.3f}{out_tag}"
        )
        running_dur = offset + next_dur
        prev_tag = out_tag

    cmd = [
        str(ffmpeg_bin),
        "-y",
        "-v",
        "error",
        "-filter_threads",
        "1",
        "-filter_complex_threads",
        "1",
        *inputs,
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[v]",
        *h264_encoder_args(ffmpeg_bin, cq=12),
        "-r",
        str(fps),
        str(stitched_out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    if res.returncode != 0 or not stitched_out.exists() or stitched_out.stat().st_size < 4096:
        # Pairwise 2-stream fallback keeps peak decoder memory bounded on low-commit Windows systems.
        with tempfile.TemporaryDirectory(prefix="creatoros_xfade_") as td:
            td_path = Path(td)
            cur_clip = rendered_clips[0]
            cur_dur = float(clip_records[0].get("actual_duration_sec") or plan[0]["duration_sec"] or 1.0)
            for idx in range(len(rendered_clips) - 1):
                nxt_clip = rendered_clips[idx + 1]
                nxt_dur = float(clip_records[idx + 1].get("actual_duration_sec") or plan[idx + 1]["duration_sec"] or 1.0)
                eff_xfade = min(xfade_sec, max(0.05, min(cur_dur, nxt_dur) * 0.4))
                offset = max(0.05, cur_dur - eff_xfade)
                trans = plan[idx]["xfade"]
                if trans == "cut":
                    eff_xfade = 0.03
                    offset = max(0.05, cur_dur - eff_xfade)
                    trans = "fade"
                is_last = idx == len(rendered_clips) - 2
                out_step = stitched_out if is_last else (td_path / f"step_{idx}.mp4")
                step_cmd = [
                    str(ffmpeg_bin),
                    "-y",
                    "-v",
                    "error",
                    "-threads",
                    "1",
                    "-i",
                    str(cur_clip),
                    "-threads",
                    "1",
                    "-i",
                    str(nxt_clip),
                    "-filter_complex",
                    f"[0:v][1:v]xfade=transition={trans}:duration={eff_xfade:.3f}:offset={offset:.3f}[v]",
                    "-map",
                    "[v]",
                    *h264_encoder_args(ffmpeg_bin, cq=12 if is_last else 10),
                    "-r",
                    str(fps),
                    str(out_step),
                ]
                step_res = subprocess.run(step_cmd, capture_output=True, text=True, timeout=180, check=False)
                if step_res.returncode != 0 or not out_step.exists():
                    raise RuntimeError(f"FFmpeg xfade assembly failed: {step_res.stderr[-600:]}")
                cur_clip = out_step
                cur_dur = probe_media_duration(ffprobe_bin, out_step) or (offset + nxt_dur)

    return stitched_out, clip_records
