"""Phase 3: Shared Documentary Style Bible, Intelligent VisualRouter & Gate 3 Vision Asset QA."""
from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageStat

from creatoros import blender_bridge, blender_doc_scenes
from creatoros.config import Settings
from creatoros.fallbacks import MAJOR, MINOR, record_fallback
from creatoros.local_gpu_image import generate_ai_scenes_and_depths, is_local_gpu_worker_ready
from creatoros.models import AspectRatio, ResearchDossier, StoryboardBeat, VideoScript


@dataclass(frozen=True)
class StyleBible:
    """Cohesive Documentary Visual Identity shared across AI stills, 2D motion graphics, and overlays."""

    name: str
    bg_hex: str
    surface_hex: str
    text_hex: str
    muted_hex: str
    accent_hex: str
    secondary_hex: str
    warn_hex: str
    font_display: str
    font_mono: str
    grain_opacity: float
    glow_blur_px: int
    sdxl_style_suffix: str
    sdxl_negative_suffix: str
    default_particles: str = "dust"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


STYLE_BIBLES: dict[str, StyleBible] = {
    "dark_cosmos_slate": StyleBible(
        name="dark_cosmos_slate",
        bg_hex="#060A14",
        surface_hex="#0F172A",
        text_hex="#F8FAFC",
        muted_hex="#94A3B8",
        accent_hex="#38BDF8",
        secondary_hex="#FBBF24",
        warn_hex="#F59E0B",
        font_display="Space Grotesk",
        font_mono="JetBrains Mono",
        grain_opacity=0.06,
        glow_blur_px=18,
        sdxl_style_suffix=(
            "cinematic documentary visual, deep cosmic slate shadows, glowing cyan and warm gold rim lighting, "
            "strong foreground midground background depth layers, volumetric atmosphere, ultra crisp detail"
        ),
        sdxl_negative_suffix=(
            "cartoon, stickman, flat clipart, speech bubble, watermark, legible text, words, letters, "
            "typography, blurry, deformed anatomy, extra fingers, distorted hands, oversaturated neon"
        ),
        default_particles="stars",
    ),
    "warm_history": StyleBible(
        name="warm_history",
        bg_hex="#130E0A",
        surface_hex="#211811",
        text_hex="#FAF3E8",
        muted_hex="#C4B5A5",
        accent_hex="#D97706",
        secondary_hex="#F59E0B",
        warn_hex="#EF4444",
        font_display="Merriweather",
        font_mono="JetBrains Mono",
        grain_opacity=0.09,
        glow_blur_px=14,
        sdxl_style_suffix=(
            "editorial historical documentary cinematography, warm tungsten amber key light, rich deep shadows, "
            "atmospheric dust motes, pronounced foreground and background depth separation, 35mm realism"
        ),
        sdxl_negative_suffix=(
            "cartoon, stickman, flat clipart, modern smartphone, speech bubble, watermark, legible text, words, "
            "letters, blurry, distorted hands, extra fingers"
        ),
        default_particles="dust",
    ),
    "tech_noir": StyleBible(
        name="tech_noir",
        bg_hex="#070A0F",
        surface_hex="#111827",
        text_hex="#F1F5F9",
        muted_hex="#94A3B8",
        accent_hex="#10B981",
        secondary_hex="#3B82F6",
        warn_hex="#F43F5E",
        font_display="Inter",
        font_mono="JetBrains Mono",
        grain_opacity=0.05,
        glow_blur_px=16,
        sdxl_style_suffix=(
            "investigative technology documentary frame, obsidian shadows, crisp cool steel rim lighting, "
            "distinct foreground subject against deep architectural backdrop, photorealistic editorial lens"
        ),
        sdxl_negative_suffix=(
            "cartoon, stickman, clipart, speech bubble, watermark, legible text, garbled UI text, words, "
            "letters, blurry, deformed hands, extra limbs"
        ),
        default_particles="dust",
    ),
}


def select_style_bible(script: VideoScript) -> StyleBible:
    """Pick one cohesive documentary StyleBible for the entire video."""
    mood = (script.music_mood or "").lower()
    topic = (script.topic or "").lower()
    if any(k in topic or k in mood for k in ("space", "sun", "earth", "universe", "planet", "cosmos", "dark_mystery")):
        return STYLE_BIBLES["dark_cosmos_slate"]
    if any(k in topic or k in mood for k in ("history", "ancient", "war", "empire", "civilization", "wonder")):
        return STYLE_BIBLES["warm_history"]
    if "tension" in mood or any(k in topic for k in ("ai", "algorithm", "power", "grid", "hack", "brain", "tech")):
        return STYLE_BIBLES["tech_noir"]
    return STYLE_BIBLES["dark_cosmos_slate"]


