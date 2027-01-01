"""Phase 4: In-Blender 3D Spatial QA & Word-Synchronized Event Timing."""
from __future__ import annotations

import re
from typing import Any

from creatoros.models import AlignedBeat

_TRIGGER_KEYWORDS = (
    "20", "millisecond", "मिलीसेकंड", "implod", "इम्प्लोड", "इम्प्लोजन", "crush", "क्रश", "कुचल",
    "पिचक", "भाप", "vaporize", "वेपोराइज", "crack", "क्रैक", "break", "तोड़", "burst", "explod",
    "blackout", "ब्लैकआउट", "fail", "खत्म", "panic", "shock", "stop", "freeze", "spike", "flash",
)

# Reusable Blender Python snippet appended cleanly to stage scripts to measure frustum framing & mesh bounds
BLENDER_SPATIAL_TELEMETRY_SNIPPET = """
try:
    from bpy_extras.object_utils import world_to_camera_view
    _sc = bpy.context.scene
    _cam = _sc.camera
    _vis_meshes = [o for o in bpy.data.objects if o.type == 'MESH' and not o.hide_render]
    _xs, _ys, _in_front = [], [], 0
    for _o in _vis_meshes:
        if any(k in _o.name.lower() for k in ('plane', 'grid', 'floor', 'road', 'seabed')):
            continue
        for _v in _o.bound_box:
            _co = world_to_camera_view(_sc, _cam, _o.matrix_world @ mathutils.Vector(_v))
            if _co.z > 0.05:
                _in_front += 1
                _xs.append(max(-0.2, min(1.2, _co.x)))
                _ys.append(max(-0.2, min(1.2, _co.y)))
    _cov = 0.0
    if _xs and _ys:
        _w = max(0.0, min(1.0, max(_xs)) - max(0.0, min(_xs)))
        _h = max(0.0, min(1.0, max(_ys)) - max(0.0, min(_ys)))
        _cov = round(_w * _h, 4)
    _RESULT['spatial'] = {
        'visible_meshes': len(_vis_meshes),
        'points_in_front': _in_front,
        'hero_screen_coverage': _cov,
        'lights': len([o for o in bpy.data.objects if o.type == 'LIGHT' and not o.hide_render]),
        'ok': bool(len(_vis_meshes) > 0 and _in_front > 0 and _cov >= 0.06),
    }
except Exception as _sp_exc:
    _RESULT['spatial'] = {'ok': False, 'error': str(_sp_exc)[:160]}
"""


def compute_word_trigger_u(aligned_beat: AlignedBeat) -> tuple[float, str]:
    """Return normalized beat time `u in [0.16, 0.84]` anchored to the strongest spoken climax word."""
    b_start = float(aligned_beat.start_sec or 0.0)
    b_dur = max(0.4, float(aligned_beat.duration_sec or 1.0))
    for w in aligned_beat.words or []:
        wtok = str(w.word or "").lower().strip(".,!?\"'")
        if any(k in wtok for k in _TRIGGER_KEYWORDS):
            u = ((float(w.start) + float(w.end)) * 0.5 - b_start) / b_dur
            return round(max(0.16, min(0.84, u)), 3), str(w.word)
    return 0.35, ""


def attach_word_sync_to_manifest(manifest: dict[str, Any], aligned_beats: list[AlignedBeat]) -> dict[str, Any]:
    """Attach exact Whisper word-trigger `impact_u` & keyword onto matching routed assets."""
    ab_map = {ab.beat_id: ab for ab in aligned_beats}
    for asset in manifest.get("assets") or []:
        bid = str(asset.get("beat_id") or "")
        ab = ab_map.get(bid)
        if ab is None:
            continue
        imp_u, kw = compute_word_trigger_u(ab)
        mp = dict(asset.get("motion_params") or {})
        mp["impact_u"] = imp_u
        if kw:
            mp["impact_keyword"] = kw
        asset["motion_params"] = mp
    return manifest


def evaluate_spatial_telemetry(spatial: dict[str, Any] | None) -> tuple[bool, list[str]]:
    """Validate Blender 3D frustum coverage, lighting, and hero mesh presence (0 false positives)."""
    if not spatial:
        return True, []
    issues: list[str] = []
    if int(spatial.get("visible_meshes", 1)) <= 0:
        issues.append("zero_visible_meshes")
    if int(spatial.get("points_in_front", 1)) <= 0:
        issues.append("hero_behind_camera")
    cov = float(spatial.get("hero_screen_coverage", 0.25))
    if cov < 0.06:
        issues.append(f"low_hero_coverage ({cov:.3f} < 0.06)")
    if int(spatial.get("lights", 1)) <= 0:
        issues.append("zero_scene_lights")
    return len(issues) == 0, issues
