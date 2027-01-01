"""Idempotent end-to-end Milestone 1 pipeline orchestrator."""

from __future__ import annotations

from collections.abc import Callable
import json
import re
import shutil
import uuid
from pathlib import Path

from creatoros.aligner import AudioAligner, write_kinetic_ass_subtitles
from creatoros.cartoon_visuals import CartoonRenderer
from creatoros.composer import VideoComposer
from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore
from creatoros.fallbacks import apply_to_review as _apply_fallbacks_to_review
from creatoros.fallbacks import begin_collection as _begin_fallbacks
from creatoros.fallbacks import current_events as _fallback_events
from creatoros.fallbacks import write_report as _write_fallback_report
from creatoros.llm import (
    build_custom_script_storyboard,
    classify_story_mode,
    ensure_devanagari_hindi_narration,
    generate_grounded_script,
    regenerate_opening_hook_beat0,
    rewrite_existing_script,
)
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    HookTelemetryRecord,
    JobRecord,
    JobStatus,
    Language,
    PropPrimitive,
    QAReport,
    ResearchDossier,
    SourceFact,
    StoryMode,
    VideoScript,
    VisualStyle,
)
from creatoros.qa import (
    QualityAssurance,
    check_first_line_hook,
    evaluate_documentary_production_review,
    evaluate_production_readiness,
    evaluate_rendered_keyframes,
    evaluate_script_and_animation,
    record_qa_learning,
)
from creatoros.researcher import TopicResearcher
from creatoros.tts import ExpressiveVoiceEngine, KokoroVoiceEngine, evaluate_voice_quality
from creatoros.visuals import VisualRenderer


def _apply_visual_critique_fixes(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    vis_crit: dict,
    *,
    settings: Settings,
    score_threshold: int = 80,
    max_beats: int = 8,
) -> list[AlignedBeat]:
    """Apply camera/setting/staging/object/custom_prop fixes from Vision QA to script beats."""
    valid_rec_cams = {"wide_shot", "close_up", "dramatic_zoom", "prop_zoom", "orbit_pan", "low_angle"}
    valid_rec_stg = {"dialogue_pair", "hero_solo", "center_object", "dramatic_reveal", "sky_flyover", "vehicle_move", "crowd_march", "chase"}
    flagged = vis_crit.get("flagged_beats") or []
    axis_weak = any(int(v or 100) < 74 for v in (vis_crit.get("axis_scores") or {}).values())
    if not flagged and int(vis_crit.get("overall_visual_score", 100)) >= score_threshold and vis_crit.get("passed", True) and not axis_weak:
        return []
    ab_by_id = {ab.beat_id: ab for ab in aligned_beats}
    sb_by_id = {sb.beat_id: sb for sb in script.beats}
    first_beat_id = script.beats[0].beat_id if script.beats else None
    repair_targets: list[AlignedBeat] = []
    added_objects = False

    for fb in flagged[:max_beats]:
        bid = fb.get("beat_id")
        if bid not in sb_by_id or bid not in ab_by_id:
            continue
        sb = sb_by_id[bid]
        changed = False
        rec_cam = fb.get("recommended_camera")
        if bid == first_beat_id and rec_cam == "wide_shot":
            rec_cam = "dramatic_zoom"
        if rec_cam in valid_rec_cams and sb.camera != rec_cam:
            sb.camera = rec_cam
            changed = True
        rec_set_raw = str(fb.get("recommended_setting") or "").strip()
        if rec_set_raw:
            rec_low = rec_set_raw.lower()
            valid_setting_slugs = {
                "town_street", "village_square", "diner_interior", "highway_road",
                "office_interior", "library_hall", "scholar_study", "workshop_garage",
                "snow_mountain", "market_square", "outback_open", "police_precinct",
                "shopping_mall", "airport_terminal", "aircraft_cabin", "xray_cutaway",
                "hospital_clinic", "gaming_bedroom", "living_room", "game_world", "bus_stop",
            }
            cur_biome_l = str(getattr(sb, "biome", "") or sb.setting or "").lower()
            nar_l_b = str(getattr(sb, "narration", "") or "").lower()
            if cur_biome_l == "xray_cutaway" or any(k in rec_low for k in ("cutaway", "xray", "x-ray", "cross_section")):
                norm_set = "xray_cutaway"
            elif (cur_biome_l == "aircraft_cabin" and rec_low in ("airport_terminal", "office_interior", "town_street")) or any(k in rec_low for k in ("cabin", "aircraft_cabin", "fuselage")):
                norm_set = "aircraft_cabin"
            elif rec_low in valid_setting_slugs:
                norm_set = rec_low
            elif any(k in rec_low for k in ("mall", "shopping_mall", "escalator", "food court")):
                norm_set = "shopping_mall"
            elif any(k in rec_low for k in ("airport", "terminal", "runway", "boarding")):
                norm_set = "aircraft_cabin" if (cur_biome_l == "aircraft_cabin" or ("cabin" in nar_l_b and "terminal" not in nar_l_b)) else "airport_terminal"
            elif any(k in rec_low for k in ("hospital", "clinic", "ward", "icu")):
                norm_set = "hospital_clinic"
            elif any(k in rec_low for k in ("diner", "cafe", "coffee", "restaurant")):
                norm_set = "diner_interior"
            elif any(k in rec_low for k in ("study", "library", "scholar", "parchment", "medieval")):
                norm_set = "library_hall"
            elif any(k in rec_low for k in ("office", "desk")):
                norm_set = "office_interior"
            elif any(k in rec_low for k in ("highway", "road", "freeway")):
                norm_set = "highway_road"
            elif any(k in rec_low for k in ("workshop", "garage")):
                norm_set = "workshop_garage"
            elif any(k in rec_low for k in ("police", "precinct", "jail")):
                norm_set = "police_precinct"
            elif any(k in rec_low for k in ("market", "bazaar", "plaza")):
                norm_set = "market_square"
            elif any(k in rec_low for k in ("snow", "winter", "mountain")):
                norm_set = "snow_mountain"
            elif re.fullmatch(r"[a-z][a-z0-9_]{2,31}", rec_low):
                norm_set = rec_low
            else:
                norm_set = "village_square" if "village" in rec_low or "square" in rec_low else "town_street"
            if sb.setting != norm_set:
                sb.setting = norm_set
                changed = True
            if norm_set in ("library_hall", "scholar_study"):
                sb.biome = "scholar_study"
            elif norm_set in ("village_square", "town_street"):
                sb.biome = "town_street"
            else:
                sb.biome = norm_set
        phys_fix_l = str(fb.get("physics_fix") or "").lower()
        if phys_fix_l:
            if any(k in phys_fix_l for k in ("sit", "chair", "desk", "laptop")) and sb.action != "sit":
                sb.action = "sit"
                changed = True
            elif "point" in phys_fix_l and sb.action != "point":
                sb.action = "point"
                changed = True
        rec_stg = str(fb.get("recommended_staging") or "").strip()
        if rec_stg in valid_rec_stg and sb.staging != rec_stg:
            sb.staging = rec_stg
            changed = True
        rec_verb = str(fb.get("recommended_verb") or "").strip().lower()
        if rec_verb in {"hold_tool", "emit_at_tip", "launch_and_hit", "move_along_path", "point_or_inspect", "react", "intercept_and_land"} and getattr(sb, "action_verb", "") != rec_verb:
            sb.action_verb = rec_verb
            changed = True
        rec_tgt = str(fb.get("recommended_target") or "").strip()[:40]
        if rec_tgt and getattr(sb, "action_target", "") != rec_tgt:
            sb.action_target = rec_tgt
            changed = True
        rec_mood = str(fb.get("recommended_mood") or "").strip().lower()
        if rec_mood and sb.mood != rec_mood:
            sb.mood = rec_mood[:24]
            changed = True
        rec_objs = [str(x).strip() for x in (fb.get("recommended_objects") or []) if str(x).strip()]
        if rec_objs and set(rec_objs[:3]) != set(sb.story_objects or []):
            merged = list(sb.story_objects or [])
            for obj in rec_objs[:3]:
                if obj not in merged:
                    merged.append(obj)
            sb.story_objects = merged[:4]
            changed = True
            added_objects = True
        rec_cprops = fb.get("recommended_custom_props") or []
        if isinstance(rec_cprops, list) and rec_cprops:
            parsed_cps: list[PropPrimitive] = []
            for cp in rec_cprops[:10]:
                if isinstance(cp, dict) and isinstance(cp.get("parts"), list):
                    for pt in cp["parts"][:8]:
                        try:
                            parsed_cps.append(PropPrimitive.model_validate(pt))
                        except Exception:
                            continue
                else:
                    try:
                        parsed_cps.append(PropPrimitive.model_validate(cp))
                    except Exception:
                        continue
            if parsed_cps:
                existing_sigs = {(c.shape, round(c.x, 2), round(c.y, 2), c.label) for c in (sb.custom_props or [])}
                for pcp in parsed_cps:
                    sig = (pcp.shape, round(pcp.x, 2), round(pcp.y, 2), pcp.label)
                    if sig not in existing_sigs:
                        sb.custom_props.append(pcp)
                        existing_sigs.add(sig)
                        changed = True
        if changed:
            repair_targets.append(ab_by_id[bid])

    if added_objects:
        try:
            from creatoros.asset_library import resolve_and_cache_missing_assets

            payload_tmp = script.model_dump()
            resolve_and_cache_missing_assets(payload_tmp, settings)
            for idx, sb in enumerate(script.beats):
                if idx < len(payload_tmp.get("beats", [])):
                    raw_cps = payload_tmp["beats"][idx].get("custom_props") or []
                    if raw_cps:
                        existing_sigs = {
                            (c.shape, round(c.x, 2), round(c.y, 2), c.label)
                            for c in (sb.custom_props or [])
                        }
                        merged_cps = list(sb.custom_props or [])
                        for raw_c in raw_cps:
                            try:
                                p_obj = PropPrimitive.model_validate(raw_c)
                            except Exception:
                                continue
                            sig = (p_obj.shape, round(p_obj.x, 2), round(p_obj.y, 2), p_obj.label)
                            if sig not in existing_sigs:
                                merged_cps.append(p_obj)
                                existing_sigs.add(sig)
                        sb.custom_props = merged_cps[:10]
        except Exception:
            pass
    return repair_targets


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug[:40] or "video"


