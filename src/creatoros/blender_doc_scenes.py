"""Blender 5.3 EEVEE Documentary 3D Scene Renderer (`.glb`/`.blend` + procedural physics scenes).

Generates short, genuine animated 3D clips (~16-20 EEVEE frames interpolated smoothly to 30 fps)
so real `.glb` props and procedural physical simulations render reliably within RTX 3050 budgets.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from creatoros import blender_bridge
from creatoros.ffmpeg_utils import h264_encoder_args

PROCEDURAL_3D_PRESETS = {
    "procedural_orbital_rig",
    "procedural_earth_freeze",
    "procedural_city_blackout",
    "procedural_pressure_cutaway",
    "ocean_submarine",
}


def pick_procedural_preset(query: str) -> str | None:
    """Return a matching procedural Blender EEVEE 3D simulation preset if the query depicts one."""
    q = re.sub(r"\b(?:without|no|missing)\s+(?:the\s+)?sun\b", "sunless", (query or "").lower())
    if any(k in q for k in ("blackout", "power grid", "lights go out", "city dark", "streetlights")):
        return "procedural_city_blackout"
    if any(k in q for k in ("freeze", "freezing earth", "ice age", "glacier", "sub-zero", "-200", "-100", "frost")):
        return "procedural_earth_freeze"
    if any(k in q for k in ("submarine", "titanic", "submersible", "implosion")):
        return "ocean_submarine"
    if any(k in q for k in ("pressure", "cabin", "airplane window", "pin-hole", "pinhole", "hull", "decompress", "depth")):
        return "procedural_pressure_cutaway"
    if any(k in q for k in ("sun", "orbit", "orbital", "solar system", "planet", "earth", "gravity")):
        return "procedural_orbital_rig"
    return None


def _encode_eevee_frames(
    frames_dir: Path,
    render_fps: float,
    out_fps: int,
    width: int,
    height: int,
    duration_sec: float,
    out_mp4: Path,
    ffmpeg_bin: Path,
    *,
    frame_ext: str = "png",
) -> Path:
    ff_cmd = [
        str(ffmpeg_bin),
        "-y",
        "-v",
        "error",
        "-framerate",
        f"{render_fps:.3f}",
        "-i",
        str(frames_dir / f"f_%05d.{frame_ext}"),
        "-vf",
        f"scale={width}:{height}:flags=lanczos",
        "-r",
        str(out_fps),
        *h264_encoder_args(ffmpeg_bin, cq=12),
        "-t",
        f"{duration_sec:.3f}",
        str(out_mp4),
    ]
    ff = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=120, check=False)
    if ff.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"FFmpeg EEVEE encode failed: {ff.stderr[-300:]}")
    return out_mp4


def _common_blender_setup(bg_hex: str, rw: int, rh: int, total_f: int, *, clear_empty: bool) -> str:
    hx = bg_hex.lstrip("#") or "060A14"
    r_v = int(hx[0:2], 16) / 255.0
    g_v = int(hx[2:4], 16) / 255.0
    b_v = int(hx[4:6], 16) / 255.0
    preamble = "bpy.ops.wm.read_factory_settings(use_empty=True)\n" if clear_empty else ""
    return f"""
import bpy, math, mathutils
{preamble}scene = bpy.context.scene
for eng in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE'):
    try:
        scene.render.engine = eng
        break
    except Exception:
        pass
scene.render.resolution_x = {rw}
scene.render.resolution_y = {rh}
scene.render.fps = 24
scene.frame_start = 1
scene.frame_end = {total_f}
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGB'
scene.render.image_settings.compression = 0
try:
    if hasattr(scene, 'eevee'):
        if hasattr(scene.eevee, 'taa_render_samples'):
            scene.eevee.taa_render_samples = 8
        if hasattr(scene.eevee, 'use_raytracing'):
            scene.eevee.use_raytracing = False
        if hasattr(scene.eevee, 'shadow_resolution_scale'):
            scene.eevee.shadow_resolution_scale = 0.75
except Exception:
    pass
if scene.world is None:
    scene.world = bpy.data.worlds.new('World')
scene.world.use_nodes = True
bg = scene.world.node_tree.nodes.get('Background')
if bg:
    bg.inputs[0].default_value = ({r_v:.4f}, {g_v:.4f}, {b_v:.4f}, 1.0)
    bg.inputs[1].default_value = 0.75
"""


def render_model_asset_clip(
    *,
    asset_path: Path,
    out_mp4: Path,
    duration_sec: float,
    width: int,
    height: int,
    fps: int,
    bg_hex: str,
    accent_hex: str,
    ffmpeg_bin: Path,
) -> Path:
    """Render an orbiting 3-point studio shot of a `.blend` or `.glb`/`.gltf` model in Blender EEVEE."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total_f = min(32, max(16, int(round(duration_sec * 10.0))))
    render_fps = max(4.0, total_f / max(0.35, duration_sec))
    rw, rh = (1080, 1920) if height >= width else (1920, 1080)
    is_glb = asset_path.suffix.lower() in (".glb", ".gltf")
    ac = accent_hex.lstrip("#") or "38BDF8"
    ar, ag, ab = int(ac[0:2], 16) / 255.0, int(ac[2:4], 16) / 255.0, int(ac[4:6], 16) / 255.0

    with tempfile.TemporaryDirectory(prefix="creatoros_b3d_") as td:
        frames_dir = Path(td)
        if is_glb:
            load_block = (
                _common_blender_setup(bg_hex, rw, rh, total_f, clear_empty=True)
                + f"\nbpy.ops.import_scene.gltf(filepath={json.dumps(str(asset_path.resolve()))})\n"
            )
        else:
            load_block = _common_blender_setup(bg_hex, rw, rh, total_f, clear_empty=False).replace(
                "scene = bpy.context.scene",
                f"bpy.ops.wm.open_mainfile(filepath={json.dumps(str(asset_path.resolve()))})\nscene = bpy.context.scene",
            )

        bpy_code = (
            load_block
            + f"""
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
if not meshes:
    raise RuntimeError('No meshes in 3D asset')
pts = [o.matrix_world @ mathutils.Vector(v) for o in meshes for v in o.bound_box]
center = sum(pts, mathutils.Vector((0, 0, 0))) / max(1, len(pts))
span = max(0.6, max((p - center).length for p in pts))

target = bpy.data.objects.new('CamTarget', None)
target.location = center
bpy.context.scene.collection.objects.link(target)

cam_data = bpy.data.cameras.new('DocCam')
cam_data.lens = 36
cam = bpy.data.objects.new('DocCam', cam_data)
bpy.context.scene.collection.objects.link(cam)
scene.camera = cam
cns = cam.constraints.new(type='TRACK_TO')
cns.target = target
cns.track_axis = 'TRACK_NEGATIVE_Z'
cns.up_axis = 'UP_Y'

key = bpy.data.lights.new('KeyLight', type='AREA')
key.energy = max(400.0, 450.0 * span)
key_obj = bpy.data.objects.new('KeyLight', key)
key_obj.location = (center.x + span * 2.2, center.y - span * 2.2, center.z + span * 1.8)
bpy.context.scene.collection.objects.link(key_obj)

rim = bpy.data.lights.new('RimLight', type='AREA')
rim.energy = max(250.0, 280.0 * span)
rim.color = ({ar:.3f}, {ag:.3f}, {ab:.3f})
rim_obj = bpy.data.objects.new('RimLight', rim)
rim_obj.location = (center.x - span * 2.0, center.y + span * 2.0, center.z + span * 1.2)
bpy.context.scene.collection.objects.link(rim_obj)

for f in range(1, {total_f} + 1):
    u = (f - 1) / max(1, {total_f} - 1)
    ang = -0.65 + 1.05 * u
    dist = span * (2.5 - 0.50 * u)
    cam.location = (center.x + math.sin(ang) * dist, center.y - math.cos(ang) * dist, center.z + span * 0.42)
    scene.frame_set(f)
    scene.render.filepath = str({json.dumps(str(frames_dir))} + f'/f_{{f:05d}}.png')
    bpy.ops.render.render(write_still=True)
"""
        )
        res = blender_bridge.run_blender_script(bpy_code, timeout_sec=180)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "Blender model render failed")
        return _encode_eevee_frames(frames_dir, render_fps, fps, width, height, duration_sec, out_mp4, ffmpeg_bin)


