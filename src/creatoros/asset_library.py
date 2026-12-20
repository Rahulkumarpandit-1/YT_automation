"""Persistent procedural 3D asset library (auto-creates & caches missing objects, worlds, and characters)."""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any

# Built-in 3D object keys already handled natively inside cartoon_visuals.py (`buildStoryObject`)
BUILTIN_STORY_OBJECTS = {
    "potted_plant", "plastic_plant", "watering_can", "acid_bottle", "drip_pipe",
    "balcony_railing", "zoom_reticle_hud", "bed_frame", "money_tree", "coding_desk",
    "dual_monitors", "skyscraper_floors", "vault_safe", "treasure_chest", "candy_jar",
    "lie_detector", "coffee_machine", "fridge", "pizza", "mirror", "emu", "wheat_crop",
    "army_truck", "television", "doorbell_camera", "lottery_ticket", "projector",
    "delivery_bag", "smartphone", "fountain", "stage", "desk", "sofa", "newspaper",
    "vault_door", "phone", "laptop",
    "document", "book", "blueprint", "briefcase", "letter", "clipboard", "contract",
    "server", "database", "firewall", "clock", "timer",
    # Native RicksClips V1.1 sculpt3d/zones3d objects & human/ground nouns (do not synthesize random primitive blobs)
    "car", "stopped_car", "sedan", "truck", "semi_truck", "bus", "traffic_light",
    "coffee_mug", "coffee", "tea_glass", "tea_cup", "cup", "mug", "office_door", "door",
    "street_lamp", "lamp", "building", "buildings", "cottage", "shop", "pavement",
    "road", "street", "sidewalk", "hand", "hands", "shoes", "shoe", "wristwatch",
    "watch", "crow", "crows", "bird", "birds", "flock", "frozen_crowd", "crowd",
    "frozen_pedestrians", "frozen_friend", "hero_figure", "boss_figure", "hero_hand",
    "airplane", "jet", "plane", "mall_showcase", "escalator", "check_in_counter",
    "luggage_cart", "hospital_bed", "shopping_cart", "shelf_aisle", "brain_holo",
    "submersible", "submarine", "submarine_model", "sea_creature", "anglerfish",
    "hydrothermal_vent", "ocean_trench", "pressure_hull", "pressure_cutaway",
    "sonar_screen", "sonar", "depth_gauge", "research_vessel",
}

_SKIP_SYNTH_SUBSTRINGS = ("_figure", "_crowd", "_pedestrian", "_hand", "pedestrian", "pavement", "sidewalk")

_GEO_CATALOG_PATH = Path(__file__).resolve().parents[2] / "assets" / "geo" / "catalog.json"
ASSETS_MODELS_DIR = Path(__file__).resolve().parents[2] / "assets" / "models"


def load_bundled_geo_catalog() -> dict[str, list[dict[str, Any]]]:
    """Load offline self-authored CC0 prop blueprints from assets/geo/catalog.json."""
    if not _GEO_CATALOG_PATH.exists():
        return {}
    try:
        raw = json.loads(_GEO_CATALOG_PATH.read_text(encoding="utf-8"))
        assets = raw.get("assets") if isinstance(raw, dict) else {}
        if isinstance(assets, dict):
            return {
                _canon_key(str(k)): [sanitize_prop_part(p) for p in v[:14] if isinstance(p, dict)]
                for k, v in assets.items()
                if isinstance(v, list) and v
            }
    except Exception:
        pass
    return {}

_LIB_LOCK = threading.Lock()


def _canon_key(raw: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", (raw or "").strip().lower()).strip("_")[:48]


def _clamp_f(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(val)))
    except (TypeError, ValueError):
        return default


def sanitize_prop_part(part: dict[str, Any]) -> dict[str, Any]:
    """Normalize one procedural 3D primitive part for cartoon_visuals.buildCustomProp."""
    valid_shapes = {
        "box", "cylinder", "sphere", "cone", "torus", "arch", "screen", "plant", "tree",
        "vehicle", "sign_board", "shelf_rack", "liquid_pour", "paint_roller_wall",
        "stopwatch_dial", "swatch_card", "story_card", "floor_crack", "bucket_bowl", "table_counter",
        "cell_bars", "ring", "star_cluster",
        "sun_disc", "light_beam", "glow_halo", "nebula_cloud", "foliage_cluster",
        "water_ripples", "planet_ringed",
    }
    valid_motions = {
        "static", "spin", "bob", "pour", "drip", "glide", "sway", "pulse",
        "paint_stroke", "tick", "grow", "travel_x", "orbit", "flicker_fade", "trail",
        "hover", "rise", "fall", "shake_impact", "fly_across",
    }
    sh = str(part.get("shape") or "sphere").strip().lower()
    mo = str(part.get("motion") or "static").strip().lower()
    raw_lbl = str(part.get("label") or "").strip()[:24]
    if raw_lbl.lower() in {"body", "torso", "head", "arm", "leg", "part", "object", "screen", "item", "mesh"}:
        raw_lbl = ""
    out: dict[str, Any] = {
        "shape": sh if sh in valid_shapes else "sphere",
        "color": str(part.get("color") or "#f8fafc")[:16],
        "label": raw_lbl,
        "x": _clamp_f(part.get("x"), 0.0, -4.5, 4.5),
        "y": _clamp_f(part.get("y"), 1.2, -1.0, 5.5),
        "z": _clamp_f(part.get("z"), -1.5, -8.0, 3.0),
        "sx": _clamp_f(part.get("sx"), 1.0, 0.1, 5.0),
        "sy": _clamp_f(part.get("sy"), 1.0, 0.1, 5.0),
        "sz": _clamp_f(part.get("sz"), 1.0, 0.1, 5.0),
        "rx": _clamp_f(part.get("rx"), 0.0, -3.2, 3.2),
        "ry": _clamp_f(part.get("ry"), 0.0, -3.2, 3.2),
        "rz": _clamp_f(part.get("rz"), 0.0, -3.2, 3.2),
        "motion": mo if mo in valid_motions else "static",
    }
    emissive = str(part.get("emissive") or "").strip()[:16]
    if emissive:
        out["emissive"] = emissive
        out["emissiveIntensity"] = _clamp_f(part.get("emissiveIntensity"), 0.9, 0.0, 2.5)
    if part.get("opacity") is not None:
        out["opacity"] = _clamp_f(part.get("opacity"), 1.0, 0.05, 1.0)
    return out


