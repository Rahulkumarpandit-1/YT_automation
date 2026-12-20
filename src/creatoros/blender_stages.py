"""Phase 2: Universal Multi-Role Blender 5.3 EEVEE Stage Engines.

Provides three domain-general, coordinated 3D world & cutaway engines matching the
`1080x1920` native PNG + AgX quality bar of `ocean_submarine`:
  - `anatomy_cutaway` (Zack D. / Professor Of How translucent body + organ/flow cutaway)
  - `town_street_stage` (BlenderKit/GLB street, cars, signals, lights, GeoNodes trees)
  - `engineering_machine` (validated hero GLB/BLEND inside luminous stage + stress/X-ray rig)
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from creatoros import blender_bridge
from creatoros.blender_doc_scenes import _common_blender_setup, _encode_eevee_frames

MULTI_ROLE_STAGES = {"anatomy_cutaway", "town_street_stage", "engineering_machine", "space_cosmos"}


def pick_stage_for_topic(topic: str, beat_text: str = "", *, settings: Any = None) -> tuple[str | None, Path | None]:
    """Select the strongest multi-role Blender stage (and optional hero asset) for a topic/beat."""
    full = f"{topic} {beat_text}".lower()
    if any(k in full for k in ("submarine", "titanic", "submersible", "ocean implosion")):
        return None, None  # Handled by specialized ocean_submarine coordinator
    if re.search(
        r"\b(?:heart|brain|lungs?|blood|artery|arteries|neuron|human body|sleep|fever|"
        r"stomach|spine|anatomy|body|organs?|dil|dimag|khoon|kidneys?|liver|"
        r"intestines?|gut|bladder|only water)\b|electrolyte|dehydrat",
        full,
    ):
        return "anatomy_cutaway", None
    # Use town_street_stage specifically for underground grid cutaway / traffic signal mechanism beats;
    # broad city skyline/blackout atmosphere renders photorealistically via SDXL 2.5D Depth Parallax.
    beat_low = (beat_text or "").lower()
    if any(k in beat_low for k in ("traffic light", "signal", "underground cable", "grid cable", "intersection", "traffic signal")):
        return "town_street_stage", None
    if any(k in full for k in (
        "space", "sun", "earth", "moon", "mars", "planet", "asteroid", "comet", "galaxy", "orbit",
        "telescope", "hubble", "webb", "jwst", "apollo", "iss", "satellite", "black hole", "cosmos", "suraj",
    )):
        hero = blender_bridge.resolve_or_fetch_3d_asset(f"{beat_text} {topic}", settings=settings) if settings is not None else blender_bridge.find_matching_local_3d_asset(f"{beat_text} {topic}")
        return "space_cosmos", hero
    hero = blender_bridge.resolve_or_fetch_3d_asset(f"{beat_text} {topic}", settings=settings) if settings is not None else blender_bridge.find_matching_local_3d_asset(f"{beat_text} {topic}")
    if any(k in full for k in ("airplane", "aircraft", "plane", "jet", "cabin", "pinhole", "decompress")):
        return "engineering_machine", None  # Uses multi-part beveled airliner + cabin cutaway rig
    if hero is not None and hero.exists() and hero.stat().st_size >= 80 * 1024 and any(
        k in full for k in ("press", "hydraulic", "microscope", "server", "rack", "rocket", "tank", "cylinder", "barrel", "lamborghini", "supercar", "engine", "machine", "car", "vehicle")
    ):
        return "engineering_machine", hero
    return None, None


def stage_shot_plan(
    stage_name: str,
    beat_idx: int,
    total_beats: int,
    narration: str = "",
    visual_objective: str = "",
    *,
    asset_path: Path | None = None,
    used_roles: set[str] | None = None,
    prev_role: str = "",
    prev_organ: str = "",
) -> dict[str, Any]:
    """Compute coordinated role + domain-matched HUD telemetry for one stage beat."""
    txt = f"{narration} {visual_objective}".lower()
    frac = (beat_idx + 1) / max(1, total_beats)

    if stage_name == "anatomy_cutaway":
        if any(k in txt for k in ("brain", "neuro", "dimag", "memory", "sleep", "focus", "clarity")):
            organ = "brain"
        elif any(k in txt for k in ("lung", "breath", "oxygen", "phephde")):
            organ = "lungs"
        elif any(k in txt for k in ("kidney", "sodium", "potassium", "electrolyte", "urine", "filter", "gurda")):
            organ = "kidneys"
        elif any(k in txt for k in ("liver", "glycogen", "ketone", "fat", "detox", "jigar")):
            organ = "liver"
        elif any(k in txt for k in ("intestine", "stomach", "gut", "digest", "pet")):
            organ = "intestine"
        elif any(k in txt for k in ("bladder",)):
            organ = "bladder"
        else:
            organ = "heart"
        if beat_idx == 0:
            role = "organ_hook"
        elif any(k in txt for k in ("flow", "blood", "signal", "electric", "pulse", "impulse", "nerve", "pump", "dhadkan", "nadi", "flush", "filter")):
            role = "blood_impulse"
        elif any(k in txt for k in ("damage", "fail", "clog", "pressure", "rupture", "burst", "block", "danger", "khatam", "attack", "unstable", "fatal", "risk", "shrink")):
            role = "trauma_damage"
        elif beat_idx == total_beats - 1 or any(k in txt for k in ("recover", "heal", "protect", "safe", "balance")):
            role = "recovery_payoff"
        else:
            role = "body_xray"
        if prev_role == role and prev_organ == organ:
            alt_roles = ("blood_impulse", "body_xray", "trauma_damage", "organ_hook", "recovery_payoff")
            role = next((r for r in alt_roles if r != prev_role and (not used_roles or r not in used_roles)), next((r for r in alt_roles if r != prev_role), role))
        telemetry_by_organ = {
            "heart": ("HEART RATE", "BPM", int(round(72 + 85 * (beat_idx / max(1, total_beats)))), int(round(72 + 115 * frac)), "STRESS LOAD", "MMHG", int(round(110 + 95 * (beat_idx / max(1, total_beats)))), int(round(110 + 110 * frac)), 220),
            "brain": ("NEURAL CLARITY", "HZ", int(round(14 + 28 * frac)), int(round(18 + 38 * frac)), "STRESS INDEX", "%", int(round(25 + 45 * frac)), int(round(35 + 50 * frac)), 100),
            "lungs": ("O2 SATURATION", "%", int(round(99 - 14 * frac)), int(round(97 - 18 * frac)), "RESP LOAD", "%", int(round(30 + 48 * frac)), int(round(40 + 52 * frac)), 100),
            "liver": ("GLYCOGEN STORE", "%", max(5, int(round(92 - 75 * frac))), max(2, int(round(78 - 74 * frac))), "KETONE RATE", "%", int(round(10 + 75 * frac)), int(round(20 + 78 * frac)), 100),
            "kidneys": ("FILTRATION", "%", int(round(85 - 35 * frac)), int(round(75 - 42 * frac)), "Na+ / K+ LOSS", "%", int(round(15 + 65 * frac)), int(round(28 + 68 * frac)), 100),
            "intestine": ("ABSORPTION", "%", int(round(40 + 45 * frac)), int(round(55 + 38 * frac)), "WATER FLUX", "%", int(round(50 + 40 * frac)), int(round(65 + 30 * frac)), 100),
            "bladder": ("FLUID VOLUME", "%", int(round(35 + 50 * frac)), int(round(55 + 42 * frac)), "DILUTION", "%", int(round(60 + 35 * frac)), int(round(72 + 25 * frac)), 100),
        }
        l_lbl, l_unit, l_s, l_e, r_lbl, r_unit, r_s, r_e, m_ref = telemetry_by_organ.get(organ, telemetry_by_organ["heart"])
        return {
            "stage_name": "anatomy_cutaway",
            "shot_role": role,
            "organ_focus": organ,
            "hud_left_label": l_lbl,
            "hud_left_unit": l_unit,
            "start_depth_m": l_s,
            "end_depth_m": l_e,
            "hud_right_label": r_lbl,
            "hud_right_unit": r_unit,
            "start_atm": r_s,
            "end_atm": r_e,
            "hud_max_ref": m_ref,
            "callout_text": f"{organ.upper()} CUTAWAY • {role.replace('_', ' ').upper()}",
        }

    if stage_name == "town_street_stage":
        if beat_idx == 0:
            role = "rush_hour_hook"
        elif any(k in txt for k in ("underground", "cable", "grid", "wire", "transformer", "cutaway", "zameen", "power")):
            role = "grid_cutaway"
        elif any(k in txt for k in ("blackout", "dark", "off", "fail", "band", "crash", "collapse", "no light")):
            role = "blackout_wave"
        elif any(k in txt for k in ("signal", "traffic", "red", "green", "light", "car", "jam")):
            role = "signal_malfunction"
        elif beat_idx == total_beats - 1:
            role = "city_recovery"
        else:
            role = "traffic_street_flow"
        load_s = 82 if role != "blackout_wave" else 98
        load_e = 12 if role == "blackout_wave" else int(round(45 + 50 * frac))
        return {
            "stage_name": "town_street_stage",
            "shot_role": role,
            "hud_left_label": "GRID LOAD",
            "hud_left_unit": "MW",
            "start_depth_m": load_s * 10,
            "end_depth_m": load_e * 10,
            "hud_right_label": "TRAFFIC INDEX",
            "hud_right_unit": "%",
            "start_atm": int(round(35 + 50 * frac)),
            "end_atm": int(round(55 + 42 * frac)),
            "hud_max_ref": 1000,
            "callout_text": f"CITY GRID • {role.replace('_', ' ').upper()}",
        }

    if stage_name == "space_cosmos":
        if beat_idx == 0:
            role = "cosmos_hook"
        elif any(k in txt for k in ("impact", "crash", "hit", "collide", "explod", "vanish", "disappear", "black hole")):
            role = "impact_trajectory"
        elif any(k in txt for k in ("orbit", "gravity", "path", "spin", "circle", "rotate")):
            role = "orbital_pass"
        elif beat_idx == total_beats - 1:
            role = "cosmos_payoff"
        else:
            role = "deep_space_scan"
        if prev_role == role:
            alt = ("orbital_pass", "deep_space_scan", "impact_trajectory", "cosmos_hook", "cosmos_payoff")
            role = next((r for r in alt if r != prev_role and (not used_roles or r not in used_roles)), next((r for r in alt if r != prev_role), role))
        label_slug = asset_path.stem.replace("nasa_", "").replace("_", " ").upper()[:18] if asset_path else "DEEP COSMOS"
        return {
            "stage_name": "space_cosmos",
            "shot_role": role,
            "asset_path": str(asset_path) if asset_path else "",
            "hud_left_label": "VELOCITY",
            "hud_left_unit": "KM/S",
            "start_depth_m": int(round(18 + 24 * (beat_idx / max(1, total_beats)))),
            "end_depth_m": int(round(24 + 34 * frac)),
            "hud_right_label": "DISTANCE",
            "hud_right_unit": "M KM",
            "start_atm": int(round(12 + 120 * (beat_idx / max(1, total_beats)))),
            "end_atm": int(round(20 + 150 * frac)),
            "hud_max_ref": 400,
            "callout_text": f"{label_slug} • {role.replace('_', ' ').upper()}",
        }

    # engineering_machine (hero GLB/BLEND inside luminous stage + stress/X-ray rig)
    if beat_idx == 0:
        role = "hero_hook"
    elif any(k in txt for k in ("inside", "internal", "cutaway", "engine", "cabin", "core", "layer")):
        role = "xray_cutaway"
    elif any(k in txt for k in ("break", "tear", "fail", "burst", "explod", "crack", "snap", "collapse")):
        role = "impact_failure"
    elif any(k in txt for k in ("force", "pressure", "wind", "air", "stress", "load", "speed", "push")):
        role = "stress_arrows"
    elif beat_idx == total_beats - 1:
        role = "recovery_payoff"
    else:
        role = "scale_compare"
    label_slug = asset_path.stem.replace("_", " ").upper()[:18] if asset_path else "MECHANISM"
    return {
        "stage_name": "engineering_machine",
        "shot_role": role,
        "asset_path": str(asset_path) if asset_path else "",
        "hud_left_label": "LOAD FORCE",
        "hud_left_unit": "kN",
        "start_depth_m": int(round(120 + 680 * (beat_idx / max(1, total_beats)))),
        "end_depth_m": int(round(200 + 800 * frac)),
        "hud_right_label": "PEAK STRESS",
        "hud_right_unit": "BAR",
        "start_atm": int(round(40 + 280 * (beat_idx / max(1, total_beats)))),
        "end_atm": int(round(65 + 310 * frac)),
        "hud_max_ref": 1000,
        "callout_text": f"{label_slug} • {role.replace('_', ' ').upper()}",
    }


def _resolve_stage_pbr_and_hdri(stage_name: str, *, allow_fetch: bool = False) -> tuple[str, str]:
    """Locate (or zero-key fetch) ambientCG PBR textures + Poly Haven HDRI on `D:\\AIStudio\\3d_vault`."""
    from creatoros.asset_vault import DEFAULT_VAULT_DIR, fetch_ambientcg_material, fetch_polyhaven_hdri

    mat_q = "rock" if stage_name == "space_cosmos" else ("metal" if stage_name == "engineering_machine" else "concrete")
    hdr_q = "night" if stage_name == "space_cosmos" else "studio"
    mats_dir = DEFAULT_VAULT_DIR / "materials"
    hdrs_dir = DEFAULT_VAULT_DIR / "hdris"

    pbr_dir = ""
    if mats_dir.exists():
        for d in sorted(mats_dir.iterdir()):
            if d.is_dir() and any(d.glob("*Color*")):
                pbr_dir = str(d.resolve())
                if mat_q in d.name.lower():
                    break
    if not pbr_dir and allow_fetch:
        got = fetch_ambientcg_material(mat_q)
        if got:
            pbr_dir = str(got.resolve())

    hdri_path = ""
    if hdrs_dir.exists():
        hdrs = sorted(list(hdrs_dir.glob("*.hdr")) + list(hdrs_dir.glob("*.exr")))
        if hdrs:
            hdri_path = str(hdrs[0].resolve())
    if not hdri_path and allow_fetch:
        got_h = fetch_polyhaven_hdri(hdr_q)
        if got_h:
            hdri_path = str(got_h.resolve())

    return pbr_dir, hdri_path


def _bpy_pbr_and_hdri_helpers(pbr_dir: str, hdri_path: str, hdri_strength: float = 0.55) -> str:
    return f"""
