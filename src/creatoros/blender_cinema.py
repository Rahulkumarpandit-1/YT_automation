"""Headless Blender 5.3.1 EEVEE Cinema Renderer (Agent 3).

Renders high-detail 3D environments, CC0 `.glb` imports, volumetric lighting,
physical simulations / X-ray cutaways (`blender_cg`), and 1080x1920 Master Plates +
exact Mist Z-Depth maps (`depth_parallax`) in a single Blender process.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from creatoros.blender_bridge import run_blender_script
from creatoros.config import Settings
from creatoros.depth_parallax_renderer import render_depth_parallax_shot
from creatoros.fallbacks import MINOR, record_fallback
from creatoros.llm import LLMRouter


def _parse_shot_bpy_blocks(text: str) -> dict[str, str]:
    """Extract `=== SHOT shot_XX === ... === END SHOT ===` Python blocks cleanly without JSON escaping issues."""
    import re as _re

    out: dict[str, str] = {}
    if not text:
        return out
    pattern = _re.compile(
        r"===\s*SHOT\s+([A-Za-z0-9_]+)\s*===\s*(.*?)(?=(?:===\s*END\s*SHOT\s*===|===\s*SHOT\s+[A-Za-z0-9_]+\s*===|\Z))",
        _re.DOTALL | _re.IGNORECASE,
    )
    for m in pattern.finditer(text):
        sid = m.group(1).strip()
        code = m.group(2).strip()
        code = _re.sub(r"^```(?:python|py)?\s*", "", code, flags=_re.IGNORECASE)
        code = _re.sub(r"\s*```$", "", code)
        code = code.strip()
        if code:
            out[sid] = code
    return out


_BPY_HELPERS_GUIDE = (
    "Helpers ALREADY defined in scope (ALWAYS prefer these — they return the created Blender Object!):\n"
    "- `mk_mat(name, base=(r,g,b,1), metallic=0.2, roughness=0.35, emit=None, emit_strength=0.0)` (3- or 4-tuples both OK)\n"
    "- `add_box(loc=(0,1.8,0), scale=(1,1,1), rot=(0,0,0), mat=None)` -> Object\n"
    "- `add_sphere(loc=(0,1.8,0), r=0.5, scale=(1,1,1), mat=None)` -> Object\n"
    "- `add_cyl(loc=(0,1.8,0), r=0.3, depth=1.0, rot=(0,0,0), mat=None)` -> Object\n"
    "- `add_cone(loc=(0,1.8,0), r1=0.4, r2=0.0, depth=1.0, rot=(0,0,0), mat=None)` -> Object\n"
    "- `add_torus(loc=(0,1.8,0), major_r=0.8, minor_r=0.06, rot=(0,0,0), mat=None)` -> Object\n"
    "- `add_text(text='10 SEC', loc=(0,1.5,1.2), size=0.42, mat=None)` -> 3D extruded Text Object\n"
    "- `animated.append(('bob', obj))` or `('spin', obj)` or `('crush_pulse', obj)`\n"
    "RULES:\n"
    "1. NEVER assign the return value of `bpy.ops.*` (use `add_box`/`add_sphere`/`add_cyl`/`add_torus`/`add_text` instead!).\n"
    "2. Keep code flat (no nested `def`), bright colors with emissive highlights, hero centered near `(0, 1.8, 0.35)` facing `-Y`.\n"
    "3. Wrap each shot strictly as:\n"
    "=== SHOT shot_01 ===\n"
    "# python lines\n"
    "=== END SHOT ==="
)


def _author_custom_bpy_for_shots(
    shots: list[dict[str, Any]],
    settings: Settings,
) -> list[dict[str, Any]]:
    """Ask LLM in batches of 4 to write bespoke Blender `bpy` geometry blocks for every shot."""
    if not (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key):
        record_fallback("blender_bpy", "no_llm_key", detail="No LLM key; using procedural Blender presets.")
        return shots
    router = LLMRouter(settings)
    by_shot: dict[str, str] = {}
    try:
        sys_p = (
            "You are a Senior Blender 5.x Python Technical Artist creating vibrant 3D documentary scenes "
            "(Zack D. Films + Fern style). Never use cartoon stickmen or generic cones. "
            + _BPY_HELPERS_GUIDE
        )
        for i in range(0, len(shots), 4):
            chunk = shots[i : i + 4]
            shot_specs = "\n".join(
                f"- {s['shot_id']} (preset={s['env_preset']}, mode={s['mode']}, accent={s.get('accent_color','#00e5ff')}): "
                f"narration={s.get('narration','')!r} | hero_mechanic={s.get('hero_mechanic','')!r}"
                for s in chunk
            )
            usr_p = (
                f"Build DISTINCT, bright, multi-part 3D hero geometry matching the narration & hero_mechanic "
                f"for each shot below:\n{shot_specs}\n\nOutput === SHOT shot_XX === ... === END SHOT === blocks only."
            )
            try:
                text, _ = router.complete_text(sys_p, usr_p)
                by_shot.update(_parse_shot_bpy_blocks(text))
            except Exception as exc:
                record_fallback("blender_bpy", f"batch_{i}_failed", severity=MINOR, detail=f"{type(exc).__name__}: {exc}")

        enriched = []
        missing_or_invalid = 0
        for s in shots:
            code = by_shot.get(s["shot_id"])
            if isinstance(code, str) and ("add_" in code or "bpy.ops." in code):
                try:
                    compile(code, f"<{s['shot_id']}>", "exec")
                    enriched.append({**s, "custom_bpy": code})
                    continue
                except SyntaxError as exc:
                    record_fallback("blender_bpy", f"syntax_error_{s['shot_id']}", severity=MINOR, detail=str(exc))
            missing_or_invalid += 1
            enriched.append(s)
        if missing_or_invalid == len(shots):
            record_fallback("blender_bpy", "all_custom_bpy_missing", detail="LLM returned no valid bpy snippets.")
        return enriched
    finally:
        router.close()


def _evaluate_shots_with_vision(
    shots: list[dict[str, Any]],
    preview_by_id: dict[str, Path],
    out_by_id: dict[str, dict[str, Any]],
    settings: Settings,
) -> dict[str, dict[str, Any]]:
    """Run Gemini Vision critic over actual rendered Blender previews for story match & brightness."""
    if not settings.gemini_api_key:
        return {}
    imgs: list[Path] = []
    desc_lines: list[str] = []
    idx_to_sid: dict[int, str] = {}
    for s in shots:
        sid = s["shot_id"]
        p = preview_by_id.get(sid)
        if not p or not p.exists():
            continue
        idx = len(imgs) + 1
        imgs.append(p)
        idx_to_sid[idx] = sid
        info = out_by_id.get(sid, {})
        desc_lines.append(
            f"Image {idx} -> {sid} (custom_bpy_ok={info.get('custom_used', False)}, err={info.get('custom_error', '')}): "
            f"narration={s.get('narration', '')!r} | expected_hero={s.get('hero_mechanic', '')!r}"
        )
    if not imgs:
        return {}

    router = LLMRouter(settings)
    try:
        sys_p = (
            "You are a ruthless Visual QA Director for viral 3D YouTube Shorts. "
            "Inspect each rendered preview image strictly against its narration and expected hero mechanic. "
            "Reject scenes that are too dark/muddy, show generic substitute cones/blobs instead of the actual story object, "
            "or look identical to adjacent shots."
        )
        usr_p = (
            "Evaluate every image below on Story Match, Brightness/Clarity, and Distinctness (score 0-100; <75 fails):\n"
            + "\n".join(desc_lines)
            + "\n\nReturn STRICT JSON:\n"
            "{\"shots\": [{\"shot_id\": \"shot_01\", \"score\": 85, \"passed\": true, \"issue\": \"\", \"fix_hint\": \"\"}]}"
        )
        text, _ = router.complete_text_with_images(sys_p, usr_p, imgs)
        import re as _re

        m = _re.search(r"\{.*\}", text or "", flags=_re.DOTALL)
        if not m:
            return {}
        parsed = json.loads(m.group(0))
        out: dict[str, dict[str, Any]] = {}
        for item in parsed.get("shots", []):
            if isinstance(item, dict) and item.get("shot_id"):
                out[str(item["shot_id"])] = item
        return out
    except Exception as exc:
        record_fallback("blender_vision_qa", "vision_critique_failed", severity=MINOR, detail=f"{type(exc).__name__}: {exc}")
        return {}
    finally:
        router.close()


def _repair_shots_bpy(
    bad_shots: list[dict[str, Any]],
    critique_by_id: dict[str, dict[str, Any]],
    out_by_id: dict[str, dict[str, Any]],
    preview_by_id: dict[str, Path],
    settings: Settings,
) -> dict[str, str]:
    """Repair failing/rejected Blender shot code in small batches using error + Vision critique."""
    if not (bad_shots and (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key)):
        return {}
    router = LLMRouter(settings)
    repaired: dict[str, str] = {}
    try:
        sys_p = (
            "You are repairing failed/rejected Blender 5.x shot snippets. "
            + _BPY_HELPERS_GUIDE
        )
        for i in range(0, len(bad_shots), 4):
            chunk = bad_shots[i : i + 4]
            imgs: list[Path] = []
            blocks: list[str] = []
            for s in chunk:
                sid = s["shot_id"]
                crit = critique_by_id.get(sid, {})
                info = out_by_id.get(sid, {})
                img = preview_by_id.get(sid)
                if img and img.exists() and len(imgs) < 4:
                    imgs.append(img)
                blocks.append(
                    f"SHOT {sid}:\n"
                    f"narration: {s.get('narration', '')}\n"
                    f"expected_hero: {s.get('hero_mechanic', '')}\n"
                    f"blender_error: {info.get('custom_error', '')}\n"
                    f"vision_issue: {crit.get('issue', 'generic or dark scene')}\n"
                    f"fix_hint: {crit.get('fix_hint', 'use add_box/add_sphere/add_cyl/add_torus/add_text to build exact story objects')}\n"
                    f"previous_code:\n{(s.get('custom_bpy') or '# none')[:500]}"
                )
            usr_p = (
                "Fix the shots below using the `add_*` and `mk_mat` helpers so EVERY shot builds unmistakable, "
                "bright, story-accurate 3D geometry without errors:\n\n"
                + "\n\n".join(blocks)
                + "\n\nOutput === SHOT shot_XX === ... === END SHOT === blocks only."
            )
            try:
                if imgs and settings.gemini_api_key:
                    text, _ = router.complete_text_with_images(sys_p, usr_p, imgs)
                else:
                    text, _ = router.complete_text(sys_p, usr_p)
                by_shot = _parse_shot_bpy_blocks(text)
                for s in chunk:
                    code = by_shot.get(s["shot_id"])
                    if isinstance(code, str) and ("add_" in code or "bpy.ops." in code):
                        try:
                            compile(code, f"<{s['shot_id']}_repair>", "exec")
                            repaired[s["shot_id"]] = code
                        except SyntaxError:
                            pass
            except Exception as exc:
                record_fallback("blender_repair", f"repair_batch_{i}_failed", severity=MINOR, detail=f"{type(exc).__name__}: {exc}")
        return repaired
    finally:
        router.close()


def _render_hud_png(hud_badge: str, accent_color: str, width: int, height: int, out_png: Path) -> Path:
    """Render a crisp interactive 1080x1920 RGBA HUD bracket + top callout pill for CG clips."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    hx = (accent_color or "#00e5ff").lstrip("#")
    if len(hx) == 6:
        ac = (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16), 210)
    else:
        ac = (0, 229, 255, 210)

    pad = int(width * 0.05)
    br = int(width * 0.045)
    top_y = int(height * 0.09)
    bot_y = int(height * 0.72)
    lw = max(3, int(width * 0.0035))

    # Corner scanner brackets
    for seg in (
        [(pad, top_y + br), (pad, top_y), (pad + br, top_y)],
        [(width - pad - br, top_y), (width - pad, top_y), (width - pad, top_y + br)],
        [(pad, bot_y - br), (pad, bot_y), (pad + br, bot_y)],
        [(width - pad - br, bot_y), (width - pad, bot_y), (width - pad, bot_y - br)],
    ):
        draw.line(seg, fill=ac, width=lw)

    badge = (hud_badge or "").strip()[:32]
    if badge:
        f_size = max(22, int(width * 0.032))
        try:
            font = ImageFont.truetype("arialbd.ttf", f_size)
        except Exception:
            font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), badge, font=font)
        tw = bbox[2] - bbox[0]
        box_w = min(width - pad * 2, tw + int(f_size * 1.9))
        box_h = int(f_size * 1.85)
        bx = pad + int(width * 0.015)
        by = int(height * 0.115)
        draw.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=12, fill=(8, 14, 26, 200), outline=ac, width=lw)
        dot_r = max(5, int(f_size * 0.22))
        cx, cy = bx + int(f_size * 0.68), by + box_h // 2
        draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=ac)
        draw.text((bx + int(f_size * 1.25), by + (box_h - f_size) // 2 - 2), badge, font=font, fill=(255, 255, 255, 250))

    img.save(out_png, "PNG")
    return out_png


def _build_blender_batch_script(
    shots: list[dict[str, Any]],
    assets_dir: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    cg_fps: int = 24,
    eevee_samples: int = 12,
) -> str:
    """Generate a single self-contained Blender 5.3.1 Python batch script for all shots."""
    shots_json = json.dumps(shots)
    assets_dir_str = str(assets_dir.resolve())
    return f"""
import bpy, math, random, json
import mathutils
from pathlib import Path
from mathutils import Vector, Euler

SHOTS = json.loads({json.dumps(shots_json)})
ASSETS_DIR = Path({json.dumps(assets_dir_str)})
ASSETS_DIR.mkdir(parents=True, exist_ok=True)
WIDTH = {int(width)}
HEIGHT = {int(height)}
CG_FPS = {int(cg_fps)}
SAMPLES = {int(eevee_samples)}

def hex_to_rgba(hx, alpha=1.0):
    hx = (hx or '#00d4ff').lstrip('#')
    if len(hx) != 6:
        return (0.0, 0.83, 1.0, alpha)
    r, g, b = int(hx[0:2], 16)/255.0, int(hx[2:4], 16)/255.0, int(hx[4:6], 16)/255.0
    return (r, g, b, alpha)

def _rgba(c, a=1.0):
    if c is None:
        return (0.2, 0.4, 0.7, a)
    c = tuple(c)
    if len(c) == 3:
        return (float(c[0]), float(c[1]), float(c[2]), float(a))
    if len(c) >= 4:
        return (float(c[0]), float(c[1]), float(c[2]), float(c[3]))
    return (0.2, 0.4, 0.7, a)

def mk_mat(name, base=(0.2, 0.4, 0.7, 1.0), metallic=0.1, roughness=0.45, emit=None, emit_strength=0.0, alpha=1.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get('Principled BSDF')
    if bsdf:
        bsdf.inputs['Base Color'].default_value = _rgba(base, alpha)
        if 'Metallic' in bsdf.inputs:
            bsdf.inputs['Metallic'].default_value = float(metallic)
        if 'Roughness' in bsdf.inputs:
            bsdf.inputs['Roughness'].default_value = float(roughness)
        if 'Alpha' in bsdf.inputs and alpha < 1.0:
            bsdf.inputs['Alpha'].default_value = float(alpha)
        if emit and emit_strength > 0.0 and 'Emission Color' in bsdf.inputs:
            bsdf.inputs['Emission Color'].default_value = _rgba(emit, 1.0)
            bsdf.inputs['Emission Strength'].default_value = min(float(emit_strength), 2.2)
    return mat

def smooth_obj(obj):
    if obj and obj.type == 'MESH' and obj.data:
        for p in obj.data.polygons:
            p.use_smooth = True

def _finish_obj(obj, rot=(0, 0, 0), mat=None, smooth=True):
    if rot:
        obj.rotation_euler = tuple(float(v) for v in rot)
    if mat is not None and hasattr(obj.data, 'materials'):
        obj.data.materials.append(mat)
    if smooth:
        smooth_obj(obj)
    return obj

def add_empty(loc=(0, 1.8, 0), rot=(0, 0, 0)):
    bpy.ops.object.empty_add(type='PLAIN_AXES', location=tuple(float(v) for v in loc))
    o = bpy.context.active_object
    if rot:
        o.rotation_euler = tuple(float(v) for v in rot)
    return o

def add_box(loc=(0, 1.8, 0), scale=(1, 1, 1), rot=(0, 0, 0), mat=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=tuple(float(v) for v in loc))
    o = bpy.context.active_object
    o.scale = tuple(float(v) for v in scale)
    return _finish_obj(o, rot=rot, mat=mat, smooth=False)

def add_sphere(loc=(0, 1.8, 0), r=0.5, scale=(1, 1, 1), mat=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=28, ring_count=18, radius=float(r), location=tuple(float(v) for v in loc))
    o = bpy.context.active_object
    o.scale = tuple(float(v) for v in scale)
    return _finish_obj(o, mat=mat, smooth=True)

def add_cyl(loc=(0, 1.8, 0), r=0.3, depth=1.0, rot=(0, 0, 0), mat=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=float(r), depth=float(depth), location=tuple(float(v) for v in loc))
    o = bpy.context.active_object
    return _finish_obj(o, rot=rot, mat=mat, smooth=True)

def add_cone(loc=(0, 1.8, 0), r1=0.4, r2=0.0, depth=1.0, rot=(0, 0, 0), mat=None):
    bpy.ops.mesh.primitive_cone_add(vertices=20, radius1=float(r1), radius2=float(r2), depth=float(depth), location=tuple(float(v) for v in loc))
    o = bpy.context.active_object
    return _finish_obj(o, rot=rot, mat=mat, smooth=True)

def add_torus(loc=(0, 1.8, 0), major_r=0.8, minor_r=0.06, rot=(0, 0, 0), mat=None):
    bpy.ops.mesh.primitive_torus_add(major_radius=float(major_r), minor_radius=float(minor_r), location=tuple(float(v) for v in loc))
    o = bpy.context.active_object
    return _finish_obj(o, rot=rot, mat=mat, smooth=True)

def add_text(text='10 SEC', loc=(0, 1.5, 1.2), size=0.42, depth=0.06, rot=(math.radians(90), 0, 0), mat=None):
    bpy.ops.object.text_add(location=tuple(float(v) for v in loc))
    o = bpy.context.active_object
    o.data.body = str(text)
    o.data.align_x = 'CENTER'
    o.data.size = float(size)
    o.data.extrude = float(depth)
    return _finish_obj(o, rot=rot, mat=mat, smooth=False)

def setup_world(scene, preset, accent_rgba):
    world = bpy.data.worlds.new('World_' + preset)
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputWorld')
    bg = nt.nodes.new('ShaderNodeBackground')
    palettes = {{
        'deep_ocean':   ((0.035, 0.19, 0.34, 1.0), 2.15),
        'xray_cutaway': ((0.035, 0.06, 0.12, 1.0), 1.65),
        'city_street':  ((0.12,  0.19, 0.32, 1.0), 2.25),
        'space_cosmos': ((0.015, 0.025, 0.065, 1.0), 1.35),
        'sky_altitude': ((0.18,  0.42, 0.78, 1.0), 2.60),
        'interior_lab': ((0.06,  0.09, 0.15, 1.0), 1.85),
    }}
    col, strength = palettes.get(preset, palettes['city_street'])
    bg.inputs['Color'].default_value = col
    bg.inputs['Strength'].default_value = strength
    nt.links.new(bg.outputs['Background'], out.inputs['Surface'])
    world.mist_settings.start = 1.5
    world.mist_settings.depth = 18.0
    world.mist_settings.falloff = 'LINEAR'

def add_lights(preset, accent_rgba):
    # High-contrast 3-point + rim lighting so mobile screens pop cleanly
    bpy.ops.object.light_add(type='AREA', location=(-3.2, -4.4, 5.2))
    key = bpy.context.active_object
    key.data.energy = 1250.0
    key.data.size = 3.5
    key.data.color = (0.85, 0.96, 1.0) if preset == 'deep_ocean' else (1.0, 0.96, 0.90)
    key.rotation_euler = (math.radians(52), 0, math.radians(-30))

    bpy.ops.object.light_add(type='SPOT', location=(3.6, 3.6, 4.4))
    rim = bpy.context.active_object
    rim.data.energy = 2100.0
    rim.data.color = accent_rgba[:3]
    rim.data.spot_size = math.radians(65)
    rim.rotation_euler = (math.radians(-48), 0, math.radians(140))

    bpy.ops.object.light_add(type='AREA', location=(0.0, -3.5, 2.2))
    fill = bpy.context.active_object
    fill.data.energy = 420.0
    fill.data.size = 4.0
    fill.data.color = (0.55, 0.85, 1.0) if preset in ('deep_ocean', 'xray_cutaway') else (1.0, 0.92, 0.82)
    fill.rotation_euler = (math.radians(78), 0, 0)

def build_env_geometry(preset, accent_rgba, seed, hero_mechanic, variant=0):
    rng = random.Random(seed)
    animated = []
    if preset == 'deep_ocean':
        # Displaced rocky trench canyon floor + side walls
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=40, y_subdivisions=40, size=26.0, location=(0, 5.0, -2.0))
        floor = bpy.context.active_object
        for v in floor.data.vertices:
            canyon = max(0.0, (abs(v.co.x) - 2.6) * 0.95)
            rough = math.sin(v.co.x * 1.1) * 0.35 + math.cos(v.co.y * 0.9) * 0.30 + math.sin((v.co.x + v.co.y) * 2.3) * 0.14
            v.co.z += canyon + rough
        floor.data.materials.append(mk_mat('Seabed', (0.03, 0.06, 0.10, 1.0), metallic=0.05, roughness=0.92))
        smooth_obj(floor)

        # Jagged volcanic trench spires
        vent_mat = mk_mat('VentRock', (0.05, 0.06, 0.08, 1.0), roughness=0.94)
        glow_mat = mk_mat('VentGlow', (1.0, 0.38, 0.08, 1.0), emit=(1.0, 0.40, 0.08, 1.0), emit_strength=4.5)
        for vx, vy, sc in [(-2.9, 5.6, 1.5), (2.7, 7.2, 2.0), (-1.8, 9.2, 2.4)]:
            bpy.ops.mesh.primitive_cone_add(vertices=9, radius1=0.75*sc, radius2=0.22*sc, depth=2.2*sc, location=(vx, vy, -1.3 + 0.6*sc))
            sp = bpy.context.active_object
            for v in sp.data.vertices:
                v.co.x += rng.uniform(-0.08, 0.08)
                v.co.y += rng.uniform(-0.08, 0.08)
            sp.data.materials.append(vent_mat)
            bpy.ops.mesh.primitive_ico_sphere_add(radius=0.14*sc, location=(vx, vy, -0.15 + 1.1*sc))
            bpy.context.active_object.data.materials.append(glow_mat)

        show_creatures = (variant % 2 == 1) or any(w in (hero_mechanic or '').lower() for w in ('dark', 'light', 'creature', 'fish', 'abyss', 'beam'))
        if show_creatures and variant != 0:
            # Bioluminescent deep-sea jellyfish & glowing abyssal orbs (distinct from Shot 1 sub!)
            jelly_mat = mk_mat('JellyGlow', (0.15, 0.85, 1.0, 1.0), emit=(0.15, 0.85, 1.0, 1.0), emit_strength=3.5)
            for jx, jy, jz, jsc in [(-0.7, 2.2, 0.6, 0.55), (0.85, 3.0, -0.1, 0.42), (0.1, 4.2, 1.1, 0.35)]:
                bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, radius=jsc, location=(jx, jy, jz))
                cap = bpy.context.active_object
                cap.scale = (1.0, 1.0, 0.58)
                cap.data.materials.append(jelly_mat)
                smooth_obj(cap)
                animated.append(('bob', cap))
        else:
            # Hero research submersible with hull ribs, twin fins, tower, viewport & propeller
            bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.0, 2.1, 0.35))
            sub_root = bpy.context.active_object
            sub_root.rotation_euler = (0.0, math.radians(-8), math.radians(-26))
            animated.append(('bob', sub_root))

            bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=20, radius=0.92, location=(0.0, 0.0, 0.0))
            hull = bpy.context.active_object
            hull.scale = (1.45, 0.66, 0.62)
            hull.data.materials.append(mk_mat('SubYellow', (0.96, 0.65, 0.05, 1.0), metallic=0.58, roughness=0.24))
            smooth_obj(hull)
            hull.parent = sub_root

            dark_trim = mk_mat('SubTrim', (0.12, 0.16, 0.22, 1.0), metallic=0.72, roughness=0.28)
            for rx in (-0.48, 0.0, 0.48):
                bpy.ops.mesh.primitive_torus_add(major_radius=0.58 if abs(rx) > 0.1 else 0.63, minor_radius=0.03, location=(rx, 0.0, 0.0))
                rib = bpy.context.active_object
                rib.rotation_euler = (0, math.radians(90), 0)
                rib.data.materials.append(dark_trim)
                smooth_obj(rib)
                rib.parent = sub_root

            bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.24, depth=0.45, location=(0.08, 0.0, 0.62))
            tower = bpy.context.active_object
            tower.data.materials.append(dark_trim)
            smooth_obj(tower)
            tower.parent = sub_root

            bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, radius=0.32, location=(-1.16, 0.0, 0.0))
            dome = bpy.context.active_object
            dome.data.materials.append(mk_mat('SubGlass', (0.25, 0.90, 1.0, 1.0), metallic=0.1, roughness=0.05, emit=(0.18, 0.85, 1.0, 1.0), emit_strength=3.6))
            smooth_obj(dome)
            dome.parent = sub_root

            bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.16, depth=0.26, location=(1.30, 0.0, 0.0))
            prop = bpy.context.active_object
            prop.rotation_euler = (0.0, math.radians(90), 0.0)
            prop.data.materials.append(mk_mat('PropMetal', (0.78, 0.82, 0.88, 1.0), metallic=0.92, roughness=0.18))
            smooth_obj(prop)
            prop.parent = sub_root

    elif preset == 'xray_cutaway':
        # Scientific X-ray pressure/mechanics cutaway chamber (clean solid rings, zero hashed alpha noise)
        bpy.ops.mesh.primitive_plane_add(size=24.0, location=(0, 3.0, -1.8))
        g = bpy.context.active_object
        g.data.materials.append(mk_mat('DarkFloor', (0.03, 0.04, 0.06, 1.0), metallic=0.4, roughness=0.3))

        # Ribbed X-ray cutaway frame rings so core is 100% crisp and visible
        rib_mat = mk_mat('CutawayRib', (0.16, 0.34, 0.52, 1.0), metallic=0.82, roughness=0.20)
        for rx in (-0.95, -0.32, 0.32, 0.95):
            bpy.ops.mesh.primitive_torus_add(major_radius=1.08, minor_radius=0.055, location=(rx, 1.8, 0.35))
            rib = bpy.context.active_object
            rib.rotation_euler = (0, math.radians(90), 0)
            rib.data.materials.append(rib_mat)
            smooth_obj(rib)

        # Inner core reacting to pressure / physics
        bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=24, radius=0.68, location=(0.0, 1.8, 0.35))
        core = bpy.context.active_object
        core.data.materials.append(mk_mat('CoreMat', accent_rgba, metallic=0.35, roughness=0.22, emit=accent_rgba, emit_strength=2.6))
        smooth_obj(core)
        animated.append(('crush_pulse', core))

        # 6 Inward glowing force/pressure arrows pointing dead-center toward core
        arrow_mat = mk_mat('ForceArrow', (1.0, 0.18, 0.14, 1.0), emit=(1.0, 0.18, 0.14, 1.0), emit_strength=4.5)
        for k in range(6):
            ang = k * (math.pi * 2 / 6)
            ax = math.cos(ang) * 1.68
            az = 0.35 + math.sin(ang) * 1.48
            bpy.ops.mesh.primitive_cone_add(vertices=18, radius1=0.16, radius2=0.0, depth=0.58, location=(ax, 1.8, az))
            arr = bpy.context.active_object
            inward_vec = Vector((-math.cos(ang), 0.0, -math.sin(ang)))
            arr.rotation_euler = inward_vec.to_track_quat('Z', 'Y').to_euler()
            arr.data.materials.append(arrow_mat)
            smooth_obj(arr)
            animated.append(('arrow_inward', (arr, ang)))

    elif preset == 'space_cosmos':
        # Planet + glowing rings + asteroid field
        bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=24, radius=1.55, location=(0.2, 3.8, 0.5))
        planet = bpy.context.active_object
        planet.data.materials.append(mk_mat('Planet', (0.14, 0.36, 0.72, 1.0), roughness=0.55, emit=accent_rgba, emit_strength=0.35))
        animated.append(('spin', planet))

        bpy.ops.mesh.primitive_torus_add(major_radius=2.55, minor_radius=0.08, location=(0.2, 3.8, 0.5))
        ring = bpy.context.active_object
        ring.rotation_euler = (math.radians(68), math.radians(18), 0)
        ring.data.materials.append(mk_mat('RingMat', accent_rgba, emit=accent_rgba, emit_strength=2.5))

        star_mat = mk_mat('StarMat', (1.0, 0.96, 0.85, 1.0), emit=(1.0, 0.96, 0.85, 1.0), emit_strength=5.0)
        for _ in range(45):
            bpy.ops.mesh.primitive_ico_sphere_add(radius=rng.uniform(0.02, 0.05), location=(rng.uniform(-6, 6), rng.uniform(5, 14), rng.uniform(-3, 5)))
            bpy.context.active_object.data.materials.append(star_mat)

    elif preset == 'sky_altitude':
        # High-altitude clouds + streamlined fuselage section
        cloud_mat = mk_mat('Cloud', (0.92, 0.95, 1.0, 1.0), roughness=0.95)
        for _ in range(18):
            bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=rng.uniform(0.6, 1.4), location=(rng.uniform(-5, 5), rng.uniform(2, 11), rng.uniform(-2.2, -0.8)))
            c = bpy.context.active_object
            c.scale = (1.6, 1.1, 0.45)
            c.data.materials.append(cloud_mat)
        bpy.ops.mesh.primitive_cylinder_add(vertices=28, radius=0.65, depth=4.2, location=(0.0, 2.2, 0.6))
        fuselage = bpy.context.active_object
        fuselage.rotation_euler = (math.radians(12), math.radians(82), math.radians(-14))
        fuselage.data.materials.append(mk_mat('PlaneMetal', (0.88, 0.91, 0.95, 1.0), metallic=0.82, roughness=0.22))
        animated.append(('bob', fuselage))

    else:
        # city_street / interior_lab: architectural skyline/blocks, wet asphalt, streetlamps, hero monolith/clock
        bpy.ops.mesh.primitive_plane_add(size=28.0, location=(0, 4.0, -1.2))
        road = bpy.context.active_object
        road.data.materials.append(mk_mat('WetAsphalt', (0.04, 0.045, 0.055, 1.0), metallic=0.25, roughness=0.18))

        b_mat = mk_mat('Building', (0.09, 0.11, 0.15, 1.0), roughness=0.75)
        win_mat = mk_mat('WinGlow', (1.0, 0.82, 0.42, 1.0), emit=(1.0, 0.82, 0.42, 1.0), emit_strength=3.5)
        for bx, by, bh in [(-3.2, 6.0, 5.0), (3.1, 6.4, 5.6), (-4.0, 10.0, 7.2), (3.8, 10.5, 6.8), (0.2, 12.0, 8.0)]:
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bx, by, -1.2 + bh/2))
            b = bpy.context.active_object
            b.scale = (1.8, 1.8, bh)
            b.data.materials.append(b_mat)
            # Glowing accent strip on building
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bx, by - 0.92, -1.2 + bh * 0.65))
            w = bpy.context.active_object
            w.scale = (1.2, 0.06, 0.25)
            w.data.materials.append(win_mat)

        # Suspended hero timepiece/orb in foreground if time/freeze/lab
        bpy.ops.mesh.primitive_torus_add(major_radius=0.65, minor_radius=0.07, location=(0.0, 1.7, 0.45))
        ring = bpy.context.active_object
        ring.rotation_euler = (math.radians(90), 0, 0)
        ring.data.materials.append(mk_mat('HeroRing', accent_rgba, metallic=0.7, roughness=0.2, emit=accent_rgba, emit_strength=2.8))
        animated.append(('spin', ring))

    return animated

def load_blend_material(mat_blend):
    if not mat_blend:
        return None
    p = Path(mat_blend)
    if not p.exists():
        return None
    try:
        with bpy.data.libraries.load(str(p), link=False) as (data_from, data_to):
            if data_from.materials:
                data_to.materials = [data_from.materials[0]]
        for m in data_to.materials:
            if m is not None:
                return m
    except Exception:
        pass
    return None

def append_blend_assets(blend_paths):
    imported = []
    for idx, bp in enumerate(blend_paths or []):
        p = Path(bp)
        if not p.exists():
            continue
        try:
            with bpy.data.libraries.load(str(p), link=False) as (data_from, data_to):
                data_to.objects = list(data_from.objects)
            meshes = []
            for o in data_to.objects:
                if o is not None:
                    bpy.context.scene.collection.objects.link(o)
                    if o.type == 'MESH':
                        meshes.append(o)
            if not meshes:
                continue
            bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.0 if idx == 0 else (-2.1 if idx % 2 == 1 else 2.1), 2.35 + idx * 1.4, -1.15))
            root = bpy.context.active_object
            max_span = 0.01
            min_z = 999.0
            for m in meshes:
                if m.parent is None:
                    m.parent = root
                for corner in m.bound_box:
                    wc = m.matrix_world @ Vector(corner)
                    min_z = min(min_z, wc.z)
                max_span = max(max_span, max(m.dimensions))
            target_size = 2.35 if idx == 0 else 3.2
            s = target_size / max_span if max_span > 0.05 else 1.0
            root.scale = (s, s, s)
            root.rotation_euler = (0.0, 0.0, math.radians(-28 if idx == 0 else 15))
            # Ground flush on z=-1.35 based on world-scaled bounding bottom
            if min_z < 900.0:
                root.location.z = -1.35 - (min_z * s)
            imported.append(root)
        except Exception:
            pass
    return imported

def build_env_backdrop(preset, accent_rgba, seed, material_blend=None):
    rng = random.Random(seed + 77)
    floor_mat = load_blend_material(material_blend)
    if preset == 'deep_ocean':
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=36, y_subdivisions=36, size=28.0, location=(0, 6.0, -1.85))
        floor = bpy.context.active_object
        for v in floor.data.vertices:
            canyon = max(0.0, (abs(v.co.x) - 2.8) * 0.90)
            v.co.z += canyon + math.sin(v.co.x * 1.1) * 0.30 + math.cos(v.co.y * 0.9) * 0.25
        floor.data.materials.append(floor_mat or mk_mat('SeabedBg', (0.05, 0.11, 0.18, 1.0), metallic=0.05, roughness=0.88))
        smooth_obj(floor)
        vent_mat = mk_mat('BgVent', (0.08, 0.10, 0.14, 1.0), roughness=0.92)
        glow_mat = mk_mat('BgVentGlow', (1.0, 0.45, 0.12, 1.0), emit=(1.0, 0.45, 0.12, 1.0), emit_strength=3.5)
        for vx, vy, sc in [(-3.4, 7.5, 1.4), (3.3, 8.8, 1.8), (-2.2, 12.0, 2.2)]:
            add_cone((vx, vy, -1.3 + 0.6*sc), r1=0.75*sc, r2=0.22*sc, depth=2.1*sc, mat=vent_mat)
            add_sphere((vx, vy, -0.2 + 1.1*sc), r=0.14*sc, mat=glow_mat)
    elif preset in ('xray_cutaway', 'interior_lab'):
        add_box((0, 6.0, -1.55), (28.0, 28.0, 0.1), mat=mk_mat('LabFloor', (0.05, 0.08, 0.14, 1.0), metallic=0.45, roughness=0.22))
        grid_mat = mk_mat('LabGrid', accent_rgba, emit=accent_rgba, emit_strength=2.4)
        for gx in (-3.0, -1.5, 0.0, 1.5, 3.0):
            add_box((gx, 6.0, -1.49), (0.04, 18.0, 0.02), mat=grid_mat)
        for gy in (1.0, 3.5, 6.0, 8.5, 11.0):
            add_box((0.0, gy, -1.49), (12.0, 0.04, 0.02), mat=grid_mat)
        pil_mat = mk_mat('LabPillar', (0.14, 0.18, 0.28, 1.0), metallic=0.6, roughness=0.35)
        for px in (-3.6, 3.6):
            add_cyl((px, 7.5, 1.2), r=0.28, depth=6.0, mat=pil_mat)
    elif preset == 'space_cosmos':
        star_mat = mk_mat('BgStar', (1.0, 0.96, 0.88, 1.0), emit=(1.0, 0.96, 0.88, 1.0), emit_strength=4.5)
        for _ in range(42):
            add_sphere((rng.uniform(-6.5, 6.5), rng.uniform(7.0, 16.0), rng.uniform(-2.5, 5.5)), r=rng.uniform(0.025, 0.055), mat=star_mat)
        add_box((0, 6.0, -2.2), (28.0, 28.0, 0.1), mat=mk_mat('CosmosFloor', (0.02, 0.03, 0.07, 1.0), metallic=0.6, roughness=0.3))
    elif preset == 'sky_altitude':
        cloud_mat = mk_mat('BgCloud', (0.94, 0.96, 1.0, 1.0), roughness=0.92)
        for _ in range(16):
            add_sphere((rng.uniform(-5.5, 5.5), rng.uniform(4.5, 13.5), rng.uniform(-2.0, -0.5)), r=rng.uniform(0.55, 1.25), scale=(1.7, 1.1, 0.45), mat=cloud_mat)
    else:
        # city_street: wet asphalt road + yellow lane dashes + skyline buildings + warm window bands + streetlamps
        add_box((0, 6.0, -1.45), (30.0, 30.0, 0.12), mat=floor_mat or mk_mat('BgAsphalt', (0.07, 0.08, 0.11, 1.0), metallic=0.25, roughness=0.25))
        stripe_mat = mk_mat('LaneDash', (1.0, 0.82, 0.18, 1.0), emit=(1.0, 0.82, 0.18, 1.0), emit_strength=1.8)
        for sy in (0.5, 2.5, 4.5, 6.5, 8.5, 10.5):
            add_box((0.0, sy, -1.38), (0.14, 1.05, 0.02), mat=stripe_mat)
        b_mat = mk_mat('CityBldg', (0.15, 0.19, 0.27, 1.0), roughness=0.65)
        w_mat = mk_mat('CityWin', (1.0, 0.86, 0.48, 1.0), emit=(1.0, 0.86, 0.48, 1.0), emit_strength=2.6)
        for bx, by, bh in [(-3.6, 7.2, 5.2), (3.5, 7.6, 5.8), (-4.4, 11.2, 7.4), (4.2, 11.6, 6.8), (0.4, 14.5, 8.2)]:
            add_box((bx, by, -1.4 + bh/2), (1.9, 1.9, bh), mat=b_mat)
            for wz in (0.35, 0.58, 0.78):
                add_box((bx, by - 0.97, -1.4 + bh * wz), (1.25, 0.05, 0.24), mat=w_mat)
        pole_mat = mk_mat('LampPole', (0.28, 0.32, 0.38, 1.0), metallic=0.8)
        bulb_mat = mk_mat('LampBulb', (1.0, 0.90, 0.60, 1.0), emit=(1.0, 0.90, 0.60, 1.0), emit_strength=5.0)
        for lx, ly in [(-2.3, 4.2), (2.3, 6.4)]:
            add_cyl((lx, ly, 0.6), r=0.05, depth=4.0, mat=pole_mat)
            add_sphere((lx * 0.85, ly, 2.55), r=0.14, mat=bulb_mat)

def import_glbs(glb_paths):
    imported = []
    for idx, gp in enumerate(glb_paths or []):
        p = Path(gp)
        if not p.exists():
            continue
        before = set(bpy.data.objects)
        try:
            bpy.ops.import_scene.gltf(filepath=str(p))
            new_objs = [o for o in bpy.data.objects if o not in before and o.type == 'MESH']
            if new_objs:
                bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.9 * (1 if idx % 2 == 0 else -1), 2.4, -0.35))
                parent = bpy.context.active_object
                for o in new_objs:
                    o.parent = parent
                # Normalize scale roughly to ~1.4m
                max_dim = max(max(o.dimensions) for o in new_objs if max(o.dimensions) > 0) or 1.0
                if max_dim > 0.01:
                    s = 1.45 / max_dim
                    parent.scale = (s, s, s)
                imported.append(parent)
        except Exception:
            pass
    return imported

def setup_compositor(scene, depth_mode=False):
    scene.use_nodes = True
    tree = getattr(scene, 'node_tree', None)
    if tree is None:
        tree = bpy.data.node_groups.new('Comp', 'CompositorNodeTree')
        scene.compositing_node_group = tree
    tree.nodes.clear()
    rl = tree.nodes.new('CompositorNodeRLayers')
    comp = None
    for ntype in ('CompositorNodeComposite', 'NodeGroupOutput'):
        try:
            comp = tree.nodes.new(ntype)
            break
        except Exception:
            pass
    if comp is not None and comp.bl_idname == 'NodeGroupOutput':
        tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')

    if depth_mode:
        inv = tree.nodes.new('CompositorNodeInvert')
        tree.links.new(rl.outputs['Mist'], inv.inputs['Color'])
        tree.links.new(inv.outputs['Color'], comp.inputs[0])
    else:
        tree.links.new(rl.outputs['Image'], comp.inputs[0])

outputs = []
for s_idx, shot in enumerate(SHOTS):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = WIDTH
    scene.render.resolution_y = HEIGHT
    scene.render.resolution_percentage = 100
    scene.view_layers[0].use_pass_mist = True
    try:
        scene.view_settings.view_transform = 'Standard'
        scene.view_settings.exposure = 0.15
    except Exception:
        pass

    preset = shot.get('env_preset', 'city_street')
    accent = hex_to_rgba(shot.get('accent_color', '#00d4ff'))
    setup_world(scene, preset, accent)
    add_lights(preset, accent)
    build_env_backdrop(preset, accent, 100 + s_idx, material_blend=shot.get('material_blend'))
    imported_blends = append_blend_assets(shot.get('blend_paths', []))
    imported_glbs = import_glbs(shot.get('glb_paths', []))
    animated = []
    if preset in ('deep_ocean', 'sky_altitude', 'space_cosmos'):
        for imp in imported_blends + imported_glbs:
            animated.append(('bob', imp))
    before_custom = len(bpy.data.objects)
    custom_bpy = shot.get('custom_bpy')
    custom_ok = False
    custom_error = ''
    if custom_bpy:
        try:
            _ns = dict(globals())
            _ns.update({{'bpy': bpy, 'math': math, 'random': random, 'mathutils': mathutils, 'Vector': Vector, 'Euler': Euler, 'mk_mat': mk_mat, 'smooth_obj': smooth_obj, 'hex_to_rgba': hex_to_rgba, 'add_empty': add_empty, 'add_box': add_box, 'add_sphere': add_sphere, 'add_cyl': add_cyl, 'add_cone': add_cone, 'add_torus': add_torus, 'add_text': add_text, 'animated': animated, 'accent': accent}})
            exec(custom_bpy, _ns)
            custom_ok = (len(bpy.data.objects) - before_custom) >= 2 or bool(imported_blends or imported_glbs)
            if not custom_ok:
                custom_error = 'custom_bpy added fewer than 2 objects'
        except Exception as _ce:
            custom_ok = False
            custom_error = f'{{type(_ce).__name__}}: {{_ce}}'
    if not custom_ok and not (imported_blends or imported_glbs):
        animated.extend(build_env_geometry(preset, accent, 100 + s_idx, shot.get('hero_mechanic', ''), variant=shot.get('shot_variant', s_idx)))

    # Distinct per-shot camera framing aiming at hero zone (0, 1.8, 0.35)
    cam_angles = [
        ((0.0, -3.2, 0.9), (math.radians(82), 0, 0)),
        ((-1.3, -2.9, 1.25), (math.radians(78), 0, math.radians(-22))),
        ((1.35, -2.7, 0.70), (math.radians(86), 0, math.radians(24))),
        ((0.0, -3.8, 1.65), (math.radians(74), 0, 0)),
    ]
    c_loc, c_rot = cam_angles[s_idx % len(cam_angles)]
    bpy.ops.object.camera_add(location=c_loc, rotation=c_rot)
    cam = bpy.context.active_object
    cam.data.lens = 28.0
    cam.data.dof.use_dof = True
    cam.data.dof.focus_distance = 4.8
    cam.data.dof.aperture_fstop = 4.0
    scene.camera = cam

    sid = shot['shot_id']
    mode = shot.get('mode', 'depth_parallax')
    if mode == 'blender_cg':
        # Render CG sequences at 720x1280 @ 18fps (5x faster) and upscale cleanly via FFmpeg
        scene.render.resolution_x = max(540, int(round(WIDTH * 0.667)))
        scene.render.resolution_y = max(960, int(round(HEIGHT * 0.667)))
        if hasattr(scene, 'eevee') and hasattr(scene.eevee, 'taa_render_samples'):
            scene.eevee.taa_render_samples = max(4, SAMPLES // 3)
        setup_compositor(scene, depth_mode=False)
        n_frames = max(12, int(round(float(shot.get('duration', 2.5)) * CG_FPS)))
        scene.frame_start = 1
        scene.frame_end = n_frames
        # Camera dolly / orbit keyframes
        cam.location = (-0.55, -3.6, 1.05)
        cam.rotation_euler = (math.radians(81), 0, math.radians(-8))
        cam.keyframe_insert(data_path='location', frame=1)
        cam.keyframe_insert(data_path='rotation_euler', frame=1)
        cam.location = (0.45, -2.55, 0.78)
        cam.rotation_euler = (math.radians(84), 0, math.radians(7))
        cam.keyframe_insert(data_path='location', frame=n_frames)
        cam.keyframe_insert(data_path='rotation_euler', frame=n_frames)

        # Animate hero objects
        for kind, target in animated:
            if kind == 'bob':
                base_z = target.location.z
                for f, dz in [(1, 0.0), (n_frames // 2, 0.22), (n_frames, -0.05)]:
                    target.location.z = base_z + dz
                    target.keyframe_insert(data_path='location', frame=f)
            elif kind == 'spin':
                target.rotation_euler.z = 0.0
                target.keyframe_insert(data_path='rotation_euler', frame=1)
                target.rotation_euler.z = math.pi * 1.5
                target.keyframe_insert(data_path='rotation_euler', frame=n_frames)
            elif kind == 'crush_pulse':
                target.scale = (1.0, 1.0, 1.0)
                target.keyframe_insert(data_path='scale', frame=1)
                target.scale = (0.62, 0.62, 0.62)
                target.keyframe_insert(data_path='scale', frame=n_frames)
            elif kind == 'arrow_inward':
                arr, ang = target
                arr.location = (math.cos(ang) * 1.95, 1.8, 0.35 + math.sin(ang) * 1.65)
                arr.keyframe_insert(data_path='location', frame=1)
                arr.location = (math.cos(ang) * 1.15, 1.8, 0.35 + math.sin(ang) * 0.95)
                arr.keyframe_insert(data_path='location', frame=n_frames)

        cg_dir = ASSETS_DIR / f'{{sid}}_cg'
        cg_dir.mkdir(parents=True, exist_ok=True)
        scene.render.filepath = str(cg_dir / 'f_')
        bpy.ops.render.render(animation=True)
        mid_idx = max(1, n_frames // 2)
        prev_png = str(cg_dir / f'f_{{mid_idx:04d}}.png')
        outputs.append({{'shot_id': sid, 'mode': 'blender_cg', 'frames_dir': str(cg_dir), 'fps': CG_FPS, 'preview': prev_png, 'custom_used': custom_ok, 'custom_error': custom_error}})
    else:
        if hasattr(scene, 'eevee') and hasattr(scene.eevee, 'taa_render_samples'):
            scene.eevee.taa_render_samples = SAMPLES
        plate_path = ASSETS_DIR / f'{{sid}}_plate.png'
        depth_path = ASSETS_DIR / f'{{sid}}_depth.png'
        setup_compositor(scene, depth_mode=False)
        scene.render.filepath = str(plate_path)
        bpy.ops.render.render(write_still=True)

        if hasattr(scene, 'eevee') and hasattr(scene.eevee, 'taa_render_samples'):
            scene.eevee.taa_render_samples = 1
        setup_compositor(scene, depth_mode=True)
        scene.render.filepath = str(depth_path)
        bpy.ops.render.render(write_still=True)
        outputs.append({{'shot_id': sid, 'mode': 'depth_parallax', 'plate': str(plate_path), 'depth': str(depth_path), 'preview': str(plate_path), 'custom_used': custom_ok, 'custom_error': custom_error}})

_RESULT['outputs'] = outputs
"""


def render_hybrid_cinema_video(
    shot_plan: dict[str, Any],
    work_dir: Path,
    out_mp4: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    eevee_samples: int = 12,
    settings: Settings | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Render all Hybrid 3D + 2.5D shots in Blender + WebGL2 and assemble raw MP4."""
    cfg = settings or Settings()
    ffmpeg_bin = str(cfg.resolve_ffmpeg())
    shots = list(shot_plan.get("shots") or [])
    if not shots:
        raise ValueError("Hybrid shot plan has no shots")

    hybrid_dir = work_dir / "hybrid_cinema"
    assets_dir = hybrid_dir / "assets"
    clips_dir = hybrid_dir / "clips"
    assets_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)

    if progress_cb:
        progress_cb(8, 100, f"Authoring bespoke Blender 3D scenes for {len(shots)} shots...")
    shots = _author_custom_bpy_for_shots(shots, cfg)

    if progress_cb:
        progress_cb(15, 100, f"Rendering {len(shots)} Blender 3D EEVEE plates & simulations...")

    batch_py = _build_blender_batch_script(
        shots,
        assets_dir,
        width=width,
        height=height,
        cg_fps=18,
        eevee_samples=eevee_samples,
    )
    bl_res = run_blender_script(batch_py, timeout_sec=max(480, len(shots) * 180))
    if not bl_res.get("ok"):
        raise RuntimeError(f"Blender batch render failed: {bl_res.get('error')} | {bl_res.get('trace', '')[-300:]}")

    out_by_id = {item["shot_id"]: item for item in (bl_res.get("outputs") or [])}

    # Vision QA & Auto-Repair Loop (up to 2 repair rounds on shots that failed custom_bpy or scored <75)
    vision_history: list[dict[str, Any]] = []
    for repair_round in range(2):
        preview_by_id: dict[str, Path] = {}
        for s in shots:
            sid = s["shot_id"]
            p_str = (out_by_id.get(sid) or {}).get("preview")
            if p_str and Path(p_str).exists():
                preview_by_id[sid] = Path(p_str)
        critique_by_id = _evaluate_shots_with_vision(shots, preview_by_id, out_by_id, cfg)
        bad_shots: list[dict[str, Any]] = []
        for s in shots:
            sid = s["shot_id"]
            info = out_by_id.get(sid, {})
            crit = critique_by_id.get(sid, {})
            low_score = crit and (not crit.get("passed", True) or int(crit.get("score", 85)) < 75)
            if (not info.get("custom_used", False)) or low_score:
                bad_shots.append(s)
        vision_history.append({
            "round": repair_round + 1,
            "critiques": critique_by_id,
            "repaired_ids": [b["shot_id"] for b in bad_shots],
        })
        if not bad_shots:
            break
        if progress_cb:
            progress_cb(34 + repair_round * 5, 100, f"Vision QA repairing {len(bad_shots)} shot(s) (round {repair_round + 1})...")
        repaired_code = _repair_shots_bpy(bad_shots, critique_by_id, out_by_id, preview_by_id, cfg)
        if not repaired_code:
            break
        sub_shots = []
        for idx_s, s in enumerate(shots):
            sid = s["shot_id"]
            if sid in repaired_code:
                shots[idx_s] = {**s, "custom_bpy": repaired_code[sid]}
                sub_shots.append(shots[idx_s])
        if not sub_shots:
            break
        rep_py = _build_blender_batch_script(
            sub_shots,
            assets_dir,
            width=width,
            height=height,
            cg_fps=18,
            eevee_samples=eevee_samples,
        )
        rep_res = run_blender_script(rep_py, timeout_sec=max(240, len(sub_shots) * 150))
        if rep_res.get("ok"):
            for item in rep_res.get("outputs") or []:
                out_by_id[item["shot_id"]] = item

    (hybrid_dir / "hybrid_vision_qa.json").write_text(json.dumps(vision_history, indent=2), encoding="utf-8")
    fallback_shots = [s["shot_id"] for s in shots if not (out_by_id.get(s["shot_id"]) or {}).get("custom_used", False)]
    if fallback_shots:
        record_fallback(
            "blender_bpy",
            "shots_fell_back_to_presets",
            severity=MINOR,
            detail=f"Fallback shots: {', '.join(fallback_shots)}",
        )

    clip_paths: list[Path] = []
    manifest_shots: list[dict[str, Any]] = []

    for idx, shot in enumerate(shots):
        sid = shot["shot_id"]
        info = out_by_id.get(sid)
        if not info:
            raise RuntimeError(f"Missing Blender output for {sid}")
        clip_mp4 = clips_dir / f"{sid}.mp4"
        if progress_cb:
            pct = 45 + int(40 * (idx / max(1, len(shots))))
            progress_cb(pct, 100, f"Compositing {sid} ({info['mode']})...")

        if info["mode"] == "blender_cg":
            frames_dir = Path(info["frames_dir"])
            cg_fps = int(info.get("fps", 18))
            hud_png = assets_dir / f"{sid}_hud.png"
            _render_hud_png(
                str(shot.get("hud_badge", "")),
                str(shot.get("accent_color", "#00e5ff")),
                width,
                height,
                hud_png,
            )
            ff_cg = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-v",
                    "error",
                    "-framerate",
                    str(cg_fps),
                    "-i",
                    str(frames_dir / "f_%04d.png"),
                    "-i",
                    str(hud_png),
                    "-filter_complex",
                    f"[0:v]scale={width}:{height}:flags=lanczos,fps={fps},eq=brightness=0.04:contrast=1.08:saturation=1.14[bg];[bg][1:v]overlay=0:0",
                    "-t",
                    f"{float(shot['duration']):.3f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    str(clip_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if ff_cg.returncode != 0 or not clip_mp4.exists():
                raise RuntimeError(f"FFmpeg encode failed for {sid}: {ff_cg.stderr[-400:]}")
        else:
            render_depth_parallax_shot(
                plate_path=Path(info["plate"]),
                depth_path=Path(info["depth"]),
                out_mp4=clip_mp4,
                duration_sec=float(shot["duration"]),
                width=width,
                height=height,
                fps=fps,
                camera_move=str(shot.get("camera_move", "dolly_push")),
                particles=str(shot.get("particles", "dust")),
                freeze_particles=bool(shot.get("freeze_particles", False)),
                water_amt=0.0025 if shot.get("env_preset") == "deep_ocean" else 0.0,
                hud_badge=str(shot.get("hud_badge", "")),
                accent_color=str(shot.get("accent_color", "#00e5ff")),
                sub_frames=2,
                settings=cfg,
            )
        clip_paths.append(clip_mp4)
        manifest_shots.append({**shot, **info, "clip_mp4": str(clip_mp4)})

    if progress_cb:
        progress_cb(90, 100, "Assembling hybrid 3D + 2.5D master video...")

    concat_txt = hybrid_dir / "concat.txt"
    concat_txt.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in clip_paths),
        encoding="utf-8",
    )
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    ff_cat = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-vf",
            "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-profile:v",
            "high",
            "-level:v",
            "4.1",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_range",
            "tv",
            "-r",
            str(fps),
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if ff_cat.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"Hybrid concat failed: {ff_cat.stderr[-500:]}")

    manifest_path = hybrid_dir / "hybrid_manifest.json"
    manifest_path.write_text(json.dumps({"shots": manifest_shots}, indent=2), encoding="utf-8")
    return {
        "video_path": str(out_mp4),
        "manifest_path": str(manifest_path),
        "shots": manifest_shots,
    }
