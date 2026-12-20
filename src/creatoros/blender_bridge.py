"""Headless Blender 5.3 + BlenderKit asset/look bridge for CreatorOS.

Supports both standard CLI `blender` executables and Windows Microsoft Store
`blender-launcher.exe` (which spawns an isolated AppContainer process without
holding the parent stdout handle, monitored via a JSON sentinel file).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any


def find_blender_executable() -> tuple[Path | None, bool]:
    """Return `(executable_path, is_store_launcher)` if Blender is available locally."""
    explicit = os.environ.get("CREATOROS_BLENDER_BIN", "").strip()
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p, "blender-launcher" in p.name.lower()

    on_path = shutil.which("blender")
    if on_path:
        p = Path(on_path)
        return p, "blender-launcher" in p.name.lower()

    for root in (
        Path("C:/Program Files/Blender Foundation"),
        Path("C:/Program Files (x86)/Blender Foundation"),
    ):
        if root.exists():
            exes = sorted(root.glob("Blender*/blender.exe"), reverse=True)
            if exes:
                return exes[0], False

    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        wa_launcher = Path(local_app) / "Microsoft" / "WindowsApps" / "blender-launcher.exe"
        if wa_launcher.is_file():
            return wa_launcher, True

    return None, False


def find_local_blenderkit_blends() -> list[dict[str, Any]]:
    """Index locally cached BlenderKit `.blend` models in `D:\\AIStudio\\3d_vault\\blenderkit_data\\models` or `~/blenderkit_data/models`."""
    candidates = [
        Path(r"D:\AIStudio\3d_vault\blenderkit_data\models"),
        Path.home() / "blenderkit_data" / "models",
    ]
    entries: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for models_root in candidates:
        if not models_root.exists():
            continue
        for folder in sorted(models_root.iterdir()):
            if not folder.is_dir():
                continue
            blends = list(folder.glob("*.blend"))
            if not blends:
                continue
            res_p = str(blends[0].resolve())
            if res_p in seen_paths:
                continue
            seen_paths.add(res_p)
            slug = re.sub(r"_[0-9a-f-]{8,}$", "", folder.name, flags=re.IGNORECASE)
            tokens = [t for t in re.split(r"[-_]+", slug.lower()) if t and t not in {"a", "the", "of", "with"}]
            entries.append({
                "slug": slug,
                "tokens": set(tokens),
                "blend_path": blends[0],
            })
    return entries


def find_matching_local_blend(query: str) -> Path | None:
    """Return the best matching local BlenderKit `.blend` file for a semantic noun query."""
    q_tokens = {
        t for t in re.split(r"[^a-z0-9]+", (query or "").lower())
        if len(t) >= 3 and t not in {"the", "with", "and", "prop", "model"}
    }
    alias_groups = [
        ({"car", "sedan", "vehicle", "auto", "supercar", "lamborghini", "driver"}, {"lamborghini", "revu"}),
        ({"boat", "ship", "vessel", "ferry", "riverboat"}, {"asian", "river", "boat"}),
        ({"building", "church", "house", "city", "town", "tower", "substation"}, {"chur", "roof", "english"}),
        ({"tree", "forest", "woods", "park", "pine", "sakura"}, {"tree", "pine", "sakura", "apple"}),
        ({"grass", "meadow", "lawn", "field", "ground"}, {"grass", "meadow", "forest"}),
    ]
    for src, extra in alias_groups:
        if q_tokens & src:
            q_tokens |= extra
    if not q_tokens:
        return None
    best_score = 0
    best_path: Path | None = None
    for item in find_local_blenderkit_blends():
        overlap = len(q_tokens & item["tokens"])
        if overlap > best_score:
            best_score = overlap
            best_path = item["blend_path"]
    return best_path if best_score >= 1 else None


def find_local_blenderkit_materials() -> list[dict[str, Any]]:
    """Index locally cached BlenderKit `.blend` materials in `~/blenderkit_data/materials`."""
    mats_root = Path.home() / "blenderkit_data" / "materials"
    if not mats_root.exists():
        return []
    entries: list[dict[str, Any]] = []
    for folder in sorted(mats_root.iterdir()):
        if not folder.is_dir():
            continue
        blends = list(folder.glob("*.blend"))
        if not blends:
            continue
        slug = re.sub(r"_[0-9a-f-]{8,}$", "", folder.name, flags=re.IGNORECASE)
        tokens = [t for t in re.split(r"[-_]+", slug.lower()) if t]
        entries.append({"slug": slug, "tokens": set(tokens), "blend_path": blends[0]})
    return entries


def find_matching_local_material(query: str) -> Path | None:
    """Return a matching local BlenderKit PBR material `.blend` file."""
    q_tokens = {t for t in re.split(r"[^a-z0-9]+", (query or "").lower()) if len(t) >= 3}
    if not q_tokens:
        return None
    best_score = 0
    best_path: Path | None = None
    for item in find_local_blenderkit_materials():
        overlap = len(q_tokens & item["tokens"])
        if overlap > best_score:
            best_score = overlap
            best_path = item["blend_path"]
    return best_path if best_score >= 1 else None


_RIG_EXCLUDE = {"alien", "rigged", "monster", "creature", "character", "human", "zombie", "beast", "robot"}
_COLOR_EXCLUDE = {"blue", "red", "dark", "black", "white", "green", "yellow", "warm", "cold", "giant", "small", "huge"}


def find_local_glb_models(models_dir: Path | None = None) -> list[dict[str, Any]]:
    """Index ONLY curated/verified GLB props listed in ``assets/models/manifest.json`` (skips raw download dumps)."""
    root = models_dir or (Path(__file__).resolve().parents[2] / "assets" / "models")
    if not root.exists():
        return []
    manifest_p = root / "manifest.json"
    allowed: dict[str, set[str]] = {}
    if manifest_p.exists():
        try:
            raw = json.loads(manifest_p.read_text(encoding="utf-8"))
            for key, info in (raw.get("models") or {}).items():
                if not isinstance(info, dict) or info.get("validated") is False:
                    continue
                fn = str(info.get("file") or "").strip()
                aliases = [str(a).lower() for a in info.get("aliases", [])]
                tags = [str(t).lower() for t in info.get("tags", [])]
                # Reject poisoned Sketchfab auto-dumps (e.g. 'industrial coffee table' aliased as 'crushed_steel_submarine')
                bad_alias = any(w in a for a in aliases for w in ("coffee table", "sofa", "chair", "desk")) and not any(
                    w in key.lower() for w in ("table", "sofa", "chair", "desk")
                )
                if bad_alias:
                    continue
                if fn:
                    toks = {t for t in re.split(r"[-_]+", key.lower()) if len(t) >= 3}
                    toks |= {t for a in aliases for t in re.split(r"[^a-z0-9]+", a) if len(t) >= 3}
                    toks |= {t for t in tags for t in re.split(r"[^a-z0-9]+", t) if len(t) >= 3}
                    allowed[fn] = toks
        except Exception:
            allowed = {}
    out: list[dict[str, Any]] = []
    for p in sorted(root.glob("*.glb")):
        if allowed and p.name not in allowed:
            continue
        tokens = allowed.get(p.name) or {t for t in re.split(r"[-_]+", p.stem.lower()) if len(t) >= 3}
        out.append({"slug": p.stem, "tokens": tokens, "asset_path": p})
    return out


def find_matching_local_3d_asset(query: str, models_dir: Path | None = None) -> Path | None:
    """Match a local `.blend` (BlenderKit) or `.glb` (`assets/models`) asset, filtering color-only/rig false hits."""
    q_raw = (query or "").lower()
    q_tokens = {
        t for t in re.split(r"[^a-z0-9]+", q_raw)
        if len(t) >= 3 and t not in {"the", "with", "and", "prop", "model"}
    } - _COLOR_EXCLUDE
    if not q_tokens:
        return None
    glb_aliases = [
        ({"submarine", "titanic", "sub", "implosion"}, {"submarine", "crushed"}),
        ({"globe", "earth", "world", "planet"}, {"globe"}),
        ({"rocket", "spaceship", "spacecraft", "launch"}, {"rocket"}),
        ({"helicopter", "chopper", "rotor"}, {"helicopter"}),
        ({"gear", "gears", "engine", "mechanism", "clockwork"}, {"gear", "assembly"}),
        ({"hydrothermal", "vent", "vents", "abyss", "trench"}, {"vents", "trench", "abyss"}),
        ({"traffic", "signal", "stoplight"}, {"traffic", "light"}),
        ({"laptop", "computer", "coding", "screen"}, {"laptop"}),
        ({"train", "railway", "locomotive"}, {"train"}),
        ({"motorcycle", "bike"}, {"motorcycle"}),
        ({"vault", "safe", "lock"}, {"vault", "safe"}),
        ({"press", "hydraulic", "crush"}, {"hydraulic", "press"}),
    ]
    expanded = set(q_tokens)
    for triggers, targets in glb_aliases:
        if q_tokens & triggers:
            expanded |= targets

    best_score = 0
    best_path: Path | None = None
    for item in find_local_glb_models(models_dir):
        toks = item["tokens"] - _COLOR_EXCLUDE
        if (toks & _RIG_EXCLUDE) and not (expanded & _RIG_EXCLUDE):
            continue
        overlap = len(expanded & toks)
        if overlap > best_score:
            best_score = overlap
            best_path = item["asset_path"]
    if best_score >= 1 and best_path is not None:
        return best_path

    # Check Disk-D downloaded vault GLBs (`D:\AIStudio\3d_vault\downloaded`)
    vault_dl = Path(r"D:\AIStudio\3d_vault\downloaded")
    if vault_dl.exists():
        for p in sorted(vault_dl.glob("*.glb")):
            toks = {t for t in re.split(r"[^a-z0-9]+", p.stem.lower()) if len(t) >= 3} - _COLOR_EXCLUDE
            if (toks & _RIG_EXCLUDE) and not (expanded & _RIG_EXCLUDE):
                continue
            overlap = len(expanded & toks)
            if overlap > best_score:
                best_score = overlap
                best_path = p
        if best_score >= 1 and best_path is not None:
            return best_path

    blend = find_matching_local_blend(query)
    if blend is not None:
        b_toks = {t for t in re.split(r"[^a-z0-9]+", blend.stem.lower()) if len(t) >= 3}
        if (b_toks & _RIG_EXCLUDE) and not (q_tokens & _RIG_EXCLUDE):
            return None
        if (b_toks - _COLOR_EXCLUDE) & q_tokens:
            return blend
    return None


def resolve_or_fetch_3d_asset(query: str, settings: Any = None) -> Path | None:
    """Resolve local 3D asset first, or auto-acquire free CC0/public-domain `.glb` into `D:\\AIStudio\\3d_vault\\downloaded`."""
    local = find_matching_local_3d_asset(query)
    if local is not None:
        return local
    try:
        from creatoros.asset_vault import auto_acquire_asset_to_vault

        fetched = auto_acquire_asset_to_vault(query, kind="model", settings=settings)
        if fetched is not None and fetched.exists():
            return fetched
    except Exception:
        pass
    return None


def run_blender_script(
    script_body: str,
    *,
    timeout_sec: int = 90,
    done_file: Path | None = None,
) -> dict[str, Any]:
    """Execute a headless Blender Python script cleanly on Windows/Linux."""
    exe, is_store = find_blender_executable()
    if exe is None:
        return {"ok": False, "error": "blender executable not found"}

    with tempfile.TemporaryDirectory(prefix="creatoros_blender_") as tmp_str:
        tmp_dir = Path(tmp_str)
        py_path = tmp_dir / "job.py"
        sentinel = done_file or (tmp_dir / "done.json")
        sentinel.unlink(missing_ok=True)
        wrapped = (
            "import json, traceback\n"
            f"_DONE_PATH = {json.dumps(str(sentinel))}\n"
            "_RESULT = {'ok': False}\n"
            "try:\n"
            + "\n".join("    " + ln for ln in script_body.splitlines())
            + "\n    _RESULT['ok'] = True\n"
            "except Exception as _exc:\n"
            "    _RESULT = {'ok': False, 'error': f'{type(_exc).__name__}: {_exc}', 'trace': traceback.format_exc()[-800:]}\n"
            "finally:\n"
            "    open(_DONE_PATH, 'w', encoding='utf-8').write(json.dumps(_RESULT))\n"
        )
        py_path.write_text(wrapped, encoding="utf-8")

        proc = subprocess.run(
            [str(exe), "-b", "-P", str(py_path)],
            capture_output=True,
            text=True,
            timeout=max(20, timeout_sec),
            check=False,
        )
        if is_store:
            deadline = time.monotonic() + timeout_sec
            while time.monotonic() < deadline:
                if sentinel.exists():
                    break
                time.sleep(0.35)
        if sentinel.exists():
            try:
                return json.loads(sentinel.read_text(encoding="utf-8"))
            except Exception as exc:
                return {"ok": False, "error": f"invalid sentinel json: {exc}"}
        return {
            "ok": False,
            "error": f"blender did not complete within {timeout_sec}s (rc={proc.returncode})",
            "stderr": (proc.stderr or "")[-400:],
        }


def _normalize_and_export_glb_script(load_stmt: str, out_glb: Path, target_height: float) -> str:
    """Build a reusable headless Blender script to ground, center, normalize, and export a GLB."""
    return f"""