_PBR_DIR = {json.dumps(pbr_dir)}
_HDRI_PATH = {json.dumps(hdri_path)}

def _apply_vault_hdri(strength={hdri_strength:.2f}):
    if not _HDRI_PATH or not Path(_HDRI_PATH).exists():
        return False
    try:
        wnt = scene.world.node_tree
        wnodes, wlinks = wnt.nodes, wnt.links
        env = wnodes.new('ShaderNodeTexEnvironment')
        env.image = bpy.data.images.load(_HDRI_PATH, check_existing=True)
        bg_n = wnodes.get('Background')
        if bg_n:
            wlinks.new(env.outputs['Color'], bg_n.inputs[0])
            bg_n.inputs[1].default_value = strength
        return True
    except Exception:
        return False

def _make_vault_pbr_mat(name, fallback_rgba=(0.08, 0.11, 0.16, 1), fallback_rough=0.35, fallback_metal=0.25, uv_scale=4.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; nodes, links = nt.nodes, nt.links
    bsdf = nodes['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = fallback_rgba
    bsdf.inputs['Roughness'].default_value = fallback_rough
    bsdf.inputs['Metallic'].default_value = fallback_metal
    if not _PBR_DIR or not Path(_PBR_DIR).exists():
        return m
    pdir = Path(_PBR_DIR)
    col_f = next(iter(sorted(pdir.glob('*Color*'))), None)
    rgh_f = next(iter(sorted(pdir.glob('*Roughness*'))), None)
    nrm_f = next(iter(sorted(pdir.glob('*NormalGL*'))), None)
    if not col_f:
        return m
    tc = nodes.new('ShaderNodeTexCoord'); mp = nodes.new('ShaderNodeMapping')
    mp.inputs['Scale'].default_value = (uv_scale, uv_scale, uv_scale)
    links.new(tc.outputs['Generated'], mp.inputs['Vector'])
    try:
        img_c = nodes.new('ShaderNodeTexImage'); img_c.image = bpy.data.images.load(str(col_f), check_existing=True)
        links.new(mp.outputs['Vector'], img_c.inputs['Vector'])
        links.new(img_c.outputs['Color'], bsdf.inputs['Base Color'])
    except Exception:
        pass
    if rgh_f:
        try:
            img_r = nodes.new('ShaderNodeTexImage'); img_r.image = bpy.data.images.load(str(rgh_f), check_existing=True)
            img_r.image.colorspace_settings.name = 'Non-Color'
            links.new(mp.outputs['Vector'], img_r.inputs['Vector'])
            links.new(img_r.outputs['Color'], bsdf.inputs['Roughness'])
        except Exception:
            pass
    if nrm_f:
        try:
            img_n = nodes.new('ShaderNodeTexImage'); img_n.image = bpy.data.images.load(str(nrm_f), check_existing=True)
            img_n.image.colorspace_settings.name = 'Non-Color'
            nmap = nodes.new('ShaderNodeNormalMap'); nmap.inputs['Strength'].default_value = 0.75
            links.new(mp.outputs['Vector'], img_n.inputs['Vector'])
            links.new(img_n.outputs['Color'], nmap.inputs['Color'])
            links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
        except Exception:
            pass
    return m
"""


def _build_space_cosmos_bpy(role: str, asset_path: str, pbr_dir: str = "", hdri_path: str = "", cam_dist_mult: float = 1.0, key_energy_mult: float = 1.0) -> str:
    return (
        _bpy_pbr_and_hdri_helpers(pbr_dir, hdri_path, hdri_strength=0.18)
        + f"""
SCENE_ROLE = {json.dumps(role)}
ASSET_PATH = {json.dumps(asset_path)}
CAM_DIST_MULT = {float(cam_dist_mult):.3f}
KEY_ENERGY_MULT = {float(key_energy_mult):.3f}

try:
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Base Contrast'
except Exception:
    pass

wnt = scene.world.node_tree; wnodes, wlinks = wnt.nodes, wnt.links
wt = wnodes.new('ShaderNodeTexCoord'); ws = wnodes.new('ShaderNodeSeparateXYZ'); wr = wnodes.new('ShaderNodeValToRGB')
wr.color_ramp.elements[0].position = 0.0; wr.color_ramp.elements[0].color = (0.002, 0.004, 0.012, 1)
em = wr.color_ramp.elements.new(0.5); em.color = (0.005, 0.012, 0.032, 1)
wr.color_ramp.elements[2].position = 1.0; wr.color_ramp.elements[2].color = (0.012, 0.028, 0.068, 1)
wlinks.new(wt.outputs['Generated'], ws.inputs['Vector']); wlinks.new(ws.outputs['Z'], wr.inputs['Fac'])
if bg: wlinks.new(wr.outputs['Color'], bg.inputs[0]); bg.inputs[1].default_value = 0.75

# Starfield Backdrop (48 luminous distant stars)
star_m = bpy.data.materials.new('StarGlow'); star_m.use_nodes = True
star_m.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.88, 0.94, 1.0, 1)
star_m.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 7.0
for si in range(42):
    ang = si * 2.39996
    rad = 9.0 + (si % 5) * 2.4
    sz = 0.03 + (si % 3) * 0.018
    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=6, radius=sz, location=(math.cos(ang)*rad, math.sin(ang)*rad, ((si * 1.7) % 10.0) - 5.0))
    st_o = bpy.context.active_object; st_o.data.materials.append(star_m)