def render_procedural_doc_clip(
    *,
    preset: str,
    out_mp4: Path,
    duration_sec: float,
    width: int,
    height: int,
    fps: int,
    bg_hex: str,
    accent_hex: str,
    ffmpeg_bin: Path,
) -> Path:
    """Render a reusable animated procedural 3D simulation scene in Blender 5.3 EEVEE."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total_f = min(32, max(16, int(round(duration_sec * 10.0))))
    render_fps = max(4.0, total_f / max(0.35, duration_sec))
    rw, rh = (1080, 1920) if height >= width else (1920, 1080)

    if preset == "procedural_city_blackout":
        scene_body = """
bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 0))
grid = bpy.context.active_object
gm = bpy.data.materials.new('GroundMat')
gm.use_nodes = True
gm.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.02, 0.03, 0.06, 1)
grid.data.materials.append(gm)

buildings = []
win_mats = []
import random
rng = random.Random(42)
for ix in range(-3, 4):
    for iy in range(-2, 4):
        if ix == 0 and iy < 2:
            continue
        bh = rng.uniform(2.5, 9.5)
        bpy.ops.mesh.primitive_cube_add(size=1.2, location=(ix * 2.1, iy * 2.4, bh * 0.5))
        b = bpy.context.active_object
        b.scale = (1.0, 1.0, bh / 1.2)
        m = bpy.data.materials.new(f'BMat_{ix}_{iy}')
        m.use_nodes = True
        bsdf = m.node_tree.nodes['Principled BSDF']
        bsdf.inputs['Base Color'].default_value = (0.05, 0.07, 0.12, 1)
        bsdf.inputs['Emission Color'].default_value = (1.0, 0.78, 0.35, 1) if (ix + iy) % 2 == 0 else (0.3, 0.78, 1.0, 1)
        bsdf.inputs['Emission Strength'].default_value = 2.8
        b.data.materials.append(m)
        buildings.append(b)
        win_mats.append((m, rng.uniform(0.22, 0.72)))

cam_d = bpy.data.cameras.new('DocCam')
cam_d.lens = 30
cam = bpy.data.objects.new('DocCam', cam_d)
bpy.context.scene.collection.objects.link(cam)
scene.camera = cam
target = bpy.data.objects.new('Tgt', None)
target.location = (0, 3.0, 2.8)
bpy.context.scene.collection.objects.link(target)
cns = cam.constraints.new('TRACK_TO')
cns.target = target
cns.track_axis = 'TRACK_NEGATIVE_Z'
cns.up_axis = 'UP_Y'

def animate_at(u):
    cam.location = (math.sin(u * 0.8) * 1.6, -7.5 + u * 2.8, 5.2 - u * 1.2)
    for m, thresh in win_mats:
        bsdf = m.node_tree.nodes['Principled BSDF']
        bsdf.inputs['Emission Strength'].default_value = 0.02 if u >= thresh else 2.8
"""
    elif preset == "procedural_earth_freeze":
        scene_body = """
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=1.6, location=(0, 0, 0))
earth = bpy.context.active_object
em = bpy.data.materials.new('EarthFreezeMat')
em.use_nodes = True
nt = em.node_tree
nodes, links = nt.nodes, nt.links
bsdf = nodes['Principled BSDF']
coord = nodes.new('ShaderNodeTexCoord')
sep = nodes.new('ShaderNodeSeparateXYZ')
abs_z = nodes.new('ShaderNodeMath'); abs_z.operation = 'ABSOLUTE'
thresh = nodes.new('ShaderNodeMath'); thresh.operation = 'SUBTRACT'
noise = nodes.new('ShaderNodeTexNoise'); noise.inputs['Scale'].default_value = 6.5
ramp = nodes.new('ShaderNodeValToRGB')
ramp.color_ramp.elements[0].position = 0.35; ramp.color_ramp.elements[0].color = (0.04, 0.25, 0.72, 1)
ramp.color_ramp.elements[1].position = 0.55; ramp.color_ramp.elements[1].color = (0.82, 0.94, 1.0, 1)
links.new(coord.outputs['Object'], sep.inputs['Vector'])
links.new(sep.outputs['Z'], abs_z.inputs[0])
links.new(abs_z.outputs['Value'], thresh.inputs[0])
links.new(thresh.outputs['Value'], ramp.inputs['Fac'])
links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
earth.data.materials.append(em)

l_d = bpy.data.lights.new('SunKey', type='SUN')
l_d.energy = 3.2
l_o = bpy.data.objects.new('SunKey', l_d)
l_o.rotation_euler = (0.8, 0.2, -0.7)
bpy.context.scene.collection.objects.link(l_o)

cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = 42
cam = bpy.data.objects.new('DocCam', cam_d)
bpy.context.scene.collection.objects.link(cam)
scene.camera = cam
target = bpy.data.objects.new('Tgt', None); target.location = (0, 0, 0)
bpy.context.scene.collection.objects.link(target)
cns = cam.constraints.new('TRACK_TO'); cns.target = target; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    earth.rotation_euler.z = u * 1.4
    # Advance frost threshold across Z latitude from poles inward
    thresh.inputs[1].default_value = -1.2 + u * 1.4
    l_d.energy = max(0.35, 3.2 - u * 2.5)
    cam.location = (math.sin(u * 0.6) * 1.5, -5.2 + u * 0.8, 1.4 - u * 0.3)
"""
    elif preset == "procedural_pressure_cutaway":
        scene_body = """
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.95, depth=3.6, location=(0, 0, 0), rotation=(0, math.pi/2, 0))
hull = bpy.context.active_object
bpy.ops.object.shade_smooth()
hm = bpy.data.materials.new('HullMat')
hm.use_nodes = True
hm.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.14, 0.22, 0.34, 1)
hm.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.88
hm.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.28
hull.data.materials.append(hm)

# Tapered submarine hull assembly under clean world-aligned Empty rig (prevents 90-deg parent axis rotation)
sub_rig = bpy.data.objects.new('SubRig', None)
bpy.context.scene.collection.objects.link(sub_rig)
hull.parent = sub_rig
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.95, location=(1.8, 0, 0))
nose = bpy.context.active_object; nose.scale = (1.1, 1.0, 1.0); bpy.ops.object.shade_smooth(); nose.parent = sub_rig; nose.data.materials.append(hm)
bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=0.95, radius2=0.18, depth=1.5, location=(-2.55, 0, 0), rotation=(0, -math.pi/2, 0))
tail = bpy.context.active_object; bpy.ops.object.shade_smooth(); tail.parent = sub_rig; tail.data.materials.append(hm)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.2, 0, 1.15))
tower = bpy.context.active_object; tower.scale = (0.95, 0.36, 0.72); tower.parent = sub_rig; tower.data.materials.append(hm)

bpy.ops.mesh.primitive_torus_add(major_radius=1.35, minor_radius=0.045, location=(0.5, 0, 0), rotation=(0, math.pi/2, 0))
ring1 = bpy.context.active_object; bpy.ops.object.shade_smooth()
bpy.ops.mesh.primitive_torus_add(major_radius=1.35, minor_radius=0.045, location=(-0.6, 0, 0), rotation=(0, math.pi/2, 0))
ring2 = bpy.context.active_object; bpy.ops.object.shade_smooth()
rm = bpy.data.materials.new('PressRing')
rm.use_nodes = True
rm.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.22, 0.78, 1.0, 1)
rm.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 5.5
ring1.data.materials.append(rm); ring2.data.materials.append(rm)