import bpy, mathutils
{load_stmt}
for obj in list(bpy.data.objects):
    if obj.type in ('CAMERA', 'LIGHT'):
        bpy.data.objects.remove(obj, do_unlink=True)
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
if not meshes:
    raise RuntimeError('No mesh objects inside imported 3D asset')
mins = [1e9, 1e9, 1e9]
maxs = [-1e9, -1e9, -1e9]
for m in meshes:
    mw = m.matrix_world
    for v in m.bound_box:
        wv = mw @ mathutils.Vector(v)
        for i in range(3):
            mins[i] = min(mins[i], wv[i])
            maxs[i] = max(maxs[i], wv[i])
cx = (mins[0] + maxs[0]) * 0.5
cy = (mins[1] + maxs[1]) * 0.5
min_z = mins[2]
span = max(0.05, max(maxs[0] - mins[0], maxs[1] - mins[1], maxs[2] - mins[2]))
scale = float({float(target_height):.4f}) / span
parent = bpy.data.objects.new('CreatorOSRoot', None)
bpy.context.scene.collection.objects.link(parent)
for m in list(bpy.context.scene.objects):
    if m is not parent and m.parent is None and m.type in ('MESH', 'EMPTY', 'ARMATURE'):
        m.parent = parent
parent.location = (-cx * scale, -cy * scale, -min_z * scale)
parent.scale = (scale, scale, scale)
bpy.ops.export_scene.gltf(
    filepath={json.dumps(str(out_glb))},
    export_format='GLB',
    export_yup=True,
    export_apply=True,
    export_materials='EXPORT',
    export_image_format='JPEG',
)
"""


def convert_blend_to_glb(blend_path: Path, out_glb: Path, *, target_height: float = 1.6, timeout_sec: int = 90) -> Path | None:
    """Open a `.blend` asset in Blender 5.3 and export a grounded, centered `.glb` for Three.js."""
    if not blend_path.exists():
        return None
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    script = _normalize_and_export_glb_script(
        f"bpy.ops.wm.open_mainfile(filepath={json.dumps(str(blend_path))})",
        out_glb,
        target_height,
    )
    res = run_blender_script(script, timeout_sec=timeout_sec)
    if res.get("ok") and out_glb.exists() and out_glb.stat().st_size > 256:
        return out_glb
    return None


def import_gltf_to_glb(gltf_path: Path, out_glb: Path, *, target_height: float = 1.6, timeout_sec: int = 90) -> Path | None:
    """Import a `.gltf` (with `.bin`/textures) into Blender 5.3 and export a normalized, self-contained `.glb`."""
    if not gltf_path.exists():
        return None
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    script = _normalize_and_export_glb_script(
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        f"bpy.ops.import_scene.gltf(filepath={json.dumps(str(gltf_path))})",
        out_glb,
        target_height,
    )
    res = run_blender_script(script, timeout_sec=timeout_sec)
    if res.get("ok") and out_glb.exists() and out_glb.stat().st_size > 256:
        return out_glb
    return None