# Glowing Orbital Ring
orb_m = bpy.data.materials.new('OrbitRing'); orb_m.use_nodes = True
orb_m.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.18, 0.76, 1.0, 1)
orb_m.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 4.2
bpy.ops.mesh.primitive_torus_add(major_radius=2.65, minor_radius=0.018, major_segments=64, minor_segments=8, location=(0, 0, 0), rotation=(0.18, 0.08, 0))
orb_ring = bpy.context.active_object; orb_ring.data.materials.append(orb_m)

hero_grp = bpy.data.objects.new('CosmosHero', None); bpy.context.scene.collection.objects.link(hero_grp)
has_nasa = False
if ASSET_PATH and Path(ASSET_PATH).exists():
    before = set(bpy.data.objects)
    try:
        if ASSET_PATH.lower().endswith('.glb') or ASSET_PATH.lower().endswith('.gltf'):
            bpy.ops.import_scene.gltf(filepath=ASSET_PATH)
        elif ASSET_PATH.lower().endswith('.blend'):
            with bpy.data.libraries.load(ASSET_PATH, link=False) as (src, dst):
                dst.objects = list(src.objects)[:12]
            for o in dst.objects:
                if o is not None: bpy.context.scene.collection.objects.link(o)
    except Exception:
        pass
    added = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in added if o.type == 'MESH']
    for o in added:
        if o.parent is None: o.parent = hero_grp
    if meshes:
        bpy.context.view_layer.update()
        pts = [o.matrix_world @ mathutils.Vector(v) for o in meshes for v in o.bound_box]
        center = sum(pts, mathutils.Vector((0, 0, 0))) / len(pts)
        span = max(0.2, max((p - center).length for p in pts))
        sf = 1.60 / span
        hero_grp.scale = (sf, sf, sf)
        hero_grp.location = (-center.x * sf, -center.y * sf, -center.z * sf)
        has_nasa = True

if not has_nasa:
    planet_m = _make_vault_pbr_mat('PlanetRock', (0.14, 0.42, 0.78, 1), 0.42, 0.08, 3.0)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=28, radius=1.05, location=(0, 0, 0))
    pl = bpy.context.active_object; bpy.ops.object.shade_smooth(); pl.parent = hero_grp; pl.data.materials.append(planet_m)
    atmo_m = bpy.data.materials.new('AtmoRim'); atmo_m.use_nodes = True
    atmo_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.16, 0.65, 1.0, 1)
    atmo_m.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.16, 0.68, 1.0, 1)
    atmo_m.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 0.85
    if 'Alpha' in atmo_m.node_tree.nodes['Principled BSDF'].inputs:
        atmo_m.node_tree.nodes['Principled BSDF'].inputs['Alpha'].default_value = 0.14
    try: atmo_m.blend_method = 'BLEND'
    except Exception: pass
    bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=20, radius=1.12, location=(0, 0, 0))
    atmo = bpy.context.active_object; bpy.ops.object.shade_smooth(); atmo.parent = hero_grp; atmo.data.materials.append(atmo_m)

# Secondary Orbiting Satellite/Asteroid Body
sat_m = bpy.data.materials.new('SatMat'); sat_m.use_nodes = True
sat_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.78, 0.74, 0.68, 1)
sat_m.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.65
sat_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.30
bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, radius=0.22, location=(2.65, 0, 0))
sat = bpy.context.active_object; bpy.ops.object.shade_smooth(); sat.data.materials.append(sat_m)

key = bpy.data.lights.new('SolarKey', type='AREA'); key.energy = 1250 * KEY_ENERGY_MULT; key.size = 4.5
ko = bpy.data.objects.new('SolarKey', key); ko.location = (4.2, -3.5, 2.2); bpy.context.scene.collection.objects.link(ko)
rim = bpy.data.lights.new('CosmicRim', type='AREA'); rim.energy = 750 * KEY_ENERGY_MULT; rim.size = 5.0; rim.color = (0.20, 0.65, 1.0); rim.use_shadow = False
ro = bpy.data.objects.new('CosmicRim', rim); ro.location = (-3.6, 3.8, 1.6); bpy.context.scene.collection.objects.link(ro)

cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = 36 if SCENE_ROLE == 'cosmos_hook' else 30
cam = bpy.data.objects.new('DocCam', cam_d); bpy.context.scene.collection.objects.link(cam); scene.camera = cam
tgt = bpy.data.objects.new('Tgt', None); tgt.location = (0, 0, 0); bpy.context.scene.collection.objects.link(tgt)
cns = cam.constraints.new('TRACK_TO'); cns.target = tgt; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    u_snap = 1.0 - (1.0 - u) ** 2.0
    hero_grp.rotation_euler = (0.12 * math.sin(u * 3.14), 0.15, u * 0.65)
    sa = u * 2.4 + 0.4
    sat.location = (math.cos(sa) * 2.65, math.sin(sa) * 2.65, math.sin(sa) * 0.35)
    ang = -0.55 + 1.05 * u_snap
    base_d = (3.8 - 0.75 * u_snap) if SCENE_ROLE == 'cosmos_hook' else (4.6 - 0.8 * u_snap)
    dist = base_d * CAM_DIST_MULT
    cam.location = (math.sin(ang) * dist, -math.cos(ang) * dist, 1.15 - u_snap * 0.35)
"""
    )


def _find_stage_props() -> dict[str, str]:
    """Locate verified clean local GLB/BlenderKit props for staging town & engineering worlds."""
    repo_root = Path(__file__).resolve().parents[2]
    models_dir = repo_root / "assets" / "models"
    props: dict[str, str] = {}
    for key in ("car_sedan", "suv", "truck", "street_traffic_light", "lamp_post", "tree_broadleaf", "bench", "bridge", "airplane"):
        p = models_dir / f"{key}.glb"
        if p.exists():
            props[key] = str(p.resolve())
    for q, tag in (("old-chinese-roof", "building_blend"), ("asian-river-boat", "boat_blend")):
        hit = blender_bridge.find_matching_local_blend(q)
        if hit and hit.exists() and hit.stat().st_size <= 28 * 1024 * 1024:
            props[tag] = str(hit.resolve())
    return props


def _find_anatomy_glbs() -> dict[str, str]:
    """Locate verified NIH HRA anatomy `.glb` files in `D:\\AIStudio\\3d_vault\\anatomy`."""
    from creatoros.asset_vault import DEFAULT_VAULT_DIR

    anat_dir = DEFAULT_VAULT_DIR / "anatomy"
    if not anat_dir.exists():
        return {}
    out: dict[str, str] = {}
    for fp in sorted(anat_dir.glob("*.glb")):
        if fp.is_file() and fp.stat().st_size > 1024:
            out[fp.stem] = str(fp.resolve())
    return out


def _build_anatomy_bpy(role: str, organ: str, anatomy_glbs: dict[str, str] | None = None) -> str:
    glbs = anatomy_glbs if anatomy_glbs is not None else _find_anatomy_glbs()
    return f"""
SCENE_ROLE = {json.dumps(role)}
ORGAN_FOCUS = {json.dumps(organ)}
ANATOMY_GLBS = {json.dumps(glbs)}

try:
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Base Contrast'
except Exception:
    pass