class AssetLibraryStore:
    """Thread-safe JSON library persisting generated 3D objects, worlds, and character presets."""

    def __init__(self, cache_dir: Path) -> None:
        self.path = cache_dir / "procedural_assets.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {"objects": {}, "worlds": {}, "characters": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {
                "objects": dict(data.get("objects") or {}),
                "worlds": dict(data.get("worlds") or {}),
                "characters": dict(data.get("characters") or {}),
            }
        except Exception:
            return {"objects": {}, "worlds": {}, "characters": {}}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def list_all(self) -> dict[str, dict[str, Any]]:
        with _LIB_LOCK:
            return self._load()

    def get_object(self, name: str) -> list[dict[str, Any]] | None:
        k = _canon_key(name)
        if not k:
            return None
        with _LIB_LOCK:
            entry = self._load()["objects"].get(k)
            if isinstance(entry, dict) and isinstance(entry.get("parts"), list):
                return [sanitize_prop_part(p) for p in entry["parts"]]
        return None

    def save_object(self, name: str, parts: list[dict[str, Any]], *, source: str = "llm") -> None:
        k = _canon_key(name)
        if not k or not parts:
            return
        clean = [sanitize_prop_part(p) for p in parts[:14] if isinstance(p, dict)]
        if not clean:
            return
        with _LIB_LOCK:
            data = self._load()
            data["objects"][k] = {"name": k, "parts": clean, "source": source}
            self._save(data)

    def get_world(self, name: str) -> dict[str, Any] | None:
        k = _canon_key(name)
        with _LIB_LOCK:
            return self._load()["worlds"].get(k) if k else None

    def save_world(self, name: str, world_entry: dict[str, Any]) -> None:
        k = _canon_key(name)
        if not k or not isinstance(world_entry, dict):
            return
        with _LIB_LOCK:
            data = self._load()
            data["worlds"][k] = world_entry
            self._save(data)

    def get_character(self, name: str) -> dict[str, Any] | None:
        k = _canon_key(name)
        with _LIB_LOCK:
            return self._load()["characters"].get(k) if k else None

    def save_character(self, name: str, spec: dict[str, Any]) -> None:
        k = _canon_key(name)
        if not k or not isinstance(spec, dict):
            return
        with _LIB_LOCK:
            data = self._load()
            data["characters"][k] = spec
            self._save(data)

    def delete(self, kind: str, name: str) -> bool:
        k = _canon_key(name)
        if kind not in ("objects", "worlds", "characters") or not k:
            return False
        with _LIB_LOCK:
            data = self._load()
            if k in data[kind]:
                del data[kind][k]
                self._save(data)
                return True
        return False