_TEXT_ARTIFACT_RE = re.compile(
    r"(?:speech\s*bubble|text\s+saying|words?\s+reading|typography|written\s+on|caption\s+reading|with\s+hindi\s+text|['\"][^'\"]{2,30}['\"]\s*(?:sign|bubble|banner|label))",
    re.IGNORECASE,
)


def anchor_sdxl_prompt(raw_prompt: str, beat: StoryboardBeat, bible: StyleBible) -> str:
    """Clean unsafe text/hand triggers and keep SDXL prompt <= 50 words (safely under CLIP 77 tokens)."""
    base = (raw_prompt or beat.visual_objective or beat.subtext or beat.narration[:90]).strip()
    base = _TEXT_ARTIFACT_RE.sub("expressive atmospheric detail", base)
    base = re.sub(r"\bclose[- ]up of (?:a )?hands?\b", "dramatic medium shot of silhouette figure", base, flags=re.I)
    # Prevent SDXL from drawing bright daylight/Sun when describing sunless/blackout/frozen darkness
    low_ctx = f"{base} {beat.narration}".lower()
    if any(k in low_ctx for k in ("without sun", "no sun", "sun vanished", "bina suraj", "frozen earth", "absolute darkness", "dark sky", "sunless", "blackout", "eternal night", "अंधेरा")):
        base = re.sub(r"\b(?:without|no|missing)\s+(?:the\s+)?sun\b", "sunless starlit void", base, flags=re.I)
        base = re.sub(r"\b(?:daylight|daytime|afternoon|sunlit|bright\s+day)\b", "pitch-black night", base, flags=re.I)
        base = f"{base}, pitch-black starry night darkness"

    is_hook = (beat.beat_id == "beat_1") or (getattr(beat, "narrative_stage", "") == "hook")
    if is_hook and any(k in base.lower() for k in ("solar system", "planets", "used to be", "missing sun")):
        base = "dramatic space view of lone crescent blue planet Earth under pitch-black starless void sky above"
    fg = ", ".join((beat.foreground_elements or [])[:2])
    bg = ", ".join((beat.background_elements or [])[:1])
    depth_bits = [b for b in (fg, bg) if b]
    depth_cue = f", foreground {', '.join(depth_bits)}" if depth_bits else ""
    hook_sky = ", pitch-dark upper sky border" if is_hook else ""
    compact_style = "cinematic documentary, deep shadows, volumetric glow, crisp depth"
    if bible.name == "warm_history":
        compact_style = "historical documentary film still, warm amber key, deep shadows, 35mm depth"
    elif bible.name == "tech_noir":
        compact_style = "investigative tech documentary still, obsidian shadow, cool steel rim light"

    words = f"{base}{hook_sky}{depth_cue}, {compact_style}".split()
    return " ".join(words[:50])


_BLENDER_RIG_TOKENS = {"alien", "rigged", "monster", "creature", "character", "human", "zombie", "beast", "robot"}
_COLOR_ADJ_TOKENS = {"blue", "red", "dark", "black", "white", "green", "yellow", "warm", "cold", "giant", "small", "huge"}


def is_safe_blend_match(blend_path: Path, query: str) -> bool:
    """Reject accidental color-only or character-rig matches (e.g. blue-alien-rigged for 'blue planet')."""
    stem_tokens = {t for t in re.split(r"[^a-z0-9]+", blend_path.stem.lower()) if len(t) >= 3}
    q_tokens = {t for t in re.split(r"[^a-z0-9]+", (query or "").lower()) if len(t) >= 3}
    if (stem_tokens & _BLENDER_RIG_TOKENS) and not (q_tokens & _BLENDER_RIG_TOKENS):
        return False
    meaningful = (stem_tokens & q_tokens) - _COLOR_ADJ_TOKENS
    return bool(meaningful)