# Clinical Deep Navy Radial World Gradient (Zack D. / Fern high-contrast studio)
wnt = scene.world.node_tree
wnodes, wlinks = wnt.nodes, wnt.links
w_tex = wnodes.new('ShaderNodeTexCoord'); w_sep = wnodes.new('ShaderNodeSeparateXYZ')
w_ramp = wnodes.new('ShaderNodeValToRGB')
w_ramp.color_ramp.elements[0].position = 0.0; w_ramp.color_ramp.elements[0].color = (0.004, 0.009, 0.022, 1)
e_m = w_ramp.color_ramp.elements.new(0.5); e_m.color = (0.008, 0.020, 0.048, 1)
w_ramp.color_ramp.elements[2].position = 1.0; w_ramp.color_ramp.elements[2].color = (0.015, 0.038, 0.082, 1)
wlinks.new(w_tex.outputs['Generated'], w_sep.inputs['Vector'])
wlinks.new(w_sep.outputs['Z'], w_ramp.inputs['Fac'])
if bg:
    wlinks.new(w_ramp.outputs['Color'], bg.inputs[0]); bg.inputs[1].default_value = 0.85

# Contoured Anatomical Ribcage & Sternum (18-deg natural rib slope, dark titanium shell)
shell_m = bpy.data.materials.new('ShellXray'); shell_m.use_nodes = True
sbsdf = shell_m.node_tree.nodes['Principled BSDF']
sbsdf.inputs['Base Color'].default_value = (0.045, 0.13, 0.24, 1)
sbsdf.inputs['Metallic'].default_value = 0.72
sbsdf.inputs['Roughness'].default_value = 0.28

rib_m = bpy.data.materials.new('BoneMat'); rib_m.use_nodes = True
rib_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.84, 0.87, 0.91, 1)
rib_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.38

vein_m = bpy.data.materials.new('VeinBlue'); vein_m.use_nodes = True
vein_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.12, 0.48, 0.95, 1)
vein_m.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.10, 0.55, 1.0, 1)
vein_m.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 1.4

body_grp = bpy.data.objects.new('AnatomyRig', None); bpy.context.scene.collection.objects.link(body_grp)

def _import_glb_group(filepath, name, mat=None):
    if not filepath:
        return None
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.gltf(filepath=filepath)
    except Exception:
        return None
    added = [o for o in bpy.data.objects if o not in before]
    if not added:
        return None
    grp = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(grp)
    grp.parent = body_grp
    for o in added:
        if o.parent is None:
            o.parent = grp
        if o.type == 'MESH':
            bpy.context.view_layer.objects.active = o
            try:
                bpy.ops.object.shade_smooth()
            except Exception:
                pass
            if mat is not None:
                o.data.materials.clear()
                o.data.materials.append(mat)
    return grp

def _world_bbox(root_obj):
    bpy.context.view_layer.update()
    pts = []
    stack = [root_obj]
    while stack:
        o = stack.pop()
        stack.extend(o.children)
        if o.type == 'MESH':
            for corner in o.bound_box:
                pts.append(o.matrix_world @ mathutils.Vector(corner))
    if not pts:
        return mathutils.Vector((0, 0, 0)), 1.0
    mn = mathutils.Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = mathutils.Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (mn + mx) * 0.5
    span = max(0.05, (mx - mn).length)
    return center, span

# Translucent Fresnel X-ray glass shell material for real skin.glb (clear center, glowing rim)
xray_m = bpy.data.materials.new('XrayGlass'); xray_m.use_nodes = True
xnt = xray_m.node_tree; xnodes, xlinks = xnt.nodes, xnt.links
xbsdf = xnodes['Principled BSDF']
xbsdf.inputs['Base Color'].default_value = (0.04, 0.22, 0.45, 1)
xbsdf.inputs['Roughness'].default_value = 0.22
if 'Emission Color' in xbsdf.inputs:
    xbsdf.inputs['Emission Color'].default_value = (0.10, 0.55, 0.95, 1)
    xbsdf.inputs['Emission Strength'].default_value = 0.45
lw = xnodes.new('ShaderNodeLayerWeight'); lw.inputs['Blend'].default_value = 0.35
ramp_x = xnodes.new('ShaderNodeValToRGB')
ramp_x.color_ramp.elements[0].position = 0.0; ramp_x.color_ramp.elements[0].color = (0.03, 0.03, 0.03, 1)
ramp_x.color_ramp.elements[1].position = 1.0; ramp_x.color_ramp.elements[1].color = (0.34, 0.34, 0.34, 1)
xlinks.new(lw.outputs['Facing'], ramp_x.inputs['Fac'])
if 'Alpha' in xbsdf.inputs:
    xlinks.new(ramp_x.outputs['Color'], xbsdf.inputs['Alpha'])
try:
    xray_m.blend_method = 'BLEND'
    xray_m.use_backface_culling = True
except Exception:
    pass

org_m = bpy.data.materials.new('OrganMat'); org_m.use_nodes = True
obsdf = org_m.node_tree.nodes['Principled BSDF']
is_trauma = SCENE_ROLE in ('organ_hook', 'trauma_damage')
_organ_colors = {{
    'brain': (0.82, 0.42, 0.54, 1),
    'lungs': (0.76, 0.36, 0.44, 1),
    'liver': (0.48, 0.12, 0.09, 1),
    'kidneys': (0.58, 0.14, 0.16, 1),
    'intestine': (0.78, 0.46, 0.42, 1),
    'bladder': (0.72, 0.32, 0.36, 1),
}}
obsdf.inputs['Base Color'].default_value = _organ_colors.get(ORGAN_FOCUS, (0.62, 0.04, 0.06, 1))
obsdf.inputs['Emission Color'].default_value = (0.90, 0.12, 0.08, 1) if is_trauma else (0.35, 0.06, 0.08, 1)
obsdf.inputs['Emission Strength'].default_value = 0.65 if is_trauma else 0.22
obsdf.inputs['Roughness'].default_value = 0.26

_organ_key_map = {{
    'heart': ['heart'],
    'brain': ['brain'],
    'lungs': ['lungs'],
    'liver': ['liver'],
    'kidneys': ['kidney_l', 'kidney_r'],
    'intestine': ['intestine_small', 'intestine_large'],
    'bladder': ['bladder'],
}}
_hero_keys = _organ_key_map.get(ORGAN_FOCUS, ['heart'])
_has_real_glbs = bool(ANATOMY_GLBS and any(k in ANATOMY_GLBS for k in _hero_keys))

organ_grp = bpy.data.objects.new('OrganCore', None); organ_grp.parent = body_grp
bpy.context.scene.collection.objects.link(organ_grp)
_hero_center = mathutils.Vector((0.0, 0.0, 0.1))
_hero_span = 1.2

if _has_real_glbs:
    # Scale NIH HRA anatomical meters (~1.83m tall) x 2.0 so camera physics match studio units cleanly
    body_grp.scale = (2.0, 2.0, 2.0)
    if 'skin' in ANATOMY_GLBS and SCENE_ROLE in ('organ_hook', 'body_xray', 'blood_impulse', 'trauma_damage', 'recovery_payoff'):
        _import_glb_group(ANATOMY_GLBS['skin'], 'SkinShell', xray_m)
    if 'vertebrae' in ANATOMY_GLBS:
        _import_glb_group(ANATOMY_GLBS['vertebrae'], 'VertebraeCol', rib_m)
    if 'vasculature' in ANATOMY_GLBS and SCENE_ROLE in ('blood_impulse', 'body_xray'):
        _import_glb_group(ANATOMY_GLBS['vasculature'], 'VasculatureNet', vein_m)
    for hk in _hero_keys:
        if hk in ANATOMY_GLBS:
            g = _import_glb_group(ANATOMY_GLBS[hk], f'Hero_{{hk}}', org_m)
            if g is not None:
                g.parent = organ_grp
    _hero_center, _hero_span = _world_bbox(organ_grp)