def _heuristic_object_blueprint(name: str) -> list[dict[str, Any]]:
    """Deterministic fallback blueprint when offline so unknown 3D objects still render cleanly."""
    k = _canon_key(name)
    if "sunray" in k or "god_ray" in k or "sunbeam" in k:
        return [
            {"shape": "sun_disc", "color": "#fef08a", "emissive": "#f59e0b", "emissiveIntensity": 1.5, "x": 1.8, "y": 3.8, "z": -3.6, "sx": 1.4, "sy": 1.4, "sz": 1.4, "motion": "pulse"},
            {"shape": "light_beam", "color": "#fef08a", "emissive": "#fde047", "emissiveIntensity": 1.2, "opacity": 0.24, "x": 1.1, "y": 2.4, "z": -3.1, "sx": 1.3, "sy": 1.4, "sz": 1.3, "motion": "sway"},
            {"shape": "glow_halo", "color": "#fbbf24", "emissive": "#f59e0b", "emissiveIntensity": 1.3, "opacity": 0.65, "x": 1.8, "y": 3.8, "z": -3.5, "sx": 1.8, "sy": 1.8, "sz": 1.8, "motion": "pulse"},
        ]
    if "sun" in k:
        return [
            {"shape": "sun_disc", "color": "#facc15", "emissive": "#f59e0b", "emissiveIntensity": 1.55, "x": -1.5, "y": 2.9, "z": -3.4, "sx": 1.5, "sy": 1.5, "sz": 1.5, "motion": "pulse"},
            {"shape": "light_beam", "color": "#fef08a", "emissive": "#fde047", "emissiveIntensity": 1.0, "opacity": 0.20, "x": -0.6, "y": 2.1, "z": -3.0, "sx": 1.1, "sy": 1.2, "sz": 1.1, "motion": "sway"},
            {"shape": "ring", "color": "#fde047", "emissive": "#fbbf24", "emissiveIntensity": 0.9, "opacity": 0.55, "x": -1.5, "y": 2.9, "z": -3.4, "sx": 2.2, "sy": 2.2, "sz": 2.2, "motion": "spin"},
        ]
    if "nebula" in k:
        return [
            {"shape": "nebula_cloud", "color": "#a855f7", "emissive": "#c084fc", "emissiveIntensity": 1.2, "opacity": 0.55, "x": 0.0, "y": 2.7, "z": -4.0, "sx": 1.8, "sy": 1.5, "sz": 1.5, "motion": "bob"},
            {"shape": "star_cluster", "color": "#fef08a", "emissive": "#60a5fa", "emissiveIntensity": 1.3, "x": 0.0, "y": 2.5, "z": -3.4, "sx": 1.5, "sy": 1.5, "sz": 1.5, "motion": "trail"},
        ]
    if (
        ("earth" in k and not any(w in k for w in ("crust", "drill", "borehole", "magma", "trench", "quake", "worm")))
        or "planet" in k
        or "saturn" in k
    ):
        return [
            {"shape": "planet_ringed" if "saturn" in k or "ring" in k else "sphere", "color": "#2563eb", "emissive": "#1d4ed8", "emissiveIntensity": 0.35, "x": 1.4, "y": 1.9, "z": -2.3, "sx": 0.85, "sy": 0.85, "sz": 0.85, "motion": "spin"},
            {"shape": "glow_halo", "color": "#60a5fa", "emissive": "#38bdf8", "emissiveIntensity": 0.9, "opacity": 0.42, "x": 1.4, "y": 1.9, "z": -2.4, "sx": 1.1, "sy": 1.1, "sz": 1.1, "motion": "pulse"},
        ]
    if "moon" in k:
        return [
            {"shape": "sphere", "color": "#e2e8f0", "emissive": "#94a3b8", "emissiveIntensity": 0.35, "x": -0.3, "y": 2.5, "z": -2.6, "sx": 0.45, "sy": 0.45, "sz": 0.45, "motion": "orbit"},
            {"shape": "glow_halo", "color": "#bfdbfe", "emissive": "#93c5fd", "emissiveIntensity": 0.85, "opacity": 0.45, "x": -0.3, "y": 2.5, "z": -2.7, "sx": 0.9, "sy": 0.9, "sz": 0.9, "motion": "pulse"},
        ]
    if "photon" in k or "light_particle" in k or "flash" in k:
        return [
            {"shape": "glow_halo", "color": "#fef08a", "emissive": "#fde047", "emissiveIntensity": 1.5, "opacity": 0.82, "x": 0.0, "y": 2.2, "z": -2.0, "sx": 0.75, "sy": 0.75, "sz": 0.75, "motion": "travel_x"},
            {"shape": "sphere", "color": "#ffffff", "emissive": "#fde047", "emissiveIntensity": 1.8, "x": 0.0, "y": 2.2, "z": -2.0, "sx": 0.22, "sy": 0.22, "sz": 0.22, "motion": "travel_x"},
        ]
    if "galaxy" in k or "star" in k:
        return [
            {"shape": "nebula_cloud", "color": "#38bdf8", "emissive": "#6366f1", "emissiveIntensity": 1.1, "opacity": 0.45, "x": 0.0, "y": 2.6, "z": -3.8, "sx": 1.7, "sy": 1.3, "sz": 1.3, "motion": "bob"},
            {"shape": "star_cluster", "color": "#fef08a", "emissive": "#60a5fa", "emissiveIntensity": 1.2, "x": 0.0, "y": 2.4, "z": -3.5, "sx": 1.6, "sy": 1.6, "sz": 1.6, "motion": "trail"},
        ]
    if "water" in k or "river" in k or "ocean" in k or "lake" in k:
        return [
            {"shape": "water_ripples", "color": "#38bdf8", "emissive": "#0ea5e9", "emissiveIntensity": 0.7, "x": 0.0, "y": 0.08, "z": -1.4, "sx": 1.5, "sy": 1.0, "sz": 1.5, "motion": "pulse"},
        ]
    if "blossom" in k or "bush" in k or "forest" in k or "garden" in k:
        return [
            {"shape": "foliage_cluster", "color": "#22c55e" if "blossom" not in k else "#f472b6", "x": -1.5, "y": 0.3, "z": -2.0, "sx": 1.2, "sy": 1.2, "sz": 1.2, "motion": "sway"},
        ]
    if "timer" in k or "clock" in k:
        return [
            {"shape": "stopwatch_dial", "color": "#0f172a", "label": "08:20", "x": 0.0, "y": 3.1, "z": -1.2, "sx": 1.0, "sy": 1.0, "sz": 1.0, "motion": "tick"},
        ]
    if any(t in k for t in ("drill", "borehole", "crust", "magma", "mantle", "trench", "tunnel", "dig")):
        return [
            {"shape": "box", "color": "#78350f", "x": 0.0, "y": 0.30, "z": -1.6, "sx": 3.2, "sy": 0.55, "sz": 1.2, "motion": "static"},
            {"shape": "box", "color": "#451a03", "x": 0.0, "y": -0.25, "z": -1.6, "sx": 3.2, "sy": 0.55, "sz": 1.2, "motion": "static"},
            {"shape": "box", "color": "#f97316", "emissive": "#ea580c", "emissiveIntensity": 1.2, "x": 0.0, "y": -0.75, "z": -1.6, "sx": 3.2, "sy": 0.45, "sz": 1.2, "motion": "pulse"},
            {"shape": "cylinder", "color": "#94a3b8", "x": 0.0, "y": 1.65, "z": -1.4, "sx": 0.35, "sy": 2.4, "sz": 0.35, "motion": "spin"},
            {"shape": "cone", "color": "#facc15", "emissive": "#f59e0b", "emissiveIntensity": 0.9, "x": 0.0, "y": 0.35, "z": -1.4, "sx": 0.48, "sy": 0.85, "sz": 0.48, "rz": 3.14, "motion": "shake_impact"},
            {"shape": "glow_halo", "color": "#f97316", "emissive": "#ef4444", "emissiveIntensity": 1.4, "opacity": 0.65, "x": 0.0, "y": 0.2, "z": -1.35, "sx": 0.9, "sy": 0.9, "sz": 0.9, "motion": "pulse"},
        ]
    if any(t in k for t in ("flood", "wave", "molasses", "tsunami", "tsunami", "sludge", "mud")):
        return [
            {"shape": "box", "color": "#451a03", "x": -0.6, "y": 0.65, "z": -1.5, "sx": 2.8, "sy": 1.25, "sz": 1.4, "motion": "travel_x"},
            {"shape": "sphere", "color": "#78350f", "x": 0.4, "y": 1.25, "z": -1.4, "sx": 1.4, "sy": 0.85, "sz": 1.1, "motion": "bob"},
            {"shape": "liquid_pour", "color": "#92400e", "x": 0.9, "y": 1.1, "z": -1.2, "sx": 0.9, "sy": 1.3, "sz": 0.9, "motion": "pour"},
        ]
    if "toaster" in k:
        return [
            {"shape": "box", "color": "#e2e8f0", "x": 0.4, "y": 0.88, "z": -1.1, "sx": 0.68, "sy": 0.48, "sz": 0.46, "motion": "shake_impact"},
            {"shape": "box", "color": "#92400e", "x": 0.4, "y": 1.22, "z": -1.1, "sx": 0.42, "sy": 0.34, "sz": 0.14, "motion": "rise"},
            {"shape": "glow_halo", "color": "#38bdf8", "emissive": "#0ea5e9", "emissiveIntensity": 1.3, "opacity": 0.72, "x": 0.4, "y": 1.05, "z": -1.0, "sx": 0.75, "sy": 0.75, "sz": 0.75, "motion": "pulse"},
        ]
    if "giant" in k or "robot" in k or "mech" in k or "villain" in k:
        return [
            {"shape": "box", "color": "#334155", "x": 0.8, "y": 1.55, "z": -2.0, "sx": 1.35, "sy": 1.75, "sz": 0.95, "motion": "bob"},
            {"shape": "box", "color": "#0f172a", "emissive": "#ef4444", "emissiveIntensity": 0.9, "x": 0.8, "y": 2.75, "z": -1.95, "sx": 0.95, "sy": 0.75, "sz": 0.8, "motion": "shake_impact"},
            {"shape": "glow_halo", "color": "#ef4444", "emissive": "#dc2626", "emissiveIntensity": 1.2, "opacity": 0.65, "x": 0.8, "y": 1.65, "z": -1.45, "sx": 0.55, "sy": 0.55, "sz": 0.55, "motion": "pulse"},
        ]
    if any(t in k for t in ("router", "wifi", "modem", "switch")):
        return [
            {"shape": "box", "color": "#1e293b", "x": 0.7, "y": 0.78, "z": -1.1, "sx": 0.65, "sy": 0.14, "sz": 0.42, "motion": "static"},
            {"shape": "cylinder", "color": "#0f172a", "x": 0.5, "y": 1.05, "z": -1.2, "sx": 0.05, "sy": 0.42, "sz": 0.05, "rz": 0.15, "motion": "static"},
            {"shape": "cylinder", "color": "#0f172a", "x": 0.9, "y": 1.05, "z": -1.2, "sx": 0.05, "sy": 0.42, "sz": 0.05, "rz": -0.15, "motion": "static"},
            {"shape": "glow_halo", "color": "#38bdf8", "emissive": "#0ea5e9", "emissiveIntensity": 1.4, "opacity": 0.7, "x": 0.7, "y": 0.88, "z": -0.9, "sx": 0.4, "sy": 0.4, "sz": 0.4, "motion": "pulse"},
        ]
    if any(t in k for t in ("stair", "steps")):
        return [
            {"shape": "box", "color": "#78350f", "x": 0.6, "y": 0.25, "z": -1.6, "sx": 1.1, "sy": 0.28, "sz": 0.55, "motion": "static"},
            {"shape": "box", "color": "#92400e", "x": 0.6, "y": 0.55, "z": -2.0, "sx": 1.1, "sy": 0.28, "sz": 0.55, "motion": "static"},
            {"shape": "box", "color": "#b45309", "x": 0.6, "y": 0.85, "z": -2.4, "sx": 1.1, "sy": 0.28, "sz": 0.55, "motion": "static"},
        ]
    if any(t in k for t in ("droplet", "drop", "raindrop")):
        return [
            {"shape": "sphere", "color": "#38bdf8", "emissive": "#0ea5e9", "emissiveIntensity": 0.6, "x": -0.6, "y": 2.1, "z": -1.2, "sx": 0.18, "sy": 0.26, "sz": 0.18, "motion": "hover"},
            {"shape": "sphere", "color": "#7dd3fc", "emissive": "#38bdf8", "emissiveIntensity": 0.6, "x": 0.5, "y": 2.4, "z": -1.4, "sx": 0.15, "sy": 0.22, "sz": 0.15, "motion": "hover"},
            {"shape": "sphere", "color": "#38bdf8", "emissive": "#0ea5e9", "emissiveIntensity": 0.6, "x": 0.1, "y": 1.75, "z": -1.0, "sx": 0.16, "sy": 0.24, "sz": 0.16, "motion": "hover"},
        ]
    if any(t in k for t in ("balcony", "railing")):
        return [
            {"shape": "box", "color": "#334155", "x": 0.0, "y": 0.92, "z": -1.1, "sx": 2.6, "sy": 0.08, "sz": 0.12, "motion": "static"},
            {"shape": "cylinder", "color": "#475569", "x": -0.9, "y": 0.46, "z": -1.1, "sx": 0.08, "sy": 0.92, "sz": 0.08, "motion": "static"},
            {"shape": "cylinder", "color": "#475569", "x": 0.0, "y": 0.46, "z": -1.1, "sx": 0.08, "sy": 0.92, "sz": 0.08, "motion": "static"},
            {"shape": "cylinder", "color": "#475569", "x": 0.9, "y": 0.46, "z": -1.1, "sx": 0.08, "sy": 0.92, "sz": 0.08, "motion": "static"},
        ]
    if any(t in k for t in ("plane", "jet", "heli", "drone", "bird", "rocket", "wing", "ufo")):
        return [
            {"shape": "cylinder", "color": "#cbd5e1", "x": 0.0, "y": 3.0, "z": -3.2, "sx": 0.45, "sy": 1.6, "sz": 0.45, "rz": 1.57, "motion": "fly_across"},
            {"shape": "box", "color": "#38bdf8", "x": 0.0, "y": 3.0, "z": -3.2, "sx": 1.9, "sy": 0.12, "sz": 0.55, "motion": "fly_across"},
            {"shape": "glow_halo", "color": "#fef08a", "emissive": "#fde047", "emissiveIntensity": 0.8, "opacity": 0.45, "x": 0.0, "y": 3.0, "z": -3.2, "sx": 0.9, "sy": 0.9, "sz": 0.9, "motion": "fly_across"},
        ]
    if any(t in k for t in ("car", "truck", "bus", "bike", "train", "ship", "boat", "tank", "van", "rover")):
        return [
            {"shape": "vehicle", "color": "#ef4444", "x": 0.0, "y": 0.1, "z": -2.0, "sx": 1.1, "sy": 1.1, "sz": 1.1, "motion": "travel_x"},
        ]
    if any(t in k for t in ("tower", "castle", "house", "temple", "bridge", "pillar", "statue", "tree")):
        return [
            {"shape": "cylinder", "color": "#64748b", "x": 0.6, "y": 1.2, "z": -2.4, "sx": 0.85, "sy": 2.4, "sz": 0.85, "motion": "static"},
            {"shape": "cone", "color": "#b45309", "x": 0.6, "y": 2.8, "z": -2.4, "sx": 1.15, "sy": 1.0, "sz": 1.15, "motion": "static"},
        ]
    return [
        {"shape": "cylinder", "color": "#475569", "x": 0.9, "y": 0.45, "z": -1.8, "sx": 0.65, "sy": 0.9, "sz": 0.65, "motion": "static"},
        {"shape": "torus", "color": "#38bdf8", "emissive": "#0ea5e9", "emissiveIntensity": 0.7, "x": 0.9, "y": 1.45, "z": -1.8, "sx": 0.55, "sy": 0.55, "sz": 0.55, "motion": "spin"},
        {"shape": "sphere", "color": "#facc15", "emissive": "#f59e0b", "emissiveIntensity": 0.85, "label": k.replace("_", " ").upper()[:18], "x": 0.9, "y": 1.45, "z": -1.8, "sx": 0.36, "sy": 0.36, "sz": 0.36, "motion": "bob"},
    ]