l_d = bpy.data.lights.new('AreaK', type='AREA'); l_d.energy = 750; l_d.color = (0.65, 0.88, 1.0)
l_o = bpy.data.objects.new('AreaK', l_d); l_o.location = (2.8, -4.5, 2.8)
bpy.context.scene.collection.objects.link(l_o)
rim_d = bpy.data.lights.new('RimK', type='AREA'); rim_d.energy = 420; rim_d.color = (0.15, 0.72, 0.98)
rim_o = bpy.data.objects.new('RimK', rim_d); rim_o.location = (-2.6, 3.6, 1.8)
bpy.context.scene.collection.objects.link(rim_o)
cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = 34
cam = bpy.data.objects.new('DocCam', cam_d); bpy.context.scene.collection.objects.link(cam)
scene.camera = cam
target = bpy.data.objects.new('Tgt', None); target.location = (0, 0, 0.15)
bpy.context.scene.collection.objects.link(target)
cns = cam.constraints.new('TRACK_TO'); cns.target = target; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    squeeze = 1.0 - 0.22 * max(0.0, u - 0.25)
    sub_rig.scale = (1.0, squeeze, squeeze)
    ps = 1.25 - 0.42 * ((u * 2.2) % 1.0)
    ring1.scale = (1.0, ps, ps); ring2.scale = (1.0, ps, ps)
    cam.location = (-2.4 + u * 2.8, -5.6 + u * 0.9, 1.75 - u * 0.35)
"""
    else:  # procedural_orbital_rig
        scene_body = """
bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=24, radius=0.95, location=(0, 0, 0))
sun = bpy.context.active_object
sm = bpy.data.materials.new('SunMat'); sm.use_nodes = True
sbsdf = sm.node_tree.nodes['Principled BSDF']
sbsdf.inputs['Emission Color'].default_value = (1.0, 0.72, 0.18, 1)
sbsdf.inputs['Emission Strength'].default_value = 9.0
sun.data.materials.append(sm)

bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, radius=0.32, location=(2.6, 0, 0))
earth = bpy.context.active_object
em = bpy.data.materials.new('EarthMat'); em.use_nodes = True
em.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.12, 0.48, 0.92, 1)
em.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.05, 0.25, 0.55, 1)
em.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 0.8
earth.data.materials.append(em)

bpy.ops.mesh.primitive_torus_add(major_radius=2.6, minor_radius=0.025, location=(0, 0, 0))
orb = bpy.context.active_object
om = bpy.data.materials.new('OrbMat'); om.use_nodes = True
om.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (0.22, 0.74, 0.97, 1)
om.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 2.5
orb.data.materials.append(om)

l_d = bpy.data.lights.new('StarPt', type='POINT'); l_d.energy = 800
l_o = bpy.data.objects.new('StarPt', l_d); l_o.location = (0, 0, 0)
bpy.context.scene.collection.objects.link(l_o)

cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = 34
cam = bpy.data.objects.new('DocCam', cam_d); bpy.context.scene.collection.objects.link(cam)
scene.camera = cam
target = bpy.data.objects.new('Tgt', None); target.location = (0.5, 0, 0)
bpy.context.scene.collection.objects.link(target)
cns = cam.constraints.new('TRACK_TO'); cns.target = target; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    if u < 0.32:
        sun.scale = (1.0, 1.0, 1.0)
        sbsdf.inputs['Emission Strength'].default_value = 9.0
        l_d.energy = 800.0
    else:
        shrink = max(0.01, 1.0 - (u - 0.32) * 3.5)
        sun.scale = (shrink, shrink, shrink)
        sbsdf.inputs['Emission Strength'].default_value = max(0.0, 9.0 * shrink)
        l_d.energy = max(35.0, 800.0 * shrink)
    ang = min(u, 0.58) * 1.35
    bx, by = 2.6 * math.cos(ang), 2.6 * math.sin(ang)
    if u <= 0.58:
        earth.location = (bx, by, 0)
    else:
        dt = (u - 0.58) * 5.2
        tx, ty = -math.sin(ang), math.cos(ang)
        earth.location = (bx + tx * dt, by + ty * dt, 0)
    cam.location = (1.0 + u * 0.8, -6.2 + u * 1.2, 3.6 - u * 0.8)
"""

    bpy_code = (
        _common_blender_setup(bg_hex, rw, rh, total_f, clear_empty=True)
        + scene_body
        + f"""
for f in range(1, {total_f} + 1):
    u = (f - 1) / max(1, {total_f} - 1)
    animate_at(u)
    scene.frame_set(f)
    scene.render.filepath = str({json.dumps(str(frames_dir_ph := '__FRAMES_DIR__'))}) + f'/f_{{f:05d}}.png'
    bpy.ops.render.render(write_still=True)