else:
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=1.35, depth=3.4, location=(0, 0.15, 0))
    torso = bpy.context.active_object; torso.scale = (1.18, 0.72, 1.0); bpy.ops.object.shade_smooth()
    torso.parent = body_grp; torso.data.materials.append(shell_m)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, -0.95, 0.05))
    acut = bpy.context.active_object; acut.scale = (3.4, 1.75, 2.75); acut.parent = body_grp; acut.hide_render = True
    bmod = torso.modifiers.new('Slice', 'BOOLEAN'); bmod.operation = 'DIFFERENCE'; bmod.object = acut
    if hasattr(bmod, 'solver'):
        try:
            bmod.solver = 'FLOAT'
        except Exception:
            pass
    bmod.show_render = SCENE_ROLE in ('organ_hook', 'body_xray', 'blood_impulse', 'trauma_damage')

    bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.14, depth=2.6, location=(0, 0.65, 0.05))
    spine = bpy.context.active_object; bpy.ops.object.shade_smooth(); spine.parent = body_grp; spine.data.materials.append(rib_m)
    for rz, rs in ((-0.75, 0.92), (-0.38, 1.06), (0.0, 1.12), (0.38, 1.04), (0.74, 0.88)):
        for side in (-1, 1):
            bpy.ops.mesh.primitive_torus_add(major_radius=0.58 * rs, minor_radius=0.048, major_segments=32, minor_segments=10, location=(side * 0.42 * rs, 0.05, rz), rotation=(0.24, side * 0.22, 0))
            rb = bpy.context.active_object; rb.scale = (1.05, 0.82, 1.0); bpy.ops.object.shade_smooth()
            rb.parent = body_grp; rb.data.materials.append(rib_m)

    if ORGAN_FOCUS == 'lungs':
        for lx in (-0.54, 0.54):
            bpy.ops.mesh.primitive_uv_sphere_add(segments=28, ring_count=16, radius=0.48, location=(lx, -0.05, 0.12))
            lg = bpy.context.active_object; lg.scale = (0.82, 0.70, 1.32); bpy.ops.object.shade_smooth()
            lg.parent = organ_grp; lg.data.materials.append(org_m)
    elif ORGAN_FOCUS == 'brain':
        for lx in (-0.30, 0.30):
            bpy.ops.mesh.primitive_uv_sphere_add(segments=28, ring_count=18, radius=0.52, location=(lx, -0.05, 0.20))
            br = bpy.context.active_object; br.scale = (0.82, 1.15, 0.90); bpy.ops.object.shade_smooth()
            br.parent = organ_grp; br.data.materials.append(org_m)
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=28, ring_count=18, radius=0.48, location=(0.08, -0.06, -0.02), rotation=(0.1, 0.32, 0.2))
        lv = bpy.context.active_object; lv.scale = (0.85, 0.78, 1.24); bpy.ops.object.shade_smooth(); lv.parent = organ_grp; lv.data.materials.append(org_m)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=14, radius=0.34, location=(-0.22, -0.10, 0.14), rotation=(0, -0.25, 0))
        rv = bpy.context.active_object; rv.scale = (0.88, 0.76, 1.05); bpy.ops.object.shade_smooth(); rv.parent = organ_grp; rv.data.materials.append(org_m)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.36, minor_radius=0.095, major_segments=28, minor_segments=12, location=(0.02, -0.02, 0.48), rotation=(math.pi / 2, 0, 0.15))
        aorta = bpy.context.active_object; bpy.ops.object.shade_smooth(); aorta.parent = organ_grp; aorta.data.materials.append(org_m)
        bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.085, depth=0.95, location=(-0.28, 0.04, 0.32), rotation=(0, 0.14, 0))
        vc = bpy.context.active_object; bpy.ops.object.shade_smooth(); vc.parent = organ_grp; vc.data.materials.append(vein_m)

# Arterial / Neural Vessel Conduit + Streaming Impulse Spheres
imp_m = bpy.data.materials.new('ImpulseMat'); imp_m.use_nodes = True
ib = imp_m.node_tree.nodes['Principled BSDF']
ib.inputs['Emission Color'].default_value = (1.0, 0.65, 0.18, 1) if ORGAN_FOCUS == 'brain' else (1.0, 0.20, 0.16, 1)
ib.inputs['Emission Strength'].default_value = 7.5
impulses = []
for ii in range(12):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=0.075, location=(0, 0, 0))
    sp = bpy.context.active_object; sp.parent = body_grp; sp.data.materials.append(imp_m); bpy.ops.object.shade_smooth()
    impulses.append((sp, ii / 12.0, -0.35 + (ii % 3) * 0.35))

# 3-Point Dramatic Studio Lighting positioned relative to hero organ center
key = bpy.data.lights.new('Key', type='AREA'); key.energy = 380; key.size = 3.5
ko = bpy.data.objects.new('Key', key); ko.location = (_hero_center.x + 2.2, _hero_center.y - 2.8, _hero_center.z + 1.6); bpy.context.scene.collection.objects.link(ko)
rim = bpy.data.lights.new('Rim', type='AREA'); rim.energy = 420; rim.size = 4.0; rim.color = (0.18, 0.65, 0.98); rim.use_shadow = False
ro = bpy.data.objects.new('Rim', rim); ro.location = (_hero_center.x - 2.0, _hero_center.y + 2.6, _hero_center.z + 1.2); bpy.context.scene.collection.objects.link(ro)
core_l = bpy.data.lights.new('CoreL', type='POINT'); core_l.energy = 90; core_l.color = (1.0, 0.20, 0.12); core_l.use_shadow = False
co = bpy.data.objects.new('CoreL', core_l); co.location = (_hero_center.x, _hero_center.y - 0.4, _hero_center.z + 0.1); bpy.context.scene.collection.objects.link(co)

cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = 35 if SCENE_ROLE == 'organ_hook' else (40 if SCENE_ROLE == 'trauma_damage' else 32)
cam = bpy.data.objects.new('DocCam', cam_d); bpy.context.scene.collection.objects.link(cam); scene.camera = cam
tgt = bpy.data.objects.new('Tgt', None); tgt.location = tuple(_hero_center); bpy.context.scene.collection.objects.link(tgt)
cns = cam.constraints.new('TRACK_TO'); cns.target = tgt; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    u_snap = 1.0 - (1.0 - u) ** 2.1
    beat = 1.0 + (0.06 if _has_real_glbs else 0.16) * abs(math.sin(u * math.pi * 4.5))
    organ_grp.scale = (beat, beat, beat)
    if _has_real_glbs:
        organ_grp.location = (_hero_center.x * 0.5 * (1.0 - beat), _hero_center.y * 0.5 * (1.0 - beat), _hero_center.z * 0.5 * (1.0 - beat))
    core_l.energy = (18.0 + 24.0 * abs(math.sin(u * math.pi * 4.5))) if _has_real_glbs else (220.0 + 260.0 * abs(math.sin(u * math.pi * 4.5)))
    _p_span = max(0.05, min(0.08 if ORGAN_FOCUS == 'brain' else 0.18, _hero_span * 0.15))
    _p_z_base = _hero_center.z * 0.5 - (0.04 if ORGAN_FOCUS == 'brain' else 0.0)
    for sp, off, x_off in impulses:
        t = (off + u * 1.8) % 1.0
        if _has_real_glbs:
            sp.scale = (0.055, 0.055, 0.055)
            sp.location = (
                _hero_center.x * 0.5 + x_off * 0.06 * math.sin(t * math.pi),
                _hero_center.y * 0.5 - 0.02 + math.sin(t * math.pi * 2) * 0.015,
                _p_z_base - _p_span + t * (_p_span * 2.0),
            )
        else:
            sp.scale = (1.0, 1.0, 1.0)
            sp.location = (x_off * math.sin(t * math.pi), -0.35 + math.sin(t * math.pi * 2) * 0.25, -1.35 + t * 2.7)
    _dist = max(1.12, _hero_span * 2.35) if SCENE_ROLE == 'organ_hook' else max(0.90, _hero_span * (1.95 if SCENE_ROLE == 'trauma_damage' else 2.65))
    if SCENE_ROLE == 'organ_hook':
        cam.location = (_hero_center.x + _dist * (0.40 - u_snap * 0.70), _hero_center.y - _dist * (1.20 - u_snap * 0.22), _hero_center.z + _dist * 0.16)
    elif SCENE_ROLE == 'trauma_damage':
        sh = math.sin(u * 42.0) * 0.02
        cam.location = (_hero_center.x + _dist * (-0.35 + u_snap * 0.7) + sh, _hero_center.y - _dist * (1.1 - u_snap * 0.18), _hero_center.z + _dist * 0.15 + sh)
    else:
        cam.location = (_hero_center.x + _dist * (-0.55 + u_snap * 1.05), _hero_center.y - _dist * (1.35 - u_snap * 0.22), _hero_center.z + _dist * (0.28 - u_snap * 0.15))
"""


def _build_town_street_bpy(role: str, props: dict[str, str]) -> str:
    return f"""
SCENE_ROLE = {json.dumps(role)}
IS_BLACKOUT = SCENE_ROLE == 'blackout_wave'

def _bevel(obj, w=0.05):
    bv = obj.modifiers.new('Bevel', 'BEVEL')
    bv.width = w
    bv.segments = 2
    bpy.ops.object.shade_smooth()

try:
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Base Contrast'
except Exception:
    pass

# Atmospheric Dusk/Night Urban Horizon Gradient
wnt = scene.world.node_tree; wnodes, wlinks = wnt.nodes, wnt.links
wt = wnodes.new('ShaderNodeTexCoord'); ws = wnodes.new('ShaderNodeSeparateXYZ'); wr = wnodes.new('ShaderNodeValToRGB')
wr.color_ramp.elements[0].position = 0.0; wr.color_ramp.elements[0].color = (0.008, 0.015, 0.036, 1) if IS_BLACKOUT else (0.018, 0.042, 0.095, 1)
em = wr.color_ramp.elements.new(0.5); em.color = (0.012, 0.025, 0.060, 1) if IS_BLACKOUT else (0.032, 0.075, 0.165, 1)
wr.color_ramp.elements[2].position = 1.0; wr.color_ramp.elements[2].color = (0.022, 0.045, 0.095, 1) if IS_BLACKOUT else (0.075, 0.165, 0.310, 1)
wlinks.new(wt.outputs['Generated'], ws.inputs['Vector']); wlinks.new(ws.outputs['Z'], wr.inputs['Fac'])
if bg: wlinks.new(wr.outputs['Color'], bg.inputs[0]); bg.inputs[1].default_value = 0.75 if IS_BLACKOUT else 1.05

