"""Bridge CreatorOS scripts & aligned beats into animated-shorts-kit (Remotion + React Three Fiber)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from creatoros.models import AlignedBeat, AspectRatio, StoryboardBeat, VideoScript

KIT_CODE_DIR = Path(__file__).resolve().parents[2] / "animated-shorts-kit" / "code"

_VALID_WHO = {
    "goldman", "woman", "man", "grandma", "youngman", "youngwoman", "shopper",
    "shopper2", "kid", "magee", "preacher", "rancher", "cop", "nurse",
    "teacher", "banker", "oldman", "paperboy", "mechanic", "baker", "mary",
}

_ROOM_ORIG = [92.0, 0.0, 8.0]
_OUTDOOR_ORIG = [142.0, 0.0, 8.0]


def _npx_bin() -> str:
    return shutil.which("npx") or ("npx.cmd" if os.name == "nt" else "npx")


def _playwright_browser_exe() -> str:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        return p.chromium.executable_path


def _map_expr(mood: str) -> str:
    m = (mood or "").strip().lower()
    if m in ("happy", "excited", "celebrate"):
        return "grin" if m == "excited" else "happy"
    if m in ("laughing",):
        return "grin"
    if m in ("smug", "smirk", "scheming"):
        return "smug"
    if m in ("proud", "confident"):
        return "proud"
    if m in ("angry", "furious"):
        return "rage" if m == "furious" else "angry"
    if m in ("shocked", "wide_eyed", "surprised"):
        return "shock"
    if m in ("worried", "sweating", "nervous", "eerie"):
        return "worried"
    if m in ("sad", "embarrassed"):
        return "sad"
    if m in ("tired", "exhausted"):
        return "tired"
    if m in ("wink",):
        return "wink"
    if m in ("deadpan",):
        return "neutral"
    return "smug"


def _map_act(action: str) -> str:
    a = (action or "").strip().lower()
    if a in ("walk", "run", "sneak", "chase"):
        return "walk"
    if a in ("celebrate", "dance"):
        return "cheer"
    if a in ("wave",):
        return "wave"
    if a in ("point",):
        return "point"
    if a in ("think", "inspect", "film", "type"):
        return "think"
    if a in ("shrug",):
        return "shrug"
    if a in ("facepalm", "slump", "recoil", "panic", "sweat"):
        return "slump"
    if a in ("tired", "shiver"):
        return "tired"
    if a in ("eureka",):
        return "eureka"
    if a in ("proud",):
        return "proud"
    if a in ("hold_card", "lean_in", "talk"):
        return "present"
    if a in ("peek", "lookside"):
        return "lookSide"
    if a in ("pull", "drag", "push"):
        return "pull"
    return "idle"


def _pick_who(ch: Any, idx: int, used: set[str], role_mem: dict[str, str], story_text: str) -> str:
    name = str(getattr(ch, "name", "") or f"Actor_{idx}").strip()
    key = name.lower()
    if key in role_mem and role_mem[key] not in used:
        return role_mem[key]

    hat = str(getattr(ch, "hat", "none") or "none").lower()
    shirt = str(getattr(ch, "shirt_style", "casual") or "casual").lower()
    acc = str(getattr(ch, "accessory", "none") or "none").lower()
    build = str(getattr(ch, "body_build", "average") or "average").lower()
    blob = f"{key} {hat} {shirt} {acc} {build}"

    candidates: list[str] = []
    if any(k in blob for k in ("cop", "police", "guard", "inspector")):
        candidates.extend(["cop", "rancher"])
    elif any(k in blob for k in ("boss", "manager", "banker", "ceo", "king", "rich", "suit")):
        candidates.extend(["banker", "goldman", "preacher", "shopper2"])
    elif any(k in blob for k in ("scientist", "doc", "prof", "inventor", "lab_coat", "research")):
        candidates.extend(["magee", "teacher", "oldman"])
    elif any(k in blob for k in ("mechanic", "worker", "engineer", "overalls", "plumber", "driver")):
        candidates.extend(["mechanic", "man"])
    elif any(k in blob for k in ("grandma", "nani", "dadi", "elderly")):
        candidates.extend(["grandma", "baker"])
    elif any(k in blob for k in ("grandpa", "oldman", "dada", "old")):
        candidates.extend(["oldman", "magee"])
    elif any(k in blob for k in ("kid", "child", "boy", "student")):
        candidates.extend(["kid", "paperboy"])
    elif any(k in blob for k in ("baker", "chef", "cook", "halwai", "apron")):
        candidates.extend(["baker", "goldman"])
    elif any(k in blob for k in ("nurse",)):
        candidates.extend(["nurse", "youngwoman"])
    elif any(k in blob for k in ("teacher",)):
        candidates.extend(["teacher", "woman"])
    elif any(k in blob for k in ("woman", "girl", "wife", "mom", "sister", "priya", "ananya", "riya")):
        candidates.extend(["youngwoman", "woman", "shopper", "mary"])
    elif any(k in blob for k in ("farmer", "villager", "rancher")):
        candidates.extend(["rancher", "man"])
    elif "hard_hat" in hat or build in ("heavy", "muscular"):
        candidates.extend(["man", "mechanic"])

    defaults = ["youngman", "goldman", "shopper2", "banker", "man", "youngwoman", "woman", "grandma", "cop", "magee"]
    for c in candidates + defaults:
        if c in _VALID_WHO and c not in used:
            role_mem[key] = c
            return c
    return "youngman" if idx == 0 else "shopper2"


def _resolve_zone(sb: StoryboardBeat | None, topic: str) -> dict[str, Any]:
    """Map beat setting/narration/objects into a clean collision-free Remotion 3D set zone.

    Priority: explicit beat `setting` FIRST, then beat-specific `narration + story_objects`,
    and ONLY use overall `topic` as a fallback if setting is generic (`city_avenue` / `default`).
    """
    setting = (sb.setting if sb else "city_avenue").strip().lower()
    objs = " ".join(sb.story_objects or []) if sb else ""
    beat_txt = f"{sb.narration if sb else ''} {objs}".lower()

    # 1. Explicit outdoor/geology setting OR explicit beat-level earth/drill keywords override generic lab/street defaults
    if setting in ("earth_crust", "underground", "volcano", "borehole") or any(
        k in beat_txt for k in ("earth crust", "borehole", "magma", "mantle", "tectonic", "drill", "ड्रिल", "underground")
    ):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "earth_crust", "origin": _OUTDOOR_ORIG}
    if setting in ("ocean_ship",):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "ocean", "origin": _OUTDOOR_ORIG}
    if setting in ("snowy_rails",):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "snow", "origin": _OUTDOOR_ORIG}
    if setting in ("space_cosmos", "moon_surface"):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "space", "origin": _OUTDOOR_ORIG}
    if setting in ("outback_plains", "village_square"):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "village", "origin": _OUTDOOR_ORIG}
    if setting in ("office_desk",):
        return {"zone": "room", "roomKind": "office", "outdoorKind": "none", "origin": _ROOM_ORIG}
    if setting in ("apartment_room",):
        return {"zone": "room", "roomKind": "apartment", "outdoorKind": "none", "origin": _ROOM_ORIG}
    if setting in ("workshop_lab",):
        return {"zone": "room", "roomKind": "lab", "outdoorKind": "none", "origin": _ROOM_ORIG}
    if setting in ("courtroom", "grand_hall"):
        return {"zone": "room", "roomKind": "court", "outdoorKind": "none", "origin": _ROOM_ORIG}
    if setting in ("vault_bank",):
        return {"zone": "room", "roomKind": "vault", "outdoorKind": "none", "origin": _ROOM_ORIG}
    if setting in ("grocery_store",):
        return {"zone": "grocery", "roomKind": "none", "outdoorKind": "none", "origin": [0.0, 0.0, 0.8]}

    # 2. Check beat-level narration/story_objects next (still per-beat!)
    if any(k in beat_txt for k in ("earth crust", "borehole", "magma", "mantle", "tectonic", "drill", "underground")):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "earth_crust", "origin": _OUTDOOR_ORIG}
    if any(k in beat_txt for k in ("ocean", "ship", "storm oil", "wave", "pirate", "sea", "boat")):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "ocean", "origin": _OUTDOOR_ORIG}
    if any(k in beat_txt for k in ("blizzard", "snow", "winter")):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "snow", "origin": _OUTDOOR_ORIG}
    if any(k in beat_txt for k in ("planet", "moon", "cosmos", "rocket")):
        return {"zone": "outdoor", "roomKind": "none", "outdoorKind": "space", "origin": _OUTDOOR_ORIG}
    if any(k in beat_txt for k in ("grocery", "shopping cart", "supermarket", "checkout", "dukaan", "shelf")):
        return {"zone": "grocery", "roomKind": "none", "outdoorKind": "none", "origin": [0.0, 0.0, 0.8]}

    # 3. Downtown 1930s block sidewalk (`z = 6.3` clear sidewalk right in front of shops from townData.ts!)
    nar = f"{beat_txt} {topic}".lower() if setting in ("", "default") else beat_txt
    shop_x = 0.0
    if setting == "cafe_street" or any(k in nar for k in ("cafe", "chai", "coffee", "restaurant")):
        shop_x = 31.4
    elif any(k in nar for k in ("bank", "loan", "robber", "cash", "teller")):
        shop_x = 22.0
    elif any(k in nar for k in ("news", "newspaper", "reporter", "press")):
        shop_x = 12.8
    elif any(k in nar for k in ("bakery", "cake", "bread", "halwai")):
        shop_x = -4.6
    elif setting == "blacksmith_shop" or any(k in nar for k in ("hardware", "tailor", "tool", "button", "blacksmith")):
        shop_x = -12.6
    elif any(k in nar for k in ("hotel", "room")):
        shop_x = 38.6
    # Guarantee no streetlamp (LAMPS_N) or street clock sits between cast (`z=6.3`) and camera (`+z`)
    _occluders = (-33.75, -24.75, -15.75, -6.75, 10.6, 15.75, 24.75, 33.75)
    for ox_occ in _occluders:
        if abs(shop_x - ox_occ) < 1.95:
            shop_x = ox_occ - 2.15 if shop_x <= ox_occ else ox_occ + 2.15
    return {"zone": "downtown", "roomKind": "none", "outdoorKind": "none", "origin": [round(shop_x, 2), 0.0, 6.3]}


def _format_custom_props(
    sb: StoryboardBeat | None,
    origin: list[float],
    beat_id: str,
    zone_info: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], tuple[str, list[float], float] | None]:
    """Place beat custom_props (or synthesized story_objects) cleanly around zone origin."""
    if not sb:
        return [], None
    ox, oy, oz = origin
    out: list[dict[str, Any]] = []
    hero_box: tuple[str, list[float], float] | None = None
    for idx, cp in enumerate((sb.custom_props or [])[:8]):
        # Skip ugly full-wall cubes or flat story_card slabs that hurt 3D set quality
        lbl = str(getattr(cp, "label", "") or "").strip()
        if str(cp.shape) == "story_card" or lbl.lower() in {"room background", "background"}:
            continue
        sx = min(0.85, max(0.14, float(cp.sx)))
        sy = min(1.35, max(0.14, float(cp.sy)))
        sz = min(0.85, max(0.14, float(cp.sz)))
        # Keep composite custom_props assembled cleanly around zone center without scattering
        px = ox + max(-1.35, min(1.35, float(cp.x)))
        py = oy + max(0.15, min(2.4, float(cp.y)))
        pz = oz - max(0.65, min(1.6, abs(float(cp.z)) if abs(float(cp.z)) > 0.25 else 1.25))
        item = {
            "id": f"{beat_id}_p{idx}",
            "shape": str(cp.shape),
            "color": str(cp.color or "#f2992a"),
            "label": lbl,
            "emissive": str(getattr(cp, "emissive", "") or ""),
            "emissiveIntensity": float(getattr(cp, "emissiveIntensity", 0.6) or 0.6),
            "opacity": float(getattr(cp, "opacity", 1.0) or 1.0),
            "x": round(px, 3),
            "y": round(py, 3),
            "z": round(pz, 3),
            "sx": round(sx, 3),
            "sy": round(sy, 3),
            "sz": round(sz, 3),
            "rx": round(float(cp.rx), 3),
            "ry": round(float(cp.ry), 3),
            "rz": round(float(cp.rz), 3),
            "motion": str(cp.motion),
        }
        out.append(item)
        if hero_box is None:
            hero_box = (f"hero_{beat_id}", [round(px, 3), round(py, 3), round(pz, 3)], round(max(sx, sy, sz) * 0.65, 3))

    # Fallback: synthesize tactile grounded hero 3D props when custom_props is empty
    if not out and (sb.story_objects or []):
        okind = (zone_info or {}).get("outdoorKind", "none")
        rkind = (zone_info or {}).get("roomKind", "none")
        for idx, obj_name in enumerate((sb.story_objects or [])[:2]):
            low = obj_name.lower()
            # Skip props already built directly into the active procedural 3D set
            if okind == "earth_crust" and any(k in low for k in ("drill", "rig")):
                continue
            if rkind in ("office", "lab", "court") and any(k in low for k in ("desk", "computer", "monitor")):
                continue
            px = ox + (0.0 if idx == 0 else -0.85)
            pz = oz - 0.72
            if any(k in low for k in ("cup", "coffee", "tea", "chai", "mug", "bottle", "jar")):
                # Grounded pedestal cafe table + mug on top (no floating mugs!)
                out.append({
                    "id": f"{beat_id}_ped{idx}", "shape": "cylinder", "color": "#5a3c26", "label": "table",
                    "emissive": "", "emissiveIntensity": 0.0, "opacity": 1.0,
                    "x": round(px, 3), "y": round(oy + 0.34, 3), "z": round(pz, 3),
                    "sx": 0.42, "sy": 0.68, "sz": 0.42, "rx": 0.0, "ry": 0.0, "rz": 0.0, "motion": "static",
                })
                shape, col, em, mot, sx, sy, sz, py = "cylinder", "#f5f5f4", "", "static", 0.16, 0.2, 0.16, 0.78
            elif any(k in low for k in ("drill", "rig", "rocket", "tower", "pipe", "cylinder", "tube")):
                shape, col, em, mot, sx, sy, sz, py = "cone", "#e11d48", "#f97316", "spin", 0.48, 0.95, 0.48, 0.48
            elif any(k in low for k in ("globe", "planet", "ball", "orb", "bomb", "gem", "rock")):
                shape, col, em, mot, sx, sy, sz, py = "sphere", "#38bdf8", "#0284c7", "bob", 0.46, 0.46, 0.46, 0.42
            elif any(k in low for k in ("computer", "monitor", "screen", "phone", "laptop", "blueprint")):
                shape, col, em, mot, sx, sy, sz, py = "box", "#1e293b", "#38bdf8", "pulse", 0.48, 0.36, 0.12, 0.56
            elif any(k in low for k in ("coin", "gold", "ring", "wheel", "hole")):
                shape, col, em, mot, sx, sy, sz, py = "torus", "#facc15", "#eab308", "spin", 0.46, 0.46, 0.2, 0.52
            else:
                # Skip unrelated indoor fallback placeholders (e.g. car_sedan/crown) so scenes stay clean
                continue
            item = {
                "id": f"{beat_id}_obj{idx}",
                "shape": shape, "color": col, "label": obj_name,
                "emissive": em, "emissiveIntensity": 0.65 if em else 0.0, "opacity": 1.0,
                "x": round(px, 3), "y": round(oy + py, 3), "z": round(pz, 3),
                "sx": sx, "sy": sy, "sz": sz, "rx": 0.0, "ry": 0.25, "rz": 0.0, "motion": mot,
            }
            out.append(item)
            if hero_box is None:
                hero_box = (f"hero_{beat_id}", [round(px, 3), round(oy + py, 3), round(pz, 3)], round(max(sx, sy, sz) * 0.65, 3))
    return out, hero_box


class RemotionKitRenderer:
    """Renders CreatorOS VideoScripts via animated-shorts-kit (Remotion + 21 chars + dynamic 3D sets + continuous camera takes)."""

    def __init__(self, kit_dir: Path | None = None, settings: Any = None) -> None:
        self.kit_dir = kit_dir or KIT_CODE_DIR
        self.settings = settings

    def prepare_project(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        *,
        language: str = "en",
        job_name: str = "auto_job",
        fix_overrides: dict[str, str] | None = None,
    ) -> Path:
        """Compile VideoScript + AlignedBeats into animated-shorts-kit TypeScript files (`timeline`, `stage`, `takes`, `look`, `set`, `solids`)."""
        vid_dir = self.kit_dir / "src" / "videos" / job_name
        pub_dir = self.kit_dir / "public" / job_name
        vid_dir.mkdir(parents=True, exist_ok=True)
        pub_dir.mkdir(parents=True, exist_ok=True)

        tpl_dir = self.kit_dir / "src" / "videos" / "_template"
        for fname in ("ENGINE", "VERSION", "tsconfig.json"):
            src_f = tpl_dir / fname
            dst_f = vid_dir / fname
            if src_f.exists() and not dst_f.exists():
                dst_f.write_bytes(src_f.read_bytes())

        beat_map = {b.beat_id: b for b in script.beats}
        is_hinglish = str(language or "").strip().lower() == "hinglish"

        # 1. Build real-time aligned WORDS & CAPS from `ab.words`
        words_all: list[list[object]] = []
        caps: list[list[int]] = []
        shot_start: dict[str, int] = {}
        shot_real: dict[str, float] = {}
        end_t = 0.0

        for ab in aligned_beats:
            shot_start[ab.beat_id] = int(round(ab.start_sec * 30))
            shot_real[ab.beat_id] = round(ab.start_sec, 3)
            end_t = max(end_t, ab.end_sec)
            sb = beat_map.get(ab.beat_id)

            cap_txt = (sb.caption if sb and is_hinglish and (sb.caption or "").strip() else "").strip()
            s_idx = len(words_all)
            if ab.words and not cap_txt:
                for wt in ab.words:
                    words_all.append([wt.word, round(float(wt.start), 3), round(float(wt.end), 3)])
            else:
                toks = (cap_txt or (sb.narration if sb else "")).split()
                if toks:
                    span_s = float(ab.words[0].start) if ab.words else ab.start_sec
                    span_e = float(ab.words[-1].end) if ab.words else ab.end_sec
                    dur_eff = max(0.3, span_e - span_s)
                    step = max(0.08, dur_eff / len(toks))
                    for wi, w in enumerate(toks):
                        words_all.append([w, round(span_s + wi * step, 3), round(span_s + (wi + 1) * step, 3)])
            for ci in range(s_idx, len(words_all), 3):
                caps.append([ci, min(ci + 2, len(words_all) - 1)])

        if not words_all:
            words_all = [["...", 0.0, max(0.5, end_t)]]
            caps = [[0, 0]]

        end_r = round(end_t, 3)
        total_f = max(30, int(round(end_t * 30)))
        (vid_dir / "timeline.ts").write_text(
            f"export const FPS = 30;\n"
            f"export const OLD_TOTAL = {total_f};\n"
            f"export const WORDS: [string, number, number][] = {json.dumps(words_all, ensure_ascii=False)};\n"
            f"export const CAPS: [number, number][] = {json.dumps(caps)};\n"
            f"export const SHOT_START: Record<string, number> = {json.dumps(shot_start)};\n"
            f"export const SHOT_REAL: Record<string, number> = {json.dumps(shot_real)};\n"
            f"export const WORDS_REAL = WORDS;\n"
            f"export const END_REAL = {end_r};\n"
            f"export const VOICE_END = {end_r};\n"
            f"export const WARP: [number, number][] = [[0, 0], [{end_r}, {end_r}]];\n"
            f"export const warp = (t: number) => t;\n",
            encoding="utf-8",
        )

        # 2. Build dynamic SHOT_META, Stage choreography, Props, Takes, Look
        role_mem: dict[str, str] = {}
        shot_meta_map: dict[str, dict[str, Any]] = {}
        stage_cases: list[str] = []
        takes_items: list[str] = []
        props_dict: dict[str, list[Any]] = {}
        kicks_list: list[dict[str, float]] = []
        whips_list: list[dict[str, float]] = []
        flashes_list: list[dict[str, float]] = []
        tod_entries: list[list[object]] = []
        interior_shots: list[str] = []
        night_scores: list[float] = []
        first_room_origin = _ROOM_ORIG

        overrides = fix_overrides or {}

        for idx, ab in enumerate(aligned_beats):
            sb = beat_map.get(ab.beat_id)
            zone_info = _resolve_zone(sb, script.topic)
            ox, oy, oz = zone_info["origin"]
            if zone_info["zone"] == "room":
                interior_shots.append(ab.beat_id)
                first_room_origin = zone_info["origin"]

            custom_props, hero_box = _format_custom_props(sb, zone_info["origin"], ab.beat_id, zone_info=zone_info)
            if hero_box:
                props_dict[hero_box[0]] = [hero_box[1], hero_box[2]]

            shot_meta_map[ab.beat_id] = {
                "zone": zone_info["zone"],
                "roomKind": zone_info["roomKind"],
                "outdoorKind": zone_info["outdoorKind"],
                "customProps": custom_props,
            }

            pal = (sb.scene_palette if sb else "warm_day").lower()
            tod = "workshop" if pal in ("noir_night", "tension_red") else ("golden" if pal == "sunset_gold" else ("indoor" if zone_info["zone"] in ("room", "grocery") else "day"))
            tod_entries.append([round(ab.start_sec, 3), tod])
            night_scores.append(0.68 if pal == "noir_night" else (0.32 if pal in ("sunset_gold", "tension_red") else 0.0))

            # Cast resolution (semantic 21-char casting with zero overlaps!)
            used_who: set[str] = set()
            cast_specs = list(sb.cast) if (sb and sb.cast) else []
            if not cast_specs:
                from creatoros.models import CharacterSpec
                cast_specs = [CharacterSpec(name="Hero")]
            actor_whos: list[str] = []
            for c_i, c_spec in enumerate(cast_specs[:2]):
                w = _pick_who(c_spec, c_i, used_who, role_mem, f"{script.topic} {sb.narration if sb else ''}")
                used_who.add(w)
                actor_whos.append(w)

            lead_who = actor_whos[0]
            partner_who = actor_whos[1] if len(actor_whos) > 1 else None
            act = _map_act(sb.action if sb else "talk")
            expr = _map_expr(sb.mood if sb else "smug")
            is_diag = bool(sb and sb.speak_mode == "dialogue")
            spk_idx = min(len(actor_whos) - 1, max(0, int(sb.active_speaker if sb else 0)))
            spk_who = actor_whos[spk_idx]

            # Walking velocity when action is walk/run/chase
            walk_dx = "0"
            if act == "walk":
                walk_dx = f"((s.t - 0.5) * {1.4 if (sb and 'run' in (sb.action or '').lower()) else 0.85:.2f})"

            base_x0 = ox - 0.58 if partner_who else ox
            base_x1 = ox + 0.58
            p_z0 = oz + 0.25
            p_z1 = oz - 0.05

            if partner_who:
                gaze0 = f"[{round(base_x1, 2)}, 1, {round(p_z1, 2)}]" if spk_idx == 1 else "'cam'"
                gaze1 = f"[{round(base_x0, 2)}, 1, {round(p_z0, 2)}]" if spk_idx == 0 else "'cam'"
                talk0 = "true" if (is_diag and spk_idx == 0) else "false"
                talk1 = "true" if (is_diag and spk_idx == 1) else "false"
                expr1 = "shock" if expr in ("smug", "proud") else ("smug" if expr in ("worried", "sad") else "worried")
                act1 = "lookSide" if act == "walk" else ("think" if is_diag and spk_idx == 0 else act)
                p1_push = (
                    f" P.push({{who: {json.dumps(partner_who)}, p: [{round(base_x1, 3)}, 0, {round(p_z1, 3)}], "
                    f"act: {json.dumps(act1)}, expr: {json.dumps(expr1)}, talk: {talk1}, gaze: {gaze1}}});"
                )
            else:
                gaze0 = f"{json.dumps(hero_box[1])}" if hero_box else "'cam'"
                talk0 = "true" if is_diag else "false"
                p1_push = ""

            has_cart = (zone_info["zone"] == "grocery") and any(
                k in (sb.narration if sb else "").lower() for k in ("cart", "trolley", "push", "store")
            )
            cart_push = f" C.push({{p: [{round(ox + 0.65, 3)}, 0, {round(oz + 0.1, 3)}], ry: -0.35}});" if has_cart else ""

            stage_cases.append(
                f"    case {json.dumps(ab.beat_id)}: "
                f"P.push({{who: {json.dumps(lead_who)}, p: [{round(base_x0, 3)} + {walk_dx}, 0, {round(p_z0, 3)}], "
                f"act: {json.dumps(act)}, expr: {json.dumps(expr)}, talk: {talk0}, gaze: {gaze0}}});"
                f"{p1_push}{cart_push} break;"
            )

            # 3. Continuous 03_CAMERA_GRAMMAR.md Take per beat (keep cast & hero props comfortably framed in 9:16!)
            safe_wide = overrides.get(ab.beat_id) == "wide"
            subj_pair = [lead_who, partner_who] if partner_who else [lead_who]
            sz_open = "WS" if safe_wide else ("FS" if partner_who else "MS")
            az_open = 11 if idx % 2 == 0 else -11
            t_start = round(ab.start_sec, 3)
            keys_code = [
                f"K(R[{json.dumps(ab.beat_id)}], {json.dumps(subj_pair)}, {json.dumps(sz_open)}, {az_open}, 6, 48, {{push: 1.04, settle: [0.04, 0.25]}})"
            ]
            if ab.duration_sec >= 1.9 and not safe_wide:
                t_mid = round(ab.start_sec + ab.duration_sec * 0.45, 3)
                move_dur = round(min(0.85, ab.duration_sec * 0.42), 3)
                if partner_who and hero_box and idx % 2 == 0:
                    target_sub: Any = [lead_who, partner_who, f"prop:{hero_box[0]}"]
                    sz_mid = "FS"
                    move_kind = "dolly"
                elif partner_who:
                    target_sub = subj_pair
                    sz_mid = "FS"
                    move_kind = "arc"
                elif hero_box:
                    target_sub = [lead_who, f"prop:{hero_box[0]}"]
                    sz_mid = "MS"
                    move_kind = "dolly"
                else:
                    target_sub = f"arms:{lead_who}"
                    sz_mid = "MCU"
                    move_kind = "pullpush"
                az_mid = -10 if az_open > 0 else 10
                keys_code.append(
                    f"K({t_mid}, {json.dumps(target_sub)}, {json.dumps(sz_mid)}, {az_mid}, 5, 44, {{move: {json.dumps(move_kind)}, dur: {move_dur}, push: 1.08}})"
                )

            takes_items.append(
                f"  {{name: {json.dumps(ab.beat_id)}, why: 'story beat take', keys: [{', '.join(keys_code)}]}},"
            )

            if sb and str(sb.transition) in ("whip_left", "whip_right") and idx > 0:
                whips_list.append({"t": t_start, "s": 0.22})
            if sb and str(sb.sfx.value) == "impact":
                kicks_list.append({"t": round(t_start + 0.15, 3), "a": 0.14, "z": 0.22})
                flashes_list.append({"t": round(t_start + 0.12, 3), "a": 0.25})

        (vid_dir / "stage.ts").write_text(
            "import {TOTAL, shotAt} from '../../engine/core/clock';\n"
            "import {autoGaze} from '../../engine/core/staging';\n"
            "import {PersonP} from '../../engine/chars/rig';\n"
            "import type {CarP, MeterP, Things} from '../../engine/kits/downtown/street';\n"
            "import type {CartP} from '../../engine/kits/grocery/store';\n"
            "import type {DynamicPropSpec, RoomKind, OutdoorKind} from '../../engine/kits/dynamic/DynamicStorySet';\n"
            "export {TOTAL, shotAt};\n"
            f"export const SHOT_META: Record<string, {{zone: string; roomKind: RoomKind; outdoorKind: OutdoorKind; customProps: DynamicPropSpec[]}}> = {json.dumps(shot_meta_map)};\n"
            "export type Stage = {people: PersonP[]; carts: CartP[]; extra: string[]; cars: CarP[]; meters: MeterP[]; things: Things; clock: number; nStoryCars: number};\n"
            "export function stage(f: number): Stage {\n"
            "  const s = shotAt(f), P: PersonP[] = [], C: CartP[] = [], K: CarP[] = [], Mt: MeterP[] = [];\n"
            "  const cx = ((f / 30) * 3.8) % 64;\n"
            "  K.push({p: [-28 + cx, 0, 11.7], ry: 0, col: '#1e3a5f'}, {p: [28 - cx, 0, 14.4], ry: Math.PI, col: '#7f1d1d'});\n"
            "  switch (s.name) {\n" + "\n".join(stage_cases) + "\n  }\n"
            "  autoGaze(P, Mt);\n"
            "  return {people: P, carts: C, extra: [], cars: K, meters: Mt, things: {}, clock: 9 + f / 30 / 120, nStoryCars: 0};\n"
            "}\n",
            encoding="utf-8",
        )

        (vid_dir / "set.tsx").write_text(
            "import React from 'react';\n"
            "import * as THREE from 'three';\n"
            "import type {Tod} from '../../engine/look/look';\n"
            "import {useMats, Set, Cart, type Mats} from '../../engine/kits/grocery/store';\n"
            "import {Town, StreetClock} from '../../engine/kits/downtown/town';\n"
            "import {Car} from '../../engine/kits/downtown/street';\n"
            "import {DynamicRoomSet, DynamicOutdoorSet, DynamicCustomProps} from '../../engine/kits/dynamic/DynamicStorySet';\n"
            "import {shotAt, SHOT_META, type Stage} from './stage';\n"
            "export const AUDIO: {voice: string | null; bed: string | null} = {voice: null, bed: null};\n"
            "export const useSetData = () => useMats();\n"
            "type P = {d: Mats; f: number; st: Stage; cam: THREE.Vector3; vel: (THREE.Vector3 | null)[]; tod: Tod};\n"
            "export const SetBefore: React.FC<P> = ({d, f, st, tod}) => {\n"
            "  const s = shotAt(f), meta = SHOT_META[s.name] || {zone: 'downtown', roomKind: 'none', outdoorKind: 'none', customProps: []};\n"
            "  return (<>\n"
            "    {(meta.zone === 'downtown' || meta.zone === 'grocery') && <><Set m={d} f={f} /><Town tod={tod} /><StreetClock hours={st.clock} />{st.cars.map((c, i) => <Car key={i} c={c} />)}{st.carts.map((ct, i) => <Cart key={i} c={ct} />)}</>}\n"
            "    {meta.zone === 'room' && <DynamicRoomSet kind={meta.roomKind} f={f} />}\n"
            "    {meta.zone === 'outdoor' && <DynamicOutdoorSet kind={meta.outdoorKind} f={f} />}\n"
            "    {meta.customProps.length > 0 && <DynamicCustomProps items={meta.customProps} f={f} />}\n"
            "  </>);\n"
            "};\n"
            "export const SetAfter: React.FC<P> = () => null;\n",
            encoding="utf-8",
        )

        (vid_dir / "solids.ts").write_text(
            "import {townSolids} from '../../engine/kits/downtown/townData';\n"
            "type Box = [number, number, number, number, number, number, string];\n"
            "export const SOLIDS: Box[] = [...townSolids()];\n"
            "export const LOGIC_SOLIDS: Box[] = townSolids().filter((b) => b[2] < 1.0 && !b[6].startsWith('far car'));\n"
            "export const GATE_WAIVERS: {key: string; kind: string; why: string}[] = [\n"
            "  {key: 'auto', kind: 'OCCL', why: 'Dynamic story props and street elements.'}\n"
            "];\n",
            encoding="utf-8",
        )

        (vid_dir / "takes.ts").write_text(
            "import {K, type Take, type Kick, type Whip, type Flash, type Props} from '../../engine/camera/takes_api';\n"
            "import {SHOT_REAL as R} from './timeline';\n"
            f"export const PROPS: Props = {json.dumps(props_dict)};\n"
            "export const TAKES: Take[] = [\n" + "\n".join(takes_items) + "\n];\n"
            f"export const KICKS: Kick[] = {json.dumps(kicks_list)};\n"
            f"export const WHIPS: Whip[] = {json.dumps(whips_list)};\n"
            f"export const FLASHES: Flash[] = {json.dumps(flashes_list)};\n",
            encoding="utf-8",
        )

        avg_mood = round(sum(night_scores) / max(1, len(night_scores)), 2)
        rx, _, rz = first_room_origin
        (vid_dir / "look.ts").write_text(
            "import type {Tod} from '../../engine/look/look';\n"
            f"export const TOD: [number, Tod][] = {json.dumps(tod_entries or [[0, 'day']])};\n"
            f"export const INTERIOR = {{shots: {json.dumps(interior_shots)}, centre: [{rx}, {rz}] as [number, number], pool: [{rx}, 0, {rz}] as [number, number, number], lamp: [{rx}, 3.6, {rz}] as [number, number, number], lampPt: [{rx}, 3.3, {rz}] as [number, number, number], cool: [{rx - 2.2}, 2.4, {rz - 2.6}] as [number, number, number], warm: [{rx}, 3.4, {rz + 0.8}] as [number, number, number]}};\n"
            f"export const MOOD = (_f: number) => {avg_mood};\n",
            encoding="utf-8",
        )
        return vid_dir

    def run_gates_and_auto_heal(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        *,
        language: str = "en",
        job_name: str = "auto_job",
    ) -> dict[str, Any]:
        """Run Remotion TypeScript logic/framing gates and auto-widen any failing shot BEFORE render."""
        npx = _npx_bin()
        res = subprocess.run(
            [npx, "tsx", "--tsconfig", f"src/videos/{job_name}/tsconfig.json", "src/engine/check/gates.ts"],
            cwd=str(self.kit_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        out_txt = (res.stdout or "") + "\n" + (res.stderr or "")
        if res.returncode == 0:
            return {"passed": True, "repaired": [], "output": out_txt[-600:]}

        bad_shots: dict[str, str] = {}
        for line in out_txt.splitlines():
            if line.strip().startswith("FAIL"):
                parts = line.split()
                if len(parts) >= 3:
                    shot_k = parts[2].split(":")[0]
                    for ab in aligned_beats:
                        if ab.beat_id == shot_k or shot_k.startswith(ab.beat_id):
                            bad_shots[ab.beat_id] = "wide"
        if bad_shots:
            self.prepare_project(script, aligned_beats, language=language, job_name=job_name, fix_overrides=bad_shots)
            res2 = subprocess.run(
                [npx, "tsx", "--tsconfig", f"src/videos/{job_name}/tsconfig.json", "src/engine/check/gates.ts"],
                cwd=str(self.kit_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            out2 = (res2.stdout or "") + "\n" + (res2.stderr or "")
            return {"passed": res2.returncode == 0, "repaired": list(bad_shots.keys()), "output": out2[-600:]}
        return {"passed": False, "repaired": [], "output": out_txt[-600:]}

    def render_keyframes_preview(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        visuals_dir: Path,
        *,
        language: str = "en",
        job_name: str = "auto_job",
    ) -> dict[str, Any]:
        """Render 1 mid-beat Remotion still per beat for fast Vision Contact-Sheet inspection BEFORE full MP4 encode."""
        visuals_dir.mkdir(parents=True, exist_ok=True)
        self.prepare_project(script, aligned_beats, language=language, job_name=job_name)
        gate_info = self.run_gates_and_auto_heal(script, aligned_beats, language=language, job_name=job_name)
        exe = _playwright_browser_exe()
        npx = _npx_bin()
        env = dict(os.environ)
        env["VIDEO"] = job_name
        env["REMOTION_LOOK"] = "full"

        rendered: list[str] = []
        for ab in aligned_beats:
            mid_f = max(0, int(round((ab.start_sec + ab.duration_sec * 0.48) * 30)))
            out_jpg = visuals_dir / f"{ab.beat_id}_keyframe.jpg"
            res = subprocess.run(
                [
                    npx, "remotion", "still", "src/index.ts", "Video",
                    str(out_jpg.resolve()),
                    f"--frame={mid_f}",
                    "--image-format=jpeg",
                    f"--browser-executable={exe}",
                ],
                cwd=str(self.kit_dir),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and out_jpg.exists():
                rendered.append(ab.beat_id)
        return {"gates": gate_info, "rendered_keyframes": rendered}

    def render_video(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        out_mp4: Path,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
        language: str = "en",
        raw_only: bool = False,
        job_name: str = "auto_job",
    ) -> Path:
        """Render the full 30fps Remotion video (silent raw MP4 when raw_only=True so VideoComposer mixes BGM+SFX)."""
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        self.prepare_project(script, aligned_beats, language=language, job_name=job_name)
        self.run_gates_and_auto_heal(script, aligned_beats, language=language, job_name=job_name)

        exe = _playwright_browser_exe()
        npx = _npx_bin()
        raw_mp4 = out_mp4 if raw_only else out_mp4.with_name(f"{out_mp4.stem}_raw.mp4")
        env = dict(os.environ)
        env["VIDEO"] = job_name
        env["REMOTION_LOOK"] = "full"
        subprocess.run(
            [npx, "remotion", "render", "src/index.ts", "Video", str(raw_mp4.resolve()), f"--browser-executable={exe}"],
            cwd=str(self.kit_dir),
            env=env,
            check=True,
        )
        if raw_only:
            return raw_mp4

        ffmpeg_bin = str(self.settings.resolve_ffmpeg()) if self.settings else "ffmpeg"
        subprocess.run(
            [ffmpeg_bin, "-y", "-loglevel", "error", "-i", str(raw_mp4), "-i", str(narration_wav), "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_mp4)],
            check=True,
        )
        return out_mp4