@dataclass
class RoutedSceneAsset:
    beat_id: str
    chosen_medium: str
    visual_objective: str
    camera: str
    transition: str
    motion_template: str = ""
    motion_params: dict[str, Any] = field(default_factory=dict)
    image_path: str = ""
    depth_path: str = ""
    footage_path: str = ""
    footage_license: str = ""
    blender_asset: str = ""
    prompt_used: str = ""
    qa_score: int = 100
    qa_passed: bool = True
    qa_notes: list[str] = field(default_factory=list)
    retries: int = 0


def _frame_composition_signature(img: Image.Image) -> np.ndarray:
    small = img.convert("L").resize((16, 16), Image.Resampling.BILINEAR)
    return np.asarray(small, dtype=np.float32) / 255.0


def inspect_still_asset_pixels(
    image_path: Path,
    *,
    min_width: int = 720,
    min_height: int = 720,
    prev_signature: np.ndarray | None = None,
) -> tuple[dict[str, Any], np.ndarray | None]:
    """Deterministic pixel QA (Gate 3 baseline): bounds, brightness, sharpness, duplicate composition."""
    if not image_path.exists() or image_path.stat().st_size < 1024:
        return {"passed": False, "score": 0, "issues": ["missing_or_empty_image"], "sharpness": 0.0, "luma": 0.0}, None

    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        gray = rgb.convert("L")
        arr = np.asarray(gray, dtype=np.float32)
        stat = ImageStat.Stat(gray)
        luma = float(stat.mean[0])
        contrast = float(stat.stddev[0])
        # Gradient sharpness energy
        gx = np.abs(np.diff(arr, axis=1)).mean()
        gy = np.abs(np.diff(arr, axis=0)).mean()
        sharpness = float(gx + gy)
        sig = _frame_composition_signature(rgb)

    issues: list[str] = []
    score = 100
    if w < min_width or h < min_height:
        issues.append(f"resolution_too_low ({w}x{h})")
        score -= 35
    if luma < 5.5:
        issues.append(f"near_black_frame (luma={luma:.1f})")
        score -= 45
    elif luma > 246.0:
        issues.append(f"blown_out_white_frame (luma={luma:.1f})")
        score -= 40
    if contrast < 10.0:
        issues.append(f"flat_contrast ({contrast:.1f})")
        score -= 25
    sharp_floor = 1.05 if luma < 45.0 else 2.0
    if sharpness < sharp_floor:
        issues.append(f"blurry_frame (grad={sharpness:.2f})")
        score -= 25
    if prev_signature is not None:
        mae = float(np.mean(np.abs(sig - prev_signature)))
        if mae < 0.045:
            issues.append(f"duplicate_composition_vs_prev (mae={mae:.3f})")
            score -= 30

    score = max(0, min(100, score))
    return (
        {
            "passed": len(issues) == 0 and score >= 70,
            "score": score,
            "width": w,
            "height": h,
            "luma": round(luma, 1),
            "contrast": round(contrast, 1),
            "sharpness": round(sharpness, 2),
            "issues": issues,
        },
        sig,
    )


def inspect_still_asset_vision(
    image_path: Path,
    beat: StoryboardBeat,
    settings: Settings,
) -> dict[str, Any] | None:
    """Optional Gemini Vision asset QA (Gate 3): relevance, garbled text, anatomy, visual quality."""
    if not settings.gemini_api_key or not image_path.exists():
        return None
    try:
        import httpx

        raw_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
        prompt = (
            f"You are a Documentary Visual QC Inspector.\n"
            f"Scene Objective: {beat.visual_objective or beat.subtext}\n"
            f"Narration Context: {beat.narration[:140]}\n"
            "Inspect this image strictly:\n"
            "1. Does it cleanly depict the visual objective?\n"
            "2. Is there garbled text, deformed anatomy, watermarks, or random stock clutter?\n"
            "3. Does it have clear cinematic lighting & depth?\n"
            'Return STRICT JSON ONLY: {"passed": true/false, "score": 0-100, "defect": "empty or concrete issue", "refined_prompt": "improved SDXL prompt if failed"}'
        )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": mime, "data": raw_b64}},
                    ]
                }
            ],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        with httpx.Client(timeout=25.0) as client:
            resp = client.post(url, params={"key": settings.gemini_api_key}, json=payload)
            if resp.status_code != 200:
                return None
            txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(txt)
            return {
                "passed": bool(data.get("passed", True)) and int(data.get("score", 80)) >= 65,
                "score": int(data.get("score", 80)),
                "defect": str(data.get("defect") or ""),
                "refined_prompt": str(data.get("refined_prompt") or ""),
            }
    except Exception:
        return None