# Wet Reflective Asphalt Road + Crosswalk Stripes + Raised Concrete Sidewalk
road_m = bpy.data.materials.new('WetAsphalt'); road_m.use_nodes = True
road_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.025, 0.030, 0.042, 1)
road_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.24
bpy.ops.mesh.primitive_plane_add(size=44, location=(0, 0, 0))
road = bpy.context.active_object; road.data.materials.append(road_m)

sw_m = bpy.data.materials.new('Sidewalk'); sw_m.use_nodes = True
sw_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.11, 0.13, 0.17, 1)
sw_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.65
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 5.0, 0.09))
sw = bpy.context.active_object; sw.scale = (40.0, 5.4, 0.18); sw.data.materials.append(sw_m); _bevel(sw, 0.03)

st_m = bpy.data.materials.new('LaneStripe'); st_m.use_nodes = True
st_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.95, 0.72, 0.14, 1)
for xi in range(-5, 6):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(xi * 3.0, 0.0, 0.015))
    ls = bpy.context.active_object; ls.scale = (1.35, 0.14, 0.02); ls.data.materials.append(st_m)
cw_m = bpy.data.materials.new('Crosswalk'); cw_m.use_nodes = True
cw_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.78, 0.82, 0.88, 1)
for yi in (-1.4, -0.7, 0.0, 0.7, 1.4):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-2.4, yi, 0.016))
    cw = bpy.context.active_object; cw.scale = (1.4, 0.34, 0.02); cw.data.materials.append(cw_m)

# Detailed Multi-Story Beveled City Buildings (Facade + Cornice + Awnings + Lit Window Bays)
bldg_m = bpy.data.materials.new('CityStone'); bldg_m.use_nodes = True
bldg_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.06, 0.08, 0.13, 1)
bldg_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.55
trim_m = bpy.data.materials.new('TrimSteel'); trim_m.use_nodes = True
trim_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.14, 0.18, 0.24, 1)
trim_m.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.75
win_m = bpy.data.materials.new('WarmWindow'); win_m.use_nodes = True
wb = win_m.node_tree.nodes['Principled BSDF']
wb.inputs['Emission Color'].default_value = (1.0, 0.76, 0.34, 1)
wb.inputs['Emission Strength'].default_value = 0.04 if IS_BLACKOUT else 3.8
neon_m = bpy.data.materials.new('StoreNeon'); neon_m.use_nodes = True
nb = neon_m.node_tree.nodes['Principled BSDF']
nb.inputs['Emission Color'].default_value = (0.12, 0.85, 1.0, 1)
nb.inputs['Emission Strength'].default_value = 0.0 if IS_BLACKOUT else 4.5

for bx, bw, bh in ((-9.8, 4.2, 7.2), (-5.0, 4.0, 5.8), (0.0, 4.4, 8.6), (5.2, 4.2, 6.4), (10.2, 4.4, 7.8)):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bx, 6.8, bh * 0.5 + 0.18))
    b = bpy.context.active_object; b.scale = (bw, 3.8, bh); b.data.materials.append(bldg_m); _bevel(b, 0.06)
    # Roof cornice & rooftop HVAC box
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bx, 6.8, bh + 0.28))
    corn = bpy.context.active_object; corn.scale = (bw + 0.22, 4.0, 0.22); corn.data.materials.append(trim_m)
    # Ground-floor shop awning + neon trim
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bx, 4.75, 1.45), rotation=(0.25, 0, 0))
    awn = bpy.context.active_object; awn.scale = (bw * 0.85, 0.65, 0.08); awn.data.materials.append(trim_m)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bx, 4.86, 1.56))
    ne = bpy.context.active_object; ne.scale = (bw * 0.72, 0.06, 0.10); ne.data.materials.append(neon_m)
    # Individual lit window bays per floor (never one flat horizontal strip!)
    floors = int(bh // 1.35)
    for fi in range(1, floors):
        wz = fi * 1.35 + 0.45
        if wz < bh - 0.3:
            for wx in (-bw * 0.28, 0.0, bw * 0.28):
                bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bx + wx, 4.88, wz))
                wn = bpy.context.active_object; wn.scale = (bw * 0.20, 0.08, 0.62); wn.data.materials.append(win_m)

# Stylized Boulevard Trees (trunk + multi-tier layered foliage)
fol_m = bpy.data.materials.new('FoliageDark'); fol_m.use_nodes = True
fol_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.04, 0.24, 0.12, 1)
for tx in (-7.4, -2.5, 2.7, 7.8):
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.09, depth=1.3, location=(tx, 2.75, 0.83))
    tr = bpy.context.active_object; tr.data.materials.append(trim_m)
    for cz, cr in ((1.65, 0.55), (2.15, 0.42)):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=cr, location=(tx, 2.75, cz))
        lf = bpy.context.active_object; bpy.ops.object.shade_smooth(); lf.data.materials.append(fol_m)

# Overhead Traffic Gantry + Streetlights
lamp_m = bpy.data.materials.new('StreetLampGlow'); lamp_m.use_nodes = True
lb = lamp_m.node_tree.nodes['Principled BSDF']
lb.inputs['Emission Color'].default_value = (1.0, 0.86, 0.55, 1); lb.inputs['Emission Strength'].default_value = 0.0 if IS_BLACKOUT else 7.0
for lx in (-5.2, 1.5, 8.2):
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.06, depth=3.8, location=(lx, 2.45, 2.08))
    p = bpy.context.active_object; p.data.materials.append(trim_m)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(lx, 1.95, 3.92))
    arm = bpy.context.active_object; arm.scale = (0.10, 1.05, 0.08); arm.data.materials.append(trim_m)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.14, location=(lx, 1.50, 3.82))
    lm = bpy.context.active_object; lm.data.materials.append(lamp_m)

bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.09, depth=4.4, location=(-2.0, 2.45, 2.38))
gp = bpy.context.active_object; gp.data.materials.append(trim_m)
bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.07, depth=2.8, location=(-2.0, 1.15, 4.45), rotation=(math.pi / 2, 0, 0))
ga = bpy.context.active_object; ga.data.materials.append(trim_m)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-2.0, 0.25, 4.15))
sh = bpy.context.active_object; sh.scale = (0.34, 0.28, 0.86); sh.data.materials.append(trim_m); _bevel(sh, 0.03)
sig_m = bpy.data.materials.new('SigGlow'); sig_m.use_nodes = True
sb = sig_m.node_tree.nodes['Principled BSDF']
sb.inputs['Emission Color'].default_value = (1.0, 0.14, 0.10, 1); sb.inputs['Emission Strength'].default_value = 9.0
bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=0.12, location=(-2.0, 0.10, 4.35))
sig_bulb = bpy.context.active_object; sig_bulb.data.materials.append(sig_m)

# Sleek Multi-Part Beveled Cars with Headlights & Taillights
def _make_car(name, col_rgb, loc, dir_x=1.0):
    rig = bpy.data.objects.new(name, None); rig.location = loc; bpy.context.scene.collection.objects.link(rig)
    cm = bpy.data.materials.new(name+'Mat'); cm.use_nodes = True
    cm.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (*col_rgb, 1)
    cm.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.72
    cm.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.22
    gl = bpy.data.materials.new(name+'Glass'); gl.use_nodes = True
    gl.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.04, 0.08, 0.14, 1)
    gl.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.10
    hlm = bpy.data.materials.new(name+'HL'); hlm.use_nodes = True
    hlm.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (1.0, 0.96, 0.85, 1)
    hlm.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 8.0
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.42))
    ch = bpy.context.active_object; ch.scale = (2.6, 1.15, 0.44); ch.parent = rig; ch.data.materials.append(cm); _bevel(ch, 0.08)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-0.15 * dir_x, 0, 0.80))
    cb = bpy.context.active_object; cb.scale = (1.35, 0.96, 0.36); cb.parent = rig; cb.data.materials.append(gl); _bevel(cb, 0.08)
    for wx in (-0.82, 0.82):
        for wy in (-0.58, 0.58):
            bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.26, depth=0.14, location=(wx, wy, 0.26), rotation=(math.pi / 2, 0, 0))
            wh = bpy.context.active_object; wh.parent = rig; wh.data.materials.append(trim_m)
    for hy in (-0.38, 0.38):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=10, ring_count=8, radius=0.07, location=(1.31 * dir_x, hy, 0.42))
        hl = bpy.context.active_object; hl.parent = rig; hl.data.materials.append(hlm)
    return rig

car1 = _make_car('SedanA', (0.14, 0.45, 0.82), (-5.5, -1.2, 0.0), 1.0)
car2 = _make_car('SedanB', (0.78, 0.16, 0.18), (5.5, 1.2, 0.0), -1.0)

if SCENE_ROLE == 'grid_cutaway':
    cab_m = bpy.data.materials.new('GridCable'); cab_m.use_nodes = True
    cab_m.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.12, 0.86, 1.0, 1)
    cab_m.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 6.5
    bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.10, depth=24.0, location=(0, -0.35, 0.12), rotation=(0, math.pi / 2, 0))
    pipe = bpy.context.active_object; pipe.data.materials.append(cab_m)