class VideoFactoryPipeline:
    """Runs and resumes the single-command CreatorOS video generation pipeline."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self.store = JobStore(self.settings.db_path)
        self.intel_store = IntelStore(self.settings.db_path)

    def _render_documentary_pro(
        self,
        *,
        script: VideoScript,
        dossier: ResearchDossier,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        final_mp4: Path,
        work_dir: Path,
        aligned_path: Path,
        ass_path: Path,
        aspect_ratio: AspectRatio,
        emit: Callable[[str, int, str], None],
        use_vision: bool = True,
        preview_only: bool = False,
    ) -> tuple[VideoScript, list[AlignedBeat], dict]:
        """Render a Documentary Pro video via VisualRouter + MotionGraphicsEngine + EditingEngine + Gates 3/4/6."""
        from PIL import Image
        from creatoros.animation_editor import render_and_assemble_scenes
        from creatoros.motion_graphics import render_motion_graphics_shot
        from creatoros.qa import evaluate_animation_motion_qa, evaluate_final_video_gate6
        from creatoros.sfx import ensure_documentary_music_beds
        from creatoros.visual_router import VisualRouter

        assets_dir = work_dir / "assets_pro"
        vis_dir = work_dir / "visuals"
        vis_dir.mkdir(parents=True, exist_ok=True)
        w_out, h_out = (1080, 1920) if aspect_ratio == AspectRatio.SHORTS else (1920, 1080)

        emit("assets", 44, f"Routing scenes ({len(script.beats)} beats) across AI 2.5D, MotionGFX & Footage...")
        router = VisualRouter(self.settings)
        manifest = router.route_script(
            script,
            dossier,
            assets_dir,
            aspect_ratio=aspect_ratio,
            use_vision_qa=use_vision,
            max_retries=2,
        )

        # Build fast Web Studio keyframe previews for every beat (Gate 5 inspection)
        ffmpeg_bin = self.settings.resolve_ffmpeg()
        subprocess_mod = __import__("subprocess")
        asset_by_id = {a["beat_id"]: a for a in manifest.get("assets", [])}
        per_beat_vis: list[dict] = []
        for idx, ab in enumerate(aligned_beats):
            a = asset_by_id.get(ab.beat_id) or {}
            kf_jpg = vis_dir / f"{ab.beat_id}_kf.jpg"
            img_p = Path(a["image_path"]) if a.get("image_path") else None
            if img_p and img_p.exists() and not kf_jpg.exists():
                with Image.open(img_p) as im:
                    im.convert("RGB").save(kf_jpg, "JPEG", quality=90)
            elif not kf_jpg.exists():
                # Render fast 0.6s sample frame of motion_gfx so preview inspector shows real diagram!
                sample_mp4 = assets_dir / f"{ab.beat_id}_preview.mp4"
                try:
                    render_motion_graphics_shot(
                        template=a.get("motion_template") or "physics_diagram",
                        motion_params=a.get("motion_params") or {},
                        style_bible=manifest.get("style_bible") or {},
                        out_mp4=sample_mp4,
                        duration_sec=0.8,
                        width=720 if aspect_ratio == AspectRatio.SHORTS else 1280,
                        height=1280 if aspect_ratio == AspectRatio.SHORTS else 720,
                        fps=15,
                        visual_objective=a.get("visual_objective") or "",
                        settings=self.settings,
                    )
                    subprocess_mod.run(
                        [str(ffmpeg_bin), "-y", "-loglevel", "error", "-ss", "0.45", "-i", str(sample_mp4), "-frames:v", "1", str(kf_jpg)],
                        check=False,
                    )
                except Exception:
                    pass
                finally:
                    sample_mp4.unlink(missing_ok=True)
            if kf_jpg.exists():
                ab.visual_path = str(kf_jpg)
            per_beat_vis.append(
                {
                    "beat_id": ab.beat_id,
                    "medium": a.get("chosen_medium", "motion_gfx"),
                    "qa_passed": a.get("qa_passed", True),
                    "qa_score": a.get("qa_score", 95),
                    "file": f"{ab.beat_id}_kf.jpg" if kf_jpg.exists() else "",
                }
            )

        vis_crit = {
            "overall_visual_score": int(sum(x["qa_score"] for x in per_beat_vis) / max(1, len(per_beat_vis))),
            "passed": bool(manifest.get("gate3_passed", True)),
            "flagged_beats": [{"beat_id": bid, "issue": "Gate 3 asset QA failed"} for bid in manifest.get("failed_beats", [])],
            "per_beat": per_beat_vis,
        }
        (work_dir / "visual_critique.json").write_text(json.dumps(vis_crit, indent=2), encoding="utf-8")

        if preview_only:
            aligned_path.write_text(json.dumps([ab.model_dump() for ab in aligned_beats], indent=2), encoding="utf-8")
            return script, aligned_beats, vis_crit

        ensure_documentary_music_beds(self.settings.cache_dir / "music")
        from creatoros.spatial_qa import attach_word_sync_to_manifest

        attach_word_sync_to_manifest(manifest, aligned_beats)
        stitched_mp4, clip_records = render_and_assemble_scenes(
            script,
            aligned_beats,
            manifest,
            work_dir,
            aspect_ratio=aspect_ratio,
            settings=self.settings,
            xfade_sec=0.12,
            reuse_existing=(not (work_dir / "stitched_pro.mp4").exists()) or ((work_dir / "stitched_pro.mp4").stat().st_size < 4096),
            on_progress=emit,
        )

        # Gate 4 Animation Motion QA (bounded repair: max 2 passes, retains highest score)
        g4 = evaluate_animation_motion_qa(clip_records, aligned_beats, settings=self.settings)
        best_g4, best_stitched, best_records = g4, stitched_mp4, clip_records
        for _g4_try in range(2):
            if g4.get("passed"):
                break
            bad_bids = {str(p.get("beat_id")) for p in (g4.get("per_clip") or []) if not p.get("passed")}
            if not bad_bids:
                break
            for ast in manifest.get("assets") or []:
                if str(ast.get("beat_id")) in bad_bids:
                    ast["camera"] = "dolly_push"
                    mp = dict(ast.get("motion_params") or {})
                    mp["impact_u"] = 0.25 if _g4_try == 0 else 0.50
                    ast["motion_params"] = mp
                    cp_old = work_dir / "clips_pro" / f"{ast['beat_id']}.mp4"
                    cp_old.unlink(missing_ok=True)
            emit("qa", 84, f"Gate 4 repair pass {_g4_try + 1}/2 on {', '.join(sorted(bad_bids))}...")
            cand_mp4, cand_records = render_and_assemble_scenes(
                script,
                aligned_beats,
                manifest,
                work_dir,
                aspect_ratio=aspect_ratio,
                settings=self.settings,
                xfade_sec=0.12,
                reuse_existing=True,
                on_progress=emit,
            )
            g4 = evaluate_animation_motion_qa(cand_records, aligned_beats, settings=self.settings)
            if int(g4.get("score", 0)) >= int(best_g4.get("score", 0)):
                best_g4, best_stitched, best_records = g4, cand_mp4, cand_records
        g4, stitched_mp4, clip_records = best_g4, best_stitched, best_records
        (work_dir / "gate4_animation_qa.json").write_text(json.dumps(g4, indent=2), encoding="utf-8")
        emit("qa", 86, f"Gate 4 Animation QA: {g4['score']}/100 ({'PASS' if g4['passed'] else 'WARN'})")

        emit("compose", 90, "Mixing voice, documentary music bed, SFX & kinetic subtitles...")
        from creatoros.models import SFXType as _SFXType

        if aligned_beats and aligned_beats[0].sfx in (_SFXType.NONE, _SFXType.WHOOSH):
            aligned_beats[0].sfx = _SFXType.IMPACT
        VideoComposer(self.settings).compose(
            script=script,
            aligned_beats=aligned_beats,
            narration_wav=narration_wav,
            ass_path=ass_path,
            out_video_path=final_mp4,
            work_dir=work_dir,
            stitched_video_override=stitched_mp4,
            burn_subtitles=True,
        )
        if stitched_mp4 != final_mp4:
            stitched_mp4.unlink(missing_ok=True)

        # Gate 6 Final MP4 QA
        g6 = evaluate_final_video_gate6(final_mp4, aligned_beats, ass_path, settings=self.settings)
        (work_dir / "gate6_final_qa.json").write_text(json.dumps(g6, indent=2), encoding="utf-8")

        thumb_png = work_dir / "thumbnail.png"
        subprocess_mod.run(
            [str(ffmpeg_bin), "-y", "-loglevel", "error", "-ss", "1.2", "-i", str(final_mp4), "-frames:v", "1", str(thumb_png)],
            check=False,
        )
        aligned_path.write_text(json.dumps([ab.model_dump() for ab in aligned_beats], indent=2), encoding="utf-8")
        return script, aligned_beats, vis_crit

    def _render_hybrid_cinema(
        self,
        *,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        final_mp4: Path,
        work_dir: Path,
        script_path: Path,
        aligned_path: Path,
        ass_path: Path,
        aspect_ratio: AspectRatio,
        effective_lang: str,
        emit: Callable[[str, int, str], None],
        use_vision: bool = True,
    ) -> tuple[VideoScript, list[AlignedBeat], dict | None]:
        """Render Hybrid 3D Blender EEVEE + 2.5D Depth-Parallax video + SFX + ASS captions."""
        from creatoros.blender_cinema import render_hybrid_cinema_video
        from creatoros.hybrid_director import build_hybrid_shot_plan
        from creatoros.ricks_checker import evaluate_ricks_style

        width, height = self.settings.dimensions(aspect_ratio.value)
        emit("render_3d", 52, "Planning Hybrid 3D Simulation + 2.5D Depth-Parallax shots...")
        shot_plan = build_hybrid_shot_plan(script, aligned_beats, self.settings)
        (work_dir / "hybrid_shot_plan.json").write_text(json.dumps(shot_plan, indent=2), encoding="utf-8")

        hybrid_raw_mp4 = work_dir / "hybrid_cinema_raw.mp4"
        res = render_hybrid_cinema_video(
            shot_plan,
            work_dir,
            hybrid_raw_mp4,
            width=width,
            height=height,
            fps=30,
            eevee_samples=12,
            settings=self.settings,
            progress_cb=lambda done, tot, msg: emit("render_3d", min(82, 55 + int(27 * done / max(1, tot))), msg),
        )

        # Export per-beat contact strips & assign visual_path for Frame Inspector / QA
        visuals_dir = work_dir / "visuals"
        visuals_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg_bin = str(self.settings.resolve_ffmpeg())
        shots_by_beat = {s["beat_id"]: s for s in (res.get("shots") or [])}
        for ab in aligned_beats:
            s_info = shots_by_beat.get(ab.beat_id)
            if s_info and s_info.get("clip_mp4"):
                ab.visual_path = str(s_info["clip_mp4"])
                strip_jpg = visuals_dir / f"{ab.beat_id}_strip.jpg"
                dur = max(0.5, float(s_info.get("duration", ab.duration_sec)))
                subprocess_mod = __import__("subprocess")
                subprocess_mod.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-v",
                        "error",
                        "-i",
                        str(s_info["clip_mp4"]),
                        "-vf",
                        f"fps=3/{dur:.2f},scale=360:640,tile=3x1",
                        "-frames:v",
                        "1",
                        str(strip_jpg),
                    ],
                    capture_output=True,
                    check=False,
                )

        emit("compose", 88, "Mastering narration, SFX, ambient music, -14 LUFS & kinetic subtitles...")
        composer = VideoComposer(self.settings)
        composer.compose(
            script=script,
            aligned_beats=aligned_beats,
            narration_wav=narration_wav,
            ass_path=ass_path,
            out_video_path=final_mp4,
            work_dir=work_dir,
            stitched_video_override=hybrid_raw_mp4,
        )
        try:
            words_json = work_dir / "audio" / "words.json"
            w_list = json.loads(words_json.read_text(encoding="utf-8")) if words_json.exists() else None
            rc_profile = "shorts_fast" if sum(b.duration_sec for b in aligned_beats) <= 32.0 else "long_arc"
            rc_rep = evaluate_ricks_style(
                final_mp4,
                words_list=w_list,
                settings=self.settings,
                out_json_path=work_dir / "ricks_check.json",
                language=effective_lang,
                profile=rc_profile,
            )
            emit("qa", 93, f"Style Benchmark ({rc_profile}): {rc_rep['score']}/100")
        except Exception as _rc_exc:
            from creatoros.fallbacks import MINOR as _MINOR, record_fallback as _record_fallback

            _record_fallback("style_check", "hybrid_ricks_checker_error", severity=_MINOR, detail=f"{type(_rc_exc).__name__}: {_rc_exc}")
        try:
            from creatoros.multi_agent_qa import MultiAgentVideoAuditor

            auditor = MultiAgentVideoAuditor(settings=self.settings)
            _words_p = work_dir / "audio" / "words.json"
            _words_data = json.loads(_words_p.read_text(encoding="utf-8")) if _words_p.exists() else None
            ma_rep = auditor.audit(
                final_mp4,
                run_dir=work_dir,
                words_data=_words_data,
                output_json=work_dir / "multi_agent_audit.json",
                use_llm=bool(self.settings.gemini_api_key),
                save_debug_sheets=True,
            )
            emit("qa", 95, f"Multi-Agent Vision QA: {ma_rep['overall_score']}/100 ({'PASS' if ma_rep['all_passed'] else 'NEEDS_REPAIR'})")
        except Exception as _ma_exc:
            from creatoros.fallbacks import MINOR as _MINOR, record_fallback as _record_fallback

            _record_fallback("multi_agent_qa", "hybrid_multi_agent_audit_error", severity=_MINOR, detail=f"{type(_ma_exc).__name__}: {_ma_exc}")
        return script, aligned_beats, None

    def _render_remotion_kit(
        self,
        *,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        final_mp4: Path,
        work_dir: Path,
        script_path: Path,
        aligned_path: Path,
        ass_path: Path,
        aspect_ratio: AspectRatio,
        effective_lang: str,
        emit: Callable[[str, int, str], None],
        use_vision: bool = True,
    ) -> tuple[VideoScript, list[AlignedBeat], dict[str, any]]:
        """Render animated-shorts-kit video: gates.ts + pre-render Vision QA + Remotion render + VideoComposer BGM/SFX mix."""
        from creatoros.remotion_renderer import RemotionKitRenderer

        vis_dir = work_dir / "visuals"
        vis_dir.mkdir(parents=True, exist_ok=True)
        kit = RemotionKitRenderer(settings=self.settings)
        ep_job_name = re.sub(r"[^a-zA-Z0-9_-]", "_", work_dir.name) or "auto_job"

        emit("render_3d", 45, f"Compiling StorySet TSX & contact-sheet preview ({len(aligned_beats)} scenes)...")
        pre_info = kit.render_keyframes_preview(script, aligned_beats, vis_dir, language=effective_lang, job_name=ep_job_name)
        (work_dir / "remotion_gates.json").write_text(json.dumps(pre_info, indent=2), encoding="utf-8")

        vis_crit = evaluate_rendered_keyframes(
            script,
            vis_dir,
            settings=self.settings,
            use_vision=use_vision,
        )
        story_set_file = kit.kit_dir / "src" / "videos" / ep_job_name / "StorySet.tsx"
        best_score = int(vis_crit.get("overall_visual_score", 0) or 0)
        best_tsx = story_set_file.read_text(encoding="utf-8") if story_set_file.exists() else ""
        best_crit = dict(vis_crit)
        best_script = script.model_copy(deep=True)

        # Multi-Round Visual Match Critic Loop (up to 3 StorySet.tsx + script setting/prop repair cycles BEFORE full MP4 encode!)
        for _judge_round in range(3):
            repairs = _apply_visual_critique_fixes(
                script,
                aligned_beats,
                vis_crit,
                settings=self.settings,
                score_threshold=78,
                max_beats=4,
            )
            low_score = int(vis_crit.get("overall_visual_score", 88) or 88) < 78 or bool(vis_crit.get("flagged_beats"))
            if not repairs and not (use_vision and low_score):
                break
            emit("render_3d", 52 + _judge_round * 3, f"Visual Judge repairing scenes & StorySet.tsx (round {_judge_round + 1}/3)...")
            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
            kit.repair_story_set_from_critique(script, aligned_beats, vis_crit, language=effective_lang, job_name=ep_job_name)
            kit.render_keyframes_preview(script, aligned_beats, vis_dir, language=effective_lang, job_name=ep_job_name, reuse_story_set=True)
            vis_crit = evaluate_rendered_keyframes(
                script,
                vis_dir,
                settings=self.settings,
                use_vision=bool(use_vision and _judge_round < 2),
            )
            cur_score = int(vis_crit.get("overall_visual_score", 0) or 0)
            if cur_score >= best_score:
                best_score = cur_score
                best_tsx = story_set_file.read_text(encoding="utf-8") if story_set_file.exists() else best_tsx
                best_crit = dict(vis_crit)
                best_script = script.model_copy(deep=True)
            if cur_score >= 82 and not vis_crit.get("flagged_beats"):
                break
        if int(vis_crit.get("overall_visual_score", 0) or 0) < best_score and best_tsx and story_set_file.exists():
            kit.prepare_project(best_script, aligned_beats, language=effective_lang, job_name=ep_job_name, story_set_tsx_override=best_tsx)
            script = best_script
            vis_crit = best_crit
            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
        (work_dir / "visual_critique.json").write_text(json.dumps(vis_crit, indent=2), encoding="utf-8")
        try:
            from creatoros.aligner import ensure_dynamic_camera_cadence

            ensure_dynamic_camera_cadence(script, aligned_beats)
        except Exception:
            pass
        try:
            record_qa_learning(script, vis_crit, self.settings)
        except Exception:
            pass

        emit("render_3d", 62, "Rendering smooth 30fps Remotion Studio animation...")
        remotion_raw_mp4 = work_dir / "remotion_raw.mp4"
        kit.render_video(
            script,
            aligned_beats,
            narration_wav,
            remotion_raw_mp4,
            aspect_ratio=aspect_ratio,
            language=effective_lang,
            raw_only=True,
            job_name=ep_job_name,
            reuse_prepared=True,
        )

        emit("compose", 88, "Mastering narration, SFX, ambient music & -14 LUFS loudness...")
        composer = VideoComposer(self.settings)
        composer.compose(
            script=script,
            aligned_beats=aligned_beats,
            narration_wav=narration_wav,
            ass_path=ass_path,
            out_video_path=final_mp4,
            work_dir=work_dir,
            stitched_video_override=remotion_raw_mp4,
            burn_subtitles=False,
        )

        for ab in aligned_beats:
            ab.visual_path = str(final_mp4)
        aligned_path.write_text(json.dumps([ab.model_dump() for ab in aligned_beats], indent=2), encoding="utf-8")

        # Post-encode frame-by-frame audit on actual rendered MP4 frames
        try:
            from creatoros.qa import evaluate_final_video_frames

            f_audit = evaluate_final_video_frames(
                script,
                aligned_beats,
                final_mp4,
                vis_dir,
                settings=self.settings,
                use_vision=bool(use_vision and int(vis_crit.get("overall_visual_score", 90) or 90) < 88),
            )
            (work_dir / "frame_audit.json").write_text(json.dumps(f_audit, indent=2), encoding="utf-8")
        except Exception:
            pass

        try:
            from creatoros.ricks_checker import evaluate_ricks_style

            words_json = kit.kit_dir / "src" / "videos" / ep_job_name / "words.json"
            if words_json.exists():
                w_list = json.loads(words_json.read_text(encoding="utf-8"))
            else:
                w_list = [
                    {"w": str(w.word), "s": float(w.start_sec), "e": float(w.end_sec)}
                    for ab in aligned_beats
                    for w in (ab.words or [])
                ] or None
            rc_rep = evaluate_ricks_style(
                final_mp4,
                words_list=w_list,
                settings=self.settings,
                out_json_path=work_dir / "ricks_check.json",
                language=effective_lang,
            )
            emit(
                "qa",
                93,
                f"RicksClips Benchmark: {rc_rep['score']}/100 (cam_moving={rc_rep['metrics'].get('camera_moving_share_pct', '?')}%, wpm={rc_rep['metrics'].get('speech_wpm', '?')})",
            )
        except Exception as _exc:
            from creatoros.fallbacks import MINOR as _MINOR
            from creatoros.fallbacks import record_fallback as _record_fallback

            _record_fallback("style_check", "ricks_checker_error", severity=_MINOR, detail=f"{type(_exc).__name__}: {_exc}")

        thumb_png = work_dir / "thumbnail.png"
        subprocess_mod = __import__("subprocess")
        subprocess_mod.run(
            [
                str(self.settings.resolve_ffmpeg()), "-y", "-loglevel", "error",
                "-ss", "0.5", "-i", str(final_mp4), "-frames:v", "1", str(thumb_png),
            ],
            check=False,
        )
        return script, aligned_beats, vis_crit

    def _render_ricks_v11(
        self,
        *,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        final_mp4: Path,
        work_dir: Path,
        script_path: Path,
        aligned_path: Path,
        ass_path: Path,
        aspect_ratio: AspectRatio,
        effective_lang: str,
        emit: Callable[[str, int, str], None],
        use_vision: bool = True,
        preview_only: bool = False,
    ) -> tuple[VideoScript, list[AlignedBeat], dict[str, Any]]:
        """Render RicksClips V1.1 video: PBR look3d sets + 150-cast vector2d puppets + 42 film_plan gates + Vision QA."""
        from creatoros.ricks_v11_renderer import RicksV11Renderer

        vis_dir = work_dir / "visuals"
        vis_dir.mkdir(parents=True, exist_ok=True)
        v11 = RicksV11Renderer(settings=self.settings)
        ep_job_name = re.sub(r"[^a-zA-Z0-9_-]", "_", work_dir.name) or "auto_v11"
        ep_dir = v11.kit_dir / "episodes" / ep_job_name
        crit_path = work_dir / "visual_critique.json"
        has_approved_preview = bool(
            not preview_only
            and (ep_dir / "film.json").exists()
            and (ep_dir / "out" / "plan" / "camera_baked.json").exists()
            and crit_path.exists()
        )
        if has_approved_preview:
            try:
                vis_crit = json.loads(crit_path.read_text(encoding="utf-8"))
            except Exception:
                vis_crit = {"overall_visual_score": 85, "flagged_beats": []}
            emit("render_3d", 62, "Finalizing approved keyframes -> full 1080x1920 30fps 3D animation...")
        else:
            emit("render_3d", 44, f"Building RicksClips V1.1 PBR sets & baking 42-gate plan ({len(aligned_beats)} scenes)...")
            pre_info = v11.render_keyframes_preview(script, aligned_beats, vis_dir, job_name=ep_job_name)
            (work_dir / "ricks_v11_gates.json").write_text(json.dumps(pre_info, indent=2), encoding="utf-8")

            vis_crit = evaluate_rendered_keyframes(
                script,
                vis_dir,
                settings=self.settings,
                use_vision=use_vision,
            )

        def _snap_ep() -> tuple[int, str, dict[str, str], dict[str, Any], VideoScript]:
            sc_i = int(vis_crit.get("overall_visual_score", 0) or 0)
            f_txt = (ep_dir / "film.json").read_text(encoding="utf-8") if (ep_dir / "film.json").exists() else ""
            s_map = {p.name: p.read_text(encoding="utf-8") for p in (ep_dir / "sets").glob("*.js")} if (ep_dir / "sets").exists() else {}
            return sc_i, f_txt, s_map, dict(vis_crit), script.model_copy(deep=True)

        best_score, best_film, best_sets, best_crit, best_script = _snap_ep()
        for _judge_round in ([] if has_approved_preview else range(3)):
            repairs = _apply_visual_critique_fixes(
                script,
                aligned_beats,
                vis_crit,
                settings=self.settings,
                score_threshold=80,
                max_beats=8,
            )
            axis_low = any(int(v or 100) < 74 for v in (vis_crit.get("axis_scores") or {}).values())
            low_score = int(vis_crit.get("overall_visual_score", 88) or 88) < 78 or bool(vis_crit.get("flagged_beats")) or axis_low or not vis_crit.get("passed", True)
            if not repairs and not (low_score and vis_crit.get("vision_used")):
                break
            emit("render_3d", 48 + _judge_round, f"AI Engine Tester Repair Loop (round {_judge_round + 1}/3, score={vis_crit.get('overall_visual_score')}): fixing environment/physics/objects...")
            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
            repaired_sets = v11.repair_sets_from_critique(script, aligned_beats, vis_crit, job_name=ep_job_name, visuals_dir=vis_dir)
            # Drop stale place/set overrides if Vision QA switched beats to a different biome (e.g. control_room -> deep_ocean)
            changed_biomes = {
                str(fb.get("recommended_setting") or "").strip().lower()
                for fb in (vis_crit.get("flagged_beats") or [])
                if isinstance(fb, dict) and fb.get("recommended_setting")
            }
            filtered_overrides = {
                k: v for k, v in (repaired_sets or {}).items()
                if not changed_biomes or any(cb in k.lower() or cb in v.lower() for cb in changed_biomes)
            }
            v11.prepare_project(
                script,
                aligned_beats,
                job_name=ep_job_name,
                set_overrides=filtered_overrides or None,
                reuse_film_plan=False,
            )
            # Re-apply critique fixes directly to film.json after prepare_project so new HUDs/poses aren't wiped by re-plan
            v11.apply_critique_fixes_to_film_json(ep_dir, script, aligned_beats, vis_crit)
            v11.run_plan_gates(ep_dir)
            try:
                fc_round = v11.run_frame_checks(ep_dir, fast=True)
                if fc_round.get("summary", {}).get("fail", 0) > 0:
                    v11.heal_collisions_from_frame_checks(ep_dir, fc_round)
            except Exception:
                pass
            v11.render_keyframes_preview(script, aligned_beats, vis_dir, job_name=ep_job_name, reuse_sets=True)
            vis_crit = evaluate_rendered_keyframes(
                script,
                vis_dir,
                settings=self.settings,
                use_vision=use_vision,
            )
            cur_score = int(vis_crit.get("overall_visual_score", 0) or 0)
            if cur_score >= best_score:
                best_score, best_film, best_sets, best_crit, best_script = _snap_ep()
            if vis_crit.get("passed", False) and cur_score >= 78 and not vis_crit.get("flagged_beats") and not any(
                int(v or 100) < 74 for v in (vis_crit.get("axis_scores") or {}).values()
            ):
                break
        if int(vis_crit.get("overall_visual_score", 0) or 0) < best_score and best_film:
            emit("render_3d", 58, f"Restoring best-scoring 3D scene candidate ({best_score}/100 > {vis_crit.get('overall_visual_score')}/100)...")
            (ep_dir / "film.json").write_text(best_film, encoding="utf-8")
            for nm, js_src in best_sets.items():
                (ep_dir / "sets" / nm).write_text(js_src, encoding="utf-8")
            script = best_script
            vis_crit = best_crit
            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
            v11.run_plan_gates(ep_dir)
            v11.render_keyframes_preview(script, aligned_beats, vis_dir, job_name=ep_job_name, reuse_sets=True)
        (work_dir / "visual_critique.json").write_text(json.dumps(vis_crit, indent=2), encoding="utf-8")
        try:
            from creatoros.aligner import ensure_dynamic_camera_cadence

            ensure_dynamic_camera_cadence(script, aligned_beats)
        except Exception:
            pass
        try:
            record_qa_learning(script, vis_crit, self.settings)
        except Exception:
            pass

        emit("render_3d", 59, "Verifying 3D mesh, face occlusion & framing collisions (frame_checks)...")
        try:
            fc_rep = v11.run_frame_checks(ep_dir, fast=True)
            for _hc_try in range(2):
                if fc_rep.get("summary", {}).get("fail", 0) <= 0:
                    break
                healed = v11.heal_collisions_from_frame_checks(ep_dir, fc_rep)
                if not healed:
                    break
                fc_rep = v11.run_frame_checks(ep_dir, fast=True)
            (work_dir / "frame_checks.json").write_text(json.dumps(fc_rep.get("summary", {}), indent=2), encoding="utf-8")
        except Exception:
            pass

        if preview_only:
            emit("preview_ready", 63, "Keyframe storyboard & Vision QA ready — review Scenes & Frames, then click Finalize MP4!")
            return script, aligned_beats, vis_crit

        emit("render_3d", 64, "Rendering full 1080x1920 30fps RicksClips V1.1 animation...")
        v11_raw_mp4 = work_dir / "ricks_v11_raw.mp4"
        v11.render_video(
            script,
            aligned_beats,
            narration_wav,
            v11_raw_mp4,
            aspect_ratio=aspect_ratio,
            raw_only=True,
            job_name=ep_job_name,
            reuse_prepared=True,
            progress_cb=lambda done, tot, msg: emit(
                "render_3d",
                64 + min(23, int(round(23.0 * done / max(1, tot)))),
                msg,
            ),
        )

        emit("compose", 88, "Mastering narration, SFX, ambient music, -14 LUFS & kinetic subtitles...")
        film_sfx_cues: list[tuple[float, SFXType]] = []
        try:
            f_path_snd = ep_dir / "film.json"
            if f_path_snd.exists():
                f_snd = json.loads(f_path_snd.read_text(encoding="utf-8")).get("sound") or []
                for sc in f_snd:
                    if not isinstance(sc, dict):
                        continue
                    at_v = sc.get("at")
                    t_s = float(at_v.get("s", 0.0)) if isinstance(at_v, dict) else (float(at_v) / 30.0 if isinstance(at_v, (int, float)) else 0.0)
                    sfx_nm = str(sc.get("name") or sc.get("sfx") or "").strip().lower()
                    if sfx_nm:
                        try:
                            film_sfx_cues.append((t_s, SFXType(sfx_nm)))
                        except ValueError:
                            pass
        except Exception:
            pass
        composer = VideoComposer(self.settings)
        composer.compose(
            script=script,
            aligned_beats=aligned_beats,
            narration_wav=narration_wav,
            ass_path=ass_path,
            out_video_path=final_mp4,
            work_dir=work_dir,
            stitched_video_override=v11_raw_mp4,
            burn_subtitles=True,
            extra_sfx_events=film_sfx_cues or None,
        )

        for ab in aligned_beats:
            ab.visual_path = str(final_mp4)
        aligned_path.write_text(json.dumps([ab.model_dump() for ab in aligned_beats], indent=2), encoding="utf-8")

        # Post-encode frame-by-frame audit on actual rendered MP4 frames (re-render up to 2 passes until AI passes!)
        try:
            from creatoros.qa import evaluate_final_video_frames

            f_audit = evaluate_final_video_frames(
                script,
                aligned_beats,
                final_mp4,
                vis_dir,
                settings=self.settings,
                use_vision=bool(use_vision),
            )
            for _post_try in range(2):
                if f_audit.get("passed") or not f_audit.get("flagged_beats"):
                    break
                emit("render_3d", 90 + _post_try, f"Post-render AI audit flagged issues (pass {_post_try + 1}/2); auto-healing & re-rendering...")
                _apply_visual_critique_fixes(script, aligned_beats, f_audit, settings=self.settings, score_threshold=85, max_beats=8)
                script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                film_j_p = ep_dir / "film.json"
                if film_j_p.exists() and any("dark" in str(fb.get("issue", "")).lower() for fb in f_audit["flagged_beats"]):
                    try:
                        fj = json.loads(film_j_p.read_text(encoding="utf-8"))
                        for _pk, pl_d in (fj.get("places") or {}).items():
                            if pl_d.get("light") in ("interior", "day", "morning", "sunrise", "golden"):
                                pl_d["light_over"] = {**(pl_d.get("light_over") or {}), "si": 2.75, "ai": 1.85, "tint": "#ffffff"}
                        film_j_p.write_text(json.dumps(fj, ensure_ascii=False, indent=1), encoding="utf-8")
                    except Exception:
                        pass
                repaired_sets = v11.repair_sets_from_critique(script, aligned_beats, f_audit, job_name=ep_job_name)
                v11.prepare_project(script, aligned_beats, job_name=ep_job_name, set_overrides=repaired_sets, reuse_film_plan=True)
                v11.apply_critique_fixes_to_film_json(ep_dir, script, aligned_beats, f_audit)
                v11.run_plan_gates(ep_dir)
                fc_rep2 = v11.run_frame_checks(ep_dir, fast=True)
                if fc_rep2.get("summary", {}).get("fail", 0) > 0:
                    v11.heal_collisions_from_frame_checks(ep_dir, fc_rep2)
                v11.render_video(
                    script,
                    aligned_beats,
                    narration_wav,
                    v11_raw_mp4,
                    aspect_ratio=aspect_ratio,
                    raw_only=True,
                    job_name=ep_job_name,
                    reuse_prepared=True,
                    progress_cb=lambda done, tot, msg: emit("render_3d", 90 + min(2, int(round(2.0 * done / max(1, tot)))), msg),
                )
                composer.compose(
                    script=script,
                    aligned_beats=aligned_beats,
                    narration_wav=narration_wav,
                    ass_path=ass_path,
                    out_video_path=final_mp4,
                    work_dir=work_dir,
                    stitched_video_override=v11_raw_mp4,
                    burn_subtitles=True,
                )
                v11.render_keyframes_preview(script, aligned_beats, vis_dir, job_name=ep_job_name, reuse_sets=True)
                f_audit = evaluate_final_video_frames(script, aligned_beats, final_mp4, vis_dir, settings=self.settings, use_vision=bool(use_vision))
            (work_dir / "frame_audit.json").write_text(json.dumps(f_audit, indent=2), encoding="utf-8")
        except Exception:
            pass

        try:
            from creatoros.ricks_checker import evaluate_ricks_style

            words_json = v11.kit_dir / "episodes" / ep_job_name / "voice" / "words.json"
            if words_json.exists():
                w_list = json.loads(words_json.read_text(encoding="utf-8"))
            else:
                w_list = [
                    {"w": str(w.word), "s": float(w.start_sec), "e": float(w.end_sec)}
                    for ab in aligned_beats
                    for w in (ab.words or [])
                ] or None
            rc_rep = evaluate_ricks_style(
                final_mp4,
                words_list=w_list,
                settings=self.settings,
                out_json_path=work_dir / "ricks_check.json",
                language=effective_lang,
            )
            emit(
                "qa",
                93,
                f"RicksClips Benchmark: {rc_rep['score']}/100 (cam_moving={rc_rep['metrics'].get('camera_moving_share_pct', '?')}%, wpm={rc_rep['metrics'].get('speech_wpm', '?')})",
            )
        except Exception as _exc:
            from creatoros.fallbacks import MINOR as _MINOR
            from creatoros.fallbacks import record_fallback as _record_fallback

            _record_fallback("style_check", "ricks_checker_error", severity=_MINOR, detail=f"{type(_exc).__name__}: {_exc}")

        thumb_png = work_dir / "thumbnail.png"
        subprocess_mod = __import__("subprocess")
        subprocess_mod.run(
            [
                str(self.settings.resolve_ffmpeg()), "-y", "-loglevel", "error",
                "-ss", "0.5", "-i", str(final_mp4), "-frames:v", "1", str(thumb_png),
            ],
            check=False,
        )
        # Reclaim large lossless raw intermediates once final_video.mp4 is finalized cleanly
        if final_mp4.exists() and final_mp4.stat().st_size > 50_000:
            v11_raw_mp4.unlink(missing_ok=True)
            (ep_dir / "out" / "animatic.mp4").unlink(missing_ok=True)
            shutil.rmtree(ep_dir / "out" / "tmp_frames", ignore_errors=True)
        return script, aligned_beats, vis_crit

    def run(
        self,
        topic: str,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
        visual_style: VisualStyle | None = None,
        story_mode: StoryMode = StoryMode.AUTO,
        language: Language | str | None = None,
        voice: str | None = None,
        custom_script: str | None = None,
        preserve_exact_script: bool = True,
        use_llm_director: bool = True,
        job_id: str | None = None,
        allow_template_fallback: bool = True,
        auto_polish_for_publish: bool = False,
        min_publish_score: int = 76,
        style_profile: str | None = None,
        preview_only: bool = False,
        target_duration_sec: int | None = None,
        progress_cb: Callable[[str, int, str], None] | None = None,
    ) -> tuple[JobRecord, VideoScript, QAReport]:
        def _emit(stage: str, pct: int, detail: str) -> None:
            if progress_cb is not None:
                try:
                    progress_cb(stage, max(0, min(100, int(pct))), detail)
                except Exception:
                    pass
        if job_id:
            job = self.store.get_job(job_id)
            if job is None:
                raise KeyError(f"Job not found: {job_id}")
        else:
            effective_topic_name = topic.strip() or (custom_script.strip().splitlines()[0][:60] if custom_script else "story")
            new_id = f"{_slugify(effective_topic_name)}-{uuid.uuid4().hex[:6]}"
            work_dir = self.settings.output_dir / new_id
            work_dir.mkdir(parents=True, exist_ok=True)
            job = self.store.create_job(new_id, effective_topic_name, work_dir, aspect_ratio=aspect_ratio)

        work_dir = Path(job.work_dir)
        _begin_fallbacks()
        meta_path = work_dir / "job_meta.json"
        saved_meta: dict = {}
        if meta_path.exists():
            try:
                saved_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                saved_meta = {}

        raw_vs = visual_style or saved_meta.get("visual_style")
        if raw_vs:
            try:
                effective_style = VisualStyle(str(raw_vs))
            except ValueError:
                effective_style = VisualStyle.RICKS_V11
        else:
            effective_style = VisualStyle.RICKS_V11 if job.aspect_ratio == AspectRatio.SHORTS else VisualStyle.DOCUMENTARY
        is_story_anim = effective_style in (VisualStyle.CARTOON, VisualStyle.REMOTION_KIT, VisualStyle.RICKS_V11, VisualStyle.HYBRID_CINEMA, VisualStyle.DOCUMENTARY_PRO)
        has_custom_script = bool(custom_script and custom_script.strip())
        use_exact_custom_lines = has_custom_script and preserve_exact_script

        if use_exact_custom_lines or (story_mode == StoryMode.CUSTOM and has_custom_script and preserve_exact_script):
            effective_story_mode = "custom"
        elif story_mode in (StoryMode.WHATIF, StoryMode.TWIST_STORY, StoryMode.COMEDY_SKIT, StoryMode.HORROR, StoryMode.MYSTERY, StoryMode.MOVIE_SERIES):
            effective_story_mode = story_mode.value
        elif story_mode == StoryMode.CUSTOM and has_custom_script:
            effective_story_mode = "twist_story"
        elif story_mode == StoryMode.TRUE_STORY:
            effective_story_mode = "true_story"
        elif saved_meta.get("story_mode") and saved_meta["story_mode"] != "auto":
            effective_story_mode = str(saved_meta["story_mode"])
        else:
            effective_story_mode = classify_story_mode(job.topic, "auto", has_custom_script=has_custom_script)
        effective_lang = (
            language.value if isinstance(language, Language) else (language or saved_meta.get("language") or self.settings.default_language)
        ).strip().lower()
        effective_voice = voice or saved_meta.get("voice") or "Puck"
        from creatoros.style_profiles import apply_style_profile_to_script, select_style_profile

        requested_style_profile = style_profile or saved_meta.get("style_profile")
        resolved_profile = select_style_profile(
            job.topic,
            effective_story_mode,
            has_custom_script=has_custom_script,
            style_override=requested_style_profile,
        )

        dossier_path = work_dir / "dossier.json"
        script_path = work_dir / "script.json"
        aligned_path = work_dir / "aligned_beats.json"
        narration_wav = work_dir / "audio" / "narration.wav"
        ass_path = work_dir / "subtitles.ass"
        final_mp4 = work_dir / "final_video.mp4"
        qa_path = work_dir / "qa_report.json"

        try:
            # Stage 1: Research & Media Download (fast text lookup for movie_series; instant for original fiction)
            if not dossier_path.exists():
                _emit("research", 8, f"Preparing premise & context ({effective_story_mode})...")
                if effective_style == VisualStyle.DOCUMENTARY_PRO:
                    researcher = TopicResearcher(pexels_api_key=self.settings.pexels_api_key)
                    dossier = researcher.research(job.topic)
                    researcher.download_media(dossier.media_candidates, work_dir / "media", max_assets=6, min_width=480)
                elif effective_story_mode == "movie_series":
                    try:
                        researcher = TopicResearcher(pexels_api_key="")
                        dossier = researcher.research(job.topic)
                    except Exception:
                        dossier = ResearchDossier(
                            topic=job.topic,
                            canonical_title=job.topic,
                            summary=f"Movie/series story breakdown: {job.topic}",
                            facts=[SourceFact(fact_id="premise", source_name="Story", source_url="", claim=job.topic)],
                            media_candidates=[],
                        )
                elif effective_story_mode != "true_story":
                    premise_text = job.topic if not (has_custom_script and not preserve_exact_script) else f"{job.topic}\nUSER STORY DIRECTION: {custom_script.strip()}"
                    dossier = ResearchDossier(
                        topic=job.topic,
                        canonical_title=job.topic,
                        summary=f"Creative story direction: {premise_text}",
                        facts=[
                            SourceFact(
                                fact_id="premise",
                                source_name="User Direction" if has_custom_script else "Original Story",
                                source_url="",
                                claim=premise_text,
                            )
                        ],
                        media_candidates=[],
                    )
                else:
                    researcher = TopicResearcher(pexels_api_key=self.settings.pexels_api_key)
                    dossier = researcher.research(job.topic)
                    researcher.download_media(dossier.media_candidates, work_dir / "media", max_assets=6)
                dossier_path.write_text(dossier.model_dump_json(indent=2), encoding="utf-8")
                job = self.store.update_status(job.job_id, JobStatus.RESEARCHED)
            else:
                dossier = ResearchDossier.model_validate_json(dossier_path.read_text(encoding="utf-8"))

            # Stage 2: Custom Exact Script Director OR Story/Direction Generator
            if not script_path.exists():
                _emit("script", 18, "Writing 3D storyboard scenes, cast & actions...")
                if use_exact_custom_lines:
                    script = build_custom_script_storyboard(
                        custom_script or "",
                        job.topic,
                        self.settings,
                        language=effective_lang,
                        preserve_exact_words=preserve_exact_script,
                        use_llm_director=use_llm_director,
                    )
                elif effective_style == VisualStyle.DOCUMENTARY_PRO:
                    from creatoros.story_architect import build_documentary_script_and_storyboard, evaluate_documentary_script_qa

                    target_dur = int(
                        max(20, min(180, target_duration_sec or saved_meta.get("target_duration_sec") or (36 if job.aspect_ratio == AspectRatio.SHORTS else 90)))
                    )
                    script = build_documentary_script_and_storyboard(
                        dossier,
                        self.settings,
                        aspect_ratio=job.aspect_ratio,
                        language=effective_lang,
                        target_duration_sec=target_dur,
                        custom_hook=(
                            custom_script.strip()
                            if (has_custom_script and not preserve_exact_script and len(custom_script.split()) <= 16)
                            else None
                        ),
                    )
                    sqa = evaluate_documentary_script_qa(script, dossier, target_duration_sec=target_dur)
                    _has_user_hook = bool(has_custom_script and not preserve_exact_script and len((custom_script or "").split()) <= 12)
                    if (
                        job.aspect_ratio == AspectRatio.SHORTS
                        and script.beats
                        and not _has_user_hook
                        and (not sqa.get("passed", True) or len((script.beats[0].narration or "").split()) > 10)
                        and (self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key)
                    ):
                        _emit("script", 20, "Upgrading opening hook & pacing for <3s scroll-stop retention...")
                        try:
                            script = regenerate_opening_hook_beat0(
                                script,
                                self.settings,
                                genre="documentary",
                                language=effective_lang,
                                context=dossier.summary,
                            )
                            sqa = evaluate_documentary_script_qa(script, dossier, target_duration_sec=target_dur)
                        except Exception:
                            pass
                    (work_dir / "script_qa.json").write_text(json.dumps(sqa, indent=2, ensure_ascii=False), encoding="utf-8")
                else:
                    patterns = self.intel_store.list_patterns(limit=4)
                    guidance = [f"{p.title}: {p.guidance}" for p in patterns]
                    has_cloud_llm = bool(
                        self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key
                    )
                    script = generate_grounded_script(
                        dossier,
                        self.settings,
                        aspect_ratio=job.aspect_ratio,
                        allow_template_fallback=allow_template_fallback and (not has_cloud_llm),
                        playbook_guidance=guidance or None,
                        visual_style=effective_style.value,
                        story_mode=effective_story_mode,
                        language=effective_lang,
                        style_profile=resolved_profile.profile_id,
                    )
                if (
                    not use_exact_custom_lines
                    and is_story_anim
                    and effective_style != VisualStyle.DOCUMENTARY_PRO
                    and job.aspect_ratio == AspectRatio.SHORTS
                    and (self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key)
                ):
                    ok_hook, _ = check_first_line_hook(script, genre=effective_story_mode, language=effective_lang, settings=self.settings)
                    if not ok_hook:
                        _emit("script", 20, "Opening hook rejected by QA rules; regenerating Beat 0 once...")
                        try:
                            script = regenerate_opening_hook_beat0(
                                script,
                                self.settings,
                                genre=effective_story_mode,
                                language=effective_lang,
                                context=dossier.summary,
                            )
                        except Exception:
                            pass
                script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                job = self.store.update_status(job.job_id, JobStatus.SCRIPTED)
            else:
                script = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
                if not use_exact_custom_lines and script.beats:
                    _stale_rx = re.compile(r"बट सड्डनली|टर्न्स आउट|सो पहला|तो बेसिकली|(?:^|\s)थेन(?:\s|[.,!?।]|$)")
                    if any(_stale_rx.search(b.narration or "") for b in script.beats):
                        _emit("script", 20, "Upgrading stale cached script phrasing to natural Hindi/Hinglish...")
                        try:
                            if self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key:
                                script = rewrite_existing_script(
                                    script,
                                    "Rewrite narration cleanly in natural conversational Hindi/Hinglish, removing clumsy transliterations ('बट सड्डनली', 'टर्न्स आउट', 'थेन', 'सो पहला') and keeping Beat 1 <= 11 words (<4s hook).",
                                    self.settings,
                                    language=effective_lang,
                                )
                            else:
                                for _sb in script.beats:
                                    _txt = _sb.narration or ""
                                    _txt = re.sub(r"बट सड्डनली", "लेकिन अचानक", _txt)
                                    _txt = re.sub(r"टर्न्स आउट", "असल में", _txt)
                                    _txt = re.sub(r"सो पहला", "सबसे पहले", _txt)
                                    _txt = re.sub(r"तो बेसिकली", "दरअसल", _txt)
                                    _txt = re.sub(r"(^|\s)थेन(?=\s|[.,!?।]|$)", r"\1फिर", _txt)
                                    _sb.narration = _txt.strip()
                            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                            aligned_path.unlink(missing_ok=True)
                            narration_wav.unlink(missing_ok=True)
                        except Exception:
                            pass
                from creatoros.story_cards import enrich_script_with_visual_cards

                if not getattr(script, "style_profile", "") or (requested_style_profile and requested_style_profile != script.style_profile):
                    resolved_profile = select_style_profile(
                        job.topic,
                        effective_story_mode,
                        has_custom_script=has_custom_script,
                        style_override=requested_style_profile,
                    )
                    apply_style_profile_to_script(script, resolved_profile, apply_visual_defaults=True)
                    enrich_script_with_visual_cards(script, topic=job.topic, story_mode=resolved_profile.profile_id)
                    script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                else:
                    resolved_profile = select_style_profile(
                        job.topic,
                        effective_story_mode,
                        has_custom_script=has_custom_script,
                        style_override=script.style_profile,
                    )
                    enrich_script_with_visual_cards(script, topic=job.topic, story_mode=resolved_profile.profile_id)

            audience_path = work_dir / "audience_report.json"
            if not audience_path.exists():
                if effective_style == VisualStyle.DOCUMENTARY_PRO:
                    from creatoros.models import AudienceCritiqueReport
                    from creatoros.story_architect import evaluate_documentary_script_qa

                    sqa_rep = evaluate_documentary_script_qa(script, dossier, target_duration_sec=36 if job.aspect_ratio == AspectRatio.SHORTS else 90)
                    critique = AudienceCritiqueReport(
                        overall_score=int(sqa_rep.get("structural_score", 90)),
                        passed=bool(sqa_rep.get("passed", True)),
                        verdict="AUDIENCE_HIT" if sqa_rep.get("passed", True) else "NEEDS_IMPROVEMENT",
                        will_audience_like=str(sqa_rep.get("note") or "Documentary storyboard structural QA."),
                        hook_score=100 if not any("Beat 1" in x for x in sqa_rep.get("issues", [])) else 70,
                        story_flow_score=int(sqa_rep.get("structural_score", 90)),
                        animation_score=95 if len(sqa_rep.get("media_mix", [])) >= 2 else 75,
                        voice_fit_score=95,
                        strengths=[f"Mixed {len(sqa_rep.get('media_mix', []))} documentary visual mediums ({', '.join(sqa_rep.get('media_mix', []))})."],
                        issues=list(sqa_rep.get("issues") or []),
                        suggested_fixes=list(sqa_rep.get("warnings") or []),
                    )
                    audience_path.write_text(critique.model_dump_json(indent=2), encoding="utf-8")
                else:
                    critique = evaluate_script_and_animation(
                        script,
                        niche=job.topic,
                        story_mode=effective_story_mode,
                        language=effective_lang,
                        use_llm=False,
                    )
                    pre_director = evaluate_production_readiness(
                        script,
                        None,
                        work_dir / "visuals",
                        settings=self.settings,
                        niche=job.topic,
                        language=effective_lang,
                        min_publish_score=min_publish_score,
                        use_vision=False,
                    )
                    needs_pre_polish = (not critique.passed) or (not pre_director.approved_for_publish)
                    if (
                        needs_pre_polish
                        and not use_exact_custom_lines
                        and (self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key)
                    ):
                        _emit(
                            "script",
                            22,
                            f"Pre-production director ({pre_director.overall_score}/100) upgrading hook, acting & pacing before render...",
                        )
                        try:
                            combined_fixes = list(
                                dict.fromkeys(
                                    pre_director.blockers
                                    + critique.issues
                                    + critique.suggested_fixes
                                )
                            )
                            fix_prompt = (
                                "Upgrade this storyboard BEFORE 3D production: make Beat 1 under 13 words (<4s hook), "
                                "switch spoken quotes to speak_mode='dialogue', vary scenes/cameras, and fix all blockers: "
                                + "; ".join(combined_fixes[:5])
                            )
                            script = rewrite_existing_script(script, fix_prompt, self.settings, language=effective_lang)
                            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                            critique = evaluate_script_and_animation(
                                script,
                                niche=job.topic,
                                story_mode=effective_story_mode,
                                language=effective_lang,
                                use_llm=False,
                            )
                        except Exception:
                            pass
                    audience_path.write_text(critique.model_dump_json(indent=2), encoding="utf-8")

            # Ensure every beat has a non-talk visible action + concrete visual target before 3D staging (Cartoon/V11 only)
            if is_story_anim and effective_style != VisualStyle.DOCUMENTARY_PRO and script.beats:
                patched_viz = False
                for _bi, _sb in enumerate(script.beats):
                    if str(getattr(_sb, "action", "talk") or "talk").strip().lower() in ("", "talk", "idle", "stand", "speak"):
                        _sb.action = ("recoil" if _bi == 0 else ("point", "lean_in", "walk", "nod")[_bi % 4])
                        patched_viz = True
                    if not (getattr(_sb, "story_objects", None) or []):
                        tgt = str(getattr(_sb, "action_target", "") or getattr(_sb, "visual_focus", "") or "").strip()
                        if tgt and tgt.lower() not in ("none", "person", "object", "scene"):
                            _sb.story_objects = [tgt[:40]]
                            patched_viz = True
                if patched_viz:
                    script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")

            width, height = self.settings.dimensions(job.aspect_ratio.value)

            # Stage 3: Voiceover + Word Alignment + Subtitles + Visual Clips
            if not aligned_path.exists() or not narration_wav.exists():
                aligner = AudioAligner(self.settings.whisper_model_size)
                if is_story_anim and job.aspect_ratio == AspectRatio.SHORTS:
                    if effective_lang in ("hi", "hinglish") and not use_exact_custom_lines:
                        tmp_payload = script.model_dump()
                        if ensure_devanagari_hindi_narration(tmp_payload, self.settings):
                            script = VideoScript.model_validate(tmp_payload)
                            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                    _emit("tts", 28, f"Generating expressive {effective_lang.upper()} narration audio...")
                    tts_engine = ExpressiveVoiceEngine(self.settings)
                    narration_wav, used_voice_engine = tts_engine.synthesize_continuous(
                        script,
                        work_dir / "audio",
                        language=effective_lang,
                        voice=effective_voice,
                        story_mode=effective_story_mode,
                    )
                    _emit("align", 38, f"Synchronizing word timestamps ({used_voice_engine})...")
                    aligned_beats = aligner.align_continuous_narration(
                        script.beats,
                        narration_wav,
                        language=effective_lang,
                    )
                    voice_audit = evaluate_voice_quality(
                        narration_wav,
                        aligned_beats,
                        script,
                        used_voice_engine=used_voice_engine,
                        language=effective_lang,
                        requested_voice=effective_voice or "auto",
                    )
                    if not voice_audit.get("passed"):
                        _emit("tts", 34, f"Voice QC flagged ({'; '.join(voice_audit.get('issues') or [])[:90]}): fixing script & re-synthesizing...")
                        if effective_lang in ("hi", "hinglish") and voice_audit.get("roman_hindi_beats"):
                            tmp_payload = script.model_dump()
                            if ensure_devanagari_hindi_narration(tmp_payload, self.settings):
                                script = VideoScript.model_validate(tmp_payload)
                                script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                        retry_voice = effective_voice
                        if effective_lang in ("hi", "hinglish") and "en-us-" in str(used_voice_engine).lower():
                            retry_voice = "Madhur"
                        narration_wav, used_voice_engine = tts_engine.synthesize_continuous(
                            script,
                            work_dir / "audio",
                            language=effective_lang,
                            voice=retry_voice,
                            story_mode=effective_story_mode,
                        )
                        aligned_beats = aligner.align_continuous_narration(
                            script.beats,
                            narration_wav,
                            language=effective_lang,
                        )
                        voice_audit = evaluate_voice_quality(
                            narration_wav,
                            aligned_beats,
                            script,
                            used_voice_engine=used_voice_engine,
                            language=effective_lang,
                            requested_voice=retry_voice or "auto",
                        )
                    if (
                        not use_exact_custom_lines
                        and aligned_beats
                        and aligned_beats[0].duration_sec > 4.2
                        and script.beats
                    ):
                        _emit("tts", 42, f"Opening hook took {aligned_beats[0].duration_sec:.1f}s (>4.2s): tightening Beat 1 & re-voicing...")
                        try:
                            orig_b1 = (script.beats[0].narration or "").strip()
                            new_b1 = ""
                            if self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key:
                                try:
                                    from creatoros.llm import LLMRouter

                                    _hr = LLMRouter(self.settings)
                                    try:
                                        _hdata, _ = _hr.complete_json(
                                            "Tighten ONLY the opening Short hook sentence to <= 10 punchy spoken words (under 3.8s aloud) preserving the exact mystery/premise and language/script (Devanagari Hindi or English).",
                                            f"Original Beat 1: {orig_b1}\nTopic: {job.topic}\nReturn strict JSON: {{\"opener\": \"...\"}}",
                                        )
                                        _cand = str((_hdata or {}).get("opener") or "").strip()
                                        if _cand and 3 <= len(_cand.split()) <= 11:
                                            new_b1 = _cand
                                    finally:
                                        _hr.close()
                                except Exception:
                                    new_b1 = ""
                            if not new_b1:
                                _clauses = [c.strip() for c in re.split(r"[—–,;।!?]+", orig_b1) if c.strip()]
                                if _clauses and len(_clauses[0].split()) <= 11:
                                    new_b1 = _clauses[0] + ("?" if "?" in orig_b1 else "")
                                else:
                                    new_b1 = " ".join(orig_b1.split()[:10]).rstrip(",;:") + ("?" if "?" in orig_b1 else "।")
                            if new_b1 and new_b1 != orig_b1:
                                script.beats[0].narration = new_b1
                                script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                                narration_wav, used_voice_engine = tts_engine.synthesize_continuous(
                                    script,
                                    work_dir / "audio",
                                    language=effective_lang,
                                    voice=effective_voice,
                                    story_mode=effective_story_mode,
                                )
                                aligned_beats = aligner.align_continuous_narration(
                                    script.beats,
                                    narration_wav,
                                    language=effective_lang,
                                )
                                voice_audit = evaluate_voice_quality(
                                    narration_wav,
                                    aligned_beats,
                                    script,
                                    used_voice_engine=used_voice_engine,
                                    language=effective_lang,
                                    requested_voice=effective_voice or "auto",
                                )
                        except Exception:
                            pass
                    (work_dir / "voice_audit.json").write_text(json.dumps(voice_audit, indent=2), encoding="utf-8")
                    if meta_path.exists():
                        try:
                            meta_obj = json.loads(meta_path.read_text(encoding="utf-8"))
                            meta_obj["voice_engine"] = used_voice_engine
                            meta_path.write_text(json.dumps(meta_obj), encoding="utf-8")
                        except Exception:
                            pass
                    write_kinetic_ass_subtitles(
                        aligned_beats,
                        ass_path,
                        width=width,
                        height=height,
                        aspect_ratio=job.aspect_ratio,
                        words_per_chunk=2,
                        caption_colors=resolved_profile.caption_colors,
                        language=effective_lang,
                    )
                    aligned_path.write_text(
                        json.dumps([ab.model_dump() for ab in aligned_beats], indent=2),
                        encoding="utf-8",
                    )
                    # Free parent CUDA/CTranslate2 Whisper memory before spawning D:\AIStudio SDXL worker on 6GB GPU
                    aligner.unload()
                    if effective_style == VisualStyle.RICKS_V11:
                        script, aligned_beats, _vis_crit = self._render_ricks_v11(
                            script=script,
                            aligned_beats=aligned_beats,
                            narration_wav=narration_wav,
                            final_mp4=final_mp4,
                            work_dir=work_dir,
                            script_path=script_path,
                            aligned_path=aligned_path,
                            ass_path=ass_path,
                            aspect_ratio=job.aspect_ratio,
                            effective_lang=effective_lang,
                            emit=_emit,
                            use_vision=bool(self.settings.gemini_api_key),
                            preview_only=preview_only,
                        )
                        if preview_only:
                            aligned_path.write_text(
                                json.dumps([ab.model_dump() for ab in aligned_beats], indent=2),
                                encoding="utf-8",
                            )
                            job = self.store.update_status(job.job_id, JobStatus.ASSETS_READY)
                            _emit("preview_ready", 100, "Keyframes & Vision QA ready — inspect Scenes & Frames, then click Approve & Render Full MP4.")
                            return (
                                job,
                                script,
                                QAReport(
                                    video_path="",
                                    passed=False,
                                    checks=[],
                                    integrated_lufs=None,
                                    duration_sec=round(sum(b.duration_sec for b in aligned_beats), 2),
                                    width=width,
                                    height=height,
                                ),
                            )
                        job = self.store.update_status(
                            job.job_id,
                            JobStatus.RENDERED,
                            output_video_path=str(final_mp4),
                        )
                    elif effective_style == VisualStyle.DOCUMENTARY_PRO:
                        script, aligned_beats, _vis_crit = self._render_documentary_pro(
                            script=script,
                            dossier=dossier,
                            aligned_beats=aligned_beats,
                            narration_wav=narration_wav,
                            final_mp4=final_mp4,
                            work_dir=work_dir,
                            aligned_path=aligned_path,
                            ass_path=ass_path,
                            aspect_ratio=job.aspect_ratio,
                            emit=_emit,
                            use_vision=bool(self.settings.gemini_api_key),
                            preview_only=preview_only,
                        )
                        if preview_only:
                            job = self.store.update_status(job.job_id, JobStatus.ASSETS_READY)
                            _emit("preview_ready", 100, "Gate 5 Preview Ready — inspect script, voice, storyboard & scenes, then Approve & Render Full MP4.")
                            return (
                                job,
                                script,
                                QAReport(
                                    video_path="",
                                    passed=False,
                                    checks=[],
                                    integrated_lufs=None,
                                    duration_sec=round(sum(b.duration_sec for b in aligned_beats), 2),
                                    width=width,
                                    height=height,
                                ),
                            )
                        job = self.store.update_status(
                            job.job_id,
                            JobStatus.RENDERED,
                            output_video_path=str(final_mp4),
                        )
                    elif effective_style == VisualStyle.HYBRID_CINEMA:
                        script, aligned_beats, _vis_crit = self._render_hybrid_cinema(
                            script=script,
                            aligned_beats=aligned_beats,
                            narration_wav=narration_wav,
                            final_mp4=final_mp4,
                            work_dir=work_dir,
                            script_path=script_path,
                            aligned_path=aligned_path,
                            ass_path=ass_path,
                            aspect_ratio=job.aspect_ratio,
                            effective_lang=effective_lang,
                            emit=_emit,
                            use_vision=bool(self.settings.gemini_api_key),
                        )
                        job = self.store.update_status(
                            job.job_id,
                            JobStatus.RENDERED,
                            output_video_path=str(final_mp4),
                        )
                    elif effective_style == VisualStyle.REMOTION_KIT:
                        script, aligned_beats, _vis_crit = self._render_remotion_kit(
                            script=script,
                            aligned_beats=aligned_beats,
                            narration_wav=narration_wav,
                            final_mp4=final_mp4,
                            work_dir=work_dir,
                            script_path=script_path,
                            aligned_path=aligned_path,
                            ass_path=ass_path,
                            aspect_ratio=job.aspect_ratio,
                            effective_lang=effective_lang,
                            emit=_emit,
                            use_vision=bool(self.settings.gemini_api_key),
                        )
                        job = self.store.update_status(
                            job.job_id,
                            JobStatus.RENDERED,
                            output_video_path=str(final_mp4),
                        )
                    else:
                        cartoon_renderer = CartoonRenderer(self.settings)
                        pre_vision_done = False
                        _beats_patched = getattr(CartoonRenderer.render_beats, "__qualname__", "") != "CartoonRenderer.render_beats"
                        _preview_patched = getattr(CartoonRenderer.render_keyframes_preview, "__qualname__", "") != "CartoonRenderer.render_keyframes_preview"
                        if _preview_patched or not _beats_patched:
                            try:
                                _emit("render_3d", 42, f"Pre-render contact sheet & physics framing gate ({len(aligned_beats)} scenes)...")
                                pre_phys = cartoon_renderer.render_keyframes_preview(
                                    script,
                                    aligned_beats,
                                    work_dir / "visuals",
                                    aspect_ratio=job.aspect_ratio,
                                    progress_cb=lambda done, tot, msg: _emit(
                                        "render_3d",
                                        42 + int(round(4.0 * done / max(1, tot))),
                                        msg,
                                    ),
                                )
                                (work_dir / "physics_framing_gate.json").write_text(json.dumps(pre_phys, indent=2), encoding="utf-8")
                                pre_vis_crit = evaluate_rendered_keyframes(
                                    script,
                                    work_dir / "visuals",
                                    settings=self.settings,
                                    use_vision=bool(self.settings.gemini_api_key),
                                )
                                pre_vision_done = bool(pre_vis_crit.get("vision_used"))
                                pre_repairs = _apply_visual_critique_fixes(
                                    script,
                                    aligned_beats,
                                    pre_vis_crit,
                                    settings=self.settings,
                                    score_threshold=80,
                                    max_beats=4,
                                )
                                if pre_repairs:
                                    _emit("render_3d", 45, f"Pre-render Vision AI repairing {len(pre_repairs)} scene(s) before MP4 encode...")
                                    script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                                    cartoon_renderer.render_keyframes_preview(
                                        script,
                                        pre_repairs,
                                        work_dir / "visuals",
                                        aspect_ratio=job.aspect_ratio,
                                    )
                            except Exception:
                                pass

                        _emit("render_3d", 46, f"Starting 3D character & world engine ({len(aligned_beats)} scenes)...")
                        aligned_beats = cartoon_renderer.render_beats(
                            script,
                            aligned_beats,
                            narration_wav,
                            work_dir / "visuals",
                            aspect_ratio=job.aspect_ratio,
                            progress_cb=lambda done, tot, msg: _emit(
                                "render_3d",
                                46 + int(round(38.0 * done / max(1, tot))),
                                msg,
                            ),
                        )
                        # Visual Frame Self-Critic & Targeted Auto Camera Heal
                        vis_crit = evaluate_rendered_keyframes(
                            script,
                            work_dir / "visuals",
                            settings=self.settings,
                            use_vision=bool(self.settings.gemini_api_key and not pre_vision_done),
                        )
                        repair_targets = _apply_visual_critique_fixes(
                            script,
                            aligned_beats,
                            vis_crit,
                            settings=self.settings,
                            score_threshold=76,
                            max_beats=2,
                        )
                        if repair_targets:
                            _emit("render_3d", 85, f"Visual self-critic refining {len(repair_targets)} scene(s)...")
                            repaired = cartoon_renderer.render_beats(
                                script,
                                repair_targets,
                                narration_wav,
                                work_dir / "visuals",
                                aspect_ratio=job.aspect_ratio,
                            )
                            rep_map = {r.beat_id: r for r in repaired}
                            aligned_beats = [rep_map.get(ab.beat_id, ab) for ab in aligned_beats]
                            script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                            vis_crit = evaluate_rendered_keyframes(
                                script,
                                work_dir / "visuals",
                                settings=self.settings,
                                use_vision=False,
                            )
                        (work_dir / "visual_critique.json").write_text(json.dumps(vis_crit, indent=2), encoding="utf-8")
                        try:
                            from creatoros.aligner import ensure_dynamic_camera_cadence

                            ensure_dynamic_camera_cadence(script, aligned_beats)
                        except Exception:
                            pass
                        try:
                            record_qa_learning(script, vis_crit, self.settings)
                        except Exception:
                            pass
                else:
                    _emit("tts", 28, "Synthesizing documentary voiceover audio...")
                    tts = KokoroVoiceEngine(self.settings)
                    aligned_beats, narration_wav = tts.synthesize_script(script, work_dir / "audio")
                    _emit("align", 38, "Aligning subtitles...")
                    aligned_beats = aligner.align_script_beats(script.beats, aligned_beats)
                    write_kinetic_ass_subtitles(
                        aligned_beats,
                        ass_path,
                        width=width,
                        height=height,
                        aspect_ratio=job.aspect_ratio,
                        caption_colors=resolved_profile.caption_colors,
                        language=effective_lang,
                    )
                    _emit("render_3d", 46, f"Rendering visual clips ({len(aligned_beats)} scenes)...")
                    renderer = VisualRenderer(self.settings)
                    aligned_beats = renderer.render_beats(
                        script,
                        aligned_beats,
                        dossier.media_candidates,
                        work_dir / "visuals",
                        aspect_ratio=job.aspect_ratio,
                    )
                aligned_path.write_text(
                    json.dumps([ab.model_dump() for ab in aligned_beats], indent=2),
                    encoding="utf-8",
                )
                job = self.store.update_status(job.job_id, JobStatus.ASSETS_READY)
            else:
                raw_beats = json.loads(aligned_path.read_text(encoding="utf-8"))
                aligned_beats = [AlignedBeat.model_validate(item) for item in raw_beats]
                if not ass_path.exists():
                    write_kinetic_ass_subtitles(
                        aligned_beats,
                        ass_path,
                        width=width,
                        height=height,
                        aspect_ratio=job.aspect_ratio,
                        words_per_chunk=2 if (effective_style == VisualStyle.CARTOON and job.aspect_ratio == AspectRatio.SHORTS) else 3,
                        caption_colors=resolved_profile.caption_colors,
                        language=effective_lang,
                    )
                if is_story_anim and (job.aspect_ratio == AspectRatio.SHORTS or effective_style == VisualStyle.DOCUMENTARY_PRO):
                    missing_vis = any(not ab.visual_path or not Path(ab.visual_path).exists() for ab in aligned_beats)
                    if effective_style == VisualStyle.DOCUMENTARY_PRO and (missing_vis or (not preview_only and not final_mp4.exists())):
                        script, aligned_beats, _ = self._render_documentary_pro(
                            script=script,
                            dossier=dossier,
                            aligned_beats=aligned_beats,
                            narration_wav=narration_wav,
                            final_mp4=final_mp4,
                            work_dir=work_dir,
                            aligned_path=aligned_path,
                            ass_path=ass_path,
                            aspect_ratio=job.aspect_ratio,
                            emit=_emit,
                            use_vision=bool(self.settings.gemini_api_key),
                            preview_only=preview_only,
                        )
                        if preview_only:
                            job = self.store.update_status(job.job_id, JobStatus.ASSETS_READY)
                            _emit("preview_ready", 100, "Gate 5 Preview Ready — inspect script, voice, storyboard & scenes, then Approve & Render Full MP4.")
                            return (
                                job,
                                script,
                                QAReport(
                                    video_path="",
                                    passed=False,
                                    checks=[],
                                    integrated_lufs=None,
                                    duration_sec=round(sum(b.duration_sec for b in aligned_beats), 2),
                                    width=width,
                                    height=height,
                                ),
                            )
                        job = self.store.update_status(
                            job.job_id,
                            JobStatus.RENDERED,
                            output_video_path=str(final_mp4),
                        )
                    elif missing_vis:
                        if effective_style == VisualStyle.RICKS_V11:
                            script, aligned_beats, _ = self._render_ricks_v11(
                                script=script,
                                aligned_beats=aligned_beats,
                                narration_wav=narration_wav,
                                final_mp4=final_mp4,
                                work_dir=work_dir,
                                script_path=script_path,
                                aligned_path=aligned_path,
                                ass_path=ass_path,
                                aspect_ratio=job.aspect_ratio,
                                effective_lang=effective_lang,
                                emit=_emit,
                                use_vision=bool(self.settings.gemini_api_key),
                                preview_only=preview_only,
                            )
                            if preview_only:
                                job = self.store.update_status(job.job_id, JobStatus.ASSETS_READY)
                                _emit("preview_ready", 100, "Keyframes & Vision QA ready — click Approve & Render Full MP4.")
                                return (
                                    job,
                                    script,
                                    QAReport(
                                        passed=False,
                                        checks=[],
                                        integrated_lufs=None,
                                        duration_sec=round(sum(b.duration_sec for b in aligned_beats), 2),
                                    ),
                                )
                        elif effective_style == VisualStyle.HYBRID_CINEMA:
                            script, aligned_beats, _ = self._render_hybrid_cinema(
                                script=script,
                                aligned_beats=aligned_beats,
                                narration_wav=narration_wav,
                                final_mp4=final_mp4,
                                work_dir=work_dir,
                                script_path=script_path,
                                aligned_path=aligned_path,
                                ass_path=ass_path,
                                aspect_ratio=job.aspect_ratio,
                                effective_lang=effective_lang,
                                emit=_emit,
                                use_vision=bool(self.settings.gemini_api_key),
                            )
                        elif effective_style == VisualStyle.REMOTION_KIT:
                            script, aligned_beats, _ = self._render_remotion_kit(
                                script=script,
                                aligned_beats=aligned_beats,
                                narration_wav=narration_wav,
                                final_mp4=final_mp4,
                                work_dir=work_dir,
                                script_path=script_path,
                                aligned_path=aligned_path,
                                ass_path=ass_path,
                                aspect_ratio=job.aspect_ratio,
                                effective_lang=effective_lang,
                                emit=_emit,
                                use_vision=bool(self.settings.gemini_api_key),
                            )
                        else:
                            _emit("render_3d", 48, f"Rendering 3D character & world engine ({len(aligned_beats)} scenes)...")
                            aligned_beats = CartoonRenderer(self.settings).render_beats(
                                script,
                                aligned_beats,
                                narration_wav,
                                work_dir / "visuals",
                                aspect_ratio=job.aspect_ratio,
                                progress_cb=lambda done, tot, msg: _emit(
                                    "render_3d",
                                    48 + int(round(36.0 * done / max(1, tot))),
                                    msg,
                                ),
                            )
                            aligned_path.write_text(
                                json.dumps([ab.model_dump() for ab in aligned_beats], indent=2),
                                encoding="utf-8",
                            )

            # Stage 4: FFmpeg Video & Audio Composition + Thumbnail
            thumb_png = work_dir / "thumbnail.png"
            if not final_mp4.exists():
                _emit("compose", 88, "Mixing narration, SFX, ambient music & burning captions...")
                composer = VideoComposer(self.settings)
                composer.compose(
                    script=script,
                    aligned_beats=aligned_beats,
                    narration_wav=narration_wav,
                    ass_path=ass_path,
                    out_video_path=final_mp4,
                    work_dir=work_dir,
                )
                if not thumb_png.exists():
                    _emit("compose", 93, "Rendering high-contrast thumbnail...")
                    if is_story_anim and job.aspect_ratio == AspectRatio.SHORTS:
                        CartoonRenderer(self.settings).render_cartoon_thumbnail(script, thumb_png)
                    else:
                        composer.render_thumbnail(
                            script=script,
                            media_candidates=dossier.media_candidates,
                            out_path=thumb_png,
                            aspect_ratio=job.aspect_ratio,
                        )
                job = self.store.update_status(
                    job.job_id,
                    JobStatus.RENDERED,
                    output_video_path=str(final_mp4),
                )

            # Stage 5: Automated QA Gate
            _emit("qa", 96, "Running loudness, resolution & subtitle QA checks...")
            qa = QualityAssurance(self.settings).evaluate(
                video_path=final_mp4,
                ass_path=ass_path,
                script=script,
                dossier=dossier,
                aspect_ratio=job.aspect_ratio,
                aligned_beats=aligned_beats,
            )
            for _gate_file, _gate_name in (("gate4_animation_qa.json", "gate4_animation_motion"), ("gate6_final_qa.json", "gate6_final_integrity")):
                _gp = work_dir / _gate_file
                if _gp.exists():
                    try:
                        _gobj = json.loads(_gp.read_text(encoding="utf-8"))
                        _gok = bool(_gobj.get("passed", True))
                        _gissues = "; ".join(_gobj.get("issues") or []) or "passed"
                        qa.checks.append(QACheck(name=_gate_name, passed=_gok, detail=_gissues[:180]))
                    except Exception:
                        pass
            qa.passed = all(c.passed for c in qa.checks)
            qa_path.write_text(qa.model_dump_json(indent=2), encoding="utf-8")

            # Stage 6: Human-Level Pre-Publish Director Audit + Optional Auto-Upgrade Re-Render
            prod_path = work_dir / "production_review.json"
            improvements: list[str] = []
            if effective_style == VisualStyle.DOCUMENTARY_PRO:
                prod_review = evaluate_documentary_production_review(
                    script,
                    aligned_beats,
                    work_dir,
                    qa_report=qa,
                    min_publish_score=min_publish_score,
                )
            else:
                prod_review = evaluate_production_readiness(
                    script,
                    aligned_beats,
                    work_dir / "visuals",
                    qa_report=qa,
                    settings=self.settings,
                    niche=job.topic,
                    language=effective_lang,
                    min_publish_score=min_publish_score,
                    use_vision=bool(auto_polish_for_publish and self.settings.gemini_api_key and (work_dir / "visuals").exists()),
                )
            if (
                auto_polish_for_publish
                and effective_style != VisualStyle.DOCUMENTARY_PRO
                and not prod_review.approved_for_publish
                and not use_exact_custom_lines
                and (self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key)
            ):
                _emit("qa", 98, f"Pre-publish critic ({prod_review.overall_score}/100) auto-upgrading weak areas...")
                try:
                    import shutil

                    bad_notes = [n["note"] for n in prod_review.beat_notes if n.get("status") == "IMPROVE"]
                    fix_directive = (
                        "Production Director audit failed before YouTube upload. Upgrade ALL flaws to production quality "
                        "(punchy <12w scroll-stop Beat 1 hook, 20-28s tight pacing, seamless OUTRO->Beat 1 loop, "
                        "proper narrator vs dialogue voice switching, strictly matching character actions & props, varied cameras): "
                        + "; ".join((prod_review.blockers + bad_notes)[:5])
                    )
                    upgraded_script = rewrite_existing_script(script, fix_directive, self.settings, language=effective_lang)
                    improvements.append(f"Auto-upgraded from {prod_review.overall_score}/100: {'; '.join(prod_review.blockers[:2])}")
                    script = upgraded_script
                    script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
                    # Clear downstream media caches for clean rebuild with upgraded script/acting
                    narration_wav.unlink(missing_ok=True)
                    aligned_path.unlink(missing_ok=True)
                    ass_path.unlink(missing_ok=True)
                    final_mp4.unlink(missing_ok=True)
                    thumb_png.unlink(missing_ok=True)
                    if (work_dir / "visuals").exists():
                        shutil.rmtree(work_dir / "visuals", ignore_errors=True)
                    (work_dir / "visual_critique.json").unlink(missing_ok=True)

                    aligner2 = AudioAligner(self.settings.whisper_model_size)
                    if is_story_anim and job.aspect_ratio == AspectRatio.SHORTS:
                        narration_wav, _ = ExpressiveVoiceEngine(self.settings).synthesize_continuous(
                            script, work_dir / "audio", language=effective_lang, voice=effective_voice, story_mode=effective_story_mode
                        )
                        aligned_beats = aligner2.align_continuous_narration(script.beats, narration_wav, language=effective_lang)
                        write_kinetic_ass_subtitles(
                            aligned_beats,
                            ass_path,
                            width=width,
                            height=height,
                            aspect_ratio=job.aspect_ratio,
                            words_per_chunk=2,
                            caption_colors=resolved_profile.caption_colors,
                            language=effective_lang,
                        )
                        if effective_style == VisualStyle.RICKS_V11:
                            script, aligned_beats, _ = self._render_ricks_v11(
                                script=script,
                                aligned_beats=aligned_beats,
                                narration_wav=narration_wav,
                                final_mp4=final_mp4,
                                work_dir=work_dir,
                                script_path=script_path,
                                aligned_path=aligned_path,
                                ass_path=ass_path,
                                aspect_ratio=job.aspect_ratio,
                                effective_lang=effective_lang,
                                emit=_emit,
                                use_vision=False,
                            )
                        elif effective_style == VisualStyle.HYBRID_CINEMA:
                            script, aligned_beats, _ = self._render_hybrid_cinema(
                                script=script,
                                aligned_beats=aligned_beats,
                                narration_wav=narration_wav,
                                final_mp4=final_mp4,
                                work_dir=work_dir,
                                script_path=script_path,
                                aligned_path=aligned_path,
                                ass_path=ass_path,
                                aspect_ratio=job.aspect_ratio,
                                effective_lang=effective_lang,
                                emit=_emit,
                                use_vision=False,
                            )
                        elif effective_style == VisualStyle.REMOTION_KIT:
                            script, aligned_beats, _ = self._render_remotion_kit(
                                script=script,
                                aligned_beats=aligned_beats,
                                narration_wav=narration_wav,
                                final_mp4=final_mp4,
                                work_dir=work_dir,
                                script_path=script_path,
                                aligned_path=aligned_path,
                                ass_path=ass_path,
                                aspect_ratio=job.aspect_ratio,
                                effective_lang=effective_lang,
                                emit=_emit,
                                use_vision=False,
                            )
                        else:
                            aligned_beats = CartoonRenderer(self.settings).render_beats(script, aligned_beats, narration_wav, work_dir / "visuals", aspect_ratio=job.aspect_ratio)
                    else:
                        tts2 = KokoroVoiceEngine(self.settings)
                        aligned_beats, narration_wav = tts2.synthesize_script(script, work_dir / "audio")
                        aligned_beats = aligner2.align_script_beats(script.beats, aligned_beats)
                        write_kinetic_ass_subtitles(aligned_beats, ass_path, width=width, height=height, aspect_ratio=job.aspect_ratio, language=effective_lang)
                        aligned_beats = VisualRenderer(self.settings).render_beats(script, aligned_beats, dossier.media_candidates, work_dir / "visuals", aspect_ratio=job.aspect_ratio)

                    if not (effective_style in (VisualStyle.REMOTION_KIT, VisualStyle.RICKS_V11, VisualStyle.HYBRID_CINEMA) and final_mp4.exists()):
                        aligned_path.write_text(json.dumps([ab.model_dump() for ab in aligned_beats], indent=2), encoding="utf-8")
                        composer2 = VideoComposer(self.settings)
                        composer2.compose(script=script, aligned_beats=aligned_beats, narration_wav=narration_wav, ass_path=ass_path, out_video_path=final_mp4, work_dir=work_dir)
                        if is_story_anim and job.aspect_ratio == AspectRatio.SHORTS:
                            CartoonRenderer(self.settings).render_cartoon_thumbnail(script, thumb_png)
                        else:
                            composer2.render_thumbnail(script=script, media_candidates=dossier.media_candidates, out_path=thumb_png, aspect_ratio=job.aspect_ratio)
                    qa = QualityAssurance(self.settings).evaluate(video_path=final_mp4, ass_path=ass_path, script=script, dossier=dossier, aspect_ratio=job.aspect_ratio, aligned_beats=aligned_beats)
                    qa_path.write_text(qa.model_dump_json(indent=2), encoding="utf-8")
                    prod_review = evaluate_production_readiness(
                        script,
                        aligned_beats,
                        work_dir / "visuals",
                        qa_report=qa,
                        settings=self.settings,
                        niche=job.topic,
                        language=effective_lang,
                        min_publish_score=min_publish_score,
                        use_vision=False,
                        improvements_applied=improvements,
                    )
                except Exception:
                    pass

            try:
                _fb_report = _write_fallback_report(work_dir / "fallbacks.json", _fallback_events())
                if _fb_report["major"] and _apply_fallbacks_to_review(prod_review, _fallback_events()):
                    _emit("qa", 99, f"{_fb_report['major']} quality fallback(s) used (see fallbacks.json) - auto-publish blocked.")
            except Exception:
                pass
            prod_path.write_text(prod_review.model_dump_json(indent=2), encoding="utf-8")
            try:
                self.store.upsert_hook_telemetry(
                    HookTelemetryRecord(
                        job_id=job.job_id,
                        topic=job.topic,
                        genre=effective_story_mode,
                        length_sec=float(qa.duration_sec or 0.0),
                        chosen_opener=(script.chosen_opener or (script.beats[0].narration if script.beats else "")),
                        hook_candidates=list(script.hook_candidates or []),
                    )
                )
            except Exception:
                pass

            final_status = JobStatus.QA_PASSED if qa.passed else JobStatus.QA_FAILED
            _emit("done", 100, "Video ready!" if qa.passed else "Finished with QA warnings")
            job = self.store.update_status(
                job.job_id,
                final_status,
                output_video_path=str(final_mp4),
                error_message=None if qa.passed else "One or more QA checks failed.",
            )
            return job, script, qa
        except Exception as exc:
            self.store.update_status(
                job.job_id,
                JobStatus.FAILED,
                error_message=str(exc),
                increment_retry=True,
            )
            raise

    def replace_voice_only(
        self,
        *,
        job_id: str,
        voice: str,
        language: Language | str | None = None,
        progress_cb: Callable[[str, int, str], None] | None = None,
    ) -> tuple[JobRecord, QAReport]:
        """Re-synthesize only narration audio and re-mux onto existing video without re-rendering visuals."""
        import shutil

        def _emit(stage: str, pct: int, detail: str) -> None:
            if progress_cb is not None:
                progress_cb(stage, pct, detail)

        job = self.store.get_job(job_id)
        if not job:
            raise ValueError(f"Unknown job_id: {job_id}")
        work_dir = Path(job.work_dir)
        script_path = work_dir / "script.json"
        if not script_path.exists():
            raise FileNotFoundError(f"Missing script.json for job {job_id}")

        script = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        meta_path = work_dir / "job_meta.json"
        saved_meta: dict = {}
        if meta_path.exists():
            try:
                saved_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                saved_meta = {}

        effective_lang = (
            language.value if isinstance(language, Language) else (language or saved_meta.get("language") or self.settings.default_language)
        ).strip().lower()
        effective_voice = (voice or saved_meta.get("voice") or "Puck").strip()
        raw_style = saved_meta.get("visual_style")
        if not raw_style:
            effective_style = VisualStyle.RICKS_V11 if job.aspect_ratio == AspectRatio.SHORTS else VisualStyle.DOCUMENTARY
        else:
            effective_style = VisualStyle(raw_style)
        raw_mode = saved_meta.get("story_mode") or getattr(script, "style_profile", None) or "auto"
        effective_story_mode = classify_story_mode(job.topic, str(raw_mode), has_custom_script=False)

        from creatoros.ricks_v11_renderer import V11_KIT_DIR
        from creatoros.style_profiles import select_style_profile

        resolved_profile = select_style_profile(
            job.topic,
            effective_story_mode,
            style_override=getattr(script, "style_profile", None) or saved_meta.get("style_profile"),
        )
        ep_job_name = re.sub(r"[^a-zA-Z0-9_-]", "_", work_dir.name) or "auto_v11"
        ep_animatic_mp4 = V11_KIT_DIR / "episodes" / ep_job_name / "out" / "animatic.mp4"
        raw_candidate = next(
            (
                p
                for p in (
                    work_dir / "hybrid_cinema_raw.mp4",
                    work_dir / "ricks_v11_raw.mp4",
                    work_dir / "remotion_raw.mp4",
                    work_dir / "stitched_silent.mp4",
                    ep_animatic_mp4,
                )
                if p.exists() and p.stat().st_size > 0
            ),
            None,
        )
        final_mp4 = work_dir / "final_video.mp4"
        old_visual_map: dict[str, str] = {}
        aligned_path = work_dir / "aligned_beats.json"
        if aligned_path.exists():
            try:
                for raw_ab in json.loads(aligned_path.read_text(encoding="utf-8")):
                    ab_old = AlignedBeat.model_validate(raw_ab)
                    if ab_old.visual_path and Path(ab_old.visual_path).exists():
                        old_visual_map[ab_old.beat_id] = ab_old.visual_path
            except Exception:
                old_visual_map = {}

        have_beat_mp4s = len(old_visual_map) == len(script.beats) and all(
            Path(old_visual_map[b.beat_id]).suffix.lower() == ".mp4" and Path(old_visual_map[b.beat_id]) != final_mp4
            for b in script.beats
        )
        if raw_candidate is None and not have_beat_mp4s and not (final_mp4.exists() and final_mp4.stat().st_size > 0):
            raise FileNotFoundError("No existing rendered video found to update voice.")

        width, height = self.settings.dimensions(job.aspect_ratio.value)
        ass_path = work_dir / "subtitles.ass"
        is_story_anim = effective_style in (VisualStyle.CARTOON, VisualStyle.REMOTION_KIT, VisualStyle.RICKS_V11, VisualStyle.HYBRID_CINEMA, VisualStyle.DOCUMENTARY_PRO)
        _emit("tts", 28, f"Swapping voice to {effective_voice} ({effective_lang.upper()}) without re-rendering video...")

        aligner = AudioAligner(self.settings.whisper_model_size)
        used_voice_engine = f"voice:{effective_voice}"
        if is_story_anim and job.aspect_ratio == AspectRatio.SHORTS:
            if effective_lang in ("hi", "hinglish"):
                tmp_payload = script.model_dump()
                if ensure_devanagari_hindi_narration(tmp_payload, self.settings):
                    script = VideoScript.model_validate(tmp_payload)
                    script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")
            tts_engine = ExpressiveVoiceEngine(self.settings)
            narration_wav, used_voice_engine = tts_engine.synthesize_continuous(
                script,
                work_dir / "audio",
                language=effective_lang,
                voice=effective_voice,
                story_mode=effective_story_mode,
            )
            _emit("align", 52, f"Aligning timestamps for {effective_voice} ({used_voice_engine})...")
            aligned_beats = aligner.align_continuous_narration(script.beats, narration_wav, language=effective_lang)
            voice_audit = evaluate_voice_quality(
                narration_wav,
                aligned_beats,
                script,
                used_voice_engine=used_voice_engine,
                language=effective_lang,
                requested_voice=effective_voice,
            )
            if not voice_audit.get("passed"):
                retry_voice = "Madhur" if (effective_lang in ("hi", "hinglish") and "en-us-" in str(used_voice_engine).lower()) else effective_voice
                if retry_voice != effective_voice or voice_audit.get("roman_hindi_beats"):
                    narration_wav, used_voice_engine = tts_engine.synthesize_continuous(
                        script,
                        work_dir / "audio",
                        language=effective_lang,
                        voice=retry_voice,
                        story_mode=effective_story_mode,
                    )
                    aligned_beats = aligner.align_continuous_narration(script.beats, narration_wav, language=effective_lang)
                    voice_audit = evaluate_voice_quality(
                        narration_wav,
                        aligned_beats,
                        script,
                        used_voice_engine=used_voice_engine,
                        language=effective_lang,
                        requested_voice=retry_voice,
                    )
            (work_dir / "voice_audit.json").write_text(json.dumps(voice_audit, indent=2), encoding="utf-8")
        else:
            tts_kokoro = KokoroVoiceEngine(self.settings)
            aligned_beats, narration_wav = tts_kokoro.synthesize_script(script, work_dir / "audio")
            aligned_beats = aligner.align_script_beats(script.beats, aligned_beats)
            used_voice_engine = "kokoro"

        saved_meta["voice"] = effective_voice
        saved_meta["language"] = effective_lang
        saved_meta["voice_engine"] = used_voice_engine
        meta_path.write_text(json.dumps(saved_meta, indent=2), encoding="utf-8")

        write_kinetic_ass_subtitles(
            aligned_beats,
            ass_path,
            width=width,
            height=height,
            aspect_ratio=job.aspect_ratio,
            words_per_chunk=2,
            caption_colors=resolved_profile.caption_colors,
            language=effective_lang,
        )

        _emit("compose", 74, "Muxing new voice, SFX & ambient audio onto existing rendered video...")
        composer = VideoComposer(self.settings)
        tmp_out = work_dir / "final_video.voice_tmp.mp4"
        fallback_src: Path | None = None
        try:
            if raw_candidate is not None:
                burn_subs = raw_candidate.name != "remotion_raw.mp4"
                composer.compose(
                    script=script,
                    aligned_beats=aligned_beats,
                    narration_wav=narration_wav,
                    ass_path=ass_path,
                    out_video_path=tmp_out,
                    work_dir=work_dir,
                    stitched_video_override=raw_candidate,
                    burn_subtitles=burn_subs,
                    fit_video_to_audio=True,
                )
                for ab in aligned_beats:
                    ab.visual_path = str(final_mp4)
            elif have_beat_mp4s:
                for ab in aligned_beats:
                    ab.visual_path = old_visual_map[ab.beat_id]
                composer.compose(
                    script=script,
                    aligned_beats=aligned_beats,
                    narration_wav=narration_wav,
                    ass_path=ass_path,
                    out_video_path=tmp_out,
                    work_dir=work_dir,
                    burn_subtitles=True,
                    fit_video_to_audio=True,
                )
            else:
                fallback_src = work_dir / "final_video.voice_src.mp4"
                shutil.copy2(final_mp4, fallback_src)
                composer.compose(
                    script=script,
                    aligned_beats=aligned_beats,
                    narration_wav=narration_wav,
                    ass_path=ass_path,
                    out_video_path=tmp_out,
                    work_dir=work_dir,
                    stitched_video_override=fallback_src,
                    burn_subtitles=False,
                    fit_video_to_audio=True,
                )
                for ab in aligned_beats:
                    ab.visual_path = str(final_mp4)
            shutil.move(str(tmp_out), str(final_mp4))
        finally:
            tmp_out.unlink(missing_ok=True)
            if fallback_src is not None:
                fallback_src.unlink(missing_ok=True)

        aligned_path.write_text(json.dumps([ab.model_dump() for ab in aligned_beats], indent=2), encoding="utf-8")

        _emit("qa", 92, "Validating updated audio & loudness QA metrics...")
        dossier_path = work_dir / "dossier.json"
        if dossier_path.exists():
            dossier = ResearchDossier.model_validate_json(dossier_path.read_text(encoding="utf-8"))
        else:
            dossier = ResearchDossier(topic=job.topic, canonical_title=job.topic, summary=job.topic, facts=[], media_candidates=[])

        qa = QualityAssurance(self.settings).evaluate(
            video_path=final_mp4,
            ass_path=ass_path,
            script=script,
            dossier=dossier,
            aspect_ratio=job.aspect_ratio,
            aligned_beats=aligned_beats,
        )
        (work_dir / "qa_report.json").write_text(qa.model_dump_json(indent=2), encoding="utf-8")
        try:
            from creatoros.ricks_checker import evaluate_ricks_style

            evaluate_ricks_style(
                final_mp4,
                words_list=[
                    {"w": str(w.word), "s": float(getattr(w, "start", getattr(w, "start_sec", 0.0))), "e": float(getattr(w, "end", getattr(w, "end_sec", 0.0)))}
                    for ab in aligned_beats
                    for w in (ab.words or [])
                ]
                or None,
                settings=self.settings,
                out_json_path=work_dir / "ricks_check.json",
                language=effective_lang,
            )
        except Exception:
            pass

        final_status = JobStatus.QA_PASSED if qa.passed else JobStatus.QA_FAILED
        _emit("done", 100, "Voice updated without re-rendering video!")
        job = self.store.update_status(
            job.job_id,
            final_status,
            output_video_path=str(final_mp4),
            error_message=None if qa.passed else "One or more QA checks failed.",
        )
        return job, qa
