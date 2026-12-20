"""Hybrid 3D Simulation + 2.5D Depth-Parallax Shot Director (Agent 1 & 2).

Plans each Short as a sequence of non-cartoon cinematic shots combining:
- `blender_cg`: Real animated 3D Blender 5.3.1 EEVEE physics / X-ray cutaway / mechanical motion.
- `depth_parallax`: High-detail Blender EEVEE master plate + exact Mist Z-depth rendered via WebGL2
  `depthshot.js` with sub-frame motion blur and deterministic atmospheric particles.
"""
from __future__ import annotations

import json
import re
from typing import Any

from creatoros.asset_library import fetch_free_glb_asset
from creatoros.blender_bridge import find_matching_local_blend, find_matching_local_material
from creatoros.config import Settings
from creatoros.fallbacks import record_fallback
from creatoros.llm import LLMRouter
from creatoros.models import AlignedBeat, VideoScript


ENV_PRESETS = (
    "deep_ocean",
    "xray_cutaway",
    "city_street",
    "space_cosmos",
    "sky_altitude",
    "interior_lab",
)

CAMERA_MOVES = (
    "dolly_push",
    "dolly_pull",
    "truck_right",
    "dolly_zoom_tension",
    "crane_dive",
)

PARTICLE_MODES = ("bubbles", "rain", "embers", "dust", "none")


def _infer_env_preset(text: str, setting: str = "") -> str:
    hay = f"{setting} {text}".lower()
    if any(k in hay for k in ("cutaway", "xray", "x-ray", "pressure", "crush", "hydraulic", "atm", "implod", "inside", "mechanism", "hole", "valve", "दबाव", "क्रश", "अंदर")):
        return "xray_cutaway"
    if any(k in hay for k in ("ocean", "sea", "trench", "mariana", "submarine", "submersible", "underwater", "समुद्र", "गहराई", "पनडुब्बी")):
        return "deep_ocean"
    if any(k in hay for k in ("space", "planet", "black hole", "galaxy", "orbit", "earth", "star", "अंतरिक्ष", "पृथ्वी")):
        return "space_cosmos"
    if any(k in hay for k in ("plane", "airplane", "aircraft", "sky", "cloud", "flight", "विमान", "आसमान", "बादल")):
        return "sky_altitude"
    if any(k in hay for k in ("lab", "room", "desk", "watch", "phone", "clock", "room", "कमरा", "फोन", "घड़ी")):
        return "interior_lab"
    return "city_street"


def _infer_particles(env_preset: str, text: str) -> tuple[str, bool]:
    hay = text.lower()
    frozen = any(k in hay for k in ("froze", "freeze", "frozen", "stopped", "motionless", "रुक", "थम", "फ्रीज"))
    if env_preset == "deep_ocean":
        return "bubbles", frozen
    if any(k in hay for k in ("rain", "storm", "drop", "बारिश")):
        return "rain", frozen
    if env_preset in ("xray_cutaway", "space_cosmos"):
        return "dust", frozen
    if any(k in hay for k in ("fire", "heat", "explosion", "आग", "गर्म")):
        return "embers", frozen
    return "dust", frozen


def _extract_glb_queries(text: str, story_objects: list[str], env_preset: str) -> list[str]:
    candidates: list[str] = []
    for obj in story_objects:
        clean = re.sub(r"[^a-z0-9 _-]", "", str(obj).lower()).strip().replace("_", " ")
        if clean and clean not in {"none", "person", "people", "object", "scene"}:
            candidates.append(clean)
    hay = text.lower()
    keyword_map = [
        (("car", "traffic", "sedan", "vehicle", "गाड़ी"), "car"),
        (("airplane", "plane", "aircraft", "विमान"), "airplane"),
        (("submarine", "submersible", "पनडुब्बी"), "submarine"),
        (("clock", "watch", "घड़ी"), "clock"),
        (("rock", "boulder", "stone", "चट्टान"), "rock boulder"),
        (("chair", "seat", "कुर्सी"), "chair"),
        (("desk", "table", "मेज"), "desk"),
        (("tree", "forest", "पेड़"), "tree"),
    ]
    for kws, q in keyword_map:
        if any(k in hay for k in kws) and q not in candidates:
            candidates.append(q)
    if not candidates:
        if env_preset == "deep_ocean":
            candidates.append("rock boulder")
        elif env_preset == "city_street":
            candidates.append("car")
    return candidates[:2]


