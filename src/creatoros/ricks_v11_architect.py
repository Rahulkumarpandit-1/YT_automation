"""Story-to-RicksClips V1.1 Scene & Performance Architect (threejs_film + look3d + poses + vector2d_characters)."""
from __future__ import annotations

import json
import re
from typing import Any

from creatoros.config import Settings
from creatoros.llm import LLMRouter
from creatoros.models import AlignedBeat, StoryboardBeat, VideoScript

_JS_FENCE_RE = re.compile(r"```(?:js|javascript|mjs)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

# Exact cast names available across ricksclips-v11-kit/templates/vector2d_characters/code/sheets/*.mjs
_CAST_BY_ROLE: list[tuple[tuple[str, ...], str, float]] = [
    (("king", "raja", "monarch"), "king", 1.82),
    (("queen", "rani"), "queen", 1.72),
    (("prince", "knight", "guard", "soldier", "warrior"), "knight", 1.80),
    (("pharaoh",), "pharaoh", 1.80),
    (("emperor", "ruler"), "emperor", 1.82),
    (("einstein",), "einstein", 1.74),
    (("tesla",), "tesla", 1.82),
    (("curie",), "curie", 1.70),
    (("scientist", "researcher", "prof", "chemist", "geologist", "physicist"), "scientist", 1.76),
    (("doctor", "surgeon", "medic"), "doctor", 1.78),
    (("nurse",), "nurse", 1.70),
    (("police", "cop", "inspector", "officer", "havaldar", "daroga"), "police", 1.78),
    (("sheriff",), "sheriff", 1.80),
    (("detective", "investigator"), "outlaw", 1.78),
    (("pilot", "aviator", "captain", "baron"), "aviator", 1.78),
    (("astronaut", "cosmonaut"), "astronaut", 1.78),
    (("engineer", "worker", "builder", "miner", "foreman", "contractor"), "construction", 1.78),
    (("mechanic",), "mechanic", 1.78),
    (("blacksmith", "woodcut", "lumber", "chopper"), "blacksmith", 1.82),
    (("farmer", "villager", "peasant", "gardener", "planter"), "farmer", 1.76),
    (("teacher", "librarian", "scholar", "historian", "archivist"), "scholar", 1.76),
    (("judge", "lawyer", "magistrate"), "judge", 1.80),
    (("boss", "manager", "ceo", "banker", "billionaire", "owner", "merchant"), "business", 1.78),
    (("chef", "cook"), "chef", 1.76),
    (("barista", "waiter", "clerk", "cashier", "shopkeeper", "vendor"), "dokandar", 1.74),
    (("coder", "developer", "programmer", "hacker", "intern"), "programmer", 1.74),
    (("kid", "child", "boy", "student", "teen"), "scout", 1.32),
    (("old", "elder", "grandpa", "baba", "chacha"), "chacha", 1.70),
    (("woman", "girl", "lady", "mom", "mother"), "soccermom", 1.70),
    (("wizard", "mage", "sorcerer"), "wizard", 1.80),
    (("robot", "ai", "android"), "robot", 1.78),
    (("alien",), "alien", 1.72),
    (("ghost", "spirit"), "ghost", 1.74),
    (("burglar", "thief", "robber", "chor"), "burglar", 1.76),
    (("swindler", "conman", "scammer"), "swindler", 1.76),
    (("bystander", "stranger", "crowd", "friend", "neighbor", "neighbour", "man", "guy"), "bepari", 1.76),
]

_BG_CROWD_ROTATION: list[tuple[str, float]] = [
    ("cast:farmer", 1.75),
    ("cast:chacha", 1.68),
    ("cast:dokandar", 1.72),
    ("cast:sheriff", 1.79),
    ("cast:chef", 1.74),
    ("cast:mechanic", 1.77),
    ("cast:knitgran", 1.66),
    ("cast:fishgramps", 1.70),
]

# Verified motion_styles move IDs in ricksclips-v11-kit/templates/motion_styles/library.mjs
_TRAINED_MOVES: dict[str, tuple[str, str]] = {
    "chop": ("m:hammer/A", "m:hammer/B"),
    "inspect": ("m:inspect/A+props", "m:inspect/B+props"),
    "clue": ("m:inspect/B+props", "m:react/idea"),
    "plant": ("kneel_work", "m:cheer/A"),
    "money": ("hold_out", "m:thumbs/B"),
    "phone": ("m:phone/A+props", "m:phone/B+props"),
    "write": ("write", "m:react/idea"),
    "panic": ("m:react/backaway", "m:react/hide"),
    "shock": ("m:react/backaway", "m:facepalm/A"),
    "laugh": ("m:laugh/C", "m:shrug/A"),
    "think": ("m:react/confused", "m:react/idea"),
    "idea": ("m:react/idea", "m:thumbs/B"),
    "secret": ("m:whisper/A", "m:peek/A"),
    "sneak": ("m:sneak/A", "m:sneak/B"),
    "celebrate": ("m:cheer/A", "m:react/dance"),
    "angry": ("m:react/stomp", "m:react/fury"),
    "push": ("m:push/A", "m:thumbs/B"),
    "wait": ("m:wait/B", "m:shrug/A"),
    "kneel": ("m:kneel/B", "m:react/idea"),
    "button": ("m:button/A", "m:button/B"),
}

_MEME_FACE_MAP: dict[str, str] = {
    "happy": "delight",
    "excited": "starstruck",
    "celebrate": "delight",
    "laughing": "hysterical",
    "smug": "k:smirk",
    "smirk": "k:smirk",
    "scheming": "evil",
    "proud": "proud",
    "confident": "k:smirk",
    "swag": "cool",
    "angry": "rage",
    "furious": "rage",
    "shock": "jawdrop",
    "shocked": "jawdrop",
    "wide_eyed": "omg",
    "stunned": "terrified",
    "surprised": "k:surprised",
    "confused": "confused",
    "panic": "scream",
    "worried": "terrified",
    "sweating": "strain",
    "nervous": "awkward",
    "scared": "terrified",
    "eerie": "sus",
    "sad": "k:sad",
    "embarrassed": "awkward",
    "tired": "tired",
    "wink": "flirty",
    "deadpan": "bruh",
    "curious": "k:open",
    "neutral": "k:standard",
}


def resolve_v11_puppet(name: str, role: str = "", shirt_style: str = "", hat: str = "", topic: str = "") -> tuple[str, float]:
    """Select an authentic cast puppet (`cast:<name>`) from `vector2d_characters` sheets using exact word-boundary matching."""
    def _has_kw(hay: str, kw: str) -> bool:
        return bool(re.search(rf"\b{re.escape(kw)}\b", hay))

    blob = f"{name} {role} {shirt_style} {hat}".lower()
    for keys, cast_name, height in _CAST_BY_ROLE:
        if any(_has_kw(blob, k) for k in keys):
            return f"cast:{cast_name}", height
    if _has_kw(blob, "hero") or _has_kw(blob, "protagonist") or _has_kw(blob, "narrator") or _has_kw(blob, "main"):
        return "cast:khoddeder2", 1.76
    tlow = (topic or "").lower()
    for keys, cast_name, height in _CAST_BY_ROLE:
        if any(_has_kw(tlow, k) for k in keys):
            return f"cast:{cast_name}", height
    return "cast:bepari", 1.76


def map_v11_face(mood: str) -> str:
    m = (mood or "").strip().lower()
    return _MEME_FACE_MAP.get(m, "k:standard")


def map_v11_pose_and_prop(action: str, narration: str = "", objects: list[str] | None = None) -> tuple[str, str | None, str | None, str]:
    """Map story action + context -> (primary_pose, follow_pose, prop_name, hand)."""
    a = (action or "").strip().lower()
    txt = f"{a} {narration} {' '.join(objects or [])}".lower()

    prop: str | None = None
    if any(k in txt for k in ("coin", "cash", "money", "rupee", "inr", "dollar", "paise", "paid", "bounty", "note")):
        prop = "coin"
    elif any(k in txt for k in ("letter", "blueprint", "paper", "map", "contract", "bill")):
        prop = "letter"
    elif any(k in txt for k in ("book", "diary", "ledger", "khata", "kitab", "journal")):
        prop = "khata"
    elif any(k in txt for k in ("notebook", "pen", "write")):
        prop = "notebook"
    elif any(k in txt for k in ("phone", "call", "text", "camera", "record")):
        prop = "phone"
    elif any(k in txt for k in ("watch", "clock", "timer", "countdown")):
        prop = "watch"
    elif any(k in txt for k in ("tea", "chai", "coffee", "cup", "mug")):
        prop = "tea"
    elif any(k in txt for k in ("bottle", "oil", "potion", "chemical", "acid", "serum")):
        prop = "bottle"
    elif any(k in txt for k in ("key", "lock", "unlock")):
        prop = "key"
    elif any(k in txt for k in ("sword", "knight", "blade", "duel")):
        prop = "sword"
    elif any(k in txt for k in ("box", "chest", "package", "crate", "briefcase")):
        prop = "box"

    hand = "R" if prop else None

    if a in ("chop", "cut", "axe", "hack") or any(k in txt for k in ("chop", "axe", "katwaya", "cut down")):
        return "kneel_hammer", "kneel_hammer_hit", None, "R"
    if a in ("dig", "plant", "shovel", "bury") or any(k in txt for k in ("plant", "sapling", "paudha", "dig", "roots", "seed")):
        return "kneel_work", "hold_up", None, "R"
    if a in ("operate", "switch", "lever", "machine") or any(k in txt for k in ("lever", "button", "valve", "rig", "drill")):
        return "reach_up", "heave", None, "R"
    if a in ("inspect", "examine", "search", "zoom"):
        return "bend_down", "finger_up", prop, hand
    if a in ("read", "write"):
        return "write", "hold_up", prop or "notebook", "R"
    if a in ("phone", "call", "text"):
        return "hold_watch", "point_out", "phone", "R"
    if a in ("celebrate", "dance", "cheer", "eureka", "discover", "idea"):
        return "cheer", "clap", None, None
    if a in ("recoil", "panic", "shock", "jump", "scared"):
        return "flinch", "hand_mouth", None, None
    if a in ("pull", "drag", "push"):
        return "heave", "push", None, None
    if a in ("shrug", "confused", "doubt", "facepalm"):
        return "shrug", "hand_mouth", None, None
    if a in ("point", "show", "present"):
        return ("hold_out" if prop else "point_out"), "finger_up", prop, hand
    if a in ("talk", "whisper", "lean_in"):
        return "lean_in", "point_out", prop, hand
    if a in ("walk", "run", "sneak", "chase"):
        return "cool", "point_out", prop, hand
    if prop in ("coin", "letter", "key", "tea", "bottle", "box"):
        return "hold_out", "hold_up", prop, "R"
    return "hands_hips", "point_out", prop, hand


def classify_v11_place(sb: StoryboardBeat | None, topic: str) -> dict[str, str]:
    """Resolve beat setting/narration -> cohesive V1.1 PBR environment kind, sky/light preset, and palette."""
    setting = (sb.setting if sb else "city_avenue").strip().lower()
    objs = " ".join(sb.story_objects or []) if sb else ""
    beat_txt = f"{setting} {sb.narration if sb else ''} {objs}".lower()
    txt = f"{beat_txt} {topic}".lower()
    pal = (sb.scene_palette if sb else "warm_day").lower()
    weather = str(getattr(sb, "weather", "clear") or "clear").lower() if sb else "clear"

    # Decide time-of-day & storm strictly from THIS beat's weather/palette/narration (not global topic!)
    storm_words = ("storm", "toofan", "thunder", "lightning", "rain", "barish", "dark sky", "aasman kala", "bijli")
    is_storm = weather in ("rain", "storm") or any(w in beat_txt for w in storm_words)
    is_night = pal == "noir_night" or any(w in beat_txt for w in ("night", "raat", "midnight", "3 am", "3:14"))
    if is_storm:
        light = "night" if is_night else "golden"
        sky_kind = "night-storm" if light == "night" else "dusk-storm"
    elif is_night:
        light, sky_kind = "night", "night-storm"
    elif pal in ("sunset_gold", "tension_red"):
        light, sky_kind = "golden", "dusk-storm"
    else:
        light, sky_kind = "day", "clear-day"

    # Match rich place archetypes (police/indoor precincts checked BEFORE train 'station'!)
    if setting in ("earth_crust", "underground", "volcano", "borehole") or any(k in txt for k in ("borehole", "magma", "crust", "drill")):
        return {"kind": "earth_crust", "light": "golden", "sky_kind": "dusk-storm"}
    if setting == "desert_pipeline" or any(k in txt for k in ("desert", "pipeline", "sand", "canyon")):
        return {"kind": "desert", "light": "golden", "sky_kind": "dusk-storm"}
    if setting in ("forest_woods", "forest", "woods", "garden", "park") or any(k in txt for k in ("tree", "ped", "pedh", "sapling", "paudha", "forest", "woodcut", "lumber")):
        return {"kind": "forest", "light": light, "sky_kind": sky_kind}
    if setting == "airfield_sky" or any(k in txt for k in ("biplane", "triplane", "airfield", "hangar", "runway", "cockpit")):
        return {"kind": "airfield", "light": light, "sky_kind": sky_kind}
    if setting in ("ocean_ship",) or any(k in txt for k in ("ocean", "ship", "sea", "wave")):
        return {"kind": "ocean", "light": light, "sky_kind": sky_kind}
    if setting == "police_station_office" or any(k in txt for k in ("police", "thief", "arrest", "cctv", "thana", "chor", "jail", "lockup", "precinct", "handcuff")):
        return {"kind": "police", "light": "interior", "sky_kind": "clear-day"}
    if setting == "snowy_rails" or any(k in txt for k in ("train", "rail", "railway", "snow", "platform", "train station")):
        return {"kind": "station", "light": light, "sky_kind": sky_kind}
    if setting == "library_hall" or any(k in txt for k in ("library", "librarian", "bookshelf", "archive")):
        return {"kind": "library", "light": "interior", "sky_kind": "clear-day"}
    if setting == "science_lab" or any(k in txt for k in ("lab", "microscope", "test tube", "reactor")):
        return {"kind": "lab", "light": "interior", "sky_kind": "clear-day"}
    if setting in ("office_desk", "courtroom", "bank_vault"):
        return {"kind": "office", "light": "interior", "sky_kind": "clear-day"}
    if setting in ("apartment_room",):
        return {"kind": "room", "light": "interior", "sky_kind": "clear-day"}
    if setting in ("outback_plains", "village_square") or any(k in txt for k in ("village", "gaon", "bazaar", "market", "plaza")):
        return {"kind": "village", "light": light, "sky_kind": sky_kind}
    if setting == "grocery_aisle" or any(k in txt for k in ("grocery", "store", "shop", "market", "stall")):
        return {"kind": "shop", "light": "interior", "sky_kind": "clear-day"}
    return {"kind": "street", "light": light, "sky_kind": sky_kind}


def _is_direct_character_speech(sb: StoryboardBeat | None, nar: str) -> bool:
    """Only move mouth on actual character dialogue/quotes, never on third-person narrator voiceover."""
    if not sb:
        return False
    if str(getattr(sb, "speak_mode", "") or "").lower() == "dialogue":
        return True
    txt = (nar or "").strip()
    return ('"' in txt) or ("'" in txt and any(w in txt.lower() for w in ("kaha", "pucha", "bola", "said", "asked")))


def _plan_beat_choreography(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    beat_place_key: dict[str, str],
    places: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generate a RicksClips PICTURE_PLAN per beat: focus mode, close-ups, trained m: moves & prop interaction targets."""
    plan: list[dict[str, Any]] = []
    beat_map = {b.beat_id: b for b in script.beats}
    object_inserts_used = 0
    total_beats = max(1, len(aligned_beats))

    for idx, ab in enumerate(aligned_beats):
        sb = beat_map.get(ab.beat_id)
        nar = (sb.narration if sb else (ab.subtitle_text or "")).strip()
        objs = " ".join(sb.story_objects or []) if sb else ""
        act_str = str(getattr(sb, "action", "") or "").lower()
        mood_str = str(getattr(sb, "mood", "") or "").lower()
        txt = f"{nar} {objs} {act_str}".lower()
        pkey = beat_place_key[ab.beat_id]
        kind = places.get(pkey, {}).get("set", "").split("_")[0]

        is_chop = any(k in txt for k in ("chop", "axe", "kaat", "katwaya", "fell", "ped kaat"))
        is_plant = any(k in txt for k in ("sapling", "paudha", "plant", "lagaya", "sprout", "silver plant", "chandi ka"))
        is_rot = any(k in txt for k in ("rot", "rotten", "hollow", "sad chuka", "sada", "khokhla", "insect", "inside", "andar se", "evidence", "clue", "proof", "blueprint", "footprint"))
        is_cctv = any(k in txt for k in ("cctv", "camera", "footage", "monitor", "video", "screen", "recording"))
        is_money = any(k in txt for k in ("paisa", "paise", "rupaye", "hazaar", "paid", "stranger", "ajnabee", "coin", "cash", "money", "bribe"))
        is_storm = any(k in txt for k in ("storm", "toofan", "khatra", "danger", "thunder", "lightning", "bijli", "wind", "hawa"))
        is_mock = any(k in txt for k in ("mazaak", "paagal", "pagal", "kharab", "dimag", "laugh", "mock", "kyu", "kyun", "bhai"))
        is_dialogue = _is_direct_character_speech(sb, nar)

        focus = "character_action"
        shot_mode = "W"
        target_anchor = "center"
        hero_pos = [0.0, 0.25, 0.0]
        partner_pos = [0.44, 0.34, 0.0]
        pose0, pose1, prop_kind, hand = map_v11_pose_and_prop(act_str or "present", nar, list(sb.story_objects or []) if sb else [])

        if idx == 0:
            # Frame 0 RULE: open on hero + bystander in wide hook doing the strange setup act
            focus = "hook_pay_crowd" if is_money else ("hook_action" if is_chop or is_cctv else "hook_setup")
            shot_mode = "W"
            hero_pos = [-0.40, 0.28, 0.0]
            partner_pos = [0.44, 0.34, 0.0]
            if is_money:
                pose0, pose1, prop_kind, hand = "hold_out", "hold_up", "coin", "R"
            elif is_cctv:
                pose0, pose1, prop_kind, hand = "m:inspect/A+props", "m:react/idea", None, None
        elif is_rot or is_cctv or (act_str in ("inspect", "examine", "search") and object_inserts_used < 2):
            focus = "cctv_evidence" if is_cctv else "rotten_proof"
            target_anchor = "cctv_screen" if is_cctv else "rotten_core"
            # Keep O framing <= 15% of total video (max 1-2 tight close-up beats of <= 1.3s + medium approach)
            shot_mode = "O" if (object_inserts_used < 2 and idx not in (0, total_beats - 1)) else "M"
            if shot_mode == "O":
                object_inserts_used += 1
            hero_pos = [-0.45, 0.42, 0.0] if not is_cctv else [-0.42, 0.45, 0.0]
            pose0, pose1 = _TRAINED_MOVES["clue"] if not is_cctv else _TRAINED_MOVES["inspect"]
            prop_kind, hand = None, None
        elif is_chop:
            focus = "chop_oak"
            target_anchor = "hero_stump"
            shot_mode = "W"
            hero_pos = [0.16, 0.72, 0.0]
            pose0, pose1 = "kneel_hammer", "kneel_hammer_hit"
            prop_kind, hand = None, None
        elif is_plant:
            focus = "plant_sapling"
            target_anchor = "sapling"
            shot_mode = "W" if idx % 2 == 0 else "M"
            hero_pos = [-0.34, 0.56, 0.0]
            pose0, pose1 = _TRAINED_MOVES["plant"]
            prop_kind, hand = None, None
            if object_inserts_used < 2 and ab.duration_sec >= 2.0 and idx < total_beats - 1:
                shot_mode = "O_mid"
                object_inserts_used += 1
        elif is_storm:
            focus = "storm_danger"
            target_anchor = "hero_stump" if "tree" in objs.lower() or kind == "forest" else "prop_focus"
            shot_mode = "W"
            hero_pos = [-0.28, 0.32, 0.0]
            pose0, pose1 = _TRAINED_MOVES["panic"]
            prop_kind, hand = None, None
        elif is_mock or mood_str in ("shocked", "confused", "laughing", "smug"):
            focus = "crowd_reaction"
            shot_mode = "M" if idx % 2 == 1 else "W"
            hero_pos = [-0.40, 0.26, 0.0]
            partner_pos = [0.44, 0.34, 0.0]
            pose0, pose1 = _TRAINED_MOVES["laugh"] if is_mock and not is_dialogue else _TRAINED_MOVES["idea"]
            prop_kind, hand = None, None
        elif idx == total_beats - 1:
            focus = "payoff_resolve"
            shot_mode = "W"
            hero_pos = [0.0, 0.28, 0.0]
            pose0, pose1 = ("m:thumbs/B", "m:cheer/A") if mood_str in ("happy", "excited", "proud") else ("m:react/idea", "m:thumbs/B")
            prop_kind, hand = None, None
        else:
            # Map remaining beats dynamically from Beat Action -> trained comedy move
            for key, pair in _TRAINED_MOVES.items():
                if key in act_str or key in mood_str:
                    pose0, pose1 = pair
                    prop_kind, hand = None, None
                    break

        plan.append({
            "beat_id": ab.beat_id,
            "start_sec": round(ab.start_sec, 3),
            "end_sec": round(ab.end_sec, 3),
            "focus": focus,
            "shot_mode": shot_mode,
            "target_anchor": target_anchor,
            "hero_pos": hero_pos,
            "partner_pos": partner_pos,
            "pose0": pose0,
            "pose1": pose1,
            "prop": prop_kind,
            "hand": hand,
            "is_direct_speech": is_dialogue,
            "narration": nar,
            "objects": list(sb.story_objects or []) if sb else [],
        })
    return plan


def build_deterministic_set_js(
    place_key: str,
    place_spec: dict[str, str],
    script: VideoScript,
    beat_hints: list[StoryboardBeat],
    beat_timings: list[dict[str, Any]] | None = None,
) -> str:
    """Build a dense, multi-part, textured `look3d.mjs` Three.js set module with beat-synced object animation."""
    kind = place_spec.get("kind") or (place_key.rsplit("_", 1)[0] if "_" in place_key else "forest")
    sky_kind = place_spec.get("sky_kind", "clear-day")
    blob = " ".join([script.topic] + [b.narration for b in beat_hints] + [" ".join(b.story_objects or []) for b in beat_hints]).lower()
    has_cut_tree = any(w in blob for w in ("tree", "ped", "pedh", "chop", "axe", "katwaya", "stump"))
    has_sapling = any(w in blob for w in ("sapling", "paudha", "plant", "silver", "chandi", "jadein", "roots"))
    has_lightning = (
        sky_kind in ("night-storm", "dusk-storm")
        or any(w in blob for w in ("storm", "toofan", "lightning", "thunder", "bijli", "spark"))
    )
    has_lever = any(w in blob for w in ("lever", "switch", "valve", "machine", "meter", "control", "drill"))
    has_cart = any(w in blob for w in ("cart", "trolley", "wagon", "barrel", "crate"))
    has_police = kind == "police" or any(w in blob for w in ("police", "thief", "cctv", "arrest", "thana", "chor", "jail", "footage"))

    # Derive exact story-synced transition windows from beat_timings
    timings = beat_timings or []
    chop_t0, chop_t1 = 4.5, 6.8
    plant_t0, plant_t1 = 7.5, 9.8
    rot_t0 = 12.0
    storm_t0 = 18.0
    cctv_t0 = 3.0
    for bt in timings:
        btxt = f"{bt.get('narration', '')} {' '.join(bt.get('objects') or [])} {bt.get('focus', '')}".lower()
        s0, s1 = float(bt.get("start_sec", 0.0)), float(bt.get("end_sec", 2.0))
        if any(w in btxt for w in ("chop", "axe", "kaat", "katwaya", "chop_oak")):
            chop_t0, chop_t1 = s0, max(s0 + 1.4, s1)
        elif any(w in btxt for w in ("sapling", "paudha", "plant", "lagaya", "plant_sapling")):
            plant_t0, plant_t1 = s0, max(s0 + 1.5, s1)
        elif any(w in btxt for w in ("rot", "sad", "hollow", "rotten_proof")):
            rot_t0 = s0
        elif any(w in btxt for w in ("storm", "toofan", "khatra", "storm_danger")):
            storm_t0 = s0
        elif any(w in btxt for w in ("cctv", "footage", "cctv_evidence")):
            cctv_t0 = s0
    bolt_frame = max(30, int(round(storm_t0 * 30.0)) + 12)

    return f"""// Auto-generated RicksClips V1.1 PBR Three.js Set ({place_key} / {kind})
export function build(THREE, scene, film, ctx) {{
  const {{ B2T, toon, pbr, relief, sky, trees, fx }} = ctx;
  const n = {{}};
  const add = (m, name, role, o = {{}}) => {{
    n[name] = (n[name] || 0) + 1;
    m.name = n[name] > 1 ? `${{name}}_${{String(n[name]).padStart(2, '0')}}` : name;
    m.userData.role = role;
    m.castShadow = o.cast ?? true;
    m.receiveShadow = true;
    (o.parent || scene).add(m);
    return m;
  }};
  const box = (name, role, w, d, h, at, mat, o = {{}}) => {{
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.copy(B2T([at[0], at[1], (at[2] || 0) + h / 2]));
    if (o.rot) m.rotation.y = o.rot;
    return add(m, name, role, o);
  }};
  const cyl = (name, role, r, h, at, mat, o = {{}}) => {{
    const m = new THREE.Mesh(new THREE.CylinderGeometry(o.r2 ?? r, r, h, o.seg ?? 20), mat);
    m.position.copy(B2T([at[0], at[1], (at[2] || 0) + h / 2]));
    if (o.rx) m.rotation.x = o.rx;
    if (o.rz) m.rotation.z = o.rz;
    return add(m, name, role, o);
  }};
  const sph = (name, role, r, at, mat, o = {{}}) => {{
    const m = new THREE.Mesh(new THREE.SphereGeometry(r, 14, 10), mat);
    m.position.copy(B2T(at));
    if (o.scale) m.scale.set(...o.scale);
    return add(m, name, role, o);
  }};

  const iron = pbr.metal('iron');
  const steel = pbr.metal('steel');
  const bronze = pbr.metal('bronze');
  const gold = pbr.metal('gold');
  const wet = pbr.metal('wet');
  const wood = relief('wood', '#7a5638', {{ scale: 1.5 }});
  const woodDark = relief('wood', '#4a3525', {{ scale: 1.4, seed: 2 }});
  const cobble = relief('cobble', '#8c8378', {{ scale: 1.3 }});
  const stone = relief('stone', '#aba090', {{ scale: 2.0, seed: 3 }});
  const brick = relief('brick', '#9c5b43', {{ scale: 1.4 }});
  const grass = relief('grass', '#587442', {{ scale: 2.6 }});
  const mud = relief('mud', '#755c44', {{ scale: 2.4 }});
  const plaster = relief('plaster', '#dfd4bc', {{ scale: 2.2 }});
  const bark = relief('bark', '#5c412d', {{ scale: 1.0 }});
  const tile = relief('tile', '#8b4533', {{ scale: 1.6 }});

  const kind = {json.dumps(kind)};
  const indoor = ['room', 'library', 'lab', 'office', 'shop', 'police'].includes(kind);

  // 1. Multi-layered PBR Ground & Depth Borders
  if (indoor) {{
    box('floor_planks', 'wood', 14, 14, 0.2, [0, 3.0, -0.2], (kind === 'lab' || kind === 'police') ? stone : wood, {{ cast: false }});
    box('ceiling_slab', 'plaster', 14, 14, 0.2, [0, 3.0, 4.7], plaster, {{ cast: false }});
    for (const [fx, fy] of [[-1.6, 2.4], [1.6, 2.4]]) {{
      const fixt = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.08, 0.35), new THREE.MeshBasicMaterial({{ color: '#fff8e2' }}));
      fixt.position.copy(B2T([fx, fy, 4.56]));
      add(fixt, 'ceiling_light', 'lamp', {{ cast: false }});
    }}
    box('wall_back', 'plaster', 14, 0.35, 4.8, [0, 7.2, 0], kind === 'library' ? woodDark : (kind === 'police' ? relief('plaster', '#ccd4dd', {{ scale: 2.0 }}) : plaster), {{ cast: false }});
    box('wall_left', 'plaster', 0.35, 14, 4.8, [-5.6, 2.0, 0], kind === 'library' ? woodDark : plaster, {{ cast: false }});
    box('wall_right', 'plaster', 0.35, 14, 4.8, [5.6, 2.0, 0], kind === 'library' ? woodDark : plaster, {{ cast: false }});
    box('wainscot_back', 'wood', 13.6, 0.12, 1.05, [0, 6.95, 0], kind === 'police' ? iron : woodDark, {{ cast: false }});
    box('rug_center', 'cloth', 3.6, 2.8, 0.02, [0, 0.6, 0], toon(kind === 'police' ? '#273a54' : (kind === 'lab' ? '#3a546a' : '#82342c')), {{ cast: false }});
    box('win_frame', 'wood', 2.2, 0.18, 1.85, [-2.6, 6.98, 1.5], woodDark);
    const pane = new THREE.Mesh(new THREE.PlaneGeometry(1.85, 1.5), new THREE.MeshBasicMaterial({{ color: '#cce4f6' }}));
    pane.position.copy(B2T([-2.6, 6.9, 2.4]));
    add(pane, 'window_glass', 'lamp', {{ cast: false }});
    box('win_mullion_v', 'wood', 0.08, 0.2, 1.55, [-2.6, 6.9, 1.6], woodDark);
    box('win_mullion_h', 'wood', 1.9, 0.2, 0.08, [-2.6, 6.9, 2.38], woodDark);
    // Warm overhead precinct light panel so interior faces and props stay crisp & bright
    const ceilFill = new THREE.PointLight('#fff6e5', 3.2, 18, 1.2);
    ceilFill.position.copy(B2T([0.0, 1.2, 3.6]));
    scene.add(ceilFill);
    const deskFill = new THREE.PointLight('#d8f0ff', 1.8, 10, 1.4);
    deskFill.position.copy(B2T([0.65, 1.8, 2.2]));
    scene.add(deskFill);
  }} else if (kind === 'desert') {{
    box('desert_sand', 'ground', 90, 90, 0.2, [0, 22, -0.2], mud, {{ cast: false }});
    box('desert_road', 'stone', 2.4, 24, 0.03, [0, 4, 0], cobble, {{ cast: false }});
    for (let i = -3; i <= 3; i++) sph('dune', 'ground', 4.5 + Math.abs(i), [i * 6.5, 22 + Math.abs(i) * 3, -1.5], mud, {{ scale: [1.6, 0.45, 1.1] }});
  }} else if (kind === 'earth_crust') {{
    box('rock_floor', 'stone', 32, 32, 0.2, [0, 6, -0.2], stone, {{ cast: false }});
    box('strata_lower', 'brick', 26, 2.0, 2.2, [0, 12.5, 0], brick);
    box('strata_upper', 'mud', 26, 2.1, 2.0, [0, 12.6, 2.2], mud);
    box('strata_top', 'ground', 26, 2.2, 0.6, [0, 12.6, 4.2], grass);
    cyl('bore_ring', 'metal', 1.05, 0.22, [-2.4, 4.8, 0], iron, {{ seg: 24 }});
    box('rig_leg_L', 'metal', 0.16, 0.16, 4.2, [-3.1, 4.8, 0], steel);
    box('rig_leg_R', 'metal', 0.16, 0.16, 4.2, [-1.7, 4.8, 0], steel);
    box('rig_cross', 'metal', 1.8, 0.3, 0.3, [-2.4, 4.8, 3.9], gold);
  }} else {{
    box('meadow_ground', 'ground', 110, 110, 0.2, [0, 26, -0.2], grass, {{ cast: false }});
    box('cobble_path', 'stone', 2.5, 32, 0.03, [0, 6.0, 0], cobble, {{ cast: false }});
    box('flagstone_apron', 'stone', 4.4, 4.2, 0.025, [0, 0.8, 0], stone, {{ cast: false }});
    box('curb_L', 'stone', 0.22, 26, 0.12, [-1.35, 6.0, 0], stone);
    box('curb_R', 'stone', 0.22, 26, 0.12, [1.35, 6.0, 0], stone);
    box('garden_wall_back', 'brick', 26, 0.45, 0.95, [0, 10.2, 0], brick);
    box('wall_coping', 'stone', 26.2, 0.56, 0.14, [0, 10.2, 0.95], stone);
  }}

  // 2. Detailed 6-10 Part Buildings / Interior Landmarks
  const dynamicObjs = {{}};
  if (!indoor && ['village', 'street', 'forest', 'station', 'airfield'].includes(kind)) {{
    const houses = kind === 'forest'
      ? [[-4.8, 7.6, -0.22], [5.2, 8.8, 0.25]]
      : [[-4.4, 7.2, -0.18], [4.6, 7.4, 0.18], [-7.5, 12.5, 0.08], [7.8, 13.0, -0.08]];
    for (const [hx, hy, rot] of houses) {{
      const g = new THREE.Group();
      g.position.copy(B2T([hx, hy, 0]));
      g.rotation.y = rot;
      scene.add(g);
      box('cottage_body', 'plaster', 3.4, 2.8, 2.9, [0, 0, 0], plaster, {{ parent: g }});
      box('cottage_base', 'brick', 3.52, 2.92, 0.55, [0, 0, 0], brick, {{ parent: g }});
      box('timber_beam_mid', 'wood', 3.55, 2.95, 0.14, [0, 0, 1.55], woodDark, {{ parent: g }});
      box('timber_beam_top', 'wood', 3.55, 2.95, 0.16, [0, 0, 2.85], woodDark, {{ parent: g }});
      box('cottage_door', 'wood', 0.78, 0.14, 1.65, [0.65, -1.42, 0.02], woodDark, {{ parent: g }});
      box('door_handle', 'metal', 0.08, 0.1, 0.08, [0.4, -1.48, 0.88], gold, {{ parent: g }});
      box('cottage_win_trim', 'wood', 0.95, 0.12, 0.95, [-0.65, -1.42, 1.15], woodDark, {{ parent: g }});
      const glow = new THREE.Mesh(new THREE.PlaneGeometry(0.76, 0.76), new THREE.MeshBasicMaterial({{ color: '#ffe599' }}));
      glow.position.copy(B2T([-0.65, -1.49, 1.55]));
      glow.rotation.y = Math.PI;
      add(glow, 'cottage_win_glass', 'lamp', {{ parent: g, cast: false }});
      const roof = new THREE.Mesh(new THREE.ConeGeometry(2.75, 1.55, 4), tile);
      roof.position.copy(B2T([0, 0, 3.65]));
      roof.rotation.y = Math.PI / 4;
      add(roof, 'cottage_roof', 'roof', {{ parent: g }});
      box('chimney', 'brick', 0.45, 0.45, 1.25, [-0.95, 0.4, 3.4], brick, {{ parent: g }});
    }}
    for (const [lx, ly] of [[-2.0, 2.8], [2.1, 4.6], [-2.2, 8.2]]) {{
      cyl('lamp_base', 'metal', 0.16, 0.35, [lx, ly, 0], iron);
      cyl('lamp_post', 'metal', 0.055, 2.4, [lx, ly, 0.3], iron);
      box('lamp_cap', 'metal', 0.34, 0.34, 0.12, [lx, ly, 2.88], iron);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.14, 14, 10), new THREE.MeshBasicMaterial({{ color: '#ffea9c' }}));
      bulb.position.copy(B2T([lx, ly, 2.75]));
      add(bulb, 'lamp_globe', 'lamp', {{ cast: false }});
    }}
  }} else if ({'true' if has_police else 'false'}) {{
    // Precinct station: sergeant desk + animated CCTV monitor + holding cell bars + evidence board
    box('police_desk', 'wood', 2.4, 0.9, 0.85, [0.45, 2.6, 0], woodDark);
    box('desk_top', 'wood', 2.48, 0.98, 0.06, [0.45, 2.6, 0.84], wood);
    // Animated CCTV monitor console on desk at [0.85, 2.55, 0.9] facing camera (-Y)
    box('cctv_housing', 'metal', 1.25, 0.30, 0.86, [0.85, 2.58, 0.90], iron);
    box('cctv_bezel', 'metal', 1.12, 0.06, 0.74, [0.85, 2.41, 0.96], steel);
    const scr = new THREE.Mesh(new THREE.PlaneGeometry(1.02, 0.66), new THREE.MeshBasicMaterial({{ color: '#14495e', side: THREE.DoubleSide }}));
    scr.position.copy(B2T([0.85, 2.36, 1.33]));
    add(scr, 'cctv_screen_bg', 'lamp', {{ cast: false }});
    // Crisp suspect figure silhouette & loot sack inside CCTV monitor screen
    const figHead = new THREE.Mesh(new THREE.CircleGeometry(0.11, 16), new THREE.MeshBasicMaterial({{ color: '#dff9ff', side: THREE.DoubleSide }}));
    figHead.position.copy(B2T([0.78, 2.35, 1.44]));
    add(figHead, 'cctv_fig_head', 'lamp', {{ cast: false }});
    const figBody = new THREE.Mesh(new THREE.PlaneGeometry(0.24, 0.26), new THREE.MeshBasicMaterial({{ color: '#a5f3fc', side: THREE.DoubleSide }}));
    figBody.position.copy(B2T([0.78, 2.35, 1.22]));
    add(figBody, 'cctv_fig_body', 'lamp', {{ cast: false }});
    const lootSack = new THREE.Mesh(new THREE.CircleGeometry(0.10, 14), new THREE.MeshBasicMaterial({{ color: '#fde68a', side: THREE.DoubleSide }}));
    lootSack.position.copy(B2T([0.96, 2.35, 1.26]));
    add(lootSack, 'cctv_sack', 'lamp', {{ cast: false }});
    const scanBand = new THREE.Mesh(new THREE.PlaneGeometry(0.98, 0.09), new THREE.MeshBasicMaterial({{ color: '#67e8f9', transparent: true, opacity: 0.75, side: THREE.DoubleSide }}));
    scanBand.position.copy(B2T([0.85, 2.34, 1.33]));
    add(scanBand, 'cctv_scan', 'lamp', {{ cast: false }});
    const recDot = new THREE.Mesh(new THREE.SphereGeometry(0.045, 10, 8), new THREE.MeshBasicMaterial({{ color: '#ff3b3b' }}));
    recDot.position.copy(B2T([0.46, 2.34, 1.56]));
    add(recDot, 'cctv_rec', 'lamp', {{ cast: false }});
    // Cell bars on right wall + case evidence board behind desk
    for (let bi = 0; bi < 6; bi++) {{
      cyl('cell_bar', 'metal', 0.04, 3.1, [2.4 + bi * 0.38, 5.4, 0], steel);
    }}
    box('cell_rail', 'metal', 2.4, 0.1, 0.1, [3.35, 5.4, 2.95], iron);
    box('evidence_board', 'wood', 2.4, 0.12, 1.4, [-1.5, 6.85, 1.45], wood);
    box('board_paper_1', 'plaster', 0.65, 0.04, 0.8, [-1.9, 6.76, 1.65], plaster);
    box('board_paper_2', 'plaster', 0.55, 0.04, 0.5, [-1.1, 6.76, 1.85], plaster);
    dynamicObjs.cctvScan = scanBand;
    dynamicObjs.cctvRec = recDot;
  }} else if (kind === 'library' || kind === 'office' || kind === 'lab') {{
    for (const bx of [-3.4, -0.2, 3.0]) {{
      box('shelf_frame', 'wood', 2.4, 0.55, 3.2, [bx, 6.5, 0], woodDark);
      for (const sz of [0.6, 1.3, 2.0, 2.7]) {{
        box('shelf_plank', 'wood', 2.2, 0.58, 0.08, [bx, 6.45, sz], wood);
        for (let k = 0; k < 5; k++) {{
          box('prop_row', 'cloth', 0.24, 0.36, 0.42 + (k % 3) * 0.08, [bx - 0.82 + k * 0.4, 6.4, sz + 0.08],
            k % 2 === 0 ? toon(['#8f2d2d', '#28527a', '#3a6b48', '#a37b2c'][k % 4]) : relief('plaster', '#d8cdb4'));
        }}
      }}
    }}
    box('hero_desk', 'wood', 2.2, 0.95, 0.82, [0, 3.1, 0], wood);
    box('desk_inlay', 'metal', 1.9, 0.75, 0.04, [0, 3.1, 0.82], stone);
    cyl('desk_lamp_base', 'metal', 0.14, 0.08, [0.75, 3.05, 0.84], bronze);
    cyl('desk_lamp_stem', 'metal', 0.03, 0.42, [0.75, 3.05, 0.92], bronze);
    const shade = new THREE.Mesh(new THREE.ConeGeometry(0.22, 0.18, 16), toon('#266941'));
    shade.position.copy(B2T([0.75, 3.05, 1.36]));
    add(shade, 'desk_lamp_shade', 'wood');
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.07, 10, 8), new THREE.MeshBasicMaterial({{ color: '#ffea9c' }}));
    bulb.position.copy(B2T([0.75, 3.05, 1.28]));
    add(bulb, 'lamp_globe', 'lamp', {{ cast: false }});
  }}

  // 3. Story-Specific Interactive Hero Objects synced to Exact Beat Timestamps
  if ({'true' if has_cut_tree else 'false'}) {{
    // Detailed felled/hero oak RIGHT side [0.82, 0.92, 0]: rooted stump + exposed hollow rotten dark interior cavity
    cyl('hero_stump', 'wood', 0.36, 0.56, [0.82, 0.92, 0], bark, {{ seg: 20 }});
    cyl('hero_stump_rim', 'wood', 0.31, 0.05, [0.82, 0.92, 0.56], wood, {{ seg: 20 }});
    // Dark hollow decayed cavity + toxic moss/crack fissures revealed cleanly on top & front edge of stump
    cyl('hero_rotten_cavity', 'wood', 0.21, 0.09, [0.82, 0.92, 0.57], relief('mud', '#1d120c', {{ scale: 3.0 }}), {{ seg: 18 }});
    box('rot_crack_front', 'wood', 0.11, 0.42, 0.36, [0.82, 0.74, 0.20], woodDark, {{ rot: 0.15 }});
    box('rot_crack_1', 'wood', 0.48, 0.07, 0.14, [0.82, 0.92, 0.56], woodDark, {{ rot: 0.45 }});
    box('rot_crack_2', 'wood', 0.46, 0.07, 0.14, [0.82, 0.92, 0.56], woodDark, {{ rot: -0.65 }});
    const upperTree = new THREE.Group();
    upperTree.position.copy(B2T([0.82, 0.92, 0.56]));
    scene.add(upperTree);
    cyl('hero_trunk', 'wood', 0.26, 2.3, [0, 0, 0], bark, {{ parent: upperTree, seg: 20 }});
    box('hero_branch_1', 'wood', 0.9, 0.14, 0.14, [0.42, 0, 1.35], bark, {{ parent: upperTree, rot: 0.2 }});
    dynamicObjs.upperTree = upperTree;
  }}
  if ({'true' if has_sapling else 'false'}) {{
    // Shimmering silver sapling cleanly separated on LEFT soil bed [-0.92, 0.72, 0]
    const sap = new THREE.Group();
    sap.position.copy(B2T([-0.92, 0.72, 0]));
    scene.add(sap);
    cyl('sapling_stem', 'metal', 0.055, 0.95, [0, 0, 0], steel, {{ parent: sap }});
    for (const [dx, dz, ang] of [[-0.18, 0.55, 0.55], [0.18, 0.72, -0.55], [0, 0.96, 0]]) {{
      sph('sapling_leaf', 'metal', 0.14, [dx, 0, dz], gold, {{ parent: sap, scale: [1.1, 0.7, 1.1] }});
    }}
    box('sapling_soil', 'ground', 0.95, 0.95, 0.08, [-0.92, 0.72, 0], mud);
    dynamicObjs.sapling = sap;
  }}
  if ({'true' if has_lever else 'false'}) {{
    box('console_pedestal', 'metal', 0.75, 0.58, 1.05, [-1.35, 1.4, 0], iron);
    const arm = new THREE.Group();
    arm.position.copy(B2T([-1.35, 1.4, 1.05]));
    scene.add(arm);
    cyl('lever_rod', 'metal', 0.04, 0.65, [0, 0, 0], steel, {{ parent: arm }});
    sph('lever_knob', 'metal', 0.1, [0, 0, 0.65], bronze, {{ parent: arm }});
    dynamicObjs.lever = arm;
  }}
  if ({'true' if has_cart else 'false'}) {{
    box('cart_bed', 'wood', 1.35, 0.85, 0.52, [-1.5, 2.1, 0.35], wood);
    for (const [wx, wy] of [[-2.05, 1.65], [-0.95, 1.65], [-2.05, 2.55], [-0.95, 2.55]]) {{
      cyl('cart_wheel', 'wood', 0.24, 0.1, [wx, wy, 0.24], woodDark, {{ rx: Math.PI / 2 }});
    }}
  }}

  // 4. Organic Cluster Scatter
  const swayGroup = new THREE.Group();
  scene.add(swayGroup);
  if (!indoor) {{
    for (let i = 0; i < 6; i++) {{
      box('fence_post', 'wood', 0.12, 0.12, 0.88, [-3.6 + i * 1.45, 4.8, 0], woodDark);
    }}
    box('fence_rail_top', 'wood', 7.6, 0.08, 0.1, [0, 4.8, 0.68], wood);
    box('fence_rail_bot', 'wood', 7.6, 0.08, 0.09, [0, 4.8, 0.34], wood);
    box('prop_crate_1', 'wood', 0.58, 0.58, 0.54, [-2.15, 2.4, 0], wood, {{ rot: 0.28 }});
    box('prop_crate_2', 'wood', 0.45, 0.45, 0.44, [-1.62, 2.65, 0], woodDark, {{ rot: -0.22 }});
    cyl('prop_barrel', 'wood', 0.28, 0.72, [2.25, 2.8, 0], woodDark);
    cyl('barrel_hoop', 'metal', 0.295, 0.05, [2.25, 2.8, 0.2], iron);
    cyl('barrel_hoop2', 'metal', 0.295, 0.05, [2.25, 2.8, 0.56], iron);
    for (const [rx, ry, rs] of [[-1.7, 3.6, 0.32], [-1.35, 3.85, 0.22], [1.9, 3.9, 0.36], [2.25, 4.2, 0.2], [-2.9, 1.4, 0.26]]) {{
      sph('moss_rock', 'stone', rs, [rx, ry, rs * 0.42], stone, {{ scale: [1.3, 0.75, 1.0] }});
    }}
    trees.tree({{ kind: 'oak', at: [-3.4, 6.2, 0], seed: 3, height: 6.2 }});
    trees.tree({{ kind: 'oak', at: [3.6, 6.5, 0], seed: 7, height: 6.6 }});
    trees.tree({{ kind: 'olive', at: [-5.8, 11.2, 0], seed: 11, height: 5.8 }});
    trees.tree({{ kind: 'cypress', at: [6.0, 12.2, 0], seed: 15, height: 9.2 }});
    trees.tree({{ kind: 'blossom', at: [0.4, 13.8, 0], seed: 19, height: 6.5 }});
    for (let i = -3; i <= 3; i++) {{
      trees.tree({{ kind: i % 2 === 0 ? 'cypress' : 'oak', at: [i * 5.2, 22 + Math.abs(i) * 2.5, 0], seed: 30 + i, height: 7.5 + (Math.abs(i) % 3) * 1.8 }});
    }}
  }}

  // 5. Real Sky Dome & Story-Timed Storm Lightning (`fx.bolt`)
  const cloudGrp = !indoor ? sky.clouds({{ kind: (ctx.place && ctx.place.sky_kind) || {json.dumps(sky_kind)}, seed: 5 }}) : null;
  let bolt = null;
  if (!indoor && {'true' if has_lightning else 'false'}) {{
    bolt = fx.bolt({{ plan: true, from: [2.2, 8.5, 16.0], to: [1.45, 0.45, 0.9], frame: {bolt_frame}, leader: 4, clouds: cloudGrp, seed: 11 }});
  }}

  const CHOP_T0 = {chop_t0:.2f}, CHOP_T1 = {chop_t1:.2f};
  const PLANT_T0 = {plant_t0:.2f}, PLANT_T1 = {plant_t1:.2f};
  const ROT_T0 = {rot_t0:.2f}, STORM_T0 = {storm_t0:.2f};

  return {{
    anchors: {{
      center: [0, 0.5, 0],
      hero_prop: {('[0.82, 0.92, 0.58]' if has_cut_tree else ('[0.85, 2.36, 1.33]' if has_police else '[-0.92, 0.72, 0.45]'))},
      rotten_core: [0.82, 0.92, 0.58],
      sapling: [-0.92, 0.72, 0.48],
      cctv_screen: [0.85, 2.36, 1.33],
      prop_focus: {('[0.85, 2.36, 1.33]' if has_police else ('[0.82, 0.92, 0.58]' if has_cut_tree else '[-0.92, 0.72, 0.48]'))},
      back: [0, 6.0, 0],
    }},
    update: (f, t) => {{
      if (dynamicObjs.upperTree) {{
        // Anticipation shake on axe hits then fall cleanly backward (+Y -> rotation.x < 0 in Three.js B2T!) so rotten cavity faces camera!
        if (t < CHOP_T0) {{
          dynamicObjs.upperTree.rotation.z = 0;
          dynamicObjs.upperTree.rotation.x = 0;
        }} else if (t < CHOP_T0 + 0.55) {{
          dynamicObjs.upperTree.rotation.z = Math.sin((t - CHOP_T0) * 42) * 0.06;
        }} else {{
          const u = Math.min(1, Math.max(0, (t - (CHOP_T0 + 0.55)) / Math.max(0.6, CHOP_T1 - CHOP_T0 - 0.55)));
          dynamicObjs.upperTree.rotation.x = -Math.pow(u, 1.6) * 1.48;
          dynamicObjs.upperTree.rotation.z = -Math.pow(u, 1.6) * 0.45;
        }}
      }}
      if (dynamicObjs.sapling) {{
        // Sprout smoothly upward right on the planting beat
        const growFrac = t < PLANT_T0 ? 0.14 : Math.min(1.0, 0.14 + 0.86 * Math.min(1, (t - PLANT_T0) / Math.max(0.8, PLANT_T1 - PLANT_T0)));
        dynamicObjs.sapling.scale.setScalar(growFrac);
        dynamicObjs.sapling.rotation.y = t >= PLANT_T0 ? Math.sin(t * 2.2) * 0.12 : 0;
      }}
      if (dynamicObjs.cctvScan) {{
        const span = ((t * 0.65) % 1.0) - 0.5;
        dynamicObjs.cctvScan.position.copy(B2T([0.85, 2.35, 1.33 + span * 0.44]));
      }}
      if (dynamicObjs.cctvRec) {{
        dynamicObjs.cctvRec.visible = (Math.floor(t * 2.5) % 2) === 0;
      }}
      if (dynamicObjs.lever) {{
        dynamicObjs.lever.rotation.x = Math.sin(t * 1.4) * 0.45;
      }}
      if (bolt && t >= STORM_T0 - 0.5) bolt.update(t);
    }},
  }};
}}
"""


def generate_v11_set_js(
    place_key: str,
    place_spec: dict[str, str],
    script: VideoScript,
    beat_hints: list[StoryboardBeat],
    *,
    settings: Settings | None = None,
    prev_js: str = "",
    error_feedback: str = "",
    beat_timings: list[dict[str, Any]] | None = None,
) -> str:
    """Author a story-tailored PBR `sets/<place>.js` module via Gemini/LLM following `CB_RULES` & `look3d.mjs`."""
    api_key = settings.gemini_api_key if settings else ""
    if not api_key and not (settings and (settings.groq_api_key or settings.openrouter_api_key)):
        return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)

    timings_by_id = {t["beat_id"]: t for t in (beat_timings or [])}
    beat_summary = "\n".join(
        f"- {b.beat_id} [{b.setting}] t={timings_by_id.get(b.beat_id, {}).get('start_sec', '?')}..{timings_by_id.get(b.beat_id, {}).get('end_sec', '?')}s "
        f"(focus={timings_by_id.get(b.beat_id, {}).get('focus', '')}): {b.narration} | objs={b.story_objects} | act={b.action}"
        for b in beat_hints
    )
    repair_blk = f"\nFIX THIS PREVIOUS JS ERROR / GATE CRITIQUE:\n{error_feedback}\n" if error_feedback else ""
    prompt = f"""You are the Lead 3D Set Builder for RicksClips V1.1 Three.js engine (`templates/threejs_film/look3d.mjs`).