def load_models_manifest(models_dir: Path | None = None) -> dict[str, Any]:
    """Load curated CC0 asset manifest (`assets/models/manifest.json`) if present."""
    root = models_dir or ASSETS_MODELS_DIR
    mf_path = root / "manifest.json"
    if not mf_path.is_file():
        return {}
    try:
        data = json.loads(mf_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def resolve_manifest_model_key(name: str, models_dir: Path | None = None) -> str:
    """Resolve an object name or alias to its canonical manifest model key."""
    k = _canon_key(name)
    if not k:
        return ""
    mf = load_models_manifest(models_dir)
    aliases = mf.get("aliases") or {}
    if k in aliases:
        return str(aliases[k])
    return k


def get_model_sockets(name: str, models_dir: Path | None = None) -> dict[str, list[float]]:
    """Return interaction socket offsets (`seat`, `driver_seat`, `table_top`, `door_handle`, `hand_grip`) for a model."""
    mf = load_models_manifest(models_dir)
    canon = resolve_manifest_model_key(name, models_dir)
    entry = (mf.get("models") or {}).get(canon) or {}
    sockets = entry.get("sockets") or {}
    return dict(sockets) if isinstance(sockets, dict) else {}


def find_cached_glb(name: str, models_dir: Path | None = None) -> Path | None:
    """Return local cached `.glb` path if present for a canonical object key or manifest alias."""
    k = _canon_key(name)
    if not k:
        return None
    root = models_dir or ASSETS_MODELS_DIR
    resolved = resolve_manifest_model_key(k, models_dir=root)
    for cand_key in (k, resolved):
        if not cand_key:
            continue
        candidate = root / f"{cand_key}.glb"
        if candidate.is_file() and candidate.stat().st_size > 64:
            return candidate
    return None


def register_glb_in_manifest(
    key: str,
    glb_path: Path,
    *,
    aliases: list[str] | None = None,
    license_name: str = "CC0-1.0",
) -> None:
    """Thread-safely register a cached/generated `.glb` in `assets/models/manifest.json`."""
    k = _canon_key(key)
    if not k or not glb_path.exists():
        return
    try:
        if glb_path.resolve().parent != ASSETS_MODELS_DIR.resolve():
            return
    except Exception:
        return
    manifest_path = ASSETS_MODELS_DIR / "manifest.json"
    with _LIB_LOCK:
        data: dict[str, Any] = {"version": 1, "license": "CC0-1.0", "models": {}}
        if manifest_path.exists():
            try:
                loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                pass
        models = data.setdefault("models", {})
        if k not in models:
            models[k] = {
                "file": glb_path.name,
                "license": license_name,
                "aliases": sorted({k.replace("_", " "), *(aliases or [])}),
                "tags": ["dynamic", "universal"],
            }
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def fetch_polyhaven_glb(
    name: str,
    *,
    models_dir: Path | None = None,
    cache_dir: Path | None = None,
    max_bytes: int = 8_000_000,
) -> Path | None:
    """Fetch a free CC0 3D model (zero API key needed) from Poly Haven & pack to normalized `.glb` via Blender."""
    k = _canon_key(name)
    if not k:
        return None
    root = models_dir or ASSETS_MODELS_DIR
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{k}.glb"
    if target.exists() and target.stat().st_size > 256:
        return target

    q_tokens = {t for t in re.split(r"[^a-z0-9]+", k) if len(t) >= 3}
    if not q_tokens:
        return None
    try:
        import httpx
        import tempfile
        import time as _time
    except Exception:
        return None

    idx_cache = (cache_dir or (Path.cwd() / ".cache")) / "polyhaven_models.json"
    catalog: dict[str, Any] = {}
    try:
        if idx_cache.exists() and (_time.time() - idx_cache.stat().st_mtime) < 86_400:
            catalog = json.loads(idx_cache.read_text(encoding="utf-8"))
        else:
            with httpx.Client(timeout=12.0) as client:
                r = client.get("https://api.polyhaven.com/assets?t=models")
                if r.status_code == 200 and isinstance(r.json(), dict):
                    catalog = r.json()
                    idx_cache.parent.mkdir(parents=True, exist_ok=True)
                    idx_cache.write_text(json.dumps(catalog), encoding="utf-8")
    except Exception:
        return None

    best_id: str | None = None
    best_score = 0
    for asset_id, meta in catalog.items():
        if not isinstance(meta, dict):
            continue
        blob_tokens = set(re.split(r"[^a-z0-9]+", asset_id.lower()))
        for t in (meta.get("tags") or []) + (meta.get("categories") or []) + [meta.get("name") or ""]:
            blob_tokens.update(re.split(r"[^a-z0-9]+", str(t).lower()))
        overlap = len(q_tokens & blob_tokens)
        if overlap > best_score:
            best_score = overlap
            best_id = asset_id
    if not best_id or best_score < 1:
        return None

    try:
        from creatoros.blender_bridge import import_gltf_to_glb

        with httpx.Client(timeout=25.0, follow_redirects=True) as client:
            f_resp = client.get(f"https://api.polyhaven.com/files/{best_id}")
            if f_resp.status_code != 200:
                return None
            gltf_map = (f_resp.json() or {}).get("gltf") or {}
            res_entry = (gltf_map.get("1k") or gltf_map.get("2k") or {}).get("gltf") or {}
            main_url = str(res_entry.get("url") or "").strip()
            if not main_url:
                return None
            with tempfile.TemporaryDirectory(prefix="polyhaven_") as td:
                tdir = Path(td)
                main_path = tdir / Path(main_url.split("?")[0]).name
                blob = client.get(main_url)
                if blob.status_code != 200 or len(blob.content) > max_bytes:
                    return None
                main_path.write_bytes(blob.content)
                for rel_p, inc in (res_entry.get("include") or {}).items():
                    inc_url = str((inc or {}).get("url") or "").strip()
                    if not inc_url:
                        continue
                    sub = client.get(inc_url)
                    if sub.status_code == 200 and len(sub.content) <= max_bytes:
                        dst = tdir / rel_p
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(sub.content)
                exported = import_gltf_to_glb(main_path, target)
                if exported is not None:
                    register_glb_in_manifest(k, exported, aliases=[best_id.replace("_", " ")], license_name="CC0-1.0")
                    return exported
    except Exception:
        pass
    return None


def fetch_meshy_glb(
    name: str,
    *,
    api_key: str = "",
    models_dir: Path | None = None,
    max_wait_sec: int = 90,
) -> Path | None:
    """Optionally generate any custom universe 3D `.glb` prop via Meshy v2 Text-to-3D API."""
    if not api_key.strip():
        return None
    k = _canon_key(name)
    if not k:
        return None
    root = models_dir or ASSETS_MODELS_DIR
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{k}.glb"
    if target.exists() and target.stat().st_size > 256:
        return target
    try:
        import httpx
        import time as _time

        headers = {"Authorization": f"Bearer {api_key.strip()}"}
        prompt_txt = f"Stylized clean toon-friendly 3D model of a {k.replace('_', ' ')}, crisp silhouette, bright readable colors, single grounded object"
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            create_r = client.post(
                "https://api.meshy.ai/openapi/v2/text-to-3d",
                headers=headers,
                json={"mode": "preview", "prompt": prompt_txt, "art_style": "sculpture", "should_remesh": True},
            )
            if create_r.status_code not in (200, 202):
                return None
            task_id = str((create_r.json() or {}).get("result") or "").strip()
            if not task_id:
                return None
            deadline = _time.monotonic() + max_wait_sec
            while _time.monotonic() < deadline:
                _time.sleep(3.0)
                st = client.get(f"https://api.meshy.ai/openapi/v2/text-to-3d/{task_id}", headers=headers)
                if st.status_code != 200:
                    continue
                payload = st.json() or {}
                if payload.get("status") == "SUCCEEDED":
                    glb_url = str(((payload.get("model_urls") or {}).get("glb")) or "").strip()
                    if glb_url:
                        blob = client.get(glb_url)
                        if blob.status_code == 200 and blob.content[:4] == b"glTF":
                            target.write_bytes(blob.content)
                            register_glb_in_manifest(k, target, license_name="Meshy-AI")
                            return target
                    break
                if payload.get("status") in ("FAILED", "CANCELED"):
                    break
    except Exception:
        pass
    return None


def fetch_free_glb_asset(
    name: str,
    *,
    poly_pizza_key: str = "",
    sketchfab_token: str = "",
    meshy_key: str = "",
    models_dir: Path | None = None,
    cache_dir: Path | None = None,
    max_bytes: int = 8_000_000,
) -> Path | None:
    """Resolve `.glb` via Local Cache -> BlenderKit `.blend` -> Free Poly Haven CC0 -> Poly Pizza -> Sketchfab -> Meshy."""
    existing = find_cached_glb(name, models_dir=models_dir)
    if existing is not None:
        register_glb_in_manifest(name, existing)
        return existing
    k = _canon_key(name)
    if not k:
        return None
    query = k.replace("_", " ").strip()
    root = models_dir or ASSETS_MODELS_DIR
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{k}.glb"

    # 0a) Local BlenderKit downloaded `.blend` -> normalized `.glb` via Blender 5.3
    try:
        from creatoros.blender_bridge import convert_blend_to_glb, find_matching_local_blend

        bk_blend = find_matching_local_blend(query)
        if bk_blend is not None:
            exported = convert_blend_to_glb(bk_blend, target)
            if exported is not None:
                register_glb_in_manifest(k, exported, license_name="BlenderKit-Local")
                return exported
    except Exception:
        pass

    # 0b) Free Poly Haven CC0 3D library (no API key needed)
    ph_path = fetch_polyhaven_glb(k, models_dir=root, cache_dir=cache_dir, max_bytes=max_bytes)
    if ph_path is not None:
        return ph_path

    try:
        import httpx
        from urllib.parse import quote
    except Exception:
        return None

    # 1) Poly Pizza REST API (stylized low-poly CC0/CC-BY .glb)
    if poly_pizza_key:
        try:
            with httpx.Client(timeout=12.0, follow_redirects=True) as client:
                resp = client.get(
                    f"https://api.poly.pizza/v1.1/search/{quote(query)}",
                    headers={"x-auth-token": poly_pizza_key.strip()},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    results = data.get("results") if isinstance(data, dict) else (data if isinstance(data, list) else [])
                    for item in results[:8]:
                        if not isinstance(item, dict):
                            continue
                        dl = str(item.get("Download") or item.get("download") or "").strip()
                        tris = int(item.get("TriCount") or item.get("triCount") or 0)
                        if not dl or (tris > 45_000):
                            continue
                        blob = client.get(dl)
                        if blob.status_code == 200 and 128 <= len(blob.content) <= max_bytes and blob.content[:4] == b"glTF":
                            target.write_bytes(blob.content)
                            register_glb_in_manifest(k, target, license_name="PolyPizza-CC")
                            return target
        except Exception:
            pass

    # 2) Sketchfab Data API v3 (downloadable CC models)
    if sketchfab_token:
        try:
            with httpx.Client(timeout=12.0, follow_redirects=True) as client:
                resp = client.get(
                    "https://api.sketchfab.com/v3/search",
                    params={"type": "models", "q": query, "downloadable": "true", "archives_flavours": "false"},
                    headers={"Authorization": f"Token {sketchfab_token.strip()}"},
                )
                if resp.status_code == 200:
                    results = (resp.json() or {}).get("results") or []
                    for item in results[:5]:
                        uid = str(item.get("uid") or "").strip()
                        if not uid:
                            continue
                        dl_resp = client.get(
                            f"https://api.sketchfab.com/v3/models/{uid}/download",
                            headers={"Authorization": f"Token {sketchfab_token.strip()}"},
                        )
                        if dl_resp.status_code != 200:
                            continue
                        glb_info = (dl_resp.json() or {}).get("glb") or {}
                        dl_url = str(glb_info.get("url") or "").strip()
                        if not dl_url:
                            continue
                        blob = client.get(dl_url)
                        if blob.status_code == 200 and 128 <= len(blob.content) <= max_bytes and blob.content[:4] == b"glTF":
                            target.write_bytes(blob.content)
                            register_glb_in_manifest(k, target, license_name="Sketchfab-CC")
                            return target
        except Exception:
            pass

    # 3) Meshy AI custom Text-to-3D generation (optional when MESHY_API_KEY configured)
    if meshy_key:
        meshy_path = fetch_meshy_glb(k, api_key=meshy_key, models_dir=root)
        if meshy_path is not None:
            return meshy_path

    return None


def resolve_and_cache_missing_assets(
    payload: dict[str, Any],
    settings: Any,
    *,
    router: Any = None,
    allow_remote: bool = True,
) -> dict[str, int]:
    """Ensure any unknown `story_objects` in payload are synthesized once, saved to library, and injected as `custom_props`."""
    store = AssetLibraryStore(settings.cache_dir)
    bundled_geo = load_bundled_geo_catalog()
    missing: list[str] = []
    seen_missing: set[str] = set()
    resolved_cache: dict[str, list[dict[str, Any]]] = {}

    resolved_glb: set[str] = set()
    poly_key = str(getattr(settings, "poly_pizza_api_key", "") or "").strip()
    sf_token = str(getattr(settings, "sketchfab_api_token", "") or "").strip()
    meshy_key = str(getattr(settings, "meshy_api_key", "") or "").strip()
    skip_external = os.environ.get("CREATOROS_OFFLINE_ASSETS", "").strip() == "1"

    beats = payload.get("beats") or []
    for b in beats:
        if not isinstance(b, dict):
            continue
        for obj in b.get("story_objects") or []:
            k = _canon_key(str(obj))
            if not k or k in BUILTIN_STORY_OBJECTS or any(sub in k for sub in _SKIP_SYNTH_SUBSTRINGS) or k in resolved_cache or k in resolved_glb:
                continue
            glb_path = find_cached_glb(k)
            if glb_path is None and allow_remote and not skip_external and (router is not None or poly_key or sf_token or meshy_key):
                glb_path = fetch_free_glb_asset(
                    k,
                    poly_pizza_key=poly_key,
                    sketchfab_token=sf_token,
                    meshy_key=meshy_key,
                    cache_dir=getattr(settings, "cache_dir", None),
                )
            if glb_path is not None:
                resolved_glb.add(k)
                continue
            if k in bundled_geo:
                resolved_cache[k] = [dict(p) for p in bundled_geo[k]]
                continue
            cached = store.get_object(k)
            if cached:
                resolved_cache[k] = cached
            elif k not in seen_missing:
                seen_missing.add(k)
                missing.append(k)

        # Save reusable non-generic character presets by name when they have distinct world traits
        for ch in b.get("cast") or []:
            if isinstance(ch, dict) and ch.get("name"):
                cname = _canon_key(str(ch["name"]))
                if cname and cname not in ("hero", "narrator", "character", "friend", "witness") and (
                    float(ch.get("scale", 1.0)) != 1.0 or ch.get("power_aura") or float(ch.get("float_y", 0.0)) > 0
                ):
                    if not store.get_character(cname):
                        store.save_character(cname, ch)

    synthesized_count = 0
    if missing and router is not None:
        try:
            sys_msg = (
                "You are a 3D Procedural Asset Designer for Three.js Shorts. "
                "Design rich, unmistakable, multi-part animated 3D dioramas (4 to 8 parts per object so any viewer recognizes it immediately, NEVER generic single blobs or placeholder text like 'Body'/'Screen'). "
                "Valid shapes: sun_disc, light_beam, glow_halo, nebula_cloud, planet_ringed, foliage_cluster, water_ripples, sphere, cylinder, box, cone, torus, ring, star_cluster, screen, sign_board, stopwatch_dial, vehicle, tree, plant, liquid_pour. "
                "Valid motions: static, spin, bob, pulse, travel_x, orbit, flicker_fade, trail, tick, sway, glide, hover, rise, fall, shake_impact, fly_across, pour. "
                "Return strict JSON: {\"objects\": {\"<name>\": [{\"shape\":..., \"color\":\"#hex\", \"emissive\":\"#hex\", \"emissiveIntensity\":1.0, \"opacity\":1.0, \"x\":0, \"y\":1.6, \"z\":-1.8, \"sx\":1.0, \"sy\":1.0, \"sz\":1.0, \"motion\":\"pulse\", \"label\":\"\"}]}}"
            )
            usr_msg = f"TOPIC: {payload.get('topic', '')}\nMISSING 3D OBJECTS: {missing[:10]}"
            data, _ = router.complete_json(sys_msg, usr_msg)
            objs = data.get("objects") if isinstance(data, dict) else {}
            if isinstance(objs, dict):
                for m_name in missing:
                    parts = objs.get(m_name)
                    if isinstance(parts, list) and parts:
                        clean: list[dict[str, Any]] = []
                        for cp_raw in parts[:10]:
                            if isinstance(cp_raw, dict):
                                cp = sanitize_prop_part(cp_raw)
                                lbl_l = str(cp.get("label") or "").strip().lower()
                                if lbl_l in {"brim", "crown", "cap", "collar", "sleeve", "panel", "side", "base", "top", "seat", "chair", "desk", "leg", "back"}:
                                    cp["label"] = ""
                                # Keep synthesized objects out of the character's legs/chest/head overlap zone
                                if (
                                    str(cp.get("shape") or "") not in {"floor_crack", "water_ripples"}
                                    and abs(float(cp.get("x", 0.0))) < 0.65
                                    and abs(float(cp.get("z", 0.0))) < 0.65
                                    and 0.15 <= float(cp.get("y", 0.0)) <= 2.3
                                ):
                                    cp["x"] = 1.38
                                    cp["z"] = -1.25
                                clean.append(cp)
                        if clean:
                            store.save_object(m_name, clean, source="llm")
                            resolved_cache[m_name] = clean
                            synthesized_count += 1
        except Exception:
            pass

    for m_name in missing:
        if m_name not in resolved_cache:
            bp = _heuristic_object_blueprint(m_name)
            store.save_object(m_name, bp, source="heuristic")
            resolved_cache[m_name] = bp
            synthesized_count += 1

    # Inject saved blueprints into beat.custom_props so cartoon_visuals renders them immediately
    reused_count = 0
    for b in beats:
        if not isinstance(b, dict):
            continue
        existing_props = list(b.get("custom_props") or [])
        for obj in b.get("story_objects") or []:
            k = _canon_key(str(obj))
            if k in resolved_cache:
                reused_count += 1
                for part in resolved_cache[k]:
                    if len(existing_props) < 16:
                        existing_props.append(dict(part))
        b["custom_props"] = existing_props

    return {"synthesized": synthesized_count, "injected": reused_count}