def build_hybrid_shot_plan(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    settings: Settings | None = None,
    *,
    max_shots: int = 12,
    max_shot_sec: float = 2.8,
) -> dict[str, Any]:
    """Build a Hybrid 3D + 2.5D shot plan covering 100% of the timeline with rapid cuts."""
    cfg = settings or Settings()
    beat_map = {b.beat_id: b for b in (script.beats or [])}
    total_end = max((float(ab.end_sec) for ab in aligned_beats), default=20.0)

    llm_plan: dict[str, Any] | None = None
    has_key = bool(cfg.gemini_api_key or cfg.groq_api_key or cfg.openrouter_api_key)
    if has_key and aligned_beats:
        router = LLMRouter(cfg)
        try:
            beat_lines = []
            for ab in aligned_beats:
                b = beat_map.get(ab.beat_id)
                narration_line = getattr(b, "narration", "") or ""
                beat_lines.append(
                    f"- {ab.beat_id} [{ab.start_sec:.2f}s..{ab.end_sec:.2f}s]: "
                    f"narration={narration_line!r} | visual_hint={getattr(b, 'visual_prompt', '')!r} | "
                    f"objects={getattr(b, 'story_objects', [])}"
                )
            sys_prompt = (
                "You are a 3D Documentary & Simulation Director (Zack D. Films + Fern style). "
                "NO cartoon stickmen. Every shot is either 'blender_cg' (true animated 3D physics, "
                "mechanical cutaway, or moving camera around 3D hero geometry) OR 'depth_parallax' "
                "(dramatic bright volumetric 3D still + Z-depth dolly with particles). "
                "Shot 1 (0.0s) MUST be a bright, unmistakable visual shock hook showing the exact "
                "subject of the story in action, never an empty dark box."
            )
            user_prompt = (
                f"TOPIC: {script.topic}\n"
                f"BEATS:\n" + "\n".join(beat_lines) + "\n\n"
                "Return STRICT JSON with one entry per beat (including an optional 'cutaway_mechanic' "
                "for secondary angle cuts on longer beats):\n"
                "{\n"
                '  "shots": [\n'
                "    {\n"
                '      "beat_id": "beat_1",\n'
                '      "mode": "blender_cg" | "depth_parallax",\n'
                '      "env_preset": "deep_ocean|xray_cutaway|city_street|space_cosmos|sky_altitude|interior_lab",\n'
                '      "camera_move": "dolly_push|dolly_pull|truck_right|dolly_zoom_tension|crane_dive",\n'
                '      "particles": "bubbles|rain|embers|dust|none",\n'
                '      "freeze_particles": false,\n'
                '      "hero_mechanic": "exact 3D hero object, scale, action & physical detail to show",\n'
                '      "cutaway_mechanic": "second distinct camera/macro/X-ray angle for the second half of this beat",\n'
                '      "hud_badge": "SHORT 2-4 WORD ON-SCREEN METRIC OR LABEL",\n'
                '      "glb_queries": ["optional simple noun for CC0 3D model e.g. router, submarine, car, clock"],\n'
                '      "accent_color": "#00e5ff"\n'
                "    }\n"
                "  ]\n"
                "}\n"
            )
            raw, _ = router.complete_json(sys_prompt, user_prompt)
            if isinstance(raw, dict) and isinstance(raw.get("shots"), list) and raw["shots"]:
                llm_plan = raw
        except Exception as exc:
            record_fallback("hybrid_director", "llm_shot_plan_failed", detail=f"{type(exc).__name__}: {exc}")
        finally:
            router.close()

    llm_by_beat = {}
    if llm_plan:
        for item in llm_plan["shots"]:
            if isinstance(item, dict) and item.get("beat_id"):
                llm_by_beat[str(item["beat_id"])] = item

    shots: list[dict[str, Any]] = []
    glb_cache: dict[str, str | None] = {}
    allow_network_glbs = bool(cfg.gemini_api_key or cfg.openrouter_api_key)
    cg_count = 0
    shot_num = 0

    for b_idx, ab in enumerate(aligned_beats):
        b = beat_map.get(ab.beat_id)
        narration = str(getattr(b, "narration", "") or "")
        vis_prompt = str(getattr(b, "visual_prompt", "") or "")
        story_objs = list(getattr(b, "story_objects", None) or [])
        spec = llm_by_beat.get(ab.beat_id, {})

        hero_text = str(spec.get("hero_mechanic") or vis_prompt or narration[:120])
        cutaway_text = str(spec.get("cutaway_mechanic") or f"Tight macro / cross-section close-up revealing internal mechanics: {hero_text}")
        env_preset = str(spec.get("env_preset") or _infer_env_preset(f"{narration} {vis_prompt}", str(getattr(b, "setting", ""))))
        if any(k in f"{narration} {hero_text}".lower() for k in ("pressure", "crush", "hydraulic", "implod", "दबाव", "क्रश")):
            env_preset = "xray_cutaway"
        if env_preset not in ENV_PRESETS:
            env_preset = _infer_env_preset(f"{narration} {vis_prompt}")

        p_default, frozen_default = _infer_particles(env_preset, f"{narration} {vis_prompt}")
        particles = str(spec.get("particles") or p_default)
        if particles not in PARTICLE_MODES:
            particles = p_default
        freeze_particles = bool(spec.get("freeze_particles", frozen_default))

        queries = spec.get("glb_queries") if isinstance(spec.get("glb_queries"), list) else None
        if not queries:
            queries = _extract_glb_queries(f"{narration} {vis_prompt}", story_objs, env_preset)

        resolved_glbs: list[str] = []
        resolved_blends: list[str] = []
        for q in queries[:2]:
            q_clean = str(q).strip().lower()
            if not q_clean:
                continue
            lb = find_matching_local_blend(q_clean)
            if lb and str(lb) not in resolved_blends:
                resolved_blends.append(str(lb))
                continue
            if q_clean not in glb_cache:
                glb_path = None
                if allow_network_glbs:
                    try:
                        glb_path = fetch_free_glb_asset(q_clean, settings=cfg)
                    except Exception:
                        glb_path = None
                glb_cache[q_clean] = str(glb_path) if glb_path and glb_path.exists() else None
            if glb_cache[q_clean]:
                resolved_glbs.append(glb_cache[q_clean])  # type: ignore[arg-type]

        mat_query = "water caustics" if env_preset == "deep_ocean" else ("rocky ground" if env_preset == "city_street" else "")
        mat_blend_path = find_matching_local_material(mat_query) if mat_query else None

        beat_start = float(ab.start_sec)
        beat_end = float(ab.end_sec)
        beat_dur = max(0.6, beat_end - beat_start)
        n_sub = 1 if beat_dur <= max_shot_sec else min(3, max(2, int(round(beat_dur / 2.1))))
        sub_dur = beat_dur / n_sub
        hud_base = str(spec.get("hud_badge") or "").strip()[:32]
        if not hud_base:
            nums = re.findall(r"\d[\d,.]*\s*[a-zA-Z%°]*", narration)
            if nums:
                hud_base = nums[0].strip().upper()[:24]
            elif story_objs:
                hud_base = str(story_objs[0]).replace("_", " ").upper()[:24]

        for sub_i in range(n_sub):
            if len(shots) >= max_shots:
                break
            shot_num += 1
            t0 = beat_start + sub_i * sub_dur
            t1 = beat_end if sub_i == n_sub - 1 else (beat_start + (sub_i + 1) * sub_dur)

            # Cap blender_cg to max 2 punchy hero/cutaway shots so full Short renders smoothly
            want_cg = (b_idx == 0 and sub_i == 0) or (env_preset == "xray_cutaway" and sub_i == 0 and cg_count < 2)
            mode = "blender_cg" if (want_cg and cg_count < 2) else "depth_parallax"
            if mode == "blender_cg":
                cg_count += 1

            sub_env = "xray_cutaway" if (sub_i == 1 and env_preset != "xray_cutaway") else env_preset
            base_cam = str(spec.get("camera_move") or CAMERA_MOVES[b_idx % len(CAMERA_MOVES)])
            if base_cam not in CAMERA_MOVES:
                base_cam = CAMERA_MOVES[b_idx % len(CAMERA_MOVES)]
            cam_move = base_cam if sub_i == 0 else CAMERA_MOVES[(b_idx + sub_i + 1) % len(CAMERA_MOVES)]

            sub_hero = hero_text if sub_i == 0 else (cutaway_text if sub_i == 1 else f"Dramatic pull-back aftermath angle: {hero_text}")

            shots.append({
                "shot_id": f"shot_{shot_num:02d}",
                "beat_id": ab.beat_id,
                "t_start": round(t0, 3),
                "t_end": round(t1, 3),
                "duration": round(max(0.6, t1 - t0), 3),
                "narration": narration,
                "mode": mode,
                "env_preset": sub_env,
                "camera_move": cam_move,
                "particles": particles,
                "freeze_particles": freeze_particles,
                "hero_mechanic": sub_hero,
                "shot_variant": shot_num - 1,
                "hud_badge": hud_base if sub_i == 0 else (f"SCAN #{sub_i + 1}" if not hud_base else f"{hud_base} • ZOOM"),
                "accent_color": str(spec.get("accent_color") or ("#ff3b5c" if sub_env == "xray_cutaway" else "#00e5ff")),
                "glb_paths": resolved_glbs,
                "blend_paths": resolved_blends,
                "material_blend": str(mat_blend_path) if mat_blend_path else None,
            })

    return {
        "topic": script.topic,
        "total_duration": round(total_end, 3),
        "shots": shots,
    }