Write ONE complete valid ES module `export function build(THREE, scene, film, ctx)` for place "{place_key}" (archetype="{place_spec.get('kind')}", sky_kind="{place_spec.get('sky_kind')}").

TOPIC: {script.topic}
BEATS & EXACT TIMINGS IN THIS LOCATION:
{beat_summary}
{repair_blk}
CRITICAL TECHNICAL RULES:
1. Plan coordinates: metres, Z UP (z=0 is the floor!), Y AWAY (+Y goes deeper into background behind characters, camera looks from -Y toward +Y), X left/right. Use `ctx.B2T([x, y, z])` for every Three.js `position.copy(...)`!
2. Keep character standing stage `x in [-1.6, 1.6], y in [-0.6, 1.4], z >= 0` CLEAR of giant blocking walls so characters & camera stay unobstructed! Place furniture, buildings, props in background `y >= 1.8` or flanking stage near `[0.78, 0.90, 0]` / `[-0.85, 0.95, 0]`.
3. MANDATORY `look3d.mjs` MATERIALS (NO flat solid `toon` boxes on terrain/buildings, NO plastic spheres for trees):
   - Use `const {{ B2T, toon, pbr, relief, sky, trees, fx }} = ctx;`
   - Floors, walls, roads, planks, brick, rocks MUST use `relief('stone'|'cobble'|'brick'|'wood'|'mud'|'bark'|'grass'|'tile'|'plaster', '#hex', {{ scale: 1.4 }})`.
   - Metal props (levers, pipes, gates, bell, lantern posts, CCTV monitors, cell bars, drills, weapons) MUST use `pbr.metal('iron'|'steel'|'bronze'|'gold'|'brass'|'wet')`.
   - Outdoor trees MUST use `trees.tree({{ kind: 'oak'|'cypress'|'olive'|'blossom', at: [x, y, 0], seed: N, height: 6.5 }})`. Never SphereGeometry tree balls!
   - Non-indoor scenes MUST call `const clouds = sky.clouds({{ kind: {json.dumps(place_spec.get('sky_kind', 'clear-day'))}, seed: 5 }});`!
   - Never add `THREE.BackSide` ink shells to the world.