"""
    )
    with tempfile.TemporaryDirectory(prefix="creatoros_bproc_") as td:
        frames_dir = Path(td)
        final_code = bpy_code.replace(json.dumps(str(frames_dir_ph)), json.dumps(str(frames_dir)))
        res = blender_bridge.run_blender_script(final_code, timeout_sec=180)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or f"Blender procedural {preset} failed")
        return _encode_eevee_frames(frames_dir, render_fps, fps, width, height, duration_sec, out_mp4, ffmpeg_bin)


def ocean_submarine_shot_plan(
    beat_idx: int,
    total_beats: int,
    narration: str = "",
    visual_objective: str = "",
) -> dict[str, Any]:
    """Derive a coordinated ocean-submarine shot config + HUD telemetry from narration & beat position."""
    nar_low = (narration or "").lower()
    vis_low = (visual_objective or "").lower()
    frac0 = beat_idx / max(1, total_beats)
    frac1 = (beat_idx + 1) / max(1, total_beats)
    start_m = int(round(50 + 3750 * frac0))
    end_m = int(round(50 + 3750 * frac1))

    def _pick_from(txt: str) -> tuple[str, int, int, str] | None:
        if any(k in txt for k in ("millisecond", "मिलीसेकंड", "पिचक", "भाप", "इम्प्लोड", "इम्प्लोजन", "implod", "collaps")):
            return ("implosion_climax", 3400, 3800, "STRUCTURAL IMPLOSION < 20 MS")
        if any(k in txt for k in ("specialized", "cameron", "bathysphere", "sphere", "versus", "vs", "तुलना", "स्पेशलाइज्ड", "टिक", "कमजोर", "कमज़ोर")):
            return ("sub_comparison", 3720, 3800, "STANDARD HULL VS TITANIUM SPHERE")
        if any(k in txt for k in ("bow", "stern", "intact", "split", "बाउ", "स्टर्न", "अखंड", "डूबी", "1912")):
            return ("bow_stern_split", 3760, 3800, "1912 WRECK • INTACT BOW & STERN")
        if any(k in txt for k in ("inside", "interior", "cabin", "cutaway", "crew", "पॉकेट", "जिस्म", "अंदर", "केबिन", "संरचना", "इंजीनियरिंग")):
            return ("cutaway_interior", max(600, start_m), end_m, "CABIN INTERIOR CUTAWAY")
        if any(k in txt for k in ("pressure", "atm", "force", "squeeze", "दबाव", "एटीएम", "बल", "प्रेशर", "वज़न", "वजन", "हाथी", "पाउंड", "crush", "क्रश", "कुचल")):
            return ("pressure_squeeze", start_m, end_m, f"{max(80, end_m // 10)} ATM EXTERNAL PRESSURE")
        if any(k in txt for k in ("जाती", "पहुँच", "पहुंच", "enter", "descend", "sink", "dive", "गहराई में")):
            return ("descent_opening", start_m, end_m, f"DEEP DESCENT • {end_m:,} M")
        if any(k in txt for k in ("wreck", "titanic", "टाइटेनिक", "floor", "फर्श", "bottom", "मलबे", "मलबा", "तह", "अंत", "darkness", "debris")):
            return ("wreck_payoff", 3750, 3800, "TITANIC WRECK • 3,800 M")
        return None

    if beat_idx == 0:
        role = "implosion_hook"
        start_m, end_m = 3680, 3800
        callout = "FLASH-FORWARD • < 20 MS CRUSH"
    elif (picked := (_pick_from(nar_low) or _pick_from(vis_low))) is not None:
        role, start_m, end_m, callout = picked
    elif beat_idx == total_beats - 1:
        role, start_m, end_m, callout = ("wreck_payoff", 3750, 3800, "TITANIC WRECK • 3,800 M")
    else:
        cycle = (
            "implosion_hook",
            "pressure_squeeze",
            "implosion_climax",
            "cutaway_interior",
            "sub_comparison",
            "bow_stern_split",
            "descent_opening",
            "wreck_payoff",
        )
        role = cycle[min(beat_idx, len(cycle) - 1)]
        callout = f"DEPTH ZONE: {end_m:,} M"

    start_atm = max(1, int(round(1 + start_m / 10.0)))
    end_atm = max(1, int(round(1 + end_m / 10.0)))
    return {
        "shot_role": role,
        "start_depth_m": start_m,
        "end_depth_m": end_m,
        "start_atm": start_atm,
        "end_atm": end_atm,
        "callout_text": callout,
    }


def render_ocean_submarine_shot(
    *,
    shot_params: dict[str, Any],
    out_mp4: Path,
    duration_sec: float,
    width: int,
    height: int,
    fps: int,
    ffmpeg_bin: Path,
) -> Path:
    """Render a full coordinated Blender 5.3 EEVEE Ocean + Multi-Part Submarine + Cutaway + Pressure shot."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total_f = min(36, max(18, int(round(duration_sec * 10.0))))
    render_fps = max(4.0, total_f / max(0.35, duration_sec))
    rw, rh = (1080, 1920) if height >= width else (1920, 1080)

    role = str(shot_params.get("shot_role") or "descent_opening")
    s_dep = float(shot_params.get("start_depth_m", 100))
    e_dep = float(shot_params.get("end_depth_m", 3800))
    imp_u = max(0.15, min(0.82, float(shot_params.get("impact_u", 0.25) or 0.25)))

    scene_script = f"""
import random
SCENE_ROLE = {json.dumps(role)}
START_DEPTH = {s_dep:.1f}
END_DEPTH = {e_dep:.1f}
IMPACT_U = {imp_u:.3f}

def _bevel(obj, w=0.08):
    bv = obj.modifiers.new('Bevel', 'BEVEL')
    bv.width = w
    bv.segments = 3
    bpy.ops.object.shade_smooth()

try:
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Base Contrast'
except Exception:
    pass

# Luminous Deep-Ocean Vertical Gradient World Shader (prevents metallic hull edges from reflecting pitch black)
wnt = scene.world.node_tree
wnodes, wlinks = wnt.nodes, wnt.links
bg_out = wnodes.get('World Output')
w_tex = wnodes.new('ShaderNodeTexCoord')
w_sep = wnodes.new('ShaderNodeSeparateXYZ')
w_ramp = wnodes.new('ShaderNodeValToRGB')
w_ramp.color_ramp.elements[0].position = 0.0; w_ramp.color_ramp.elements[0].color = (0.005, 0.025, 0.062, 1)
e_mid = w_ramp.color_ramp.elements.new(0.48); e_mid.color = (0.010, 0.052, 0.118, 1)
w_ramp.color_ramp.elements[2].position = 1.0; w_ramp.color_ramp.elements[2].color = (0.020, 0.105, 0.195, 1)
wlinks.new(w_tex.outputs['Generated'], w_sep.inputs['Vector'])
wlinks.new(w_sep.outputs['Z'], w_ramp.inputs['Fac'])
if bg:
    wlinks.new(w_ramp.outputs['Color'], bg.inputs[0])
    bg.inputs[1].default_value = 1.05

# 1. Ocean Abyssal Environment: Caustic Terrain Floor, Distant Ridges & Wreck Bow Silhouette
floor_z = -2.75 if SCENE_ROLE in ('wreck_payoff', 'bow_stern_split') else -3.85
bpy.ops.mesh.primitive_grid_add(x_subdivisions=24, y_subdivisions=24, size=38, location=(0, 3.0, floor_z))
floor = bpy.context.active_object
for v in floor.data.vertices:
    x, y = v.co.x, v.co.y
    v.co.z += 0.36 * math.sin(x * 0.55) * math.cos(y * 0.45) + 0.14 * math.sin(x * 1.4 + y * 1.1)
bpy.ops.object.shade_smooth()
fm = bpy.data.materials.new('SeabedMat'); fm.use_nodes = True
fnt = fm.node_tree; fnodes, flinks = fnt.nodes, fnt.links
fbsdf = fnodes['Principled BSDF']
fnoise = fnodes.new('ShaderNodeTexNoise'); fnoise.inputs['Scale'].default_value = 4.2
framp = fnodes.new('ShaderNodeValToRGB')
framp.color_ramp.elements[0].position = 0.25; framp.color_ramp.elements[0].color = (0.016, 0.062, 0.118, 1)
framp.color_ramp.elements[1].position = 0.78; framp.color_ramp.elements[1].color = (0.042, 0.145, 0.245, 1)
flinks.new(fnoise.outputs['Fac'], framp.inputs['Fac'])
flinks.new(framp.outputs['Color'], fbsdf.inputs['Base Color'])
fbsdf.inputs['Roughness'].default_value = 0.85
floor.data.materials.append(fm)

# Subtle background abyssal sea-mount ridges for atmospheric ocean depth
for ri, (rx, ry, rz, rs) in enumerate(((-4.2, 8.8, -2.1, 1.8), (3.8, 9.6, -2.2, 2.2), (0.2, 11.2, -2.5, 2.6))):
    bpy.ops.mesh.primitive_cone_add(vertices=7, radius1=rs, radius2=0.35, depth=3.2, location=(rx, ry, rz), rotation=(0, 0, ri * 0.8))
    rg = bpy.context.active_object; bpy.ops.object.shade_smooth(); rg.data.materials.append(fm)

# Sunken ship wreck bow, deckhouse, angled dark-capped funnels, rust noise & scattered debris (for wreck_payoff)
wreck_grp = bpy.data.objects.new('WreckSilhouette', None)
bpy.context.scene.collection.objects.link(wreck_grp)
wm = bpy.data.materials.new('RustedWreck'); wm.use_nodes = True
wnt = wm.node_tree; wnodes, wlinks = wnt.nodes, wnt.links
wbsdf = wnodes['Principled BSDF']
wnoise = wnodes.new('ShaderNodeTexNoise'); wnoise.inputs['Scale'].default_value = 9.0
wramp = wnodes.new('ShaderNodeValToRGB')
wramp.color_ramp.elements[0].position = 0.25; wramp.color_ramp.elements[0].color = (0.04, 0.03, 0.028, 1)
wramp.color_ramp.elements[1].position = 0.72; wramp.color_ramp.elements[1].color = (0.22, 0.09, 0.045, 1)
wlinks.new(wnoise.outputs['Fac'], wramp.inputs['Fac'])
wlinks.new(wramp.outputs['Color'], wbsdf.inputs['Base Color'])
wbsdf.inputs['Roughness'].default_value = 0.88
wbsdf.inputs['Metallic'].default_value = 0.35

stack_m = bpy.data.materials.new('WreckStack'); stack_m.use_nodes = True
stack_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.16, 0.08, 0.04, 1)
stack_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.82
soot_m = bpy.data.materials.new('SootTop'); soot_m.use_nodes = True
soot_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.02, 0.02, 0.025, 1)
soot_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.90

bow_grp = bpy.data.objects.new('BowDeckRig', None)
bow_grp.parent = wreck_grp
bpy.context.scene.collection.objects.link(bow_grp)

bpy.ops.mesh.primitive_cone_add(vertices=12, radius1=1.45, radius2=0.14, depth=5.2, location=(0.2, 2.8, -1.75), rotation=(0.12, 1.38, -0.35))
w_hull = bpy.context.active_object; w_hull.scale = (0.62, 0.95, 1.10); w_hull.parent = bow_grp; w_hull.data.materials.append(wm); _bevel(w_hull, 0.04)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-0.55, 2.95, -0.95), rotation=(0.08, -0.15, -0.25))
w_deck = bpy.context.active_object; w_deck.scale = (1.55, 0.80, 0.48); w_deck.parent = bow_grp; w_deck.data.materials.append(wm); _bevel(w_deck, 0.04)
for f_i, fx in enumerate((-0.82, -0.15)):
    bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.15, depth=0.92, location=(fx, 3.05, -0.36), rotation=(0.16, -0.24 - f_i * 0.14, 0))
    fn = bpy.context.active_object; fn.parent = bow_grp; fn.data.materials.append(stack_m)
    bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.156, depth=0.22, location=(fx - 0.08, 3.00, 0.06), rotation=(0.16, -0.24 - f_i * 0.14, 0))
    fcap = bpy.context.active_object; fcap.parent = bow_grp; fcap.data.materials.append(soot_m)
for r_i in range(6):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-0.85 + r_i * 0.40, 2.25 + r_i * 0.16, -1.12 - r_i * 0.05))
    post = bpy.context.active_object; post.scale = (0.035, 0.035, 0.48); post.parent = bow_grp; post.data.materials.append(soot_m)
for d_i in range(7):
    bpy.ops.mesh.primitive_cube_add(size=0.45, location=(-2.0 + d_i * 0.68, 1.4 + (d_i % 3) * 0.55, -2.55), rotation=(0.1 * d_i, 0.2, d_i * 0.7))
    deb = bpy.context.active_object; deb.scale = (1.1, 0.55, 0.18); deb.parent = wreck_grp; deb.data.materials.append(wm)
if SCENE_ROLE == 'bow_stern_split':
    bow_grp.location = (-1.25, -0.10, 0.0)
    bpy.ops.mesh.primitive_cube_add(size=1.1, location=(1.85, 3.1, -1.75), rotation=(-0.22, 0.35, 0.42))
    w_stern = bpy.context.active_object; w_stern.scale = (1.65, 0.95, 0.72); w_stern.parent = wreck_grp; w_stern.data.materials.append(wm); _bevel(w_stern, 0.03)
    for gi in range(4):
        bpy.ops.mesh.primitive_cube_add(size=0.25, location=(0.2 + gi * 0.45, 2.5, -2.0 + (gi % 2) * 0.35), rotation=(0.4 * gi, -0.5, 0.3))
        gr = bpy.context.active_object; gr.scale = (2.1, 0.25, 0.25); gr.parent = wreck_grp; gr.data.materials.append(soot_m)
for _ch in wreck_grp.children_recursive:
    _ch.hide_render = SCENE_ROLE not in ('wreck_payoff', 'bow_stern_split')
wreck_grp.location = (0, 0, 0 if SCENE_ROLE in ('wreck_payoff', 'bow_stern_split') else -400)

# Armor Titanium Sphere Comparison Rig (for sub_comparison: thin flexing sub vs armored bathysphere)
comp_grp = bpy.data.objects.new('CompRig', None)
bpy.context.scene.collection.objects.link(comp_grp)
arm_m = bpy.data.materials.new('ArmorSphereMat'); arm_m.use_nodes = True
absdf = arm_m.node_tree.nodes['Principled BSDF']
absdf.inputs['Base Color'].default_value = (0.14, 0.72, 0.96, 1)
absdf.inputs['Metallic'].default_value = 0.88
absdf.inputs['Roughness'].default_value = 0.20
bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=20, radius=1.02, location=(1.45, -0.35, 0.0))
armor_sph = bpy.context.active_object; bpy.ops.object.shade_smooth(); armor_sph.parent = comp_grp; armor_sph.data.materials.append(arm_m)
bpy.ops.mesh.primitive_torus_add(major_radius=1.18, minor_radius=0.055, major_segments=48, minor_segments=14, location=(1.45, -0.35, 0.0))
armor_ring = bpy.context.active_object; bpy.ops.object.shade_smooth(); armor_ring.parent = comp_grp; armor_ring.data.materials.append(arm_m)
for _cch in comp_grp.children_recursive:
    _cch.hide_render = SCENE_ROLE != 'sub_comparison'
comp_grp.location = (0, 0, 0 if SCENE_ROLE == 'sub_comparison' else -400)
ray_mats = []

# Rising Bubble / Marine-Snow Particles (18 crisp emissive spheres - zero expensive alpha sorting)
bubbles = []
bm = bpy.data.materials.new('BubbleMat'); bm.use_nodes = True
bbsdf = bm.node_tree.nodes['Principled BSDF']
bbsdf.inputs['Base Color'].default_value = (0.72, 0.94, 1.0, 1)
bbsdf.inputs['Emission Color'].default_value = (0.35, 0.82, 1.0, 1)
bbsdf.inputs['Emission Strength'].default_value = 1.6
bbsdf.inputs['Roughness'].default_value = 0.1
rng = random.Random(101)
for bi in range(18):
    br = rng.uniform(0.028, 0.065)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=br, location=(0, 0, 0))
    bo = bpy.context.active_object; bpy.ops.object.shade_smooth(); bo.data.materials.append(bm)
    bubbles.append((bo, rng.uniform(-4.5, 4.5), rng.uniform(-2.8, 3.8), rng.uniform(-3.0, 2.8), rng.uniform(1.2, 3.2)))

# 2. Multi-Part Hero Submarine + Cutaway Cabin
sub_rig = bpy.data.objects.new('SubRig', None)
bpy.context.scene.collection.objects.link(sub_rig)

hull_m = bpy.data.materials.new('CarbonTitanium'); hull_m.use_nodes = True
hbsdf = hull_m.node_tree.nodes['Principled BSDF']
hbsdf.inputs['Base Color'].default_value = (0.16, 0.24, 0.34, 1)
hbsdf.inputs['Metallic'].default_value = 0.78
hbsdf.inputs['Roughness'].default_value = 0.34

trim_m = bpy.data.materials.new('AmberTrim'); trim_m.use_nodes = True
trim_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.85, 0.52, 0.08, 1)
trim_m.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.55
trim_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.28

dark_trim_m = bpy.data.materials.new('DarkCarbon'); dark_trim_m.use_nodes = True
dark_trim_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.07, 0.10, 0.15, 1)
dark_trim_m.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.85
dark_trim_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.30

bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.88, depth=3.8, location=(0, 0, 0), rotation=(0, math.pi / 2, 0))
hull = bpy.context.active_object; bpy.ops.object.shade_smooth(); hull.parent = sub_rig; hull.data.materials.append(hull_m)
sol_mod = hull.modifiers.new('WallThick', 'SOLIDIFY')
sol_mod.thickness = 0.06
sol_mod.offset = -1.0

# External structural hull panel seam collars & dorsal spine (breaks flat cylinder look)
for cx in (-1.55, -0.55, 0.55, 1.55):
    bpy.ops.mesh.primitive_torus_add(major_radius=0.89, minor_radius=0.028, major_segments=48, minor_segments=12, location=(cx, 0, 0), rotation=(0, math.pi / 2, 0))
    col = bpy.context.active_object; bpy.ops.object.shade_smooth(); col.parent = sub_rig; col.data.materials.append(dark_trim_m)
    col.hide_render = SCENE_ROLE in ('cutaway_interior', 'pressure_squeeze', 'implosion_climax')

bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-0.55, 0, 0.87))
spine = bpy.context.active_object; spine.scale = (2.4, 0.14, 0.12); spine.parent = sub_rig; spine.data.materials.append(hull_m); _bevel(spine, 0.02)
bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.11, depth=0.35, location=(1.82, -0.45, -0.52), rotation=(0, math.pi / 2, 0))
lamp_l = bpy.context.active_object; bpy.ops.object.shade_smooth(); lamp_l.parent = sub_rig; lamp_l.data.materials.append(trim_m)
bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.11, depth=0.35, location=(1.82, 0.45, -0.52), rotation=(0, math.pi / 2, 0))
lamp_r = bpy.context.active_object; bpy.ops.object.shade_smooth(); lamp_r.parent = sub_rig; lamp_r.data.materials.append(trim_m)

bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=0.88, radius2=0.14, depth=1.35, location=(-2.55, 0, 0), rotation=(0, -math.pi / 2, 0))
stern = bpy.context.active_object; bpy.ops.object.shade_smooth(); stern.parent = sub_rig; stern.data.materials.append(dark_trim_m)

# Acrylic Dome Nose
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.84, location=(1.88, 0, 0))
dome = bpy.context.active_object; bpy.ops.object.shade_smooth(); dome.parent = sub_rig
gm = bpy.data.materials.new('GlassDome'); gm.use_nodes = True
gbsdf = gm.node_tree.nodes['Principled BSDF']
gbsdf.inputs['Base Color'].default_value = (0.05, 0.30, 0.52, 1)
gbsdf.inputs['Emission Color'].default_value = (0.04, 0.24, 0.44, 1)
gbsdf.inputs['Emission Strength'].default_value = 0.42
gbsdf.inputs['Roughness'].default_value = 0.18
dome.data.materials.append(gm)

# Beveled Conning Sail + Accent Stripe + Dive Fins + Tail Shroud
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.25, 0, 0.98))
sail = bpy.context.active_object; sail.scale = (1.18, 0.30, 0.56); sail.parent = sub_rig; sail.data.materials.append(dark_trim_m); _bevel(sail, 0.08)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.25, 0, 1.18))
sail_cap = bpy.context.active_object; sail_cap.scale = (1.05, 0.24, 0.08); sail_cap.parent = sub_rig; sail_cap.data.materials.append(trim_m); _bevel(sail_cap, 0.02)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-1.85, 0, 0))
fins = bpy.context.active_object; fins.scale = (0.42, 2.25, 0.07); fins.parent = sub_rig; fins.data.materials.append(trim_m); _bevel(fins, 0.03)
bpy.ops.mesh.primitive_torus_add(major_radius=0.45, minor_radius=0.06, location=(-3.25, 0, 0), rotation=(0, math.pi / 2, 0))
shroud = bpy.context.active_object; bpy.ops.object.shade_smooth(); shroud.parent = sub_rig; shroud.data.materials.append(trim_m)

prop_grp = bpy.data.objects.new('PropSpin', None); prop_grp.location = (-3.25, 0, 0); prop_grp.parent = sub_rig
bpy.context.scene.collection.objects.link(prop_grp)
for bp in range(2):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0), rotation=(bp * math.pi / 2, 0, 0.3))
    bl = bpy.context.active_object; bl.scale = (0.05, 0.72, 0.14); bl.parent = prop_grp; bl.data.materials.append(trim_m)

# Interior Cutaway Cabin (smooth structural ribs, dark deck, sloped pilot chair + multi-screen cockpit console)
rib_m = bpy.data.materials.new('TitanRib'); rib_m.use_nodes = True
rib_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.58, 0.66, 0.74, 1)
rib_m.node_tree.nodes['Principled BSDF'].inputs['Metallic'].default_value = 0.92
rib_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.25
for rx in (-0.95, 0.0, 0.95):
    bpy.ops.mesh.primitive_torus_add(major_radius=0.76, minor_radius=0.055, major_segments=48, minor_segments=18, location=(rx, 0, 0), rotation=(0, math.pi / 2, 0))
    rb = bpy.context.active_object; bpy.ops.object.shade_smooth(); rb.parent = sub_rig; rb.data.materials.append(rib_m)

bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.15, 0, -0.45))
deck = bpy.context.active_object; deck.scale = (2.8, 1.15, 0.08); deck.parent = sub_rig; deck.data.materials.append(dark_trim_m)

# Dark Console Housing + 2 Distinct Glowing Telemetry Screens (no white solid block!)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(1.15, 0, -0.14))
con_body = bpy.context.active_object; con_body.scale = (0.34, 0.86, 0.44); con_body.parent = sub_rig; con_body.data.materials.append(dark_trim_m); _bevel(con_body, 0.05)

con_m = bpy.data.materials.new('ConsoleGlow'); con_m.use_nodes = True
cbsdf = con_m.node_tree.nodes['Principled BSDF']
cbsdf.inputs['Emission Color'].default_value = (0.12, 0.82, 1.0, 1)
cbsdf.inputs['Emission Strength'].default_value = 4.2
for sy in (-0.20, 0.20):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.98, sy, -0.05), rotation=(0, -0.25, 0))
    scr = bpy.context.active_object; scr.scale = (0.04, 0.28, 0.18); scr.parent = sub_rig; scr.data.materials.append(con_m)

seat_m = bpy.data.materials.new('SeatMat'); seat_m.use_nodes = True
seat_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.55, 0.14, 0.10, 1)
seat_m.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = 0.55
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.25, 0.14, -0.28))
seat_pad = bpy.context.active_object; seat_pad.scale = (0.44, 0.36, 0.14); seat_pad.parent = sub_rig; seat_pad.data.materials.append(seat_m); _bevel(seat_pad, 0.04)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.06, 0.14, -0.02), rotation=(0, -0.18, 0))
seat_back = bpy.context.active_object; seat_back.scale = (0.12, 0.34, 0.46); seat_back.parent = sub_rig; seat_back.data.materials.append(seat_m); _bevel(seat_back, 0.04)
# Pilot silhouette inside submersible cabin (helmet + visor + flight suit torso)
suit_m = bpy.data.materials.new('PilotSuit'); suit_m.use_nodes = True
suit_m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.12, 0.18, 0.26, 1)
bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.14, depth=0.38, location=(0.24, 0.10, -0.04))
p_torso = bpy.context.active_object; p_torso.parent = sub_rig; p_torso.data.materials.append(suit_m); bpy.ops.object.shade_smooth()
bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=12, radius=0.13, location=(0.28, 0.10, 0.23))
p_head = bpy.context.active_object; p_head.parent = sub_rig; p_head.data.materials.append(trim_m); bpy.ops.object.shade_smooth()

# Boolean Cutaway Cutter Cube slicing camera-facing flank (Y < 0)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.1, -1.35, 0.0))
cutter = bpy.context.active_object; cutter.scale = (3.4, 2.2, 1.75); cutter.parent = sub_rig
cutter.hide_render = True; cutter.display_type = 'WIRE'
cut_mod = hull.modifiers.new('Cutaway', 'BOOLEAN')
cut_mod.operation = 'DIFFERENCE'
cut_mod.object = cutter
if hasattr(cut_mod, 'solver'):
    try:
        cut_mod.solver = 'FLOAT'
    except Exception:
        pass
show_cut = SCENE_ROLE in ('implosion_hook', 'cutaway_interior', 'pressure_squeeze', 'implosion_climax', 'sub_comparison')
cut_mod.show_render = show_cut

# Hull Deformation (mid-fuselage squeeze inward under deep hydrostatic pressure)
sq_mod = hull.modifiers.new('Crush', 'SIMPLE_DEFORM')
sq_mod.deform_method = 'TAPER'
sq_mod.deform_axis = 'Z'
sq_mod.factor = 0.0

# Radial 3D Pressure Cones (pointing inward on pressure_squeeze & implosion_climax)
parrows = []
pm = bpy.data.materials.new('PressArrowMat'); pm.use_nodes = True
pbsdf = pm.node_tree.nodes['Principled BSDF']
pbsdf.inputs['Base Color'].default_value = (1.0, 0.28, 0.14, 1)
pbsdf.inputs['Emission Color'].default_value = (1.0, 0.32, 0.12, 1)
pbsdf.inputs['Emission Strength'].default_value = 6.0
for ai in range(8):
    ang = ai * (math.pi * 2 / 8)
    bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.14, radius2=0.0, depth=0.45, location=(0, 0, 0))
    ar = bpy.context.active_object; ar.parent = sub_rig; ar.data.materials.append(pm)
    ar.hide_render = SCENE_ROLE not in ('implosion_hook', 'pressure_squeeze', 'implosion_climax')
    parrows.append((ar, ang, -0.35 + (ai % 2) * 0.7))

# Implosion Debris Plates + Core Flash Sphere (for implosion_climax & implosion_hook burst)
debris = []
for di in range(12):
    bpy.ops.mesh.primitive_cube_add(size=0.22, location=(0, 0, 0))
    db = bpy.context.active_object; db.scale = (1.3, 0.8, 0.2); db.parent = sub_rig; db.data.materials.append(hull_m)
    db.hide_render = SCENE_ROLE not in ('implosion_climax', 'implosion_hook')
    ang = di * (math.pi * 2 / 12)
    debris.append((db, (rng.uniform(-0.8, 0.8), math.cos(ang), math.sin(ang))))

bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, radius=0.45, location=(0.2, 0, 0))
shock_sph = bpy.context.active_object; bpy.ops.object.shade_smooth(); shock_sph.parent = sub_rig
shm = bpy.data.materials.new('ShockFlash'); shm.use_nodes = True
shbsdf = shm.node_tree.nodes['Principled BSDF']
shbsdf.inputs['Emission Color'].default_value = (1.0, 0.48, 0.14, 1)
shbsdf.inputs['Emission Strength'].default_value = 9.0
shbsdf.inputs['Base Color'].default_value = (1.0, 0.65, 0.20, 1)
shock_sph.data.materials.append(shm)
shock_sph.hide_render = SCENE_ROLE not in ('implosion_climax', 'implosion_hook')

# 3. Underwater Sub Lights + Overhead Depth Key + Cabin Alarm Point Light
spot_d = bpy.data.lights.new('SubSpot', type='SPOT'); spot_d.energy = 1600; spot_d.spot_size = 0.72; spot_d.spot_blend = 0.5; spot_d.color = (0.72, 0.94, 1.0)
spot_o = bpy.data.objects.new('SubSpot', spot_d); spot_o.location = (2.4, 0, -0.15); spot_o.rotation_euler = (0, -math.pi / 2 + 0.12, 0); spot_o.parent = sub_rig
bpy.context.scene.collection.objects.link(spot_o)

top_d = bpy.data.lights.new('OceanTop', type='AREA'); top_d.energy = 1150; top_d.size = 14.0; top_d.color = (0.34, 0.80, 1.0)
top_o = bpy.data.objects.new('OceanTop', top_d); top_o.location = (0, -2.5, 6.2)
bpy.context.scene.collection.objects.link(top_o)

rim_d = bpy.data.lights.new('OceanRim', type='AREA'); rim_d.energy = 1200; rim_d.size = 9.0; rim_d.color = (0.28, 0.82, 1.0); rim_d.use_shadow = False
rim_o = bpy.data.objects.new('OceanRim', rim_d); rim_o.location = (0, 4.8, 2.8)
bpy.context.scene.collection.objects.link(rim_o)
rim_cns = rim_o.constraints.new('TRACK_TO'); rim_cns.target = sub_rig; rim_cns.track_axis = 'TRACK_NEGATIVE_Z'; rim_cns.up_axis = 'UP_Y'

bot_d = bpy.data.lights.new('FloorBounce', type='AREA'); bot_d.energy = 420; bot_d.size = 11.0; bot_d.color = (0.14, 0.54, 0.84); bot_d.use_shadow = False
bot_o = bpy.data.objects.new('FloorBounce', bot_d); bot_o.location = (0, -2.5, -4.0); bot_o.rotation_euler = (math.pi, 0, 0)
bpy.context.scene.collection.objects.link(bot_o)

cab_d = bpy.data.lights.new('CabinGlow', type='POINT'); cab_d.energy = 160; cab_d.color = (0.18, 0.82, 1.0)
cab_o = bpy.data.objects.new('CabinGlow', cab_d); cab_o.location = (0.3, -0.15, 0.25); cab_o.parent = sub_rig
bpy.context.scene.collection.objects.link(cab_o)

rov_d = bpy.data.lights.new('RovBeam', type='SPOT'); rov_d.energy = 2600; rov_d.spot_size = 0.92; rov_d.spot_blend = 0.65; rov_d.color = (0.85, 0.94, 1.0)
rov_o = bpy.data.objects.new('RovBeam', rov_d); rov_o.location = (-2.6, -2.5, 1.0)
bpy.context.scene.collection.objects.link(rov_o)
rov_cns = rov_o.constraints.new('TRACK_TO'); rov_cns.target = w_hull; rov_cns.track_axis = 'TRACK_NEGATIVE_Z'; rov_cns.up_axis = 'UP_Y'
rov_o.hide_render = SCENE_ROLE not in ('wreck_payoff', 'bow_stern_split')
wfill_d = bpy.data.lights.new('WreckFill', type='AREA'); wfill_d.energy = 320; wfill_d.size = 8.0; wfill_d.color = (0.12, 0.48, 0.78)
wfill_o = bpy.data.objects.new('WreckFill', wfill_d); wfill_o.location = (0.4, -0.5, 3.6)
bpy.context.scene.collection.objects.link(wfill_o)
wfill_o.hide_render = SCENE_ROLE not in ('wreck_payoff', 'bow_stern_split')
if SCENE_ROLE in ('wreck_payoff', 'bow_stern_split'):
    fbsdf.inputs['Base Color'].default_value = (0.014, 0.038, 0.068, 1)

lens_by_role = dict(
    implosion_hook=38,
    descent_opening=24,
    pressure_squeeze=30,
    cutaway_interior=46,
    sub_comparison=28,
    implosion_climax=24,
    bow_stern_split=26,
    wreck_payoff=26,
)
cam_d = bpy.data.cameras.new('DocCam'); cam_d.lens = lens_by_role.get(SCENE_ROLE, 28)
cam = bpy.data.objects.new('DocCam', cam_d); bpy.context.scene.collection.objects.link(cam)
scene.camera = cam
tgt = bpy.data.objects.new('CamTgt', None); tgt.location = (-0.15, 0, 0)
bpy.context.scene.collection.objects.link(tgt)
cns = cam.constraints.new('TRACK_TO'); cns.target = tgt; cns.track_axis = 'TRACK_NEGATIVE_Z'; cns.up_axis = 'UP_Y'

def animate_at(u):
    u_snap = 1.0 - (1.0 - u) ** 2.2
    cur_depth = START_DEPTH + (END_DEPTH - START_DEPTH) * u_snap
    dn = min(1.0, cur_depth / 3800.0)
    if bg:
        bg.inputs[1].default_value = 1.15 - 0.32 * dn
    top_d.energy = max(460.0, 1100.0 * (1.0 - dn * 0.52))
    rim_d.energy = max(850.0, 1250.0 * (1.0 - dn * 0.32))
    for bs in ray_mats:
        bs.inputs['Alpha'].default_value = max(0.012, 0.08 * (1.0 - dn * 0.82))

    for bo, bx, by, bz0, spd in bubbles:
        zz = ((bz0 + u * spd * 1.4 + 3.2) % 6.4) - 3.2
        bo.location = (bx + math.sin(u * 8 + bz0) * 0.14, by, zz)

    prop_grp.rotation_euler.x = u * 34.0
    is_wreck_only = SCENE_ROLE in ('wreck_payoff', 'bow_stern_split')
    for _sch in sub_rig.children_recursive:
        if _sch != cutter and _sch not in ([ar for ar, _, _ in parrows] + [db for db, _ in debris] + [shock_sph]):
            _sch.hide_render = is_wreck_only
    if is_wreck_only:
        sub_rig.location = (0, 0, 400.0)

    if SCENE_ROLE == 'implosion_hook':
        # Tight front-3/4 macro crisis shot: dome & buckling hull fill portrait frame from frame 1
        sub_rig.location = (0, 0, -0.05)
        sub_rig.rotation_euler = (0.08, -0.10 + u_snap * 0.12, -0.22)
        cutter.location = (0.1, -0.95, 0)
        sq_mod.factor = -0.28 - 0.52 * u_snap
        sub_rig.scale = (1.0, max(0.50, 1.0 - 0.42 * u_snap), max(0.50, 1.0 - 0.42 * u_snap))
        cab_d.color = (1.0, 0.40, 0.12)
        cab_d.energy = 520.0 * math.exp(-2.8 * abs(u - 0.42)) + 200.0
        sh_s = 0.35 + 1.35 * math.sin(min(1.0, u * 1.3) * math.pi)
        shock_sph.scale = (sh_s, sh_s, sh_s)
        shbsdf.inputs['Emission Strength'].default_value = 9.0 * max(0.15, 1.0 - u * 0.7)
        for ar, ang, ax_x in parrows:
            d = 1.48 - 0.52 * u_snap
            ar.location = (ax_x, math.cos(ang) * d, math.sin(ang) * d)
            ar.rotation_euler = (ang + math.pi / 2, 0, 0)
        for db, (dx, dy, dz) in debris:
            spread = 0.18 + u_snap * 1.65
            db.location = (dx * spread, dy * spread - 0.15, dz * spread)
            db.rotation_euler = (spread * 3.0, spread * 2.0, 0)
        tgt.location = (0.35, 0.0, -0.05)
        shake = math.sin(u * 48.0) * 0.06
        cam.location = (2.8 - u_snap * 1.4 + shake, -4.9 + u_snap * 0.9, 0.65 - u_snap * 0.25 + shake * 0.5)
    elif SCENE_ROLE == 'descent_opening':
        # High-overhead forward chase cam pitching steeply downward into cyan water
        sub_rig.location = (-0.5 + u_snap * 1.2, 0, 0.95 - u_snap * 1.25)
        sub_rig.rotation_euler = (0, -0.38, 0.12)
        tgt.location = sub_rig.location
        cam.location = (-2.4 + u_snap * 2.0, -6.2 + u_snap * 1.4, 3.6 - u_snap * 1.6)
    elif SCENE_ROLE == 'cutaway_interior':
        # Ultra-tight cockpit macro focus on pilot & dual cyan screens as cutaway sweeps open
        sub_rig.location = (0, 0, 0.12)
        sub_rig.rotation_euler = (0, -0.04, 0.08)
        cutter.location = (0.1, -2.5 + min(1.0, u_snap * 2.0) * 1.48, 0)
        tgt.location = (0.38, 0.0, 0.04)
        cam.location = (1.65 - u_snap * 2.2, -5.2 + u_snap * 0.85, 0.72 - u_snap * 0.35)
    elif SCENE_ROLE == 'pressure_squeeze':
        # Low-angle diagonal sweep emphasizing red inward crush cones & flexing cylinder waist
        sub_rig.location = (0, 0, -0.20)
        sub_rig.rotation_euler = (0.06, -0.10, 0.14)
        cutter.location = (0.1, -1.05, 0)
        sq_mod.factor = -0.48 * max(0.0, u_snap - 0.08)
        cab_d.color = (1.0, 0.25, 0.1) if int(u * 12) % 2 == 0 else (0.18, 0.82, 1.0)
        cab_d.energy = 280.0 + 200.0 * math.sin(u * 22)
        for ar, ang, ax_x in parrows:
            d = 1.62 - 0.50 * ((u * 2.8) % 1.0)
            ar.location = (ax_x, math.cos(ang) * d, math.sin(ang) * d)
            ar.rotation_euler = (ang + math.pi / 2, 0, 0)
        tgt.location = (0.0, 0.0, -0.15)
        cam.location = (2.6 - u_snap * 4.4, -6.4 + u_snap * 1.1, -0.95 + u_snap * 1.65)
    elif SCENE_ROLE == 'sub_comparison':
        sub_rig.location = (-1.45, 0.2, 0.0)
        sub_rig.scale = (0.58, 0.58, 0.58)
        cutter.location = (0.1, -1.05, 0)
        sq_mod.factor = -0.35 * u_snap
        cab_d.color = (1.0, 0.26, 0.12)
        cab_d.energy = 220.0
        armor_ring.rotation_euler = (u * 2.4, 0.4, 0)
        tgt.location = (0.0, 0, 0.0)
        cam.location = (-1.2 + u_snap * 2.2, -7.8 + u_snap * 1.2, 0.7 - u_snap * 0.30)
    elif SCENE_ROLE == 'bow_stern_split':
        rov_o.location = (-3.2 + u_snap * 5.2, -2.8, 1.1)
        tgt.location = (-0.4 + u_snap * 0.9, 2.8, -1.2)
        cam.location = (-3.4 + u_snap * 5.4, -6.2 + u_snap * 1.5, -0.15 + u_snap * 0.35)
    elif SCENE_ROLE == 'implosion_climax':
        sub_rig.location = (0, 0, -0.30)
        cutter.location = (0.1, -0.95, 0)
        burst = max(0.0, (u - IMPACT_U) / max(0.18, 1.0 - IMPACT_U))
        sq_mod.factor = -0.25 - 0.68 * burst
        sub_rig.scale = (1.0, max(0.34, 1.0 - 0.58 * burst), max(0.34, 1.0 - 0.58 * burst))
        cab_d.color = (1.0, 0.44, 0.14)
        cab_d.energy = 520.0 * math.exp(-3.0 * abs(u - min(0.92, IMPACT_U + 0.15))) + 160.0
        sh_s = 0.2 + 1.85 * math.sin(min(1.0, burst * 1.25) * math.pi)
        shock_sph.scale = (sh_s, sh_s, sh_s)
        shbsdf.inputs['Emission Strength'].default_value = 11.0 * max(0.05, 1.0 - burst * 0.8)
        for ar, ang, ax_x in parrows:
            d = 1.45 - 0.50 * min(1.0, u * 2.2)
            ar.location = (ax_x, math.cos(ang) * d, math.sin(ang) * d)
            ar.rotation_euler = (ang + math.pi / 2, 0, 0)
        for db, (dx, dy, dz) in debris:
            spread = burst * 2.5
            db.location = (dx * spread, dy * spread - 0.3, dz * spread)
            db.rotation_euler = (spread * 2.8, spread * 1.9, 0)
        tgt.location = (-0.1, 0, -0.25)
        shake = math.sin(u * 56.0) * 0.08 * (1.0 if burst > 0.0 else 0.25)
        cam.location = (-2.2 + u_snap * 4.2 + shake, -6.8 + u_snap * 1.2, 0.95 - u_snap * 0.4 + shake * 0.6)
    else:  # wreck_payoff
        rov_o.location = (-2.6 + u_snap * 3.6, -3.2 + u_snap * 1.2, 0.8)
        tgt.location = (0.0, 2.8, -1.25)
        cam.location = (-2.8 + u_snap * 3.8, -6.2 + u_snap * 1.8, -0.25 + u_snap * 0.80)
"""

    from creatoros.spatial_qa import BLENDER_SPATIAL_TELEMETRY_SNIPPET

    bpy_code = (
        _common_blender_setup("#051224", rw, rh, total_f, clear_empty=True)
        + scene_script
        + f"""
for f in range(1, {total_f} + 1):
    u = (f - 1) / max(1, {total_f} - 1)
    animate_at(u)
    scene.frame_set(f)
    scene.render.filepath = str({json.dumps(str(frames_dir_ph := '__FRAMES_DIR__'))}) + f'/f_{{f:05d}}.png'
    bpy.ops.render.render(write_still=True)
"""
        + BLENDER_SPATIAL_TELEMETRY_SNIPPET
    )
    with tempfile.TemporaryDirectory(prefix="creatoros_oceansub_") as td:
        frames_dir = Path(td)
        final_code = bpy_code.replace(json.dumps(str(frames_dir_ph)), json.dumps(str(frames_dir)))
        res = blender_bridge.run_blender_script(final_code, timeout_sec=180)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or f"OceanSubmarine Blender render failed ({role})")
        return _encode_eevee_frames(frames_dir, render_fps, fps, width, height, duration_sec, out_mp4, ffmpeg_bin)
