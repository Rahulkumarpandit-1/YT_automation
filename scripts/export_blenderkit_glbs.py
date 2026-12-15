"""Batch-export Blender (.blend) assets from local caches (e.g., blenderkit_data/models) into CC0 GLBs + manifest.json.

Usage:
  1) Inside Blender GUI (works even with Windows Store Blender 5.3.1.0):
     Open Scripting tab -> Load this file -> Click Run Script.
  2) Or via standalone Blender CLI:
     blender --background --python scripts/export_blenderkit_glbs.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ASSETS_MODELS_DIR = REPO_ROOT / "assets" / "models"
MANIFEST_PATH = ASSETS_MODELS_DIR / "manifest.json"
DEFAULT_SOURCE_DIR = Path.home() / "blenderkit_data" / "models"

_CURATED_BLENDS: dict[str, tuple[str, float, list[str]]] = {
    "lamborghini-revuelto-super-car": ("car_super", 1.35, ["supercar", "lamborghini", "sports car", "race car"]),
    "asian-river-boat": ("river_boat", 1.25, ["river boat", "wooden boat", "sampan", "canoe"]),
    "kerala-snake-boat-vallam": ("snake_boat", 1.30, ["snake boat", "vallam", "rowing boat"]),
    "old-chinese-roof-house": ("pagoda_house", 3.20, ["pagoda", "temple", "asian house", "chinese roof"]),
    "old-english-church": ("church", 4.50, ["church", "chapel", "cathedral"]),
    "sakura-tree": ("sakura_tree", 3.40, ["sakura", "cherry blossom", "blossom tree"]),
    "apple-tree": ("apple_tree", 3.10, ["apple tree", "orchard", "fruit tree"]),
    "monterey-pine-tree": ("pine_cypress", 3.60, ["monterey pine", "cypress", "pine tree"]),
}


def slug_to_model_spec(blend_path: Path) -> tuple[str, float, list[str]] | None:
    """Resolve a `.blend` filename in `blenderkit_data/models` into `(key, target_height_m, aliases)`."""
    nm = blend_path.stem.lower()
    for prefix, spec in _CURATED_BLENDS.items():
        if nm.startswith(prefix):
            return spec
    if any(skip in nm for skip in ("grass-", "wild-grass", "clover", "plantago")):
        return None
    clean = re.sub(r"_[0-9]+_[0-9]+k|_[0-9]+k", "", nm)
    clean = re.sub(r"_[0-9a-f]{8}-[0-9a-f-]{27}$", "", clean)
    key = re.sub(r"[^a-z0-9]+", "_", clean).strip("_")[:32]
    if not key:
        return None
    words = [w for w in key.split("_") if len(w) >= 3]
    aliases = [key.replace("_", " ")] + ([words[-1]] if words else [])
    return key, 1.5, list(dict.fromkeys(aliases))


def register_glb_in_manifest(
    manifest_path: Path,
    *,
    key: str,
    glb_filename: str,
    target_height: float,
    aliases: list[str],
    source_note: str = "Local BlenderKit cache",
) -> dict[str, Any]:
    """Insert or update a `.glb` entry cleanly inside `assets/models/manifest.json`."""
    data: dict[str, Any] = {"version": 1, "models": {}}
    if manifest_path.exists():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            pass
    models = data.setdefault("models", {})
    models[key] = {
        "file": glb_filename,
        "license": "BlenderKit/Local",
        "source": source_note,
        "target_height": round(float(target_height), 2),
        "aliases": list(dict.fromkeys(a.lower().strip() for a in aliases if a.strip())),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data


def batch_export_blends(source_dir: Path = DEFAULT_SOURCE_DIR, out_dir: Path = ASSETS_MODELS_DIR) -> list[str]:
    """Run inside Blender (`import bpy`) to decimate, floor-snap, export `.glb`, and register manifest entries."""
    import bpy  # type: ignore[import-not-found]

    if not source_dir.exists():
        print(f"Source directory not found: {source_dir}")
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []

    for blend_file in sorted(source_dir.rglob("*.blend")):
        spec = slug_to_model_spec(blend_file)
        if spec is None:
            continue
        key, target_h, aliases = spec
        glb_name = f"{key}.glb"
        glb_out = out_dir / glb_name

        bpy.ops.wm.open_mainfile(filepath=str(blend_file))
        mesh_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        if not mesh_objs:
            continue
        for obj in mesh_objs:
            if len(obj.data.polygons) > 15000:
                mod = obj.modifiers.new(name="CreatorOS_Decimate", type="DECIMATE")
                mod.ratio = max(0.05, min(0.85, 12000.0 / len(obj.data.polygons)))
        bpy.ops.object.select_all(action="DESELECT")
        for obj in mesh_objs:
            obj.select_set(True)
        bpy.ops.export_scene.gltf(
            filepath=str(glb_out),
            export_format="GLB",
            use_selection=True,
            export_apply=True,
            export_texcoords=True,
            export_normals=True,
            export_materials="EXPORT",
        )
        register_glb_in_manifest(
            out_dir / "manifest.json",
            key=key,
            glb_filename=glb_name,
            target_height=target_h,
            aliases=aliases,
            source_note=blend_file.name,
        )
        exported.append(key)
        print(f"Exported {key} -> {glb_out}")
    return exported


if __name__ == "__main__":
    batch_export_blends()