4. STORY VISUALIZATION & BEAT SYNC (`update(f, t)` + `anchors.prop_focus`):
   - Build specific animated hero objects matching EVERY noun in the beats (e.g., hollow rotten stump core + falling upper oak trunk, gleaming silver sapling sprouting upward, CCTV screen showing scan bars + red REC blink, desk/vault/reactor lever).
   - Animate transitions using the EXACT `t` beat second windows listed above (do NOT animate everything at `t=2s`!).
   - Return accurate `anchors` (`center`, `hero_prop`, `prop_focus`, `back`) so CLOSE object shots aim straight at `prop_focus` cleanly without occlusion!
5. Return ONLY raw valid ES module JS starting with `export function build(THREE, scene, film, ctx) {{`."""

    router = LLMRouter(settings)  # type: ignore[arg-type]
    try:
        raw, _ = router.complete_text(
            "Output strictly executable browser ES module JS for Three.js r165 using ctx.relief, ctx.pbr, ctx.trees, ctx.sky. No markdown prose.",
            prompt,
        )
        code = _JS_FENCE_RE.sub(lambda m: m.group(1), raw).strip()
        if "```" in code:
            m = _JS_FENCE_RE.search(raw)
            if m:
                code = m.group(1).strip()
        if "export function build" not in code or ("ctx.B2T" not in code and "B2T" not in code):
            return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
        if "relief(" not in code and "pbr.metal(" not in code:
            return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
        return code
    except Exception:
        return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
    finally:
        router.close()


def _words_from_aligned(aligned_beats: list[AlignedBeat]) -> list[dict[str, Any]]:
    """Convert CreatorOS `AlignedBeat.words` into V1.1 `words.json` items (`{w, s, e}`)."""
    words_out: list[dict[str, Any]] = []
    for ab in aligned_beats:
        if ab.words:
            for wt in ab.words:
                tok = str(wt.word or "").strip()
                if tok:
                    words_out.append({"w": tok, "s": round(float(wt.start), 3), "e": round(float(wt.end), 3)})
        else:
            toks = [t for t in (ab.subtitle_text or "").split() if t.strip()]
            if toks:
                step = max(0.08, ab.duration_sec / len(toks))
                for ti, tok in enumerate(toks):
                    st = ab.start_sec + ti * step
                    en = min(ab.end_sec, st + step * 0.9)
                    words_out.append({"w": tok, "s": round(st, 3), "e": round(en, 3)})
    return words_out


def build_v11_film_package(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    *,
    settings: Settings | None = None,
    camera_wide_overrides: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, str], list[dict[str, Any]]]:
    """Build complete RicksClips V1.1 `(film_dict, set_modules_dict, words_list)` from script & word timings."""
    wide_set = camera_wide_overrides or set()
    words_list = _words_from_aligned(aligned_beats)
    total_end_sec = round(max([ab.end_sec for ab in aligned_beats] + [1.0]) + 0.35, 3)

    beat_map = {b.beat_id: b for b in script.beats}
    places: dict[str, Any] = {}
    place_specs: dict[str, dict[str, str]] = {}
    place_beats: dict[str, list[StoryboardBeat]] = {}
    beat_place_key: dict[str, str] = {}

    for idx, ab in enumerate(aligned_beats):
        sb = beat_map.get(ab.beat_id)
        pspec = classify_v11_place(sb, script.topic)
        pkey = f"{pspec['kind']}_{pspec['light']}"
        if pkey not in places:
            places[pkey] = {
                "set": pkey,
                "light": pspec["light"],
                "sky_kind": pspec["sky_kind"],
                "backdrop": 7.5 if pspec["light"] == "interior" else 13.0,
            }
            place_specs[pkey] = pspec
        place_beats.setdefault(pkey, [])
        if sb is not None:
            place_beats[pkey].append(sb)
        beat_place_key[ab.beat_id] = pkey

    # Build primary cast + background onlookers (`cast:*` 150-character roster)
    cast: dict[str, dict[str, Any]] = {}
    name_to_who: dict[str, str] = {}
    used_puppets: set[str] = set()
    actor_num = 0
    for b in script.beats:
        for cs in (b.cast or [])[:2]:
            ck = str(getattr(cs, "name", "") or "").strip()
            if not ck:
                continue
            key_l = ck.lower()
            if key_l in name_to_who:
                continue
            who = f"actor_{actor_num}"
            actor_num += 1
            puppet, h = resolve_v11_puppet(
                ck,
                str(getattr(cs, "role", "") or ""),
                str(getattr(cs, "shirt_style", "") or ""),
                str(getattr(cs, "hat", "") or ""),
                script.topic,
            )
            if puppet in used_puppets:
                puppet = _BG_CROWD_ROTATION[actor_num % len(_BG_CROWD_ROTATION)][0]
            used_puppets.add(puppet)
            cast[who] = {"puppet": puppet, "height": h, "heads_tall": 2.9}
            name_to_who[key_l] = who

    if not cast:
        cast["actor_0"] = {"puppet": "cast:khoddeder2", "height": 1.76, "heads_tall": 2.9}
        name_to_who["hero"] = "actor_0"

    primary_who = next(iter(cast.keys()))
    # Add 2 public bystanders (reused in outdoor/village/market/street/library places)
    extras_whos: list[str] = []
    for ei, (ex_puppet, ex_h) in enumerate(_BG_CROWD_ROTATION):
        if ex_puppet in used_puppets:
            continue
        ew = f"extra_{len(extras_whos)}"
        cast[ew] = {"puppet": ex_puppet, "height": ex_h, "heads_tall": 2.9}
        used_puppets.add(ex_puppet)
        extras_whos.append(ew)
        if len(extras_whos) >= 2:
            break

    takes: list[dict[str, Any]] = []
    acts: list[dict[str, Any]] = []
    sentences: list[dict[str, Any]] = []
    kicks: list[dict[str, Any]] = []
    fx_list: list[dict[str, Any]] = []
    moods_list: list[dict[str, Any]] = []
    sound_list: list[dict[str, Any]] = []

    choreo = _plan_beat_choreography(script, aligned_beats, beat_place_key, places)
    anchor_coords: dict[str, list[float]] = {
        "center": [0.0, 0.5, 0.0],
        "hero_stump": [0.82, 0.92, 0.58],
        "rotten_core": [0.82, 0.92, 0.58],
        "sapling": [-0.92, 0.72, 0.48],
        "cctv_screen": [0.85, 2.36, 1.33],
        "prop_focus": [0.82, 0.92, 0.58],
    }

    word_cursor = 0
    current_take: dict[str, Any] | None = None
    prev_lead_pos: list[float] | None = None

    for idx, ab in enumerate(aligned_beats):
        sb = beat_map.get(ab.beat_id)
        plan_row = choreo[idx]
        pkey = beat_place_key[ab.beat_id]
        is_public = any(k in pkey for k in ("forest", "village", "street", "station", "airfield"))

        # Sentence word span mapping
        w_count = len([w for w in ab.words]) if ab.words else max(1, len((ab.subtitle_text or ab.beat_id).split()))
        w0 = word_cursor
        w1 = max(w0, word_cursor + w_count - 1)
        word_cursor = w1 + 1
        w0 = min(w0, max(0, len(words_list) - 1))
        w1 = min(w1, max(0, len(words_list) - 1))

        # Cast roles for this beat
        beat_whos: list[str] = []
        for cs in (sb.cast if sb and sb.cast else [])[:2]:
            ck = str(getattr(cs, "name", "") or "").strip().lower()
            w = name_to_who.get(ck)
            if w and w not in beat_whos:
                beat_whos.append(w)
        if not beat_whos:
            beat_whos = [primary_who]
        lead_who = beat_whos[0]
        partner_who = beat_whos[1] if len(beat_whos) > 1 else None

        # Character placement (moved dynamically by PICTURE_PLAN + physical walk between positions)
        lead_pos = list(plan_row["hero_pos"]) if not partner_who else [-0.40, 0.28, 0.0]
        partner_pos = list(plan_row["partner_pos"])

        nar = plan_row["narration"]
        pose0 = plan_row["pose0"]
        pose1 = plan_row["pose1"]
        prop_kind = plan_row["prop"]
        hand = plan_row["hand"]
        face0 = map_v11_face(sb.mood if sb else "cool")
        is_diag = bool(plan_row["is_direct_speech"])
        spk_idx = min(len(beat_whos) - 1, max(0, int(sb.active_speaker if sb else 0)))
        spk_who = beat_whos[spk_idx]

        should_walk = bool(
            prev_lead_pos is not None
            and (abs(prev_lead_pos[0] - lead_pos[0]) > 0.22 or abs(prev_lead_pos[1] - lead_pos[1]) > 0.22)
        )
        prev_lead_pos = list(lead_pos)

        # Open beat act: silent acting during narrator VO, lip-sync ONLY on actual spoken character dialogue
        act_open: dict[str, Any] = {
            "who": lead_who,
            "at": 0 if idx == 0 else {"s": round(ab.start_sec, 3)},
            "pos": lead_pos,
            "view": "34" if (partner_who or abs(lead_pos[0]) > 0.1) else "front",
            "dir": 1,
            "pose": pose0,
            "face": face0,
            "visible": True,
        }
        if should_walk:
            act_open["walk"] = True
            act_open["move_s"] = 0.6
        if prop_kind and hand and not str(pose0).startswith("m:"):
            act_open["prop"] = prop_kind
            act_open["hand"] = hand
        if words_list and is_diag and (not partner_who or spk_who == lead_who):
            act_open["say"] = [w0, w1]
        if idx == len(aligned_beats) - 1 or (sb and sb.mood in ("shocked", "furious", "excited")):
            act_open["punch"] = True
            act_open["punch_s"] = 0.45
        acts.append(act_open)

        # Mid-beat kinetic pose + expression change on the peak action word
        if ab.duration_sec >= 1.35 and pose1 and pose1 != pose0:
            mid_s = round(ab.start_sec + ab.duration_sec * 0.46, 3)
            act_mid: dict[str, Any] = {
                "who": lead_who,
                "at": {"s": mid_s},
                "pose": pose1,
                "face": (
                    "jawdrop" if pose1 in ("flinch", "hand_mouth", "m:react/backaway", "m:facepalm/A")
                    else ("proud" if pose1 in ("cheer", "clap", "hold_up", "m:cheer/A", "m:thumbs/B") else face0)
                ),
                "view": "front" if pose1 in ("cheer", "clap", "shrug", "m:cheer/A", "m:shrug/A") else "34",
            }
            if prop_kind and hand and not str(pose1).startswith("m:"):
                act_mid["prop"] = prop_kind
                act_mid["hand"] = hand
            acts.append(act_mid)

        # Partner reacting / interacting
        if partner_who:
            p_face = "terrified" if face0 in ("rage", "cool", "evil") else "jawdrop"
            p_pose = "m:react/backaway" if face0 in ("rage", "shocked") else ("m:laugh/C" if plan_row["focus"] == "crowd_reaction" else "m:shrug/A")
            p_act: dict[str, Any] = {
                "who": partner_who,
                "at": 0 if idx == 0 else {"s": round(ab.start_sec, 3)},
                "pos": partner_pos,
                "view": "34",
                "dir": -1,
                "pose": p_pose,
                "face": p_face,
                "visible": True,
            }
            if words_list and is_diag and spk_who == partner_who:
                p_act["say"] = [w0, w1]
            acts.append(p_act)
        # Hide unused non-extra cast members so inactive actors never linger across beats
        active_set = {w for w in (lead_who, partner_who) if w}
        for ck_w in cast:
            if ck_w not in active_set and ck_w not in extras_whos:
                acts.append({"who": ck_w, "at": 0 if idx == 0 else {"s": round(ab.start_sec, 3)}, "visible": False})

        # Background crowd extras (`extra_0`, `extra_1`) reacting visibly in public/outdoor scenes
        for ei, ew in enumerate(extras_whos):
            ex_x = -1.95 if ei == 0 else 1.85
            ex_y = 2.65 if ei == 0 else 2.85
            acts.append({
                "who": ew,
                "at": 0 if idx == 0 else {"s": round(ab.start_sec, 3)},
                "pos": [ex_x, ex_y, 0.0],
                "view": "34",
                "dir": 1 if ex_x < 0 else -1,
                "pose": ("m:wait/B" if idx % 3 == 0 else ("m:shrug/A" if idx % 2 == 0 else "point_out")) if is_public else "stand",
                "face": "omg" if plan_row["focus"] in ("chop_oak", "storm_danger", "rotten_proof") else ("delight" if idx % 2 == 1 else "sus"),
                "visible": bool(is_public),
            })

        # Takes & Stations (continuous flowing camera + tight object inserts matching PICTURE_PLAN!)
        if current_take is None or current_take["place"] != pkey:
            current_take = {"id": f"t{len(takes) + 1}", "place": pkey, "stations": []}
            takes.append(current_take)

        subj_w = spk_who if (partner_who and is_diag) else lead_who
        s_pos = partner_pos if subj_w == partner_who else lead_pos
        shot_mode = plan_row["shot_mode"]
        targ_key = plan_row["target_anchor"]
        targ_xyz = anchor_coords.get(targ_key, [0.78, 0.90, 0.55])

        if shot_mode == "O":
            # Whole beat shows hero + object first, or open close on object proof while keeping total O <= 15%
            framing = "W"
        else:
            framing = "M" if shot_mode == "M" else "W"

        dist = 2.75 if partner_who else (2.15 if framing == "W" else 1.78)
        cam_z = 0.92 if framing == "W" else 1.02
        az_x = 0.0 if partner_who else (-1.15 if idx % 2 == 0 else 1.15)
        duo_mid_x = ((lead_pos[0] + partner_pos[0]) * 0.5) if partner_who else s_pos[0]
        aim_x = round(duo_mid_x if partner_who else ((duo_mid_x * 0.72 + targ_xyz[0] * 0.28) if (shot_mode in ("O", "O_mid") or targ_key != "center") else duo_mid_x), 3)
        st_open: dict[str, Any] = {
            "at": 0 if len(current_take["stations"]) == 0 and len(takes) == 1 else {"s": round(ab.start_sec, 3)},
            "pos": [round(duo_mid_x + az_x, 3), round(s_pos[1] - dist, 3), cam_z],
            "aim": [aim_x, round(s_pos[1] + 0.28, 3), 1.16 if framing == "W" else 1.22],
            "lens": 24,
            "subject": subj_w,
            "framing": framing,
            "shows": [w for w in [partner_who, *(extras_whos[:1] if is_public else [])] if w],
            "hold": round(min(0.82, max(0.46, ab.duration_sec * 0.40)), 2),
            "travel": round(min(0.75, max(0.38, ab.duration_sec * 0.28)), 2),
        }
        if len(current_take["stations"]) > 0 or len(takes) > 1:
            st_open["lead"] = 2
        current_take["stations"].append(st_open)

        # Second station inside longer beats -> tight OBJECT CLOSE-UP ("O") on key story evidence/prop!
        if ab.duration_sec >= 2.0:
            mid_s = round(ab.start_sec + ab.duration_sec * 0.50, 3)
            if shot_mode in ("O", "O_mid"):
                current_take["stations"].append({
                    "at": {"s": mid_s},
                    "lead": 2,
                    "pos": [round(targ_xyz[0] - 0.18, 3), round(targ_xyz[1] - 1.38, 3), round(targ_xyz[2] + 0.14, 3)],
                    "aim": [round(targ_xyz[0], 3), round(targ_xyz[1], 3), round(targ_xyz[2], 3)],
                    "lens": 28,
                    "subject": lead_who,
                    "framing": "O",
                    "shows": [],
                    "hold": 0.72,
                    "travel": 0.42,
                })
            else:
                framing2 = "M" if framing == "W" else "W"
                dist2 = 1.78 if framing2 == "M" else 2.20
                current_take["stations"].append({
                    "at": {"s": mid_s},
                    "lead": 2,
                    "pos": [round(s_pos[0] - az_x, 3), round(s_pos[1] - dist2, 3), 0.96],
                    "aim": [round(s_pos[0], 3), round(s_pos[1] + 0.25, 3), 1.20 if framing2 == "M" else 1.16],
                    "lens": 24,
                    "subject": lead_who,
                    "framing": framing2,
                    "shows": [w for w in [partner_who] if w],
                    "hold": 0.52,
                    "travel": round(min(0.65, max(0.36, ab.duration_sec * 0.24)), 2),
                })

        sentences.append({
            "text": nar,
            "words": [w0, w1],
            "subject": subj_w,
            "show": [w for w in [partner_who] if w],
        })

        # Impact kicks, world-anchored glow/glint fx, and responsive lighting mood shifts per beat
        if sb and str(sb.sfx.value) in ("impact", "boing"):
            kicks.append({"at": {"s": round(ab.start_sec + 0.15, 3)}, "amp": 1.6})
            fx_list.append({"at": {"s": round(ab.start_sec + 0.12, 3)}, "kind": "glow", "on": lead_who})
        elif idx % 2 == 1:
            fx_list.append({"at": {"s": round(ab.start_sec + 0.2, 3)}, "kind": "glow", "on": lead_who})
        if idx > 0 and (idx % 2 == 1 or plan_row["focus"] in ("chop_oak", "rotten_proof", "storm_danger", "cctv_evidence", "payoff_resolve")):
            mood_kind = "spot_hero" if plan_row["focus"] in ("rotten_proof", "cctv_evidence", "payoff_resolve") else ("cool_blue" if plan_row["focus"] == "storm_danger" else "warm_up")
            moods_list.append({"at": {"s": round(ab.start_sec, 3)}, "look": mood_kind})

    # Generate dense PBR three.js set modules per place with exact story-beat timings
    set_modules: dict[str, str] = {}
    for pkey, pspec in places.items():
        pkey_timings = [c for c in choreo if beat_place_key.get(c["beat_id"]) == pkey]
        set_modules[pkey] = generate_v11_set_js(
            pkey,
            place_specs.get(pkey, pspec),
            script,
            place_beats.get(pkey) or script.beats,
            settings=settings,
            beat_timings=pkey_timings,
        )

    film_dict: dict[str, Any] = {
        "title": script.title_candidates[0] if script.title_candidates else script.topic,
        "fps": 30,
        "end": {"s": total_end_sec},
        "size": [1080, 1920],
        "words": "voice/words.json",
        "kit3d": True,
        "face_shadow": False,
        "tween": {
            "frames": 6,
            "ease": "out",
            "walk_frames": 8,
            "idle": 0.45,
            "face_frames": 4,
            "pop": 0.07,
            "ones": True,
        },
        "camera_idea": {
            "name": "PICTURE_PLAN story-driven choreography",
            "why": "Characters walk, act, react, and reveal props on exact spoken beats with tight object inserts.",
            "signature": "motion_styles body acting synced to animated 3D story props",
        },
        "cast": cast,
        "places": places,
        "takes": takes,
        "acts": acts,
        "sentences": sentences,
        "kicks": kicks,
        "fx": fx_list,
        "moods": moods_list,
        "sound": sound_list,
    }
    return film_dict, set_modules, words_list