class VisualRouter:
    """Routes Documentary Storyboard beats to AI 2.5D, 2D Motion Graphics, Real Blender Assets, Footage, or Hybrid."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def route_script(
        self,
        script: VideoScript,
        dossier: ResearchDossier,
        assets_dir: Path,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
        use_vision_qa: bool = True,
        max_retries: int = 2,
        gpu_runner: Any | None = None,
    ) -> dict[str, Any]:
        """Materialize routed assets for every beat, run Gate 3 QA, and save `assets_manifest.json`."""
        assets_dir.mkdir(parents=True, exist_ok=True)
        bible = select_style_bible(script)
        is_shorts = aspect_ratio == AspectRatio.SHORTS
        gen_w, gen_h = (768, 1344) if is_shorts else (1344, 768)
        out_w, out_h = (1080, 1920) if is_shorts else (1920, 1080)

        routed: list[RoutedSceneAsset] = []
        gpu_tasks: list[dict[str, Any]] = []
        media_pool = list(dossier.media_candidates or [])
        used_media_paths: set[str] = set()
        used_blender_assets: set[str] = set()
        used_sub_roles: set[str] = set()
        used_stage_roles: set[str] = set()
        prev_sub_role = ""
        prev_stage_role = ""
        prev_stage_organ = ""
        prev_sub_end_m = 40
        prev_tmpl_used = ""
        total_beats = len(script.beats)
        is_submarine_doc = any(
            k in f"{script.topic} {script.description}".lower() for k in ("submarine", "titanic", "submersible")
        )
        has_blender = blender_bridge.find_blender_executable()[0] is not None

        for idx, beat in enumerate(script.beats):
            med = (getattr(beat, "visual_medium", "auto") or "auto").lower()
            if med == "auto":
                med = "motion_gfx" if beat.motion_template else "ai_25d"

            tmpl = getattr(beat, "motion_template", "") or ""
            m_params = dict(getattr(beat, "motion_params", None) or {})
            if tmpl == "scientific_comparison" and ("left_value" not in m_params or "right_value" not in m_params):
                if med == "hybrid":
                    med = "ai_25d"
                    tmpl = ""
                else:
                    tmpl = "physics_diagram"
            if med == "hybrid" and tmpl == "physics_diagram" and any(k in (beat.narration + " " + str(beat.stat_value)).lower() for k in ("°c", "temp", "freez", "cold", "heat", "ice")):
                # Never overlay gravity/light waves on temperature/freezing scenes -> keep clean AI 2.5D plate
                med = "ai_25d"
                tmpl = ""
            is_hook_beat = (beat.beat_id == "beat_1") or (getattr(beat, "narrative_stage", "") == "hook")
            q_orbit = f"{beat.visual_objective} {beat.image_prompt} {beat.visual_query}".lower()
            if med == "ai_25d" and not is_hook_beat and any(
                k in q_orbit for k in ("solar system", "planetary orbit", "orbits", "moon in orbit", "orbital trajectory", "gravity holding the moon")
            ):
                med = "motion_gfx"
                tmpl = "physics_diagram" if prev_tmpl_used == "orbital_mechanics" else "orbital_mechanics"

            if med in ("motion_gfx", "hybrid") and tmpl and tmpl == prev_tmpl_used:
                # Guarantee zero consecutive identical diagram overlays
                if med == "hybrid":
                    med = "ai_25d"
                    tmpl = ""
                else:
                    alt_cycle = ("orbital_mechanics", "timeline_map", "scale_zoom", "process_chain", "anatomy_process", "physics_diagram")
                    tmpl = next((t for t in alt_cycle if t != prev_tmpl_used), tmpl)
            if tmpl and med in ("motion_gfx", "hybrid", "blender_3d"):
                prev_tmpl_used = tmpl
            m_params["style_bible"] = bible.to_dict()
            if beat.stat_value:
                m_params.setdefault("stat_value", beat.stat_value)
            if beat.stat_label:
                m_params.setdefault("stat_label", beat.stat_label)
            if tmpl == "scale_zoom":
                cap = (beat.stat_label or beat.stat_value or "PHYSICAL SCALE").strip()
                m_params.setdefault("scale_caption", cap[:26])

            # Enforce Kinetic Beat 1 + Coordinated OceanSubmarine Documentary Engine when running live with Blender
            q_all = f"{beat.visual_query} {beat.visual_objective} {' '.join(beat.foreground_elements or [])} {beat.image_prompt}".strip()
            if is_submarine_doc and has_blender and gpu_runner is None:
                # Route all ocean_submarine documentary beats through cohesive coordinated 3D roles (no jarring photo slides)
                foot_cand = self._pick_media_candidate(beat, media_pool, used_paths=used_media_paths) if idx >= max(1, total_beats - 1) else None
                if med == "real_footage" and foot_cand is not None:
                    pass
                else:
                    sub_plan = blender_doc_scenes.ocean_submarine_shot_plan(idx, total_beats, beat.narration, beat.visual_objective or "")
                    if sub_plan["shot_role"] in used_sub_roles or sub_plan["shot_role"] == prev_sub_role:
                        role_order = (
                            ("implosion_hook", "descent_opening", "pressure_squeeze", "cutaway_interior", "sub_comparison", "bow_stern_split", "wreck_payoff", "implosion_climax")
                            if idx < max(2, total_beats - 3)
                            else ("implosion_climax", "cutaway_interior", "sub_comparison", "pressure_squeeze", "bow_stern_split", "descent_opening", "wreck_payoff", "implosion_hook")
                        )
                        alt_role = next(
                            (r for r in role_order if r not in used_sub_roles and r != prev_sub_role),
                            next(
                                (r for r in ("cutaway_interior", "sub_comparison", "pressure_squeeze", "wreck_payoff") if r != prev_sub_role),
                                sub_plan["shot_role"],
                            ),
                        )
                        sub_plan["shot_role"] = alt_role
                    prev_sub_role = sub_plan["shot_role"]
                    used_sub_roles.add(sub_plan["shot_role"])
                    if prev_sub_end_m > sub_plan["start_depth_m"] and sub_plan["shot_role"] not in ("implosion_hook", "descent_opening"):
                        sub_plan["start_depth_m"] = min(3800, prev_sub_end_m)
                        sub_plan["end_depth_m"] = min(3800, max(sub_plan["start_depth_m"], sub_plan["end_depth_m"]))
                        sub_plan["start_atm"] = max(1, int(round(1 + sub_plan["start_depth_m"] / 10.0)))
                        sub_plan["end_atm"] = max(1, int(round(1 + sub_plan["end_depth_m"] / 10.0)))
                        if sub_plan["shot_role"] == "cutaway_interior":
                            sub_plan["callout_text"] = f"DEEP SUBMERSIBLE • {sub_plan['end_depth_m']:,} M"
                        elif "EXTERNAL PRESSURE" in str(sub_plan.get("callout_text", "")):
                            sub_plan["callout_text"] = f"{sub_plan['end_atm']} ATM EXTERNAL PRESSURE"
                    if sub_plan["shot_role"] != "implosion_hook":
                        prev_sub_end_m = max(prev_sub_end_m, int(sub_plan["end_depth_m"]))
                    med = "blender_3d"
                    tmpl = "hud_telemetry"
                    m_params = {**m_params, **sub_plan, "style_bible": bible.to_dict()}
            elif has_blender and gpu_runner is None:
                from creatoros import blender_stages

                st_name, st_hero = blender_stages.pick_stage_for_topic(
                    script.topic,
                    f"{beat.narration} {beat.visual_objective}",
                    settings=self.settings,
                )
                beat_txt_low = f"{beat.narration} {beat.visual_objective} {beat.image_prompt}".lower()
                is_organ_beat = st_name == "anatomy_cutaway" and any(
                    k in beat_txt_low for k in (
                        "heart", "brain", "lung", "liver", "kidney", "intestine", "stomach", "bladder", "spine",
                        "blood", "vessel", "organ", "glycogen", "ketone", "sodium", "potassium",
                        "dil", "dimag", "phephde", "gurda", "jigar", "khoon",
                    )
                )
                want_stage = bool(st_name) and (
                    (
                        is_organ_beat
                        and (med == "blender_3d" or is_hook_beat or med in ("ai_25d", "motion_gfx"))
                    )
                    or (
                        not is_organ_beat
                        and med != "motion_gfx"
                        and len(used_stage_roles) < 2
                        and (med == "blender_3d" or is_hook_beat)
                    )
                )
                if want_stage and (
                    is_organ_beat
                    or st_hero is None
                    or str(st_hero) not in used_blender_assets
                ):
                    st_plan = blender_stages.stage_shot_plan(
                        st_name,
                        idx,
                        total_beats,
                        beat.narration,
                        beat.visual_objective or "",
                        asset_path=st_hero,
                        used_roles=used_stage_roles,
                        prev_role=prev_stage_role,
                        prev_organ=prev_stage_organ,
                    )
                    prev_stage_role = str(st_plan.get("shot_role") or "")
                    prev_stage_organ = str(st_plan.get("organ_focus") or "")
                    if prev_stage_role:
                        used_stage_roles.add(prev_stage_role)
                    if st_hero is not None and not is_organ_beat:
                        used_blender_assets.add(str(st_hero))
                    med = "blender_3d"
                    tmpl = "hud_telemetry"
                    m_params = {**m_params, **st_plan, "style_bible": bible.to_dict()}
                elif med == "blender_3d" and not is_organ_beat:
                    # Prevent repeated generic Blender stage slabs from hijacking non-organ beats.
                    med = "real_footage" if self._pick_media_candidate(beat, media_pool, used_paths=used_media_paths) is not None else (
                        "motion_gfx" if tmpl else "ai_25d"
                    )
                elif is_hook_beat and med == "ai_25d" and getattr(beat, "narrative_stage", "") == "hook":
                    m_hook_3d = blender_bridge.find_matching_local_3d_asset(q_all)
                    p_hook_3d = blender_doc_scenes.pick_procedural_preset(q_all)
                    if (m_hook_3d is not None and str(m_hook_3d) not in used_blender_assets) or p_hook_3d is not None:
                        med = "blender_3d"

            item = RoutedSceneAsset(
                beat_id=beat.beat_id,
                chosen_medium=med,
                visual_objective=beat.visual_objective or beat.subtext or beat.narration[:80],
                camera=beat.camera,
                transition=beat.transition,
                motion_template=tmpl,
                motion_params=m_params,
            )

            # Enforce Rule: Unique 3D assets / procedural EEVEE rigs per beat (stages use distinct per-beat shot_roles).
            if med == "blender_3d":
                from creatoros import blender_stages

                if is_submarine_doc and has_blender and gpu_runner is None and "shot_role" in m_params and not m_params.get("stage_name"):
                    item.blender_asset = "ocean_submarine"
                elif m_params.get("stage_name") in blender_stages.MULTI_ROLE_STAGES:
                    item.blender_asset = str(m_params["stage_name"])
                else:
                    matched_3d = blender_bridge.resolve_or_fetch_3d_asset(q_all, settings=self.settings)
                    if matched_3d is not None and not is_safe_blend_match(matched_3d, q_all):
                        matched_3d = None
                    proc_preset = blender_doc_scenes.pick_procedural_preset(q_all)
                    chosen_3d = ""
                    if proc_preset is not None and proc_preset not in used_blender_assets and (has_blender or tmpl):
                        chosen_3d = proc_preset
                    elif matched_3d is not None and str(matched_3d) not in used_blender_assets:
                        chosen_3d = str(matched_3d)

                    if chosen_3d:
                        item.blender_asset = chosen_3d
                        used_blender_assets.add(chosen_3d)
                    else:
                        record_fallback(
                            "visual_router",
                            f"no_verified_blend_asset ({beat.beat_id})",
                            severity=MINOR,
                            detail=f"Routed {beat.beat_id} from blender_3d to {'ai_25d' if (beat.image_prompt or not tmpl) else 'motion_gfx'} for visual variety.",
                        )
                        med = "ai_25d" if (beat.image_prompt or not tmpl) else "motion_gfx"
                        item.chosen_medium = med

            # Check real footage candidate pool (unique per beat + strict relevance + safe framing)
            if med == "real_footage":
                cand = self._pick_media_candidate(beat, media_pool, used_paths=used_media_paths)
                if (cand is None or not cand.local_path or not Path(cand.local_path).exists()) and gpu_runner is None:
                    q_foot = (beat.visual_query or beat.visual_objective or beat.subtext or script.topic).strip()
                    try:
                        from creatoros.researcher import TopicResearcher

                        researcher = TopicResearcher(pexels_api_key=self.settings.pexels_api_key or "")
                        cand = researcher.fetch_best_media_for_query(
                            q_foot,
                            work_dir / "media",
                            prefer_video=True,
                            exclude_paths=used_media_paths,
                            limit=4,
                        )
                    except Exception:
                        cand = None
                if cand is None or not cand.local_path or not Path(cand.local_path).exists():
                    record_fallback(
                        "visual_router",
                        f"no_cached_footage ({beat.beat_id})",
                        severity=MINOR,
                        detail="No unique matching video/image footage; upgraded to ai_25d depth scene.",
                    )
                    med = "ai_25d"
                    item.chosen_medium = "ai_25d"
                else:
                    used_media_paths.add(str(cand.local_path))
                    item.footage_path = str(cand.local_path)
                    item.footage_license = f"{cand.provider}:{cand.license_name}"

            # Queue SDXL-Lightning + Depth Anything V2 for ai_25d or hybrid backdrop
            if med in ("ai_25d", "hybrid"):
                img_path = assets_dir / f"{beat.beat_id}_plate.png"
                dep_path = assets_dir / f"{beat.beat_id}_depth.png"
                prompt = anchor_sdxl_prompt(beat.image_prompt or beat.visual_query or beat.visual_objective, beat, bible)
                item.image_path = str(img_path)
                item.depth_path = str(dep_path)
                item.prompt_used = prompt
                neg_extra = (
                    "water surface, ocean surface, surface ripples, sunbeams, sunlight, illuminated portholes, ship lights, active vessel, intact flags, shallow water, sky"
                    if any(k in prompt.lower() for k in ("sunless", "frozen", "darkness", "pitch-black", "blackout", "abyssal", "titanic", "deep ocean", "deep sea", "dark ocean", "ocean floor", "wreck"))
                    else ""
                )
                neg_parts = [p for p in (neg_extra, bible.sdxl_negative_suffix, "double horizon, stacked planets, collage, split frame") if p]
                gpu_tasks.append(
                    {
                        "beat_id": beat.beat_id,
                        "prompt": prompt,
                        "negative": ", ".join(neg_parts),
                        "out_image": str(img_path),
                        "out_depth": str(dep_path),
                        "width": gen_w,
                        "height": gen_h,
                        "target_width": out_w,
                        "target_height": out_h,
                        "seed": 1000 + idx * 97,
                        "steps": 6,
                        "cfg": 2.0,
                    }
                )

            routed.append(item)

        # Sequential GPU pass for all needed plates + depths
        gpu_stats: dict[str, Any] = {}
        runner = gpu_runner or (generate_ai_scenes_and_depths if is_local_gpu_worker_ready() else None)
        if gpu_tasks:
            if runner is None:
                record_fallback(
                    "visual_router",
                    "local_gpu_worker_unavailable",
                    severity=MAJOR,
                    detail="DreamShaperXL-Lightning / Depth-Anything-V2 worker not ready on D:\\AIStudio.",
                )
            else:
                try:
                    gpu_stats = runner(gpu_tasks, skip_existing=True)
                except Exception as gpu_exc:
                    record_fallback(
                        "visual_router",
                        "local_gpu_worker_failed",
                        severity=MAJOR,
                        detail=f"SDXL/Depth worker failed cleanly ({str(gpu_exc)[:160]}); missing plates will use MotionGFX/Blender.",
                    )

        # Gate 3 QA & selective regeneration up to max_retries
        min_w = 720 if is_shorts else 1280
        min_h = 1280 if is_shorts else 720
        prev_sig: np.ndarray | None = None
        by_id = {r.beat_id: r for r in routed}
        task_by_id = {t["beat_id"]: t for t in gpu_tasks}
        beat_by_id = {b.beat_id: b for b in script.beats}

        for r in routed:
            if r.chosen_medium not in ("ai_25d", "hybrid") or not r.image_path:
                continue
            img_p = Path(r.image_path)
            dep_p = Path(r.depth_path)
            for attempt in range(max_retries + 1):
                px_qa, sig = inspect_still_asset_pixels(img_p, min_width=min_w, min_height=min_h, prev_signature=prev_sig)
                issues = list(px_qa["issues"])
                score = int(px_qa["score"])
                if not dep_p.exists() or dep_p.stat().st_size < 4_000:
                    issues.append("missing_depth_map")
                    score = min(score, 40)

                vis_qa = None
                if px_qa["passed"] and use_vision_qa and self.settings.gemini_api_key:
                    vis_qa = inspect_still_asset_vision(img_p, beat_by_id[r.beat_id], self.settings)
                    if vis_qa and not vis_qa["passed"]:
                        issues.append(f"vision_qa: {vis_qa['defect']}")
                        score = min(score, vis_qa["score"])

                r.qa_score = score
                r.qa_passed = len(issues) == 0 and score >= 70
                r.qa_notes = issues
                r.retries = attempt

                if r.qa_passed or attempt >= max_retries or runner is None:
                    if sig is not None:
                        prev_sig = sig
                    break

                # Selective retry for THIS scene only with refined prompt & shifted seed
                t = dict(task_by_id[r.beat_id])
                t["seed"] = int(t.get("seed", 42)) + (attempt + 1) * 137
                if vis_qa and vis_qa.get("refined_prompt"):
                    t["prompt"] = anchor_sdxl_prompt(vis_qa["refined_prompt"], beat_by_id[r.beat_id], bible)
                    r.prompt_used = t["prompt"]
                else:
                    t["prompt"] = f"{t['prompt']}, wide dynamic angle variation {attempt + 2}"
                try:
                    runner([t], skip_existing=False)
                except Exception as exc:
                    record_fallback(
                        "gate3_asset_qa",
                        f"selective_retry_error ({r.beat_id})",
                        severity=MINOR,
                        detail=str(exc)[:200],
                    )
                    if sig is not None:
                        prev_sig = sig
                    break

        failed_scenes = [r.beat_id for r in routed if not r.qa_passed]
        if failed_scenes:
            record_fallback(
                "gate3_asset_qa",
                f"asset_qa_failed ({','.join(failed_scenes)})",
                severity=MAJOR,
                detail="One or more generated stills failed Gate 3 pixel/vision QA.",
            )

        manifest = {
            "topic": script.topic,
            "style_bible": bible.to_dict(),
            "aspect_ratio": aspect_ratio.value,
            "gpu_stats": gpu_stats,
            "gate3_passed": len(failed_scenes) == 0,
            "failed_beats": failed_scenes,
            "assets": [asdict(r) for r in routed],
        }
        (assets_dir / "assets_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return manifest

    def _pick_media_candidate(
        self,
        beat: StoryboardBeat,
        pool: list[Any],
        used_paths: set[str] | None = None,
    ) -> Any | None:
        if not pool:
            return None
        stop = {"the", "and", "for", "with", "into", "from", "that", "this", "what", "how", "why", "shows", "show"}
        q_raw = f"{beat.visual_query or ''} {beat.visual_objective or ''} {' '.join(beat.foreground_elements or [])}".lower()
        q_tokens = {t for t in re.findall(r"[a-zA-Z]{3,}", q_raw) if t not in stop}
        narr_low = (beat.narration or "").lower()
        is_dark_beat = any(
            k in f"{q_raw} {narr_low}"
            for k in ("without sun", "no sun", "frozen", "darkness", "pitch black", "बिन", "बिना सूरज", "रोशनी नहीं", "अंधेरा", "फ्रीज़", "ठंडी", "ठप")
        )
        best = None
        best_score = -1
        for cand in pool:
            local = getattr(cand, "local_path", None)
            if not local or not Path(local).exists():
                continue
            if used_paths and str(local) in used_paths:
                continue
            title_low = (getattr(cand, "title", "") or "").lower()
            title_toks = {t for t in re.findall(r"[a-zA-Z]{3,}", title_low) if t not in stop}
            overlap = len(q_tokens & title_toks)
            is_video = getattr(cand, "media_type", "") == "video"
            is_nasa = getattr(cand, "provider", "") == "nasa"
            # Do not slap a random sunlit earth/sunset photo onto a beat describing a frozen dark Earth!
            if is_dark_beat and not is_nasa and not is_video and any(w in title_low for w in ("sunset", "sunrise", "field", "farm", "park", "daylight")):
                continue
            # Generic Wikimedia JPGs need >= 2 meaningful noun matches; NASA & video need >= 1
            if not is_video and not is_nasa and overlap < 2:
                continue
            if overlap < 1:
                continue
            bonus = (3 if is_video else 0) + (2 if is_nasa else 0)
            score = overlap + bonus
            if score > best_score:
                best_score = score
                best = cand
        return best if best_score >= 1 else None