sun = bpy.data.lights.new('UrbanKey', type='SUN'); sun.energy = 0.6 if IS_BLACKOUT else 2.2
so = bpy.data.objects.new('UrbanKey', sun); so.rotation_euler = (0.65, 0.25, -0.5); bpy.context.scene.collection.objects.link(so)
fill = bpy.data.lights.new('SkyFill', type='AREA'); fill.energy = 280; fill.size = 16.0; fill.color = (0.28, 0.62, 0.95); fill.use_shadow = False
fo = bpy.data.objects.new('SkyFill', fill); fo.location = (0, -4.0, 8.5); bpy.context.scene.collection.objects.link(fo)

cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = 30 if SCENE_ROLE == 'signal_malfunction' else 24
cam = bpy.data.objects.new('DocCam', cam_d); bpy.context.scene.collection.objects.link(cam); scene.camera = cam
tgt = bpy.data.objects.new('Tgt', None); tgt.location = (-0.5, 1.2, 1.6); bpy.context.scene.collection.objects.link(tgt)
cns = cam.constraints.new('TRACK_TO'); cns.target = tgt; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    u_snap = 1.0 - (1.0 - u) ** 2.0
    if IS_BLACKOUT:
        wb.inputs['Emission Strength'].default_value = 3.8 if u < 0.28 else 0.03
        nb.inputs['Emission Strength'].default_value = 4.5 if u < 0.28 else 0.0
        lb.inputs['Emission Strength'].default_value = 7.0 if u < 0.28 else 0.0
        sb.inputs['Emission Strength'].default_value = 9.0 if u < 0.35 else 0.0
    else:
        sb.inputs['Emission Color'].default_value = (1.0, 0.14, 0.10, 1) if (u < 0.5 or SCENE_ROLE == 'signal_malfunction') else (0.15, 0.95, 0.35, 1)
    car1.location.x = -5.5 + u_snap * 8.5 if SCENE_ROLE != 'blackout_wave' else -5.5 + min(0.45, u) * 7.5
    car2.location.x = 5.5 - u_snap * 7.2
    if SCENE_ROLE == 'signal_malfunction':
        tgt.location = (-1.8, 1.2, 3.2)
        cam.location = (-5.2 + u_snap * 2.5, -4.5 + u_snap * 1.4, 2.2 + u_snap * 0.8)
    else:
        tgt.location = (-1.0 + u_snap * 2.2, 1.8, 1.8)
        cam.location = (-6.8 + u_snap * 6.8, -6.5 + u_snap * 1.6, 2.8 - u_snap * 0.6)
"""


def _build_engineering_bpy(role: str, asset_path: str, pbr_dir: str = "", hdri_path: str = "", cam_dist_mult: float = 1.0, key_energy_mult: float = 1.0) -> str:
    return (
        _bpy_pbr_and_hdri_helpers(pbr_dir, hdri_path, hdri_strength=0.45)
        + f"""
SCENE_ROLE = {json.dumps(role)}
ASSET_PATH = {json.dumps(asset_path)}
CAM_DIST_MULT = {float(cam_dist_mult):.3f}
KEY_ENERGY_MULT = {float(key_energy_mult):.3f}

def _bevel(obj, w=0.05):
    bv = obj.modifiers.new('Bevel', 'BEVEL')
    bv.width = w
    bv.segments = 3
    bpy.ops.object.shade_smooth()

try:
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Base Contrast'
except Exception:
    pass

if not _apply_vault_hdri(0.45):
    wnt = scene.world.node_tree; wnodes, wlinks = wnt.nodes, wnt.links
    wt = wnodes.new('ShaderNodeTexCoord'); ws = wnodes.new('ShaderNodeSeparateXYZ'); wr = wnodes.new('ShaderNodeValToRGB')
    wr.color_ramp.elements[0].position = 0.0; wr.color_ramp.elements[0].color = (0.008, 0.015, 0.036, 1)
    em = wr.color_ramp.elements.new(0.5); em.color = (0.016, 0.036, 0.078, 1)
    wr.color_ramp.elements[2].position = 1.0; wr.color_ramp.elements[2].color = (0.030, 0.068, 0.135, 1)
    wlinks.new(wt.outputs['Generated'], ws.inputs['Vector']); wlinks.new(ws.outputs['Z'], wr.inputs['Fac'])
    if bg: wlinks.new(wr.outputs['Color'], bg.inputs[0]); bg.inputs[1].default_value = 0.95

hero_grp = bpy.data.objects.new('HeroMachine', None); bpy.context.scene.collection.objects.link(hero_grp)
if ASSET_PATH and Path(ASSET_PATH).exists():
    fm = _make_vault_pbr_mat('StageFloor', (0.025, 0.042, 0.078, 1), 0.32, 0.15, 6.0)
    bpy.ops.mesh.primitive_plane_add(size=32, location=(0, 0, 0))
    fl = bpy.context.active_object; fl.data.materials.append(fm)
    before = set(bpy.data.objects)
    if ASSET_PATH.lower().endswith('.glb'):
        bpy.ops.import_scene.gltf(filepath=ASSET_PATH)
    elif ASSET_PATH.lower().endswith('.blend'):
        with bpy.data.libraries.load(ASSET_PATH, link=False) as (src, dst):
            dst.objects = list(src.objects)[:8]
        for o in dst.objects:
            if o is not None: bpy.context.scene.collection.objects.link(o)
    added = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in added if o.type == 'MESH']
    for o in added:
        if o.parent is None: o.parent = hero_grp
    if meshes:
        bpy.context.view_layer.update()
        pts = [o.matrix_world @ mathutils.Vector(v) for o in meshes for v in o.bound_box]
        center = sum(pts, mathutils.Vector((0, 0, 0))) / len(pts)
        span = max(0.3, max((p - center).length for p in pts))
        sf = 1.65 / span
        hero_grp.scale = (sf, sf, sf)
        hero_grp.location = (-center.x * sf, -center.y * sf, -min(p.z for p in pts) * sf)
else:
    # Multi-Part Beveled Commercial Aircraft + Pressurized Window/Pinhole Cutaway Rig
    am = bpy.data.materials.new('AirMetal'); am.use_nodes = True
    am.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.72, 0.78, 0.85, 1)
    am.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.82
    am.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.24
    win_g = bpy.data.materials.new('CabinGlass'); win_g.use_nodes = True
    win_g.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.12, 0.72, 0.98, 1)
    win_g.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.14, 0.78, 1.0, 1)
    win_g.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 2.6
    dark_m = bpy.data.materials.new('TurbineDark'); dark_m.use_nodes = True
    dark_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.06, 0.09, 0.14, 1)
    dark_m.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.88

    hero_grp.location = (0, 0, 1.1)
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.58, depth=4.4, location=(0, 0, 0), rotation=(0, math.pi / 2, 0))
    fuse = bpy.context.active_object; bpy.ops.object.shade_smooth(); fuse.parent = hero_grp; fuse.data.materials.append(am)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=18, radius=0.58, location=(2.2, 0, 0))
    nose = bpy.context.active_object; nose.scale = (1.35, 1.0, 1.0); bpy.ops.object.shade_smooth(); nose.parent = hero_grp; nose.data.materials.append(am)
    # Swept main wings + tail fin + twin under-wing turbofan engines
    for side in (-1, 1):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-0.15, side * 1.45, -0.14), rotation=(0, 0, side * -0.35))
        wg = bpy.context.active_object; wg.scale = (1.05, 2.5, 0.08); wg.parent = hero_grp; wg.data.materials.append(am); _bevel(wg, 0.03)
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.22, depth=0.85, location=(0.25, side * 1.05, -0.38), rotation=(0, math.pi / 2, 0))
        eng = bpy.context.active_object; bpy.ops.object.shade_smooth(); eng.parent = hero_grp; eng.data.materials.append(dark_m)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-1.95, 0, 0.82), rotation=(0, -0.32, 0))
    tf = bpy.context.active_object; tf.scale = (0.75, 0.07, 1.15); tf.parent = hero_grp; tf.data.materials.append(dark_m); _bevel(tf, 0.02)
    # Glowing passenger window panes + focal pinhole vent
    for wx in (-0.8, -0.3, 0.2, 0.7, 1.2):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(wx, -0.56, 0.14))
        wp = bpy.context.active_object; wp.scale = (0.22, 0.06, 0.28); wp.parent = hero_grp; wp.data.materials.append(win_g); _bevel(wp, 0.02)

# Directional Stress/Airflow Cones for force explanations
pm = bpy.data.materials.new('StressCone'); pm.use_nodes = True
pm.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (1.0, 0.34, 0.14, 1)
pm.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 6.5
cones = []
for ci in range(6):
    ang = ci * (math.pi * 2 / 6)
    bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.14, radius2=0.0, depth=0.45, location=(0, 0, 0))
    cn = bpy.context.active_object; cn.data.materials.append(pm)
    cn.hide_render = SCENE_ROLE not in ('hero_hook', 'stress_arrows', 'impact_failure')
    cones.append((cn, ang))

key = bpy.data.lights.new('Key', type='AREA'); key.energy = 950 * KEY_ENERGY_MULT; key.size = 5.0
ko = bpy.data.objects.new('Key', key); ko.location = (3.5, -4.2, 4.0); bpy.context.scene.collection.objects.link(ko)
rim = bpy.data.lights.new('Rim', type='AREA'); rim.energy = 850 * KEY_ENERGY_MULT; rim.size = 5.0; rim.color = (0.28, 0.80, 1.0); rim.use_shadow = False
ro = bpy.data.objects.new('Rim', rim); ro.location = (-3.5, 4.0, 3.0); bpy.context.scene.collection.objects.link(ro)

cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = 38 if SCENE_ROLE == 'hero_hook' else 30
cam = bpy.data.objects.new('DocCam', cam_d); bpy.context.scene.collection.objects.link(cam); scene.camera = cam
tgt = bpy.data.objects.new('Tgt', None); tgt.location = (0, 0, 0.85); bpy.context.scene.collection.objects.link(tgt)
cns = cam.constraints.new('TRACK_TO'); cns.target = tgt; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    u_snap = 1.0 - (1.0 - u) ** 2.1
    for cn, ang in cones:
        r = 2.4 - 0.75 * ((u * 2.2) % 1.0)
        cn.location = (math.cos(ang) * r, math.sin(ang) * r, 0.95)
        cn.rotation_euler = (math.pi / 2, 0, ang + math.pi / 2)
    ang = -0.65 + 1.15 * u_snap
    dist = ((4.1 - 0.85 * u_snap) if SCENE_ROLE == 'hero_hook' else (5.2 - 0.9 * u_snap)) * CAM_DIST_MULT
    cam.location = (math.sin(ang) * dist, -math.cos(ang) * dist, 1.75 - u_snap * 0.35)
"""
    )


def _inspect_blender_preview_vision(preview_png: Path, objective: str, settings: Any) -> dict[str, Any] | None:
    """Optional Gemini Vision critique on fast Blender preview frame -> bounded camera/light repair hints."""
    api_key = str(getattr(settings, "gemini_api_key", "") or "").strip() if settings else ""
    if not api_key or not preview_png.exists():
        return None
    try:
        import base64
        import httpx

        raw_b64 = base64.b64encode(preview_png.read_bytes()).decode("ascii")
        prompt = (
            f"You are a 3D Blender Cinematography & Lighting QA Inspector.\n"
            f"Scene Objective: {objective[:140]}\n"
            "Check this preview frame for framing and lighting issues ONLY:\n"
            'Return STRICT JSON: {"passed": true/false, "too_dark": false, "too_close": false, "too_far": false, "note": "short"}'
        )
        model = str(getattr(settings, "gemini_model", "gemini-2.5-flash") or "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "image/png", "data": raw_b64}}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        with httpx.Client(timeout=18.0) as client:
            r = client.post(url, params={"key": api_key}, json=payload)
            if r.status_code != 200:
                return None
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(txt)
    except Exception:
        return None


def _build_stage_body(
    stage_name: str,
    role: str,
    shot_params: dict[str, Any],
    *,
    pbr_dir: str = "",
    hdri_path: str = "",
    cam_dist_mult: float = 1.0,
    key_energy_mult: float = 1.0,
) -> str:
    if stage_name == "anatomy_cutaway":
        return _build_anatomy_bpy(role, str(shot_params.get("organ_focus") or "heart"))
    if stage_name == "town_street_stage":
        return _build_town_street_bpy(role, _find_stage_props())
    if stage_name == "space_cosmos":
        return _build_space_cosmos_bpy(
            role,
            str(shot_params.get("asset_path") or ""),
            pbr_dir=pbr_dir,
            hdri_path=hdri_path,
            cam_dist_mult=cam_dist_mult,
            key_energy_mult=key_energy_mult,
        )
    return _build_engineering_bpy(
        role,
        str(shot_params.get("asset_path") or ""),
        pbr_dir=pbr_dir,
        hdri_path=hdri_path,
        cam_dist_mult=cam_dist_mult,
        key_energy_mult=key_energy_mult,
    )


def render_stage_shot(
    *,
    stage_name: str,
    shot_params: dict[str, Any],
    out_mp4: Path,
    duration_sec: float,
    width: int,
    height: int,
    fps: int,
    ffmpeg_bin: Path,
    settings: Any = None,
    enable_preview_repair: bool = True,
) -> Path:
    """Render one coordinated 3D shot with autonomous Spatial QA + Gemini Vision preview repair."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    # Render 16-20 FPS native (capped at 96 frames on long beats) so duration matches audio with zero truncation
    target_f = int(round(duration_sec * (16.0 if duration_sec > 5.0 else 20.0)))
    total_f = min(96, max(24, target_f))
    render_fps = max(6.0, total_f / max(0.35, duration_sec))
    rw, rh = (1080, 1920) if height >= width else (1920, 1080)
    role = str(shot_params.get("shot_role") or "hero_hook")
    pbr_dir, hdri_path = _resolve_stage_pbr_and_hdri(stage_name, allow_fetch=False)

    from creatoros.spatial_qa import BLENDER_SPATIAL_TELEMETRY_SNIPPET, evaluate_spatial_telemetry

    cam_dist_mult = 1.0
    key_energy_mult = 1.0

    # Fast 1-frame 540x960 autonomous preflight + Spatial QA + Vision repair (space_cosmos / engineering_machine)
    if enable_preview_repair and stage_name in ("space_cosmos", "engineering_machine"):
        pw, ph = (540, 960) if height >= width else (960, 540)
        for _pass in range(2):
            with tempfile.TemporaryDirectory(prefix=f"creatoros_prev_{stage_name}_") as ptd:
                prev_png = Path(ptd) / "preview.png"
                prev_body = _build_stage_body(
                    stage_name, role, shot_params,
                    pbr_dir=pbr_dir, hdri_path=hdri_path,
                    cam_dist_mult=cam_dist_mult, key_energy_mult=key_energy_mult,
                )
                prev_code = (
                    _common_blender_setup("#060D1A", pw, ph, 1, clear_empty=True)
                    + "\ntry:\n    scene.eevee.taa_render_samples = 2\nexcept Exception:\n    pass\nfrom pathlib import Path\n"
                    + prev_body
                    + f"\nanimate_at(0.35)\nscene.frame_set(1)\nscene.render.filepath = {json.dumps(str(prev_png))}\nbpy.ops.render.render(write_still=True)\n"
                    + BLENDER_SPATIAL_TELEMETRY_SNIPPET
                )
                pres = blender_bridge.run_blender_script(prev_code, timeout_sec=60)
                if not pres.get("ok") or not prev_png.exists():
                    break
                sp_ok, sp_issues = evaluate_spatial_telemetry(pres.get("spatial"))
                need_recheck = False
                if not sp_ok:
                    if any("low_hero_coverage" in x for x in sp_issues):
                        cam_dist_mult = max(0.65, cam_dist_mult * 0.78)
                        need_recheck = True
                    if any("behind_camera" in x for x in sp_issues):
                        cam_dist_mult = min(1.5, cam_dist_mult * 1.35)
                        need_recheck = True
                else:
                    from PIL import Image, ImageStat

                    with Image.open(prev_png) as pim:
                        luma = float(ImageStat.Stat(pim.convert("L")).mean[0])
                    if luma < 11.0:
                        key_energy_mult = min(3.0, key_energy_mult * 1.8)
                        need_recheck = True
                    elif settings is not None:
                        v_rep = _inspect_blender_preview_vision(prev_png, str(shot_params.get("callout_text") or role), settings)
                        if v_rep and not v_rep.get("passed", True):
                            if v_rep.get("too_dark"):
                                key_energy_mult = min(3.0, key_energy_mult * 1.7)
                                need_recheck = True
                            if v_rep.get("too_close"):
                                cam_dist_mult = min(1.55, cam_dist_mult * 1.25)
                                need_recheck = True
                            elif v_rep.get("too_far"):
                                cam_dist_mult = max(0.65, cam_dist_mult * 0.80)
                                need_recheck = True
                if not need_recheck:
                    break

    body = _build_stage_body(
        stage_name, role, shot_params,
        pbr_dir=pbr_dir, hdri_path=hdri_path,
        cam_dist_mult=cam_dist_mult, key_energy_mult=key_energy_mult,
    )

    bpy_code = (
        _common_blender_setup("#060D1A", rw, rh, total_f, clear_empty=True)
        + "\ntry:\n    scene.eevee.taa_render_samples = 4\nexcept Exception:\n    pass\nfrom pathlib import Path\n"
        + body
        + f"""
for f in range(1, {total_f} + 1):
    u = (f - 1) / max(1, {total_f} - 1)
    animate_at(u)
    scene.frame_set(f)
    scene.render.filepath = str({json.dumps(str(frames_ph := '__FRAMES_DIR__'))}) + f'/f_{{f:05d}}.png'
    bpy.ops.render.render(write_still=True)
"""
        + BLENDER_SPATIAL_TELEMETRY_SNIPPET
    )
    with tempfile.TemporaryDirectory(prefix=f"creatoros_{stage_name}_") as td:
        frames_dir = Path(td)
        final_code = bpy_code.replace(json.dumps(str(frames_ph)), json.dumps(str(frames_dir)))
        res = blender_bridge.run_blender_script(final_code, timeout_sec=240)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or f"Blender stage {stage_name} failed ({role})")
        return _encode_eevee_frames(frames_dir, render_fps, fps, width, height, duration_sec, out_mp4, ffmpeg_bin)
