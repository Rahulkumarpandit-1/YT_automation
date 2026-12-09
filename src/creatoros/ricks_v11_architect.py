"""Story-to-RicksClips V1.1 Scene & Performance Architect (threejs_film + look3d + poses + vector2d_characters)."""
from __future__ import annotations

import json
import math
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
    (("knight", "prince", "warrior"), "knight", 1.80),
    (("soldier", "army", "military", "commander", "general", "major", "troop", "guard"), "captain", 1.78),
    (("pharaoh",), "pharaoh", 1.80),
    (("emperor", "ruler"), "emperor", 1.82),
    (("einstein",), "einstein", 1.74),
    (("tesla",), "tesla", 1.82),
    (("curie",), "curie", 1.70),
    (("scientist", "researcher", "prof", "chemist", "geologist", "physicist"), "scientist", 1.76),
    (("doctor", "surgeon", "medic"), "doctor", 1.78),
    (("nurse",), "nurse", 1.70),
    (("police", "cop", "inspector", "officer", "havaldar", "daroga", "sergeant"), "police_inspector", 1.78),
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


def choose_v11_story_face(
    mood: str,
    *,
    pose: str = "",
    focus: str = "",
    is_partner: bool = False,
    is_punch: bool = False,
) -> str:
    """Choose RicksClips calm rig faces (`k:*`) for readable acting, saving meme bursts for short punch peaks."""
    m = (mood or "").strip().lower()
    p = (pose or "").strip().lower()
    calm_map: dict[str, str] = {
        "happy": "k:happy",
        "excited": "k:happy",
        "celebrate": "k:happy",
        "laughing": "k:happy",
        "proud": "k:smirk",
        "smug": "k:smirk",
        "smirk": "k:smirk",
        "confident": "k:smirk",
        "scheming": "k:smirk",
        "mysterious": "k:smirk",
        "swag": "k:smirk",
        "angry": "k:angry",
        "furious": "k:angry",
        "skeptical": "k:angry",
        "stern": "k:angry",
        "sad": "k:sad",
        "worried": "k:sad",
        "tired": "k:sad",
        "shock": "k:open",
        "shocked": "k:open",
        "stunned": "k:open",
        "surprised": "k:surprised",
        "wide_eyed": "k:surprised",
        "panic": "k:open",
        "scared": "k:sad",
        "curious": "k:open",
        "confused": "k:open",
        "nervous": "k:open",
        "awkward": "k:open",
        "eerie": "k:open",
        "neutral": "k:standard",
    }
    calm = calm_map.get(m, "k:standard")
    if is_punch and focus not in ("hook_setup", "hook_action") and m in ("shocked", "shock", "wide_eyed"):
        return "k:surprised"
    if focus in ("hook_setup", "hook_action") and m in ("shocked", "shock"):
        return "k:open"
    return calm


def map_v11_pose_and_prop(action: str, narration: str = "", objects: list[str] | None = None) -> tuple[str, str | None, str | None, str]:
    """Map story action + context -> (primary_pose, follow_pose, prop_name, hand)."""
    a = (action or "").strip().lower()
    txt = f"{a} {narration} {' '.join(objects or [])}".lower()

    def _has_w(*kws: str) -> bool:
        return any(re.search(rf"\b{re.escape(k)}\b", txt) for k in kws)

    prop: str | None = None
    if _has_w("coin", "cash", "money", "rupee", "inr", "dollar", "paise", "paid", "bounty"):
        prop = "coin"
    elif _has_w("letter", "blueprint", "paper", "map", "contract", "bill", "claim", "scam", "document"):
        prop = "letter"
    elif _has_w("book", "diary", "ledger", "khata", "kitab", "journal"):
        prop = "khata"
    elif _has_w("notebook", "pen", "write"):
        prop = "notebook"
    elif _has_w("phone", "call", "text", "mobile"):
        prop = "phone"
    elif _has_w("watch", "clock", "timer", "countdown"):
        prop = "watch"
    elif _has_w("tea", "chai", "coffee", "cup", "mug"):
        prop = "tea"
    elif _has_w("bottle", "oil", "potion", "chemical", "acid", "serum"):
        prop = "bottle"
    elif _has_w("key", "lock", "unlock"):
        prop = "key"
    elif _has_w("sword", "knight", "blade", "duel"):
        prop = "sword"
    elif _has_w("box", "chest", "package", "crate", "briefcase"):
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
        cap_words = " ".join(str(getattr(w, "word", "") or "") for w in (ab.words or []))
        sub = f"{getattr(sb, 'caption', '') or ''} {getattr(ab, 'subtitle_text', '') or ''} {cap_words}".strip()
        nar = (sb.narration if sb else sub).strip()
        objs = " ".join(sb.story_objects or []) if sb else ""
        act_str = str(getattr(sb, "action", "") or "").lower()
        mood_str = str(getattr(sb, "mood", "") or "").lower()
        txt = f"{nar} {sub} {objs} {act_str}".lower()
        pkey = beat_place_key[ab.beat_id]
        kind = places.get(pkey, {}).get("set", "").split("_")[0]

        is_chop = any(k in txt for k in ("chop", "axe", "kaat", "katwaya", "fell", "ped kaat", "पेड़", "कुल्हाड़ी"))
        is_plant = any(k in txt for k in ("sapling", "paudha", "plant", "lagaya", "sprout", "silver plant", "chandi ka", "पौधा", "चांदी"))
        is_rot = any(k in txt for k in ("rot", "rotten", "hollow", "sad chuka", "sada", "khokhla", "insect", "inside", "andar se", "rotten_proof", "सड़", "खोखला"))
        is_inspect_verb = any(k in txt for k in ("zoom", "inspect", "examine", "search", "dekho", "dhyan se", "samne", "ज़ूम", "ध्यान", "देखो", "सामने")) or act_str in ("inspect", "examine", "search")
        is_cctv = any(k in txt for k in ("cctv", "footage", "monitor", "recording", "screen", "video", "स्क्रीन", "वीडियो", "फुटेज")) and (is_inspect_verb or idx == 0)
        is_scam_reveal = any(k in txt for k in ("scam", "insurance", "claim", "malik", "owner", "asli chor", "truth", "sach", "fake", "exposed", "स्कैम", "इंसुरेंस", "मालिक", "असली"))
        is_money = any(k in txt for k in ("paisa", "paise", "rupaye", "hazaar", "paid", "stranger", "ajnabee", "coin", "cash", "money", "bribe", "पैसे", "रुपये"))
        is_smile_mock = any(k in txt for k in ("muskura", "smug", "smile", "mazaak", "paagal", "pagal", "kharab", "dimag", "laugh", "mock", "मुस्कुरा", "दिमाग"))
        is_storm = any(k in txt for k in ("storm", "toofan", "khatra", "danger", "thunder", "lightning", "bijli", "wind", "hawa"))
        is_dialogue = _is_direct_character_speech(sb, nar)

        focus = "character_action"
        shot_mode = "W"
        target_anchor = "center"
        hero_pos = [-0.46, 0.48, 0.0] if kind == "police" else [0.0, 0.25, 0.0]
        partner_pos = [0.46, 0.50, 0.0]
        pose0, pose1, prop_kind, hand = map_v11_pose_and_prop(act_str or "present", nar, list(sb.story_objects or []) if sb else [])

        if idx == 0:
            # Frame 0 RULE: open on hero + partner in wide hook doing the setup act (never blocking own face!)
            focus = "hook_pay_crowd" if is_money else ("hook_action" if is_chop or is_cctv else "hook_setup")
            shot_mode = "W"
            hero_pos = [-0.50, 0.42, 0.0]
            partner_pos = [0.48, 0.48, 0.0]
            if is_money:
                pose0, pose1, prop_kind, hand = "hold_out", "hold_up", "coin", "R"
            elif kind == "police" or is_cctv:
                pose0, pose1, prop_kind, hand = "hold_out", "point_out", "phone", "R"
        elif is_smile_mock and not is_inspect_verb:
            focus = "crowd_reaction"
            shot_mode = "M" if idx % 2 == 1 else "W"
            hero_pos = [-0.52, 0.42, 0.0]
            partner_pos = [0.48, 0.48, 0.0]
            if is_dialogue and mood_str in ("angry", "furious", "skeptical"):
                pose0, pose1 = _TRAINED_MOVES["angry"]
            elif "muskura" in txt or mood_str in ("smug", "mysterious"):
                pose0, pose1 = "point_out", "m:react/idea"
            else:
                pose0, pose1 = _TRAINED_MOVES["laugh"] if not is_dialogue else _TRAINED_MOVES["idea"]
            prop_kind, hand = None, None
        elif is_cctv and is_inspect_verb and not is_scam_reveal:
            focus = "cctv_evidence"
            target_anchor = "cctv_screen"
            shot_mode = "O" if (object_inserts_used < 2 and idx not in (0, total_beats - 1)) else "M"
            if shot_mode == "O":
                object_inserts_used += 1
            hero_pos = [-0.66, 0.56, 0.0]
            pose0, pose1 = "lean_in", "point_out"
            prop_kind, hand = None, None
        elif is_rot or (act_str in ("inspect", "examine", "search") and object_inserts_used < 2):
            focus = "rotten_proof"
            target_anchor = "rotten_core"
            shot_mode = "O" if (object_inserts_used < 2 and idx not in (0, total_beats - 1)) else "M"
            if shot_mode == "O":
                object_inserts_used += 1
            hero_pos = [-0.45, 0.42, 0.0]
            pose0, pose1 = _TRAINED_MOVES["clue"]
            prop_kind, hand = None, None
        elif is_scam_reveal:
            focus = "cctv_evidence" if kind == "police" else "payoff_resolve"
            target_anchor = "cctv_screen" if kind == "police" else "prop_focus"
            shot_mode = "O" if (kind == "police" and object_inserts_used < 2 and idx not in (0, total_beats - 1)) else ("M" if idx % 2 == 1 else "W")
            if shot_mode == "O":
                object_inserts_used += 1
            hero_pos = [-0.54, 0.50, 0.0]
            pose0, pose1 = ("hold_out", "m:react/idea") if "claim" in txt or "scam" in txt else _TRAINED_MOVES["idea"]
            prop_kind, hand = ("letter", "R") if pose0 == "hold_out" else (None, None)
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
        elif idx == total_beats - 1:
            focus = "payoff_resolve"
            shot_mode = "W"
            hero_pos = [-0.24, 0.42, 0.0] if kind == "police" else [0.0, 0.28, 0.0]
            pose0, pose1 = ("m:thumbs/B", "m:cheer/A") if mood_str in ("happy", "excited", "proud") else ("m:react/idea", "m:shrug/A")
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
    zoom_t0, zoom_t1 = 7.0, 11.2
    scam_t0 = 11.5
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
        elif any(w in btxt for w in ("zoom", "dhyan se", "samne")):
            zoom_t0, zoom_t1 = s0, max(s0 + 1.5, s1)
        elif any(w in btxt for w in ("scam", "insurance", "claim", "malik", "owner", "asli chor")):
            scam_t0 = min(scam_t0, s0) if scam_t0 != 11.5 else s0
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
  const canvasPlane = (name, w, h, resW, resH, drawFn, at, o = {{}}) => {{
    const cv = document.createElement('canvas');
    cv.width = resW; cv.height = resH;
    const g = cv.getContext('2d');
    drawFn(g, resW, resH, 0);
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;
    const mat = new THREE.MeshBasicMaterial({{ map: tex, side: THREE.DoubleSide, toneMapped: false }});
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
    m.position.copy(B2T(at));
    if (o.rx) m.rotation.x = o.rx;
    if (o.ry) m.rotation.y = o.ry;
    add(m, name, o.role || 'lamp', {{ cast: false }});
    return {{ mesh: m, canvas: cv, ctx2d: g, tex, w: resW, h: resH }};
  }};

  const iron = pbr.metal('iron');
  const steel = pbr.metal('steel');
  const bronze = pbr.metal('bronze');
  const gold = pbr.metal('gold');
  const wet = pbr.metal('wet');
  const wood = relief('wood', '#a87444', {{ scale: 1.4 }});
  const woodDark = relief('wood', '#5c3f28', {{ scale: 1.4, seed: 2 }});
  const cobble = relief('cobble', '#968c80', {{ scale: 1.3 }});
  const stone = relief('stone', '#c4bbb0', {{ scale: 2.0, seed: 3 }});
  const brick = relief('brick', '#9c5b43', {{ scale: 1.3 }});
  const grass = relief('grass', '#5e7e46', {{ scale: 2.6 }});
  const mud = relief('mud', '#755c44', {{ scale: 2.4 }});
  const plaster = relief('plaster', '#ebe2cf', {{ scale: 2.4 }});
  const bark = relief('bark', '#5c412d', {{ scale: 1.0 }});
  const tile = relief('tile', '#c6cdd6', {{ scale: 1.6 }});

  const kind = {json.dumps(kind)};
  const indoor = ['room', 'library', 'lab', 'office', 'shop', 'police'].includes(kind);

  // 1. Multi-layered PBR Ground & Depth Borders (RicksClips bright painted brick/plaster + clean tile ceiling)
  if (indoor) {{
    const wallMat = kind === 'library'
      ? woodDark
      : (kind === 'police' || kind === 'office')
        ? relief('brick', '#5c9fa3', {{ scale: 0.85 }})
        : plaster;
    const floorMat = (kind === 'lab' || kind === 'police' || kind === 'office')
      ? relief('tile', '#cfd6de', {{ scale: 1.4 }})
      : wood;
    const ceilMat = toon('#f2efe8');
    box('floor_planks', 'wood', 14, 14, 0.2, [0, 3.0, -0.2], floorMat, {{ cast: false }});
    box('ceiling_slab', 'stone', 14, 14, 0.2, [0, 3.0, 5.8], ceilMat, {{ cast: false }});
    for (const [fx, fy] of [[-1.7, 2.2], [1.7, 2.2]]) {{
      box('light_trim', 'metal', 1.46, 0.36, 0.06, [fx, fy, 5.66], steel, {{ cast: false }});
      const fixt = new THREE.Mesh(new THREE.BoxGeometry(1.36, 0.04, 0.28), new THREE.MeshBasicMaterial({{ color: '#ffffff', toneMapped: false }}));
      fixt.position.copy(B2T([fx, fy, 5.64]));
      add(fixt, 'ceiling_light', 'lamp', {{ cast: false }});
    }}
    box('wall_back', 'brick', 14, 0.35, 6.0, [0, 5.8, 0], wallMat, {{ cast: false }});
    box('wall_left', 'brick', 0.35, 14, 6.0, [-5.2, 2.0, 0], wallMat, {{ cast: false }});
    box('wall_right', 'brick', 0.35, 14, 6.0, [5.2, 2.0, 0], wallMat, {{ cast: false }});
    box('wainscot_back', 'wood', 13.6, 0.14, 0.96, [0, 5.62, 0], kind === 'police' ? woodDark : wood, {{ cast: false }});
    box('base_trim', 'metal', 13.6, 0.16, 0.10, [0, 5.61, 0.96], steel, {{ cast: false }});
    // Framed window on back wall (left side, clear of center board) + morning sunlight glow
    box('win_frame', 'wood', 1.85, 0.18, 1.70, [-2.75, 5.60, 1.38], wood);
    const pane = new THREE.Mesh(new THREE.PlaneGeometry(1.58, 1.42), new THREE.MeshBasicMaterial({{ color: '#bfe2fa', toneMapped: false }}));
    pane.position.copy(B2T([-2.75, 5.50, 2.23]));
    add(pane, 'window_glass', 'lamp', {{ cast: false }});
    box('win_mullion_v', 'wood', 0.07, 0.20, 1.46, [-2.75, 5.50, 1.48], woodDark);
    box('win_mullion_h', 'wood', 1.64, 0.20, 0.07, [-2.75, 5.50, 2.20], woodDark);
    // Warm overhead + directional window fills so 2D cards & desk hardware stay crisp & natural
    const ceilFill = new THREE.PointLight('#fff8eb', 3.4, 20, 1.0);
    ceilFill.position.copy(B2T([-0.3, 0.8, 4.2]));
    scene.add(ceilFill);
    const frontFill = new THREE.PointLight('#eaf4ff', 1.9, 14, 1.2);
    frontFill.position.copy(B2T([0.4, -0.4, 2.4]));
    scene.add(frontFill);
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
    // Interactive Police Precinct: foreground-reachable desk [0.42, 1.38] + dynamic CanvasTexture CCTV screen + desk papers + cell bars + clock
    box('police_desk', 'wood', 2.15, 0.78, 0.78, [0.42, 1.42, 0], woodDark);
    box('desk_top', 'wood', 2.24, 0.86, 0.06, [0.42, 1.42, 0.78], wood);
    // Crisp CanvasTexture Case File / Insurance Claim sheet on desk
    canvasPlane('claim_paper', 0.44, 0.34, 256, 200, (g, W, H) => {{
      g.fillStyle = '#fbf6e8'; g.fillRect(0, 0, W, H);
      g.strokeStyle = '#231218'; g.lineWidth = 6; g.strokeRect(4, 4, W - 8, H - 8);
      g.fillStyle = '#1f2937'; g.font = 'bold 24px sans-serif'; g.fillText('CLAIM #402', 20, 42);
      g.fillStyle = '#6b7280'; for (let i = 0; i < 3; i++) g.fillRect(20, 68 + i * 26, W - 56, 8);
      g.strokeStyle = '#dc2626'; g.lineWidth = 5; g.strokeRect(W - 128, H - 62, 108, 42);
      g.fillStyle = '#dc2626'; g.font = 'bold 20px sans-serif'; g.fillText('SCAM?!', W - 114, H - 34);
    }}, [-0.24, 1.26, 0.855], {{ rx: -Math.PI / 2 + 0.02 }});
    // Desk mug + telephone prop
    cyl('desk_mug', 'metal', 0.055, 0.12, [-0.52, 1.32, 0.84], stone);
    box('desk_kbd', 'metal', 0.48, 0.18, 0.03, [0.55, 1.18, 0.84], steel);
    // Monitor stand + beveled housing at [0.55, 1.34, 0.84], glowing screen facing -Y at y=1.18, z=1.22
    cyl('cctv_stand', 'metal', 0.08, 0.14, [0.55, 1.34, 0.84], iron);
    box('cctv_housing', 'metal', 1.12, 0.24, 0.74, [0.55, 1.34, 0.94], iron);
    box('cctv_bezel', 'metal', 1.04, 0.04, 0.66, [0.55, 1.21, 0.98], steel);
    const drawCctv = (g, W, H, state) => {{
      const ph = state.phase || 1;
      const pulse = state.recOn ? 1 : 0;
      g.fillStyle = ph === 3 ? '#261420' : '#0f3042';
      g.fillRect(0, 0, W, H);
      // subtle CRT grid lines
      g.strokeStyle = 'rgba(103,232,249,0.12)'; g.lineWidth = 1.5;
      for (let y = 0; y < H; y += 20) {{ g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); }}
      for (let x = 0; x < W; x += 32) {{ g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke(); }}
      // store shelves & counter inside security feed
      const zm = ph >= 2 ? 1.55 : 1.0;
      g.save();
      g.translate(W * 0.5, H * 0.56);
      g.scale(zm, zm);
      g.fillStyle = '#1d4d63'; g.fillRect(-200, -45, 400, 125);
      // Shop counter
      g.fillStyle = '#36687f'; g.fillRect(-140, 28, 280, 52);
      // Culprit figure: in phase 1 masked, in phase 2+ zoomed & revealed as suit shop owner!
      g.fillStyle = '#231218'; g.beginPath(); g.arc(-10, -34, 34, 0, 7); g.fill();
      g.fillStyle = '#fef6ee'; g.beginPath(); g.arc(-10, -34, 29, 0, 7); g.fill();
      if (ph === 1) {{
        // bandit mask + loot sack
        g.fillStyle = '#18181b'; g.fillRect(-38, -46, 56, 18);
        g.fillStyle = '#fde68a'; g.beginPath(); g.arc(46, 14, 24, 0, 7); g.fill();
        g.fillStyle = '#15803d'; g.font = 'bold 26px sans-serif'; g.fillText('$', 38, 23);
      }} else {{
        // Revealed OWNER in tie & suit (zoomed target!)
        g.fillStyle = '#231218'; g.beginPath(); g.arc(-20, -38, 4.5, 0, 7); g.arc(0, -38, 4.5, 0, 7); g.fill();
        g.strokeStyle = '#231218'; g.lineWidth = 3.5; g.beginPath(); g.moveTo(-26, -48); g.lineTo(-12, -45); g.moveTo(10, -48); g.lineTo(-4, -45); g.stroke();
        g.beginPath(); g.arc(-10, -24, 9, 0.1, Math.PI - 0.1); g.stroke();
        g.fillStyle = '#991b1b'; g.fillRect(-38, -4, 56, 62);
        g.fillStyle = '#facc15'; g.fillRect(-15, -2, 10, 44);
      }}
      g.restore();
      if (ph >= 2) {{
        g.strokeStyle = '#ff4d4f'; g.lineWidth = 5; g.strokeRect(W * 0.28, H * 0.18, W * 0.42, H * 0.62);
        g.fillStyle = '#fef08a'; g.font = 'bold 24px sans-serif';
        g.fillText(ph === 2 ? 'ZOOM 2.2x : OWNER!' : 'INSURANCE SCAM!', 24, H - 22);
      }}
      // top bar HUD
      g.fillStyle = 'rgba(0,0,0,0.45)'; g.fillRect(0, 0, W, 42);
      g.fillStyle = '#e0f2fe'; g.font = 'bold 22px monospace'; g.fillText('CAM-03  02:14:09', 52, 29);
      if (pulse) {{ g.fillStyle = '#ef4444'; g.beginPath(); g.arc(26, 21, 10, 0, 7); g.fill(); }}
      g.fillStyle = '#38bdf8'; g.fillRect(0, Math.round(H * 0.88), Math.round(W * (ph === 1 ? 0.35 : ph === 2 ? 0.68 : 0.96)), 6);
    }};
    const cctvScr = canvasPlane('cctv_screen_panel', 0.96, 0.60, 512, 320, (g, W, H) => drawCctv(g, W, H, {{ phase: 1, recOn: true }}), [0.55, 1.18, 1.31]);
    dynamicObjs.cctv = {{ ...cctvScr, draw: drawCctv, lastSig: '' }};
    // Wall clock cleanly positioned top-right clear of window & board
    const clockView = canvasPlane('wall_clock', 0.62, 0.62, 256, 256, (g, W, H) => {{
      g.clearRect(0, 0, W, H);
      g.fillStyle = '#fbf6e8'; g.beginPath(); g.arc(128, 128, 114, 0, 7); g.fill();
      g.strokeStyle = '#3f2c1e'; g.lineWidth = 14; g.stroke();
      g.strokeStyle = '#231218'; g.lineWidth = 7; g.beginPath(); g.moveTo(128, 128); g.lineTo(128, 62); g.moveTo(128, 128); g.lineTo(176, 148); g.stroke();
    }}, [1.65, 5.56, 2.55]);
    // Cell bars on right wall + crisp WANTED/CASE bulletin board centered cleanly between window and clock
    for (let bi = 0; bi < 6; bi++) {{
      cyl('cell_bar', 'metal', 0.04, 3.2, [2.45 + bi * 0.36, 4.6, 0], steel);
    }}
    box('cell_rail', 'metal', 2.2, 0.1, 0.1, [3.35, 4.6, 3.05], iron);
    box('evidence_board', 'wood', 1.85, 0.10, 1.18, [-0.15, 5.58, 1.48], wood);
    canvasPlane('board_wanted', 0.58, 0.76, 256, 320, (g, W, H) => {{
      g.fillStyle = '#f7edd4'; g.fillRect(0, 0, W, H);
      g.strokeStyle = '#231218'; g.lineWidth = 6; g.strokeRect(4, 4, W - 8, H - 8);
      g.fillStyle = '#b91c1c'; g.font = 'bold 34px sans-serif'; g.fillText('CASE LOG', 40, 48);
      g.strokeStyle = '#231218'; g.lineWidth = 4; g.strokeRect(44, 72, W - 88, 130);
      g.beginPath(); g.arc(128, 128, 36, 0, 7); g.stroke();
      g.fillStyle = '#374151'; g.font = 'bold 22px sans-serif'; g.fillText('CCTV PROOF', 54, 255);
    }}, [-0.45, 5.50, 2.08]);
    dynamicObjs.cctvScan = null;
    dynamicObjs.cctvRec = null;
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
  const ZOOM_T0 = {zoom_t0:.2f}, SCAM_T0 = {scam_t0:.2f};

  return {{
    anchors: {{
      center: [0, 0.5, 0],
      hero_prop: {('[0.82, 0.92, 0.58]' if has_cut_tree else ('[0.55, 1.18, 1.31]' if has_police else '[-0.92, 0.72, 0.45]'))},
      rotten_core: [0.82, 0.92, 0.58],
      sapling: [-0.92, 0.72, 0.48],
      cctv_screen: [0.55, 1.18, 1.31],
      prop_focus: {('[0.55, 1.18, 1.31]' if has_police else ('[0.82, 0.92, 0.58]' if has_cut_tree else '[-0.92, 0.72, 0.48]'))},
      back: [0, 5.5, 0],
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
      if (dynamicObjs.cctv) {{
        const ph = t >= SCAM_T0 ? 3 : (t >= ZOOM_T0 ? 2 : 1);
        const recOn = (Math.floor(t * 2.5) % 2) === 0;
        const sig = ph + ':' + (recOn ? 1 : 0);
        if (sig !== dynamicObjs.cctv.lastSig) {{
          dynamicObjs.cctv.lastSig = sig;
          dynamicObjs.cctv.draw(dynamicObjs.cctv.ctx2d, dynamicObjs.cctv.w, dynamicObjs.cctv.h, {{ phase: ph, recOn }});
          dynamicObjs.cctv.tex.needsUpdate = true;
        }}
      }}
      if (dynamicObjs.lever) {{
        dynamicObjs.lever.rotation.x = Math.sin(t * 1.4) * 0.45;
      }}
      if (bolt && t >= STORM_T0 - 0.5) bolt.update(t);
    }},
  }};
}}
"""


_VALID_CAST_NAMES: set[str] = {
    "aerobics", "alien", "archer", "astronaut", "aviator", "babushka", "backpack", "ballerina", "band", "barista",
    "basketball", "bavarian", "bbqdad", "bedouin", "beethoven", "bepari", "blacksmith", "boxer", "bride", "burglar",
    "business", "captain", "catburglar", "centurion", "chacha", "cheer", "chef", "clown", "columbus", "construction",
    "cowboy", "curie", "cyclops", "darklord", "dentist", "dino", "disco", "dj", "doctor", "dokandar", "dutch",
    "eagle", "einstein", "emperor", "evilqueen", "fairy", "farmer", "firefighter", "fisherman", "fishgramps", "flapper",
    "gamer", "gangster", "geisha", "ghost", "gladiator", "goblin", "goth", "greaser", "hacker", "hawaiian", "henchman",
    "hero", "hiphop", "hippie", "imp", "influencer", "inuit", "jester", "judge", "jumprope", "khoddeder", "khoddeder2",
    "king", "knight", "knitgran", "lass", "leonardo", "lifeguard", "lincoln", "luchador", "ma", "magician", "maharaja",
    "mail", "mariachi", "mechanic", "mobboss", "monk", "mummy", "musketeer", "napoleon", "nephew", "newborn", "newdad",
    "ninja", "nurse", "opera", "outlaw", "patchwork", "pharaoh", "philosopher", "pilot", "piper", "plague", "plumber",
    "police", "police_inspector", "princess", "programmer", "prospector", "punk", "queen", "rafi", "railway", "rattle",
    "redcoat", "robot", "rockstar", "sailor", "samurai", "scholar", "scientist", "scout", "shakespeare", "sheriff",
    "singer", "skater", "skeleton", "soccer", "soccermom", "sorcerer", "spartan", "sumo", "swamp", "swindler", "tantrum",
    "teacher", "terracotta", "tesla", "timetraveller", "towelhero", "vampire", "victoria", "viking", "volcano",
    "werewolf", "witch", "wizard", "yeti", "zombie",
}

_VALID_STATIC_POSES: set[str] = {
    "stand", "hold_watch", "press_watch", "point_up", "point_out", "hands_hips", "flinch", "finger_up",
    "show_wrist", "hand_mouth", "clap", "reach_up", "hold_up", "hold_out", "push", "write", "knock",
    "heave", "crouch", "crouch_low", "kneel", "kneel_work", "kneel_hammer", "kneel_hammer_hit",
    "sit", "cheer", "sit_chair", "shrug", "cool", "dust", "lean_in", "bend_down",
    "grip_pole", "grip_point", "grip_raise", "grip_swing", "grip_hang", "grip_shield",
    "grip_two", "grip_sign", "grip_box", "grip_shoulder", "grip_push",
}

_VALID_MOVE_IDS: set[str] = {
    "walk/A", "walk/B", "walk/C", "walk/sad", "walk/skip", "walk/pace",
    "run/A", "run/B", "run/C", "sit/A", "sit/B", "sit/C",
    "wait/A", "wait/B", "wait/C", "kneel/A", "kneel/B", "kneel/C",
    "jump/A", "jump/B", "jump/C", "turn/A", "turn/B", "turn/C", "idle/A", "idle/B",
    "react/dance", "react/sob", "react/sigh", "react/stomp", "react/huff", "react/fury",
    "react/knees", "react/backaway", "react/hide", "react/idea", "react/confused",
    "hammer/A", "hammer/B", "hammer/C", "push/A", "push/B", "push/C",
    "inspect/A", "inspect/B", "inspect/C", "inspect/A+props", "inspect/B+props",
    "button/A", "button/B", "button/C", "drink/A", "drink/B", "drink/C",
    "write/A", "write/B", "write/C", "phone/A", "phone/B", "phone/C", "phone/A+props", "phone/B+props",
    "eat/A", "eat/B", "desk/A", "desk/B", "lean/A", "lean/B", "lean/C",
    "cheer/A", "cheer/B", "sneak/A", "sneak/B", "sneak/C",
    "wave/A", "wave/B", "thumbs/A", "thumbs/B", "shrug/A", "shrug/B", "shrug/C",
    "facepalm/A", "facepalm/B", "phew/A", "phew/B", "whisper/A", "whisper/B",
    "laugh/A", "laugh/B", "laugh/C", "peek/A", "peek/B", "peek/C",
    "drive/A", "drive/B", "drive/C",
    "pieces/hit", "pieces/hit+props", "pieces/tap", "pieces/tap+props",
    "pieces/stroke", "pieces/stroke+props", "pieces/gotit", "pieces/gotit+props",
    "pieces/toldyou", "pieces/toldyou+props", "pieces/hop", "pieces/laugh",
}

_VALID_PROPS: set[str] = {
    "key", "coin", "bottle", "letter", "notebook", "watch", "box", "phone",
    "pen", "sword", "net", "bowl", "tea", "fish", "wage", "khata",
}

_VALID_FACES: set[str] = {
    "k:standard", "k:open", "k:happy", "k:sad", "k:angry", "k:surprised", "k:smirk",
    "delight", "omg", "rage", "evil", "sus", "awkward", "proud", "cool", "confused", "terrified",
}


def _sanitize_v11_pose(raw_pose: str | None) -> str:
    p = (raw_pose or "stand").strip()
    if p.startswith("m:"):
        mid = p[2:]
        if mid in _VALID_MOVE_IDS:
            return p
        base = mid.split("+")[0]
        if base in _VALID_MOVE_IDS:
            return f"m:{base}"
        return "point_out"
    if p in _VALID_STATIC_POSES:
        return p
    return "point_out"


def _sanitize_v11_face(raw_face: str | None, *, is_punch: bool = False) -> str:
    f = (raw_face or "k:standard").strip()
    if f in _VALID_FACES:
        # Hold jawdrop/scream off calm dialogue; allow omg/delight/surprised cleanly
        return f
    return choose_v11_story_face(f, is_punch=is_punch)


def _sanitize_v11_puppet(raw_puppet: str | None, name: str = "", topic: str = "") -> str:
    rp = (raw_puppet or "").strip()
    if rp.startswith("form:") and rp[5:] in {"standard", "dad", "lady", "kid", "elder"}:
        return rp
    short = rp[5:] if rp.startswith("cast:") else rp
    if short in _VALID_CAST_NAMES and short != "police":
        return f"cast:{short}"
    if short == "police":
        return "cast:police_inspector"
    p, _ = resolve_v11_puppet(name or short, topic=topic)
    return p


def _find_word_span_for_window(
    words_list: list[dict[str, Any]],
    t0: float,
    t1: float,
) -> list[int] | None:
    if not words_list:
        return None
    hits = [i for i, w in enumerate(words_list) if float(w["e"]) > t0 and float(w["s"]) < t1]
    if not hits:
        return None
    return [hits[0], hits[-1]]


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
    blueprint_place: dict[str, Any] | None = None,
) -> str:
    """Author a story-tailored PBR `sets/<place>.js` module via LLM following `CB_RULES` & `look3d.mjs`."""
    has_key = bool(settings and (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key))
    if not has_key:
        return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)

    timings_by_id = {t["beat_id"]: t for t in (beat_timings or [])}
    beat_summary = "\n".join(
        f"- {b.beat_id} [{b.setting}] t={timings_by_id.get(b.beat_id, {}).get('start_sec', '?')}..{timings_by_id.get(b.beat_id, {}).get('end_sec', '?')}s: "
        f"{b.narration} | objs={b.story_objects} | act={b.action}"
        for b in beat_hints
    )
    bp_props = (blueprint_place or {}).get("props") or []
    bp_events = (blueprint_place or {}).get("animated_events") or []
    bp_brief = str((blueprint_place or {}).get("set_brief") or "").strip()
    props_contract = "\n".join(
        f"  - anchors.{p.get('name')}: pos={p.get('pos')} | desc={p.get('desc')}"
        + (f" | canvas_text={json.dumps(p.get('canvas_text'))}" if p.get("canvas_text") else "")
        for p in bp_props if isinstance(p, dict) and p.get("name")
    )
    events_contract = "\n".join(
        f"  - t={ev.get('t0')}..{ev.get('t1')}s: target={ev.get('target')} | behavior={ev.get('behavior')} | {ev.get('detail', '')}"
        for ev in bp_events if isinstance(ev, dict)
    )
    repair_blk = f"\nFIX THIS PREVIOUS JS SYNTAX/RUNTIME ERROR OR CRITIQUE:\n{error_feedback}\n" if error_feedback else ""
    light_mode = str(place_spec.get("light") or (blueprint_place or {}).get("light") or "day")
    sky_kind = str(place_spec.get("sky_kind") or (blueprint_place or {}).get("sky_kind") or "clear-day")
    indoor_flag = light_mode == "interior" or any(w in place_key for w in ("room", "office", "police", "desk", "interior", "notebook", "shop", "lab", "court"))

    prompt = f"""You are the Lead 3D Set Builder for RicksClips V1.1 Three.js engine (`templates/threejs_film/look3d.mjs`).
Write ONE complete, rich, bug-free ES module `export function build(THREE, scene, film, ctx)` for place "{place_key}" (light="{light_mode}", sky_kind="{sky_kind}", indoor={str(indoor_flag).lower()}).

STORY PREMISE: {script.topic}
SET ART DIRECTION: {bp_brief or place_spec.get('kind', 'scene')}
SPOKEN BEATS IN THIS PLACE:
{beat_summary}

EXACT WORLD PROPS & ANCHOR CONTRACT (MUST BUILD EVERY ONE AT ITS EXACT [x, y, z] & REGISTER IN `anchors` + SET `mesh.name = '<prop_name>'`!):
{props_contract or '  - Build 3-5 story-specific multi-part hero objects around [-0.9..1.2, 0.7..2.4, 0..2.2] matching the beats above.'}

TIMED ANIMATION EVENTS IN `update(f, t)` (USING EXACT SCENE SECONDS `t`):
{events_contract or '  - Animate story state transitions, rotating dials/wheels, glowing parts, or dynamic CanvasTexture redraws synced to the beat seconds above!'}
{repair_blk}
MANDATORY TECHNICAL & QUALITY RULES (FOLLOW 100%):
1. **THREE.JS Y-UP vs PLAN Z-UP AXES (CRITICAL SO CARS/SIGNS STAND UPRIGHT!):**
   - `ctx.B2T([x, y, z])` maps plan `[x, y, z]` (`z = height UP`, `y = depth AWAY`) -> Three.js `[x, z, -y]`.
   - `new THREE.BoxGeometry(width_X, height_Y_UP, depth_Z)` puts **height second**! Ground slab MUST be `BoxGeometry(18, 0.2, 18)` at `B2T([0, 6, -0.1])`. Parked vehicles MUST sit sideways along X: `car chassis = BoxGeometry(3.5, 0.55, 1.60)` at `B2T([2.15, 2.05, 0.0])` (so near bumper/side sits at `y = 1.25..2.85`, NEVER sticking forward into `y < 1.25`!), NOT `BoxGeometry(1.75, 0.55, 3.8)`!
   - Children inside a `THREE.Group` already positioned with `B2T(...)` use **Three.js `(x, height_up, -y)`**, NOT `(x, y, height_up)`! Example: vertical pole `pos.set(0, 1.4, 0)`, sign board `pos.set(0, 2.5, 0.04)`, sideways car wheels at `(±1.15, 0.34, ±0.82)` with `wheelGeo.rotateX(Math.PI / 2)`.
   - NEVER pass 3 numbers `B2T(x, y, z)` and NEVER `...B2T(...)` — always `mesh.position.copy(B2T([x, y, z]))`!
2. **OPEN ACTOR STAGE CORRIDOR (CRITICAL COLLISION RULE):** NEVER place vehicles, tables, desks, raised curbs, or solid obstacles inside the actor standing corridor `x in [-1.25, 0.35], y in [-1.2, 1.15]` or camera corridors (`y < 0`)! ALL ground/sidewalk slabs in front (`y < 2.2`) MUST have their TOP surface strictly at **`z = 0.0`** (`BoxGeometry(w, 0.2, d)` placed at `B2T([x, y, -0.1])`, NEVER `z > 0`!) so character feet and tires sit cleanly ON TOP of the floor, never clipped by a raised curb! Place large vehicles/desks cleanly to the RIGHT-BACK (`x >= 2.0, y >= 2.05` sideways along X!) or behind actors at `y >= 2.25`! Put room walls behind characters at `y >= 4.2` and flanking walls at `x = +/-5.0`, with smooth matte `toon('#f2efe8')` ceiling at `z = 5.8` if indoors.
3. Exact `look3d.mjs` + `sculpt3d.mjs` signatures (MUST follow EXACT argument types!):
   - `const {{ B2T, toon, pbr, relief, sky, trees, fx, sculpt, partFx }} = ctx;`
   - **`relief(kind, hex, opts)`**: 1st arg MUST be a preset string `'stone'|'cobble'|'brick'|'wood'|'mud'|'bark'|'grass'|'tile'|'plaster'`, 2nd arg hex `'#888888'`, 3rd optional `{{ scale: 1.4 }}`.
   - **`pbr.metal(preset)`**: arg MUST be a preset string `'iron'|'steel'|'bronze'|'gold'|'brass'|'wet'` — NEVER pass an object `{{...}}`!
    - **NEVER TELEPORT PROPS TO `z=0` OR USE `anchors.*[1]` AS HEIGHT (`Y`):** Store `const fooBase = B2T(anchors.foo);` and ONLY animate by offsetting from `fooBase` (e.g. `foo.group.position.x = fooBase.x + Math.sin(t * 2) * 0.18;`), **NEVER** assign `foo.group.position.z = Math.sin(...)` (that puts the prop at `z=0` right in front of the camera lens blocking the actor's face!).
   - **NEVER FLOAT OR USE `anchors.*[1]` AS VERTICAL HEIGHT (`Y`):** `ctx.B2T([x, y, z])` maps plan `[x, y, z]` (`y = depth away`, `z = height above floor`) -> Three.js `[x, z, -y]`. In `update(f, t)`, if you animate a group placed via `B2T(anchors.foo)`, NEVER write `foo.position.y = anchors.foo[1]` (that lifts it 2m into the sky!) — vertical base is `anchors.foo[2] || 0` (`y = 0` on the ground!).
   - **`ctx.sculpt` Curved/Beveled Grounded Builders (USE THESE INSTEAD OF RAW BOXES/SPHERES!):**
     - **Animal / Bird / Emu / Ostrich:** `const bird = sculpt.bird({{ scale: 1.0, bodyColor: '#46372d' }}); bird.group.position.copy(B2T([x, y, 0])); scene.add(bird.group);` -> grounded toes at `y=0`, curved Lathe body + Tube neck + expressive eyes + `bird.step(t, 7.0)` walk animation!
     - **Military / Cargo Truck:** `const trk = sculpt.truck({{ color: '#4d5d2b', label: 'ARMY' }}); trk.group.position.copy(B2T([x, y, 0])); scene.add(trk.group);` -> cab + windshield + wood bed + headlights + 6 MakeWheels flush on `y=0`!
     - **Car / Sedan:** `const car = sculpt.sedan({{ color: '#3b78b8' }}); car.group.position.copy(B2T([2.15, 2.05, 0])); scene.add(car.group);` -> sculpted ExtrudeGeometry body, 5-spoke wheels, red valve stem, `car.setChalkProgress(0..1)` & `car.quiverAt(f, hitFrame)`!
     - **Newspaper / Breaking News / Media Signboard:** `const board = sculpt.newsBoard({{ headline: 'EMU WAR!', subhead: 'ARMY SURRENDERS', tag: 'PRESS' }}); board.group.position.copy(B2T([x, y, 0])); scene.add(board.group);` -> grounded easel + `512x640` front-page CanvasTexture + `board.redraw(...)`!
     - **Fence / Barrier:** `const fnc = sculpt.fence({{ length: 3.2, panels: 4 }}); fnc.group.position.copy(B2T([x, y, 0])); scene.add(fnc.group);` -> `fnc.setBuiltProgress(0..1)` to rise smoothly on construction beats!
     - **Supply / Prop Crate:** `const crt = sculpt.crate({{ label: 'AMMO', color: '#9a6534' }}); crt.group.position.copy(B2T([x, y, 0])); scene.add(crt.group);`
     - **Live telemetry / monitor / kiosk:** `const kiosk = sculpt.kioskScreen({{ title: 'SCANNER', lines: ['NO VIOLATION'], accent: '#0ea5e9' }}); kiosk.group.position.copy(B2T([x, y, 0]));` (`kiosk.redraw(...)` inside `update`!)
     - **Parking meter / dial pole:** `const meter = sculpt.parkingMeter({{ label: '2H LIMIT' }}); meter.group.position.copy(B2T([x, y, 0]));`
     - **Desk / beveled block:** `sculpt.desk({{ color: '#9c6b3e' }})` and `sculpt.extrudeBox(w, h, d, r, mat)` for custom curved shapes!
     - **Spring impact recoil inside `update(f, t)`:** `sculpt.quiverMesh(mesh, f, hitFrame, amp)` and highlight pulses via `partFx.strongBlink(f, {{ f0, n: 3, len: 8 }})`!
   - **BEAT-BY-BEAT PROP VISIBILITY & MOTION (SO SCENES EVOLVE WITH THE STORY!):** Toggle story-specific props inside `update(f, t)` by beat timestamp (`t >= beatStart`), e.g. hide Beat 3's `newsBoard` until Beat 3 (`newsBoard.visible = t >= 8.0`), animate `fence.setBuiltProgress(...)` on fencing beats, move birds/vehicles smoothly along `x` while staying grounded (`y = 0`), instead of leaving one static crate frozen for all beats!
   - **CRITICAL EXACT RETURN VALUES (NEVER `.group` ON `sky.clouds` OR `[0]` ON `B2T`!):**
     - `const clouds = sky.clouds({{ kind: {json.dumps(sky_kind)}, seed: 5 }});` -> **ALREADY adds to `scene`** and returns a `THREE.Group` directly! Use `clouds.position.x = ...`, **NEVER** `clouds.group` and **NEVER** `scene.add(clouds.group)`!
     - `trees.tree({{ kind: 'oak'|'cypress'|'olive'|'blossom', at: [x, y, 0], seed: N, height: 6.2 }})` -> **ALREADY adds to `scene`** directly!
     - `B2T([x, y, z])` returns a **`THREE.Vector3`** (`B2T(...).x`, `.y`, `.z`) — **NEVER** write `B2T(...)[0]`!
     - Painted metals/cars/plastics use `toon('#5b9bd5')`.
     - If you use `sculpt.sedan(...)`, use **`sedanObj.heroWheel`**, **`sedanObj.setChalkProgress(0..1)`**, and **`sedanObj.quiverAt(f, hitFrame)`** directly — do NOT spawn a second disconnected cylinder wheel floating on the street!
     - Never add `THREE.BackSide` ink shells or raw single-box placeholders.
4. Dynamic 2D Illustrations (`THREE.CanvasTexture`): Whenever a prop has `canvas_text`, signage, dials, clocks, screens, tickets, or notebooks (and not already drawn via `sculpt.kioskScreen`), draw a crisp high-res `512x320` or `512x512` `CanvasTexture` (`colorSpace = THREE.SRGBColorSpace`, `MeshBasicMaterial({{ map: tex, toneMapped: false, side: THREE.DoubleSide }})`), AND redraw inside `update(f, t)` when its visual phase changes (remembering `tex.needsUpdate = true` only when state changes)!
5. Guard against NaN or zero-scale (`scale.setScalar(Math.max(0.01, ...))`), never use external image URLs (`fetch`/textures must be procedural or `ctx.*`), and return `{{ anchors: {{ center: [0, 0.5, 0], ...all prop coordinates... }}, update: (f, t) => {{ ... }} }}`.
6. Output ONLY raw valid JavaScript ES module code starting with `export function build(THREE, scene, film, ctx) {{` — zero markdown prose."""

    router = LLMRouter(settings)  # type: ignore[arg-type]
    try:
        raw, _ = router.complete_text(
            "Output strictly executable browser ES module JS for Three.js r165 using ctx.sculpt, ctx.partFx, ctx.relief, ctx.pbr, ctx.trees, ctx.sky, and CanvasTexture. No markdown prose.",
            prompt,
        )
        code = _JS_FENCE_RE.sub(lambda m: m.group(1), raw).strip()
        if "```" in code:
            m = _JS_FENCE_RE.search(raw)
            if m:
                code = m.group(1).strip()
        if code.lstrip().startswith("{"):
            try:
                wrapped = json.loads(code)
                if isinstance(wrapped, dict):
                    for k in ("module", "code", "js", "script"):
                        if isinstance(wrapped.get(k), str) and "export function build" in wrapped[k]:
                            code = wrapped[k].strip()
                            break
            except Exception:
                pass
        if "export function build" not in code or ("ctx.B2T" not in code and "B2T" not in code):
            return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
        if "relief(" not in code and "pbr.metal(" not in code and "toon(" not in code:
            return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
        # Sanitize common Three.js API mistakes (clouds.group / B2T(...)[0] / anchors.*[1] float / bare position.z overwrite)
        code = re.sub(r"scene\.add\(\s*([A-Za-z_]\w*)\.group\s*\)\s*;?", lambda m: "" if "cloud" in m.group(1).lower() else m.group(0), code)
        code = re.sub(r"\b(clouds\w*)\.group\b", r"\1", code)
        code = re.sub(r"B2T\(([^)]+)\)\[0\]", r"B2T(\1).x", code)
        code = re.sub(r"B2T\(([^)]+)\)\[1\]", r"B2T(\1).y", code)
        code = re.sub(r"B2T\(([^)]+)\)\[2\]", r"B2T(\1).z", code)
        code = re.sub(r"\.position\.y\s*=\s*anchors\.([A-Za-z_]\w*)\[1\]", r".position.y = (anchors.\1[2] || 0)", code)
        # Prevent `.position.z = Math.sin(...)` from overwriting B2T depth & teleporting props in front of camera at z=0!
        code = re.sub(
            r"([A-Za-z_]\w*(?:\.group)?)\.position\.z\s*=\s*Math\.(?:sin|cos)\([^;]+\)\s*[^;]*;",
            r"/* depth z locked at B2T anchor */ \1.rotation.y = Math.sin(t * 1.4) * 0.04;",
            code,
        )
        return code
    except Exception:
        return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
    finally:
        router.close()


def _author_v11_episode_blueprint(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    words_list: list[dict[str, Any]],
    total_end_sec: float,
    settings: Settings,
) -> dict[str, Any] | None:
    """Invoke the LLM Film & Camera Director to plan per-story places, named props, IK targets, & word-synced shots."""
    beat_map = {b.beat_id: b for b in script.beats}
    beat_lines: list[str] = []
    for ab in aligned_beats:
        sb = beat_map.get(ab.beat_id)
        w_toks = " ".join(f"{w.word}@{round(w.start, 2)}s" for w in (ab.words or [])[:22])
        beat_lines.append(
            f"- {ab.beat_id} [{ab.start_sec:.2f}s..{ab.end_sec:.2f}s, speak={getattr(sb, 'speak_mode', 'narrator') if sb else 'narrator'}]: "
            f"{sb.narration if sb else ''}\n  caption={getattr(sb, 'caption', '') if sb else ''} | objects={getattr(sb, 'story_objects', []) if sb else []} | words=[{w_toks}]"
        )
    cast_lines = []
    for cs in (script.beats[0].cast if script.beats and script.beats[0].cast else []):
        cast_lines.append(f"{cs.name} (role={getattr(cs, 'role', '')}, shirt={getattr(cs, 'shirt_style', '')}, hat={getattr(cs, 'hat', '')})")

    prompt = f"""You are the Lead Director, Animator & Camera Director of a RicksClips / @notsodumbtoons viral Short.
Convert THIS EXACT STORY + AUDIO WORD TIMINGS into a complete shot-by-shot JSON directing blueprint so EVERY action, prop detail, camera cut/glide, and closeup synchronizes cleanly to the exact spoken words!

TOPIC: {script.topic}
TOTAL DURATION: {total_end_sec:.2f}s (fps=30)
SCRIPT CHARACTERS: {', '.join(cast_lines) or 'Hero, Companion'}

EXACT TIMED BEATS & WORDS:
{chr(10).join(beat_lines)}

AVAILABLE PUPPETS (choose exact names — NEVER use `police_inspector` unless the story has police!):
form:standard, khoddeder2, farmer, scout, aviator, knight, sheriff, outlaw, police_inspector, mechanic, burglar, scientist, doctor, dokandar, chacha, soccermom, judge, construction, chef, scholar, cowboy, ninja, wizard, robot, alien

AVAILABLE KINETIC MOVES (`m:<id>`) & IK POSES (PREFER `m:pieces/*` FOR OBJECT CONTACT!):
- **Frame-Synced Object Contact Moves (`hand_at_prop` locks tip to prop surface):**
  - `m:pieces/stroke+props` (live chalking, wiping, drawing, marking along surface!)
  - `m:pieces/tap+props` (exact double-tap / inspection / gauge-check on two spoken beats!)
  - `m:pieces/hit+props` (windup, strike arc, palm/tool impact slap/stamp on prop!)
  - `m:pieces/gotit+props` (quiet aha / realisation chin-tap beat!)
  - `m:pieces/toldyou+props` (calm smug payoff finale!)
  - `m:pieces/hop+props`, `m:pieces/laugh+props`
- **General Kinetic Moves:** `m:inspect/A+props`, `m:inspect/B+props`, `m:write/A`, `m:write/B`, `m:phone/A`, `m:whisper/A`, `m:peek/A`, `m:shrug/A`, `m:cheer/A`, `m:wait/B`, `m:sneak/A`, `m:react/idea`, `m:react/backaway`, `m:react/stomp`, `m:react/fury`, `m:facepalm/A`, `m:hammer/A`, `m:kneel/B`, `m:push/A`, `m:walk/A`, `m:walk/B`, `m:run/A`, `m:lean/A`, `m:desk/A`
- IK Poses: `stand`, `hold_out`, `hold_up`, `point_out`, `hands_hips`, `bend_down`, `kneel_work`, `write`, `knock`, `hold_watch`, `press_watch`, `lean_in`, `shrug`, `flinch`, `cheer`, `sit_chair`, `cool`
- Held Props (`prop`): key, coin, bottle, letter, notebook, watch, box, phone, pen, sword, net, bowl, tea, fish, wage, khata
- Calm Faces (`face`): `k:standard`, `k:open`, `k:happy`, `k:sad`, `k:angry`, `k:surprised`, `k:smirk` (use `omg`, `delight`, `evil` ONLY for brief <1.5s punch reactions!)

SPATIAL & CAMERA RULES:
- Plan coordinates: metres, Z up (`z=0` is ground), +Y deeper away from camera, X left(-)/right(+). Standing characters have `z=0` (`~1.75m` tall, `y` around `0.25..1.05`).
- **OPEN ACTOR STAGE CORRIDOR:** Keep standing actors inside `x in [-1.05, 0.35], y in [0.25, 1.05]`. Place large vehicles, counters, or desks cleanly to the RIGHT-BACK (`x >= 1.75, y >= 1.85`) or behind actors (`y >= 2.20`) so actors NEVER stand inside a car hull or desk! Keep interactive prop points (`front_tire`, `monitor`, `notebook`) on the actor-facing edge around `x in [0.25, 0.85], y in [1.20, 1.65]`.
- Places (`places`): Design **2 to 5** visually distinct story locations/lighting changes matching the script progression (`day`, `morning`, `golden`, `night`, `interior`).
- Props (`places[k].props`): Define EVERY physical object needed to ACT OUT the words (`emu`, `truck`, `news_board`, `fence`, `car`, `tire`, `sign`, `notebook`, `door`, `clock`, `bucket`, `monitor`, `evidence`, etc.) with exact `[x, y, z]` coordinates grounded at `z=0.0` (ground surface) and within actor reach (`0.6–1.4m` beside actors, `y=1.3..4.2`!) + `canvas_text` for any readable newspaper/sign/monitor/clock!
- Animated Story Staging (`places[k].animated_events` + `shots`): Make characters WALK between beats (`pos` changes by `0.5–1.1m` with `walk: true` on `acts`), interact with each beat's prop (`hand_at_prop`), and swap/animate props by beat timestamp (`show` / `build` / `walk` / `redraw`)!
- `shots`: **MANDATORY FULL TIMELINE COVERAGE!** Output **10 to 16 continuous sequential shots** spanning EVERY SINGLE SECOND from `0.00s` ALL THE WAY TO `{total_end_sec:.2f}s` (cover EVERY beat; final shot MUST have `"t_end": {total_end_sec:.2f}`! NEVER stop early after 2–3 shots!). Each shot `1.6s to 3.8s`.
  - Every shot has BOTH `cam_start` (`pos`, `aim`, `lens`, `hold`) AND `cam_end` (`pos`, `aim`, `lens`, `travel`) so the camera is ALWAYS moving/pushing/drifting smoothly!
  - Mix framings: mostly `W` (whole body, `cam_z ~ 1.15–1.35`, distance `2.4–3.1m`) and `M` (`cam_z ~ 1.25`, distance `2.1–2.4m`), plus **2 to 3 `O` macro close-ups (`lens: 28–38mm`, aimed straight at `prop.pos` from `y = prop_y - 1.35..1.65`)** landing ON the exact spoken proof/object word! Keep `O` shots under 22% of total runtime and make sure non-acting foreground characters are hidden (`visible: false`) or stood behind `prop.y` so no head gets closer than `1.8m` to the macro lens!
  - Use high/POV angles when looking down at objects (`cam_z ~ 1.9`, `O` framing) or low heroic angles (`cam_z ~ 0.98`) when appropriate, while keeping standing character shots at chest/eye height (`1.15–1.35m`).
  - Specify `hand_at_prop` on any act where a character inspects, touches, points at, writes on, or cleans a world prop!
  - Only set `say: true` on beats/clauses where a character is ACTUALLY speaking quoted dialogue! Narrator voiceover lines use `say: false` (mouth closed, body acting!).

Return STRICT COMPACT JSON (omit null optional keys) covering `[0.0 .. {total_end_sec:.2f}]` matching:
{{
  "camera_idea": {{"name": "...", "why": "...", "signature": "..."}},
  "actors": [
    {{"who": "actor_0", "name": "...", "puppet": "khoddeder2", "height": 1.76}},
    {{"who": "actor_1", "name": "...", "puppet": "police_inspector", "height": 1.78}}
  ],
  "places": {{
    "street_day": {{
      "light": "day",
      "sky_kind": "clear-day",
      "backdrop": 12.0,
      "set_brief": "...",
      "props": [
        {{"name": "blue_sedan", "pos": [2.15, 2.05, 0.0], "desc": "Parked light-blue retro sedan sideways along right curb"}},
        {{"name": "front_tire", "pos": [0.95, 1.32, 0.34], "desc": "Front tire facing sidewalk with white chalk smudge & red valve stem"}},
        {{"name": "parking_sign", "pos": [-1.25, 2.35, 1.55], "desc": "Metal pole sign", "canvas_text": "2 HOUR PARKING / 8AM-6PM"}}
      ],
      "animated_events": [
        {{"t0": 0.0, "t1": 2.4, "target": "front_tire", "behavior": "wipe_chalk", "detail": "White chalk smudge fades clean as hero scrubs"}}
      ]
    }}
  }},
  "shots": [
    {{
      "place": "street_day",
      "t_start": 0.0,
      "t_end": 2.4,
      "framing": "W",
      "target_prop": "front_tire",
      "subject": "actor_0",
      "cam_start": {{"pos": [-0.95, -2.05, 1.18], "aim": [-0.10, 0.95, 0.96], "lens": 24, "hold": 0.55}},
      "cam_end": {{"pos": [-0.45, -1.85, 1.16], "aim": [0.05, 1.0, 0.98], "lens": 24, "travel": 0.65}},
      "acts": [
        {{"who": "actor_0", "at_s": 0.0, "pos": [-0.35, 0.80, 0.0], "view": "34", "dir": 1, "pose": "bend_down", "face": "k:smirk", "say": false, "hand_at_prop": "front_tire"}},
        {{"who": "actor_1", "at_s": 0.0, "visible": false}}
      ],
      "fx": [{{"at_s": 1.6, "kind": "glint", "target": "front_tire"}}],
      "highlights": [{{"at_s": 1.4, "s": 0.9, "on": "front_tire", "color": ["#ffffff", "#ffd23f"], "flare": true}}]
    }}
  ]
}}"""

    router = LLMRouter(settings)
    try:
        bp, _ = router.complete_json(
            "You are a precision RicksClips 3D Film Director. Output strictly valid JSON matching the exact schema with numeric coordinates and valid pose/puppet IDs.",
            prompt,
        )
        if isinstance(bp, dict) and isinstance(bp.get("places"), dict) and bp["places"] and isinstance(bp.get("shots"), list) and len(bp["shots"]) >= 3:
            return bp
    except Exception:
        pass
    finally:
        router.close()
    return None


def _prop_footprint(prop_name: str, desc: str = "") -> tuple[float, float]:
    """Return conservative ground-plane `(half_x, half_y)` collision radii for a 3D set prop."""
    low = f"{prop_name} {desc}".lower()
    if any(k in low for k in ("car", "sedan", "truck", "van", "bus", "tank", "wagon", "train", "vehicle")):
        return (2.05, 1.05)
    if any(k in low for k in ("fence", "barrier", "wall", "railing", "hedge")):
        return (2.35, 0.45)
    if any(k in low for k in ("building", "house", "shop", "desk", "table", "counter", "stage", "stall")):
        return (1.25, 0.72)
    if any(k in low for k in ("emu", "bird", "ostrich", "horse", "cow", "animal", "lion", "dog")):
        return (0.70, 0.55)
    if any(k in low for k in ("board", "news", "sign", "kiosk", "monitor", "screen", "chalkboard")):
        return (0.78, 0.50)
    if any(k in low for k in ("tire", "wheel", "valve", "lever", "button", "knob", "switch", "notebook", "clock", "feather", "key", "book", "cup", "mug", "lamp")):
        return (0.34, 0.30)
    return (0.58, 0.48)


def _deconflict_place_props(
    raw_props: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, list[float]], dict[str, str]]:
    """Enforce zero X/Y prop-vs-prop overlap and keep actor foreground corridor clear."""
    clean_props: list[dict[str, Any]] = []
    pcoords: dict[str, list[float]] = {"center": [0.0, 0.5, 0.0]}
    descs: dict[str, str] = {}
    placed_boxes: list[tuple[float, float, float, float]] = []

    for pr in raw_props:
        if not isinstance(pr, dict) or not pr.get("name"):
            continue
        nm = str(pr["name"]).strip()
        desc = str(pr.get("desc") or "").strip()
        pos = pr.get("pos")
        if not isinstance(pos, list) or len(pos) < 3:
            pos = [0.6 if len(placed_boxes) % 2 == 0 else -0.8, 2.0 + len(placed_boxes) * 0.7, 0.0]
        try:
            px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        except Exception:
            px, py, pz = 0.0, 2.2, 0.0
        hx, hy = _prop_footprint(nm, desc)

        # Anchor bulky ground props cleanly at z=0 so nothing floats, while preserving height on small interactive targets
        is_small_reach = hx <= 0.36
        if not is_small_reach and not any(k in nm.lower() for k in ("clock", "lamp", "bulb", "sign_hang", "balloon")):
            pz = 0.0
        else:
            pz = max(0.0, min(2.4, pz))

        # Keep foreground actor stage corridor clear (`y <= 1.45` only allowed if small interactable or clear laterally)
        min_y_allowed = 2.45 if hx >= 1.8 else (1.95 if hy >= 0.5 else (1.05 if is_small_reach else 1.75))
        if py < min_y_allowed and (not is_small_reach or abs(px) < 0.20):
            py = min_y_allowed

        # Push pairwise prop overlaps apart in depth (+Y) or laterally
        for _ in range(12):
            hit = next(
                (
                    (ox, oy, ohx, ohy)
                    for ox, oy, ohx, ohy in placed_boxes
                    if abs(px - ox) < (hx + ohx + 0.45) and abs(py - oy) < (hy + ohy + 0.40)
                ),
                None,
            )
            if not hit:
                break
            ox, oy, ohx, ohy = hit
            if abs(px) <= 1.2 and (ox * px >= 0):
                px = round(-px if abs(px) > 0.4 else (ohx + hx + 0.55 if ox <= 0 else -(ohx + hx + 0.55)), 2)
            else:
                py = round(max(py + 0.95, oy + hy + ohy + 0.50), 2)

        final_pos = [round(px, 3), round(py, 3), round(pz, 3)]
        placed_boxes.append((final_pos[0], final_pos[1], hx, hy))
        pcoords[nm] = final_pos
        descs[nm] = desc
        clean_props.append({**pr, "name": nm, "pos": final_pos})
    return clean_props, pcoords, descs


def _push_actor_clear_of_props(
    pos_xyz: list[float],
    pcoords: dict[str, list[float]],
    prop_descs: dict[str, str],
) -> list[float]:
    """Keep character inside open stage `[x in -1.45..0.85, y in 0.22..1.35]` outside every prop footprint."""
    ax = round(max(-1.45, min(0.85, float(pos_xyz[0]))), 3)
    ay = round(max(0.22, min(1.35, float(pos_xyz[1]))), 3)
    az = max(0.0, min(0.8, float(pos_xyz[2])))
    for p_nm, p_pt in pcoords.items():
        if p_nm == "center":
            continue
        hx, hy = _prop_footprint(p_nm, prop_descs.get(p_nm, ""))
        if abs(ax - p_pt[0]) < (hx + 0.46) and abs(ay - p_pt[1]) < (hy + 0.46):
            front_y = p_pt[1] - (hy + 0.52)
            if front_y >= 0.22:
                ay = round(min(1.25, front_y), 3)
            else:
                side_x = (p_pt[0] - hx - 0.52) if p_pt[0] >= ax else (p_pt[0] + hx + 0.52)
                if -1.45 <= side_x <= 0.85:
                    ax = round(side_x, 3)
                else:
                    ay = 0.22
    return [ax, ay, az]


def _compile_blueprint_to_film_package(
    bp: dict[str, Any],
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    words_list: list[dict[str, Any]],
    total_end_sec: float,
    settings: Settings,
) -> tuple[dict[str, Any], dict[str, str], list[dict[str, Any]]] | None:
    """Compile an LLM Episode Blueprint into validated RicksClips `(film_dict, set_modules, words_list)`."""
    raw_actors = bp.get("actors") or []
    cast: dict[str, dict[str, Any]] = {}
    used_puppets: set[str] = set()
    for idx, act_spec in enumerate(raw_actors[:6]):
        if not isinstance(act_spec, dict):
            continue
        who = str(act_spec.get("who") or f"actor_{idx}").strip() or f"actor_{idx}"
        puppet = _sanitize_v11_puppet(act_spec.get("puppet"), str(act_spec.get("name") or ""), script.topic)
        if puppet == "cast:business" and not any(k in (script.topic or "").lower() for k in ("stock", "trade", "wall street", "crypto")):
            puppet = "form:standard"
        if puppet in used_puppets:
            for alt, _ in _BG_CROWD_ROTATION:
                if alt not in used_puppets:
                    puppet = alt
                    break
        used_puppets.add(puppet)
        try:
            h = float(act_spec.get("height") or 1.76)
        except Exception:
            h = 1.76
        cast[who] = {"puppet": puppet, "height": max(1.15, min(2.05, round(h, 2))), "heads_tall": 2.9}
    if not cast:
        cast["actor_0"] = {"puppet": "cast:khoddeder2", "height": 1.76, "heads_tall": 2.9}
    primary_who = next(iter(cast.keys()))
    full_story_low = (f"{script.topic} " + " ".join(b.narration for b in script.beats)).lower()
    wants_crowd = any(k in full_story_low for k in ("logon", "people", "crowd", "public", "everyone", "sab", "army", "soldiers", "villagers", "media", "city", "town", "park"))
    extra_whos: list[str] = []
    if wants_crowd and len(cast) < 4:
        for ex_pup, ex_h in _BG_CROWD_ROTATION:
            if ex_pup in used_puppets:
                continue
            ew = f"extra_{len(extra_whos)}"
            cast[ew] = {"puppet": ex_pup, "height": ex_h, "heads_tall": 2.9}
            used_puppets.add(ex_pup)
            extra_whos.append(ew)
            if len(extra_whos) >= 2:
                break

    raw_places = bp.get("places") or {}
    places: dict[str, dict[str, Any]] = {}
    place_specs: dict[str, dict[str, Any]] = {}
    prop_coords_by_place: dict[str, dict[str, list[float]]] = {}
    prop_descs_by_place: dict[str, dict[str, str]] = {}

    for pkey_raw, pinfo in raw_places.items():
        if not isinstance(pinfo, dict):
            continue
        pkey = re.sub(r"[^a-zA-Z0-9_]+", "_", str(pkey_raw).strip()).strip("_").lower() or f"place_{len(places) + 1}"
        light = str(pinfo.get("light") or "day").lower()
        if light not in ("day", "morning", "golden", "night", "interior"):
            light = "day"
        sky_kind = str(pinfo.get("sky_kind") or ("night-storm" if light == "night" else ("dusk-storm" if light == "golden" else "clear-day"))).lower()
        if sky_kind not in ("clear-day", "dusk-storm", "night-storm"):
            sky_kind = "clear-day"
        try:
            bdrop = float(pinfo.get("backdrop") or (7.5 if light == "interior" else 13.0))
        except Exception:
            bdrop = 12.0
        clean_props, pcoords, pdescs = _deconflict_place_props(pinfo.get("props") or [])
        places[pkey] = {
            "set": pkey,
            "light": light,
            "sky_kind": sky_kind,
            "backdrop": max(5.0, min(24.0, bdrop)),
        }
        place_specs[pkey] = {
            **pinfo,
            "props": clean_props,
            "kind": "interior" if light == "interior" else "street",
            "light": light,
            "sky_kind": sky_kind,
        }
        prop_coords_by_place[pkey] = pcoords
        prop_descs_by_place[pkey] = pdescs

    if not places:
        return None
    # If LLM emitted only 1 place for a >= 5 beat story, synthesize a distinct visual chapter place so scenery/lighting evolves
    if len(places) == 1 and len(aligned_beats) >= 5 and len(bp.get("shots") or []) >= 2:
        only_key = next(iter(places.keys()))
        mid_key = f"{only_key.rsplit('_', 1)[0]}_golden" if not only_key.endswith("_golden") else f"{only_key.rsplit('_', 1)[0]}_morning"
        mid_light = "golden" if places[only_key]["light"] != "golden" else "morning"
        mid_sky = "dusk-storm" if mid_light == "golden" else "clear-day"
        places[mid_key] = {
            "set": mid_key,
            "light": mid_light,
            "sky_kind": mid_sky,
            "backdrop": places[only_key]["backdrop"],
        }
        place_specs[mid_key] = {
            **place_specs[only_key],
            "light": mid_light,
            "sky_kind": mid_sky,
            "set_brief": f"{place_specs[only_key].get('set_brief', '')} (dramatic {mid_light} hour progression)",
        }
        prop_coords_by_place[mid_key] = dict(prop_coords_by_place[only_key])
        prop_descs_by_place[mid_key] = dict(prop_descs_by_place[only_key])

    default_pkey = next(iter(places.keys()))
    raw_pkey_map = {str(k).strip().lower(): re.sub(r"[^a-zA-Z0-9_]+", "_", str(k).strip()).strip("_").lower() for k in raw_places}

    takes: list[dict[str, Any]] = []
    acts: list[dict[str, Any]] = []
    hand_at_list: list[dict[str, Any]] = []
    fx_list: list[dict[str, Any]] = []
    highlights_list: list[dict[str, Any]] = []
    moods_list: list[dict[str, Any]] = []
    kicks_list: list[dict[str, Any]] = []
    transitions_list: list[dict[str, Any]] = []
    sentences: list[dict[str, Any]] = []

    raw_shots = sorted(
        [s for s in (bp.get("shots") or []) if isinstance(s, dict)],
        key=lambda s: float(s.get("t_start") or 0.0),
    )
    if not raw_shots:
        return None

    # Guarantee 100% timeline coverage [0.00 .. total_end_sec] even if the LLM truncated early at ~9s
    last_cov_s = max((float(s.get("t_end") or 0.0) for s in raw_shots), default=0.0)
    if last_cov_s < total_end_sec - 1.5:
        beat_map_bp = {b.beat_id: b for b in script.beats}
        place_keys_list = list(places.keys())
        cast_keys_list = list(cast.keys())
        alt_poses = ["m:inspect/A+props", "point_out", "m:write/A", "hands_hips", "lean_in", "m:react/idea", "hold_out", "m:react/stomp"]
        alt_faces = ["k:standard", "k:smirk", "k:angry", "k:surprised", "k:happy", "k:open"]
        alt_frames = ["W", "M", "W", "O", "W", "M"]
        for b_idx, ab in enumerate(aligned_beats):
            b_st = max(last_cov_s, float(ab.start_sec))
            b_en = float(ab.end_sec)
            if b_en <= last_cov_s + 0.55:
                continue
            last_cov_s = b_en
            sb = beat_map_bp.get(ab.beat_id)
            pk_use = place_keys_list[min(len(place_keys_list) - 1, (b_idx * len(place_keys_list)) // max(1, len(aligned_beats)))]
            pc_use = prop_coords_by_place.get(pk_use, {"center": [0.45, 1.35, 0.6]})
            prop_names = [pn for pn in pc_use if pn != "center"]
            t_prop = prop_names[b_idx % len(prop_names)] if prop_names else "center"
            narr_low = (sb.narration if sb else "").lower()
            is_dlg = bool(sb and sb.speak_mode == "dialogue")
            is_final = b_idx >= len(aligned_beats) - 1
            fr_pick = "M" if is_final else alt_frames[b_idx % len(alt_frames)]
            # Match actor to cop/warden vs driver keywords when second character exists
            subj_pick = primary_who
            if len(cast_keys_list) > 1 and any(k in narr_low for k in ("warden", "officer", "police", "cop", "inspector", "stood up", "uv", "pen", "clipboard", "bench")):
                subj_pick = cast_keys_list[1]
            second_who = next((w for w in cast_keys_list if w != subj_pick), None)
            pos_main = [-0.45, 0.78, 0.0] if subj_pick == primary_who else [-1.05, 0.85, 0.0]
            syn_pose = alt_poses[b_idx % len(alt_poses)]
            if any(k in narr_low for k in ("chalk", "wipe", "scrub", "draw", "scribbl", "mark", "write", "sign")):
                syn_pose = "m:pieces/stroke+props"
            elif any(k in narr_low for k in ("tap", "scan", "point", "inspect", "meter", "valve", "check", "rim", "tire")):
                syn_pose = "m:pieces/tap+props"
            elif any(k in narr_low for k in ("slap", "slam", "hit", "stamp", "bang", "ticket")):
                syn_pose = "m:pieces/hit+props"
            elif any(k in narr_low for k in ("realiz", "aha", "idea", "clue", "knew", "caught")):
                syn_pose = "m:pieces/gotit+props"
            elif is_final:
                syn_pose = "m:pieces/toldyou+props"
            syn_acts: list[dict[str, Any]] = [
                {
                    "who": subj_pick,
                    "at_s": round(b_st, 3),
                    "pos": pos_main,
                    "view": "34",
                    "dir": 1 if pos_main[0] < 0 else -1,
                    "pose": syn_pose,
                    "face": "k:happy" if is_final else ("k:surprised" if "uv" in narr_low or "lit" in narr_low else alt_faces[b_idx % len(alt_faces)]),
                    "say": is_dlg,
                    "hand_at_prop": t_prop if t_prop != "center" and ("aim" in narr_low or "chalk" in narr_low or "tire" in narr_low or "rim" in narr_low or "pen" in narr_low or syn_pose.startswith("m:pieces/")) else "",
                }
            ]
            if second_who:
                syn_acts.append({
                    "who": second_who,
                    "at_s": round(b_st, 3),
                    "pos": [0.15, 0.82, 0.0] if subj_pick != primary_who else [-1.15, 0.90, 0.0],
                    "view": "34",
                    "dir": -1 if subj_pick != primary_who else 1,
                    "pose": "shrug" if is_final else ("hands_hips" if b_idx % 2 == 0 else "lean_in"),
                    "face": "k:surprised" if is_final else alt_faces[(b_idx + 2) % len(alt_faces)],
                    "say": False,
                })
            # Mid-beat pose/expression beat so acting stays alive on >= 1.7s shots
            if (b_en - b_st) >= 1.7:
                syn_acts.append({
                    "who": subj_pick,
                    "at_s": round(b_st + (b_en - b_st) * 0.48, 3),
                    "pos": pos_main,
                    "view": "34",
                    "dir": 1 if b_idx % 2 == 0 else -1,
                    "pose": alt_poses[(b_idx + 3) % len(alt_poses)],
                    "face": alt_faces[(b_idx + 1) % len(alt_faces)],
                    "say": is_dlg,
                })
            raw_shots.append({
                "place": pk_use,
                "t_start": round(b_st, 3),
                "t_end": round(total_end_sec if is_final else b_en, 3),
                "framing": fr_pick,
                "target_prop": t_prop,
                "subject": subj_pick,
                "cam_start": {"hold": 0.45},
                "cam_end": {"travel": 0.58},
                "acts": syn_acts,
            })

    # Subdivide any >3.0s shot into <=2.4s dynamic sub-shots so camera travels & acting never stall
    expanded_shots: list[dict[str, Any]] = []
    for sh_raw in raw_shots:
        s_t0 = float(sh_raw.get("t_start") or 0.0)
        s_t1 = float(sh_raw.get("t_end") or (s_t0 + 2.4))
        s_dur = s_t1 - s_t0
        n_chunks = int(math.ceil(s_dur / 2.45)) if s_dur > 3.0 else 1
        if n_chunks <= 1:
            expanded_shots.append(sh_raw)
            continue
        sub_len = s_dur / n_chunks
        orig_acts = list(sh_raw.get("acts") or [])
        base_fr = str(sh_raw.get("framing") or "W").upper()
        for ci in range(n_chunks):
            c_t0 = round(s_t0 + ci * sub_len, 3)
            c_t1 = round(s_t1 if ci == n_chunks - 1 else (s_t0 + (ci + 1) * sub_len), 3)
            chunk_acts = [
                dict(a, at_s=round(max(c_t0, min(c_t1 - 0.15, float(a.get("at_s") or c_t0))), 3))
                for a in orig_acts
                if (ci == 0 and float(a.get("at_s") or c_t0) < c_t1) or (c_t0 <= float(a.get("at_s") or c_t0) < c_t1)
            ]
            c_fr = base_fr if ci == 0 else ("M" if (base_fr == "W" and ci % 2 == 1) else "W")
            expanded_shots.append({
                **sh_raw,
                "t_start": c_t0,
                "t_end": c_t1,
                "framing": c_fr,
                "acts": chunk_acts,
                "fx": sh_raw.get("fx") if ci == 0 else [],
                "highlights": sh_raw.get("highlights") if ci == 0 else [],
                "mood": sh_raw.get("mood") if ci == 0 else None,
                "kick_at_s": sh_raw.get("kick_at_s") if ci == 0 else None,
                "transition": sh_raw.get("transition") if ci == 0 else None,
            })
    raw_shots = expanded_shots

    current_take: dict[str, Any] | None = None
    current_take_start_s = 0.0
    last_pos_by_who: dict[str, list[float]] = {}
    currently_visible: dict[str, list[float]] = {}
    last_act_time_by_who: dict[str, float] = {}
    prev_cam_pos: list[float] | None = None
    prev_cam_aim: list[float] | None = None
    prev_t_start = -1.0
    o_frames_used = 0.0
    max_cuts_allowed = max(1, int(total_end_sec * 0.78 / 10.0))

    for s_idx, sh in enumerate(raw_shots):
        pk_cand = raw_pkey_map.get(str(sh.get("place") or "").strip().lower(), default_pkey)
        pkey = pk_cand if pk_cand in places else default_pkey
        if len(places) == 2 and pkey == default_pkey and (len(raw_shots) // 3) <= s_idx < (2 * len(raw_shots) // 3):
            alt_keys = [k for k in places if k != default_pkey]
            if alt_keys:
                pkey = alt_keys[0]
        pcoords = prop_coords_by_place.get(pkey, {"center": [0.0, 0.5, 0.0]})
        pdescs = prop_descs_by_place.get(pkey, {})

        t_start = 0.0 if s_idx == 0 else max(prev_t_start + 0.35, float(sh.get("t_start") or (prev_t_start + 1.5)))
        if t_start >= total_end_sec - 0.3:
            break
        t_end = min(total_end_sec, max(t_start + 0.65, float(sh.get("t_end") or (t_start + 2.5))))
        dur = t_end - t_start
        prev_t_start = t_start

        framing = str(sh.get("framing") or "W").strip().upper()
        if framing not in ("W", "M", "C", "O"):
            framing = "W"
        # Convert tight face "C" closeups into "M" medium shots so heads never clip past 0.52 frame width
        if framing == "C":
            framing = "M"
        # Frame 0 RULE: always open on readable character framing (`W` or `M`), never a tight prop closeup
        if s_idx == 0 and framing == "O":
            framing = "W"
        if framing == "O":
            if (o_frames_used + dur) / max(1.0, total_end_sec) > 0.22 or s_idx == len(raw_shots) - 1:
                framing = "M"
            else:
                o_frames_used += dur

        subj_who = str(sh.get("subject") or primary_who).strip()
        if subj_who not in cast:
            subj_who = primary_who

        def _vec3(v: Any, fallback: list[float]) -> list[float]:
            if isinstance(v, list) and len(v) >= 3:
                try:
                    return [round(float(v[0]), 3), round(float(v[1]), 3), round(float(v[2]), 3)]
                except Exception:
                    pass
            return list(fallback)

        # Resolve visible actors & positions FIRST so camera calibration frames them cleanly without cropping
        seen_whos_in_shot: set[str] = set()
        shot_visible_whos: list[str] = []
        shot_visible_pos: list[list[float]] = []
        hidden_on_o: set[str] = set()
        for a_idx, raw_act in enumerate(sh.get("acts") or []):
            if not isinstance(raw_act, dict):
                continue
            who = str(raw_act.get("who") or subj_who).strip()
            if who not in cast:
                continue
            seen_whos_in_shot.add(who)
            visible = bool(raw_act.get("visible", True))
            at_s = round(max(t_start, min(t_end - 0.15, float(raw_act.get("at_s") or t_start))), 3)
            at_val: Any = 0 if (s_idx == 0 and a_idx == 0 and at_s <= 0.08) else {"s": at_s}

            if not visible:
                currently_visible.pop(who, None)
                acts.append({"who": who, "at": at_val, "visible": False})
                continue

            pos_xyz = _vec3(raw_act.get("pos"), last_pos_by_who.get(who, [-0.65 if who == primary_who else 0.35, 0.68, 0.0]))
            pos_xyz = _push_actor_clear_of_props(pos_xyz, pcoords, pdescs)
            # Keep multiple standing actors separated by >= 0.65m so bodies never intersect
            for ow, op in currently_visible.items():
                if ow != who and abs(op[0] - pos_xyz[0]) < 0.65 and abs(op[1] - pos_xyz[1]) < 0.55:
                    shift = 0.72 if pos_xyz[0] >= op[0] else -0.72
                    pos_xyz[0] = round(max(-1.45, min(0.85, op[0] + shift)), 3)
            prev_p = last_pos_by_who.get(who)
            # Ensure characters walk dynamically between beats/props instead of staying frozen on one coordinate
            if s_idx > 0 and prev_p and abs(prev_p[0] - pos_xyz[0]) <= 0.12 and abs(prev_p[1] - pos_xyz[1]) <= 0.12 and who == subj_who and at_s > 0.25:
                step_dir = -0.46 if prev_p[0] > 0.15 else 0.46
                cand_xyz = _push_actor_clear_of_props([prev_p[0] + step_dir, prev_p[1] + (0.18 if s_idx % 2 == 1 else -0.18), 0.0], pcoords, pdescs)
                if not any(abs(op[0] - cand_xyz[0]) < 0.62 and abs(op[1] - cand_xyz[1]) < 0.50 for ow, op in currently_visible.items() if ow != who):
                    pos_xyz = cand_xyz
            should_walk = bool(prev_p and (abs(prev_p[0] - pos_xyz[0]) > 0.20 or abs(prev_p[1] - pos_xyz[1]) > 0.20) and (at_s > 0.15))
            last_pos_by_who[who] = list(pos_xyz)
            currently_visible[who] = list(pos_xyz)
            if who not in shot_visible_whos:
                shot_visible_whos.append(who)
                shot_visible_pos.append(pos_xyz)

            pose = _sanitize_v11_pose(raw_act.get("pose"))
            face = _sanitize_v11_face(raw_act.get("face"), is_punch=(s_idx == len(raw_shots) - 1))
            view = str(raw_act.get("view") or "34").lower()
            if view not in ("front", "34", "side", "back"):
                view = "34"
            dir_v = -1 if int(raw_act.get("dir") or 1) < 0 else 1

            prop_name = str(raw_act.get("prop") or "").strip().lower()
            if prop_name in _VALID_PROPS and pose.startswith("m:"):
                base_id = pose[2:].split("+")[0]
                if f"{base_id}+props" in _VALID_MOVE_IDS:
                    pose = f"m:{base_id}+props"
                elif pose in ("m:write/A", "m:write/B"):
                    pose = "write"
                else:
                    pose = "hold_out"

            act_obj: dict[str, Any] = {
                "who": who,
                "at": at_val,
                "pos": pos_xyz,
                "view": view,
                "dir": dir_v,
                "pose": pose,
                "face": face,
                "visible": True,
            }
            if should_walk:
                act_obj["walk"] = True
                act_obj["move_s"] = 0.55
            if prop_name in _VALID_PROPS and not pose.startswith("m:"):
                act_obj["prop"] = prop_name
                act_obj["hand"] = "L" if str(raw_act.get("hand") or "").upper() == "L" else "R"

            if raw_act.get("say") is True:
                wspan = _find_word_span_for_window(words_list, at_s, t_end)
                if wspan:
                    act_obj["say"] = wspan

            if s_idx == len(raw_shots) - 1 and a_idx == 0:
                act_obj["punch"] = True
                act_obj["punch_s"] = 0.45

            acts.append(act_obj)
            last_act_time_by_who[who] = at_s

            hat_prop = str(raw_act.get("hand_at_prop") or "").strip()
            if hat_prop and hat_prop in pcoords:
                hp_pt = pcoords[hat_prop]
                t_f0 = int(round(at_s * 30))
                t_f1 = max(t_f0 + 8, int(round(t_end * 30)))
                if pose.startswith("m:pieces/stroke"):
                    # Emit multi-point surface sweep trajectory so chalk/tool tip rides the stroke path
                    n_seg = 4
                    span_f = max(4, (t_f1 - t_f0) // n_seg)
                    for si in range(n_seg):
                        sf0 = t_f0 + si * span_f
                        sf1 = t_f1 if si == n_seg - 1 else min(t_f1, sf0 + span_f - 1)
                        u_s = si / max(1, n_seg - 1)
                        hand_at_list.append({
                            "who": who,
                            "f0": sf0,
                            "f1": sf1,
                            "hand": "R",
                            "at": [
                                round(hp_pt[0] + (u_s - 0.5) * 0.24, 3),
                                round(hp_pt[1], 3),
                                round(max(0.15, hp_pt[2] + math.sin(u_s * math.pi) * 0.08), 3),
                            ],
                        })
                else:
                    hand_at_list.append({
                        "who": who,
                        "f0": t_f0,
                        "f1": t_f1,
                        "hand": "R",
                        "at": hp_pt,
                    })
                # Sync physical camera kicks & impact FX to pieces contact frames
                if pose.startswith("m:pieces/hit"):
                    hk_t = round(min(total_end_sec - 0.15, at_s + 1.13), 3)
                    kicks_list.append({"at": {"s": hk_t}, "amp": 0.72})
                    fx_list.append({"at": {"s": hk_t}, "kind": "dust", "pos": hp_pt})
                elif pose.startswith("m:pieces/tap"):
                    tk1 = round(min(total_end_sec - 0.20, at_s + 1.40), 3)
                    tk2 = round(min(total_end_sec - 0.10, at_s + 1.73), 3)
                    kicks_list.append({"at": {"s": tk1}, "amp": 0.34})
                    kicks_list.append({"at": {"s": tk2}, "amp": 0.42})
                    fx_list.append({"at": {"s": round(max(0.05, tk1 - 0.10), 3)}, "kind": "glint", "pos": hp_pt})

        # Ensure unseen actors in this shot are cleanly hidden, and NO visible actor stays frozen >1.9s
        if s_idx == 0:
            for cwho in cast:
                if cwho not in seen_whos_in_shot:
                    currently_visible.pop(cwho, None)
                    acts.append({"who": cwho, "at": 0, "visible": False})
        else:
            react_poses = ("lean_in", "hands_hips", "point_out", "m:wait/B", "shrug", "m:inspect/A+props")
            react_faces = ("k:standard", "k:smirk", "k:surprised", "k:open", "k:angry")
            for v_idx, (cwho, cpos) in enumerate(list(currently_visible.items())):
                if cwho not in seen_whos_in_shot and (t_start - last_act_time_by_who.get(cwho, -9.0)) >= 1.7:
                    r_at = round(t_start + 0.12 * (v_idx + 1), 3)
                    last_act_time_by_who[cwho] = r_at
                    acts.append({
                        "who": cwho,
                        "at": {"s": r_at},
                        "pos": list(cpos),
                        "view": "34",
                        "dir": 1 if cpos[0] < 0 else -1,
                        "pose": react_poses[(s_idx + v_idx) % len(react_poses)],
                        "face": react_faces[(s_idx + v_idx) % len(react_faces)],
                        "visible": True,
                    })
            if extra_whos and framing == "W" and s_idx >= 1 and len(currently_visible) < 3:
                crowd_poses = ("point_out", "m:laugh/C", "cheer", "hands_hips")
                for e_idx, ew in enumerate(extra_whos):
                    if ew in seen_whos_in_shot or ew in currently_visible:
                        continue
                    base_ex = [-1.40 if e_idx % 2 == 0 else 0.78, 1.25, 0.0]
                    ex_pos = _push_actor_clear_of_props(base_ex, pcoords, pdescs)
                    if any(abs(op[0] - ex_pos[0]) < 0.70 and abs(op[1] - ex_pos[1]) < 0.55 for op in currently_visible.values()):
                        continue
                    currently_visible[ew] = ex_pos
                    last_act_time_by_who[ew] = round(t_start + 0.1, 3)
                    acts.append({
                        "who": ew,
                        "at": {"s": round(t_start + 0.1, 3)},
                        "pos": ex_pos,
                        "view": "34",
                        "dir": 1 if ex_pos[0] < 0 else -1,
                        "pose": crowd_poses[(s_idx + e_idx) % len(crowd_poses)],
                        "face": "k:happy" if "hasi" in full_story_low or "laugh" in full_story_low else "k:open",
                        "visible": True,
                    })
                    break
            elif framing == "O":
                for ew in extra_whos:
                    if ew in currently_visible:
                        currently_visible.pop(ew, None)
                        acts.append({"who": ew, "at": {"s": round(t_start, 3)}, "visible": False})
        if not shot_visible_whos:
            shot_visible_whos = [subj_who]
            pos0 = list(currently_visible.get(subj_who) or last_pos_by_who.get(subj_who, [-0.35, 0.72, 0.0]))
            shot_visible_pos = [pos0]
            currently_visible[subj_who] = pos0
            acts.append({
                "who": subj_who,
                "at": 0 if s_idx == 0 else {"s": round(t_start, 3)},
                "pos": pos0,
                "view": "34",
                "dir": 1,
                "pose": "point_out",
                "face": "k:standard",
                "visible": True,
            })

        # Calibrate camera distance/height against ALL currently visible actors so heads NEVER exceed 0.50 frame width!
        cs = sh.get("cam_start") or {}
        ce = sh.get("cam_end") or {}
        targ_prop = str(sh.get("target_prop") or "center").strip()
        targ_xyz = pcoords.get(targ_prop, [0.45, 1.35, 0.75])
        all_vis_positions = list(currently_visible.values()) or shot_visible_pos
        cx = sum(p[0] for p in shot_visible_pos) / len(shot_visible_pos)
        cy = sum(p[1] for p in shot_visible_pos) / len(shot_visible_pos)
        if subj_who not in shot_visible_whos:
            subj_who = shot_visible_whos[0]
        shows_others = [w for w in currently_visible if w != subj_who]

        def _calibrate_station_cam(raw_cam: dict[str, Any], is_end: bool) -> tuple[list[float], list[float], int]:
            if framing == "O":
                # Keep "O" macro closeups clear of ANY visible actor foreheads even mid-travel
                has_close_actor = any(((ap[0] - targ_xyz[0]) ** 2 + (ap[1] - targ_xyz[1]) ** 2) ** 0.5 < 1.35 for ap in all_vis_positions)
                raw_p = _vec3(raw_cam.get("pos"), [targ_xyz[0] + (0.25 if is_end else -0.20), targ_xyz[1] - 1.60, max(0.76, targ_xyz[2] + 0.24)])
                dx = raw_p[0] - targ_xyz[0]
                dy = min(-1.30, raw_p[1] - targ_xyz[1])
                d = max(1.42, min(2.05, (dx * dx + dy * dy) ** 0.5))
                k = d / max(0.01, (dx * dx + dy * dy) ** 0.5)
                pos = [round(targ_xyz[0] + dx * k, 3), round(targ_xyz[1] + dy * k, 3), round(max(0.76, min(1.95, raw_p[2])), 3)]
                aim_z_o = max(targ_xyz[2], 0.72) if has_close_actor else targ_xyz[2]
                aim = [round(targ_xyz[0], 3), round(targ_xyz[1], 3), round(aim_z_o, 3)]
                lens = int(max(24, min(30 if has_close_actor else 36, float(raw_cam.get("lens") or (28 if has_close_actor else 32)))))
                min_actor_clr = max(2.12 if has_close_actor else 1.85, 0.058 * lens)
                for _ in range(10):
                    closest = min(all_vis_positions, key=lambda ap: (pos[0] - ap[0]) ** 2 + (pos[1] - ap[1]) ** 2)
                    cd = ((pos[0] - closest[0]) ** 2 + (pos[1] - closest[1]) ** 2) ** 0.5
                    if cd >= min_actor_clr:
                        break
                    pos[1] = round(pos[1] - 0.32, 3)
                return pos, aim, lens

            multi = len(all_vis_positions) > 1
            if framing == "W":
                base_d = 3.30 if multi else 2.90
                aim_z = 1.08
                cam_z_def = 1.26
                lens = 24
            else:  # "M" medium
                base_d = 2.62 if multi else 2.42
                aim_z = 1.20
                cam_z_def = 1.28
                lens = int(max(22, min(25, float(raw_cam.get("lens") or 24))))

            if is_end:
                base_d = max(2.22, base_d - 0.14)
            default_az = (0.78 if is_end else -0.78) if s_idx % 2 == 0 else (-0.78 if is_end else 0.78)
            raw_p = _vec3(raw_cam.get("pos"), [cx + default_az, cy - base_d, cam_z_def])
            dx = raw_p[0] - cx
            dy = min(-1.35, raw_p[1] - cy)
            cur_d = (dx * dx + dy * dy) ** 0.5
            if cur_d < base_d * 0.92 or cur_d > base_d * 1.25:
                scale = base_d / max(0.01, cur_d)
                dx *= scale
                dy *= scale
            cz = round(max(1.10, min(1.38, raw_p[2])), 3)
            pos = [round(cx + dx, 3), round(cy + dy, 3), cz]
            # Push camera back until EVERY visible actor sits >= 2.22m away (`head width <= 0.44`)
            min_safe_d = max(2.22, 0.056 * lens)
            closest = min(all_vis_positions, key=lambda ap: (pos[0] - ap[0]) ** 2 + (pos[1] - ap[1]) ** 2)
            cd = ((pos[0] - closest[0]) ** 2 + (pos[1] - closest[1]) ** 2) ** 0.5
            if cd < min_safe_d:
                ux = (pos[0] - closest[0]) / max(0.01, cd)
                uy = min(-0.55, (pos[1] - closest[1]) / max(0.01, cd))
                un = (ux * ux + uy * uy) ** 0.5
                pos[0] = round(closest[0] + ux / un * min_safe_d, 3)
                pos[1] = round(closest[1] + uy / un * min_safe_d, 3)
            # Clamp aim strictly near character center `cx` so off-side props NEVER pull characters out of frame
            raw_aim_x = cx if multi else (cx * 0.88 + targ_xyz[0] * 0.12 if targ_prop != "center" else cx)
            aim_x = round(max(cx - 0.14, min(cx + 0.14, raw_aim_x)), 3)
            aim = [aim_x, round(cy + 0.15, 3), aim_z]
            return pos, aim, lens

        c0_pos, c0_aim, c0_lens = _calibrate_station_cam(cs, False)
        step_dist = (sum((a - b) ** 2 for a, b in zip(prev_cam_pos, c0_pos)) ** 0.5) if prev_cam_pos else 0.0
        need_new_take = current_take is None or current_take["place"] != pkey
        if not need_new_take and step_dist > 1.35 and len(takes) < max_cuts_allowed and (t_start - current_take_start_s) >= 4.0:
            need_new_take = True
        if need_new_take:
            current_take = {"id": f"t{len(takes) + 1}", "place": pkey, "stations": []}
            takes.append(current_take)
            current_take_start_s = t_start
            prev_cam_pos = None
            prev_cam_aim = None
            step_dist = 0.0
        elif prev_cam_pos is not None and step_dist > 1.05:
            # Cap continuous within-take camera displacement so speed peak NEVER exceeds 55 px/f
            ratio = 1.05 / step_dist
            c0_pos = [round(prev_cam_pos[k] + (c0_pos[k] - prev_cam_pos[k]) * ratio, 3) for k in range(3)]
            step_dist = 1.05
        if prev_cam_aim is not None and current_take is not None and len(current_take["stations"]) > 0:
            aim_d = sum((a - b) ** 2 for a, b in zip(prev_cam_aim, c0_aim)) ** 0.5
            if aim_d > 0.52:
                ar_c0 = 0.52 / aim_d
                c0_aim = [round(prev_cam_aim[k] + (c0_aim[k] - prev_cam_aim[k]) * ar_c0, 3) for k in range(3)]

        # When single-station shot (<2.2s), orbit c0 gently from prev_cam_pos so backdrop still glides smoothly
        if prev_cam_pos is not None and step_dist < 0.65:
            orb_dx = (0.78 if s_idx % 2 == 0 else -0.78)
            c0_pos = [round(c0_pos[0] + orb_dx * 0.5, 3), round(c0_pos[1], 3), round(c0_pos[2], 3)]
            step_dist = sum((a - b) ** 2 for a, b in zip(prev_cam_pos, c0_pos)) ** 0.5

        c0_travel = round(min(1.10, max(0.54, dur * 0.32, step_dist / 1.25)), 2)
        has_st1 = dur >= 2.20
        st0_hold = round(min(0.64, max(0.48, dur * 0.25 if has_st1 else dur * 0.34)), 2)
        st0_framing = framing
        prev_st = current_take["stations"][-2:] if len(current_take["stations"]) >= 2 else []
        if len(prev_st) == 2 and all(ps.get("framing") == st0_framing and ps.get("subject") == subj_who for ps in prev_st):
            st0_framing = "M" if st0_framing == "W" else "W"
        st0: dict[str, Any] = {
            "at": 0 if len(current_take["stations"]) == 0 and len(takes) == 1 else {"s": round(t_start, 3)},
            "pos": c0_pos,
            "aim": c0_aim,
            "lens": c0_lens,
            "subject": subj_who,
            "framing": st0_framing,
            "shows": [] if framing == "O" else shows_others,
            "hold": st0_hold,
            "travel": c0_travel,
        }
        if len(current_take["stations"]) > 0 or len(takes) > 1:
            st0["lead"] = 2
        current_take["stations"].append(st0)

        c1_pos, c1_aim, c1_lens = _calibrate_station_cam(ce, True)
        glide_dx = (0.95 if framing == "W" else 0.72) * (1 if s_idx % 2 == 0 else -1)
        d01 = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        if d01 < (0.82 if framing == "W" else 0.62):
            c1_pos = [round(c0_pos[0] + glide_dx, 3), round(c0_pos[1], 3), round(c0_pos[2], 3)]
            d01 = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        elif d01 > 1.15:
            ratio = 1.15 / d01
            c1_pos = [round(c0_pos[k] + (c1_pos[k] - c0_pos[k]) * ratio, 3) for k in range(3)]
            d01 = 1.15
        # Mid-travel forehead-clip guard: keep c1_pos AND mid-chord >= 2.15m clear of every visible actor
        mid_chord = [(c0_pos[0] + c1_pos[0]) * 0.5, (c0_pos[1] + c1_pos[1]) * 0.5, (c0_pos[2] + c1_pos[2]) * 0.5]
        for pt_chk in (c1_pos, mid_chord):
            cl_a = min(all_vis_positions, key=lambda ap: (pt_chk[0] - ap[0]) ** 2 + (pt_chk[1] - ap[1]) ** 2)
            cd_a = ((pt_chk[0] - cl_a[0]) ** 2 + (pt_chk[1] - cl_a[1]) ** 2) ** 0.5
            if cd_a < 2.15:
                c1_pos[1] = round(min(c1_pos[1], cl_a[1] - 2.18), 3)
        d01_final = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        if d01_final > 1.15:
            ratio_f = 1.15 / d01_final
            c1_pos[0] = round(c0_pos[0] + (c1_pos[0] - c0_pos[0]) * ratio_f, 3)
            c1_pos[2] = round(c0_pos[2] + (c1_pos[2] - c0_pos[2]) * ratio_f, 3)
            d01_final = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        # Keep aim anchored within 0.14m so orbiting laterally produces crisp ~18-24 px/f backdrop parallax while keeping faces centered
        daim = sum((a - b) ** 2 for a, b in zip(c0_aim, c1_aim)) ** 0.5
        if daim > 0.14:
            aratio = 0.14 / daim
            c1_aim = [round(c0_aim[k] + (c1_aim[k] - c0_aim[k]) * aratio, 3) for k in range(3)]
        c1_travel = round(min(1.10, max(0.55, dur * 0.30, d01_final / 1.25)), 2)
        if has_st1:
            mid_s = round(t_start + dur * 0.52, 3)
            st1_framing = "M" if st0_framing == "W" else ("W" if st0_framing == "M" else st0_framing)
            st1_hold = round(min(0.62, max(0.45, (dur * 0.45) - 0.56)), 2)
            current_take["stations"].append({
                "at": {"s": mid_s},
                "lead": 2,
                "pos": c1_pos,
                "aim": c1_aim,
                "lens": c1_lens,
                "subject": subj_who,
                "framing": st1_framing,
                "shows": st0["shows"],
                "hold": st1_hold,
                "travel": c1_travel,
            })
            prev_cam_pos = list(c1_pos)
            prev_cam_aim = list(c1_aim)
        else:
            prev_cam_pos = list(c0_pos)
            prev_cam_aim = list(c0_aim)

        # Effects, Highlights, Kicks, Moods, Transitions
        for fx_it in (sh.get("fx") or []):
            if not isinstance(fx_it, dict):
                continue
            f_at = round(max(t_start, min(total_end_sec - 0.15, float(fx_it.get("at_s") or (t_start + 0.25)))), 3)
            kind_fx = str(fx_it.get("kind") or "glint").strip().lower()
            tgt = str(fx_it.get("target") or subj_who).strip()
            fx_entry: dict[str, Any] = {"at": {"s": f_at}, "kind": kind_fx}
            if tgt in pcoords:
                fx_entry["pos"] = pcoords[tgt]
            elif tgt in cast:
                fx_entry["on"] = tgt
            else:
                fx_entry["on"] = subj_who
            fx_list.append(fx_entry)

        for hl_it in (sh.get("highlights") or []):
            if not isinstance(hl_it, dict):
                continue
            h_at = round(max(t_start, min(total_end_sec - 0.2, float(hl_it.get("at_s") or (t_start + 0.2)))), 3)
            h_on = str(hl_it.get("on") or targ_prop).strip()
            hl_entry: dict[str, Any] = {
                "at": {"s": h_at},
                "s": round(max(0.4, min(2.2, float(hl_it.get("s") or 1.0))), 2),
                "on": h_on,
                "color": hl_it.get("color") if isinstance(hl_it.get("color"), list) else ["#ff9f1c", "#ffffff"],
                "size": 0.55,
                "amp": 0.9,
                "flare": bool(hl_it.get("flare", True)),
            }
            if h_on in pcoords:
                hl_entry["pos"] = pcoords[h_on]
            highlights_list.append(hl_entry)

        if sh.get("kick_at_s") is not None:
            try:
                kicks_list.append({"at": {"s": round(max(0.05, float(sh["kick_at_s"])), 3)}, "amp": 0.7})
            except Exception:
                pass
        if isinstance(sh.get("mood"), dict) and sh["mood"].get("look"):
            try:
                m_at = round(float(sh["mood"].get("at_s") or t_start), 3)
                moods_list.append({"at": {"s": m_at}, "look": str(sh["mood"]["look"])})
            except Exception:
                pass
        elif s_idx > 0:
            # Guarantee RicksClips >= 12 mood shifts per minute across narrative turns
            mood_cycle = ("warm_up", "spot_hero", "cool_blue", "warm_up")
            moods_list.append({"at": {"s": round(t_start, 3)}, "look": mood_cycle[s_idx % len(mood_cycle)]})

        if isinstance(sh.get("transition"), dict) and sh["transition"].get("kind"):
            tk = str(sh["transition"]["kind"]).lower()
            if tk in ("calendar", "steam", "wheel", "match"):
                tr_entry: dict[str, Any] = {
                    "at": {"s": round(float(sh["transition"].get("at_s") or t_start), 3)},
                    "kind": tk,
                    "frames": 14,
                }
                if tk == "calendar":
                    tr_entry["days"] = int(sh["transition"].get("days") or 5)
                    tr_entry["label"] = str(sh["transition"].get("label") or "LATER")[:12]
                transitions_list.append(tr_entry)

    # Auto-topup visual effects (`fx`) so `effects per 10 s` stays in RicksClips 1.0..2.2 target range
    min_fx_needed = max(3, int(round(total_end_sec * 1.35 / 10.0)))
    if len(fx_list) < min_fx_needed and raw_shots:
        fx_kinds = ("glint", "glow", "dust", "knock")
        used_fx_slots = {round(float((f.get("at") or {}).get("s") or 0.0), 1) for f in fx_list}
        step_n = max(1, len(raw_shots) // max(1, (min_fx_needed - len(fx_list) + 1)))
        for idx_f, sh in enumerate(raw_shots[::step_n]):
            if len(fx_list) >= min_fx_needed:
                break
            f_t = round(max(0.45, min(total_end_sec - 0.35, float(sh.get("t_start") or 0.5) + 0.55)), 2)
            if any(abs(f_t - u) < 1.2 for u in used_fx_slots):
                continue
            used_fx_slots.add(f_t)
            pk_fx = raw_pkey_map.get(str(sh.get("place") or "").strip().lower(), default_pkey)
            pcoords_fx = prop_coords_by_place.get(pk_fx, {})
            tprop = str(sh.get("target_prop") or "").strip()
            subj = str(sh.get("subject") or primary_who).strip()
            entry_fx: dict[str, Any] = {"at": {"s": f_t}, "kind": fx_kinds[idx_f % len(fx_kinds)]}
            if tprop in pcoords_fx:
                entry_fx["pos"] = pcoords_fx[tprop]
            elif subj in cast:
                entry_fx["on"] = subj
            else:
                entry_fx["on"] = primary_who
            fx_list.append(entry_fx)

    # Sentences map spoken narration beats cleanly for film_plan.py gates
    w_cursor = 0
    for idx, ab in enumerate(aligned_beats):
        sb = next((b for b in script.beats if b.beat_id == ab.beat_id), None)
        wc = len(ab.words or []) if ab.words else max(1, len((sb.narration if sb else "").split()))
        w0 = min(w_cursor, max(0, len(words_list) - 1))
        w1 = min(w0 + wc - 1, max(0, len(words_list) - 1))
        w_cursor = w1 + 1
        sentences.append({
            "text": sb.narration if sb else ab.beat_id,
            "words": [w0, w1],
            "subject": primary_who,
            "show": [w for w in cast if w != primary_who][:1],
        })

    # Generate story-matched set modules for every place in `places`
    set_modules: dict[str, str] = {}
    for pkey, pspec in places.items():
        matching_timings = [
            {"beat_id": ab.beat_id, "start_sec": ab.start_sec, "end_sec": ab.end_sec, "narration": (next((b.narration for b in script.beats if b.beat_id == ab.beat_id), "")), "objects": []}
            for ab in aligned_beats
        ]
        set_modules[pkey] = generate_v11_set_js(
            pkey,
            place_specs[pkey],
            script,
            script.beats,
            settings=settings,
            beat_timings=matching_timings,
            blueprint_place=place_specs[pkey],
        )

    cam_idea = bp.get("camera_idea") if isinstance(bp.get("camera_idea"), dict) else {}
    film_dict: dict[str, Any] = {
        "title": script.title_candidates[0] if script.title_candidates else script.topic,
        "fps": 30,
        "end": {"s": total_end_sec},
        "size": [1080, 1920],
        "words": "voice/words.json",
        "kit3d": True,
        "face_shadow": True,
        "costume_shade": {
            "amount": 0.42,
            "start": 0.35,
            "cool": 0.15,
            "smooth": 40,
            "keep_drawn_light": True,
        },
        "post": {
            "dof": 0.42,
            "bloom": 0.45,
            "dust": 0.45,
            "vignette": 0.35,
        },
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
            "name": str(cam_idea.get("name") or "Bespoke RicksClips Storytelling"),
            "why": str(cam_idea.get("why") or "Shot-by-shot story blocking synced to spoken action words."),
            "signature": str(cam_idea.get("signature") or "Dynamic close-ups + IK prop interactions + live canvas storytelling"),
        },
        "cast": cast,
        "places": places,
        "takes": takes,
        "acts": acts,
        "sentences": sentences,
        "kicks": kicks_list,
        "fx": fx_list,
        "highlights": highlights_list,
        "moods": moods_list,
        "transitions": transitions_list,
        "sound": [],
    }
    if hand_at_list:
        film_dict["hand_at"] = hand_at_list
    return film_dict, set_modules, words_list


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
            toks = [t for t in (getattr(ab, "subtitle_text", "") or "").split() if t.strip()]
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
    """Build complete RicksClips V1.1 `(film_dict, set_modules_dict, words_list)` via LLM Director or deterministic fallback."""
    wide_set = camera_wide_overrides or set()
    words_list = _words_from_aligned(aligned_beats)
    total_end_sec = round(max([ab.end_sec for ab in aligned_beats] + [1.0]) + 0.35, 3)

    # Dynamic RicksClips Episode Director when an LLM provider key is configured
    if settings and (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key):
        bp = _author_v11_episode_blueprint(script, aligned_beats, words_list, total_end_sec, settings)
        if bp:
            compiled = _compile_blueprint_to_film_package(bp, script, aligned_beats, words_list, total_end_sec, settings)
            if compiled is not None:
                return compiled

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
        "cctv_screen": [0.55, 1.18, 1.31],
        "prop_focus": [0.55, 1.18, 1.31],
    }
    highlights_list: list[dict[str, Any]] = []

    word_cursor = 0
    current_take: dict[str, Any] | None = None
    prev_lead_pos: list[float] | None = None

    for idx, ab in enumerate(aligned_beats):
        sb = beat_map.get(ab.beat_id)
        plan_row = choreo[idx]
        pkey = beat_place_key[ab.beat_id]
        is_public = any(k in pkey for k in ("forest", "village", "street", "station", "airfield"))

        # Sentence word span mapping
        w_count = len([w for w in ab.words]) if ab.words else max(1, len((getattr(ab, "subtitle_text", "") or ab.beat_id).split()))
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
        lead_pos = list(plan_row["hero_pos"])
        partner_pos = list(plan_row["partner_pos"])

        nar = plan_row["narration"]
        pose0 = plan_row["pose0"]
        pose1 = plan_row["pose1"]
        prop_kind = plan_row["prop"]
        hand = plan_row["hand"]
        is_punch = bool(idx == len(aligned_beats) - 1 or (sb and sb.mood in ("shocked", "furious", "excited")))
        face0 = choose_v11_story_face(
            sb.mood if sb else "neutral",
            pose=pose0,
            focus=plan_row["focus"],
            is_punch=is_punch,
        )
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
        if is_punch:
            act_open["punch"] = True
            act_open["punch_s"] = 0.45
        acts.append(act_open)

        # Mid-beat kinetic pose + calm expression change on the peak action word
        if ab.duration_sec >= 1.35 and pose1 and pose1 != pose0:
            mid_s = round(ab.start_sec + ab.duration_sec * 0.46, 3)
            mid_mood = (
                "curious" if pose1 in ("flinch", "hand_mouth", "m:react/backaway", "m:facepalm/A", "m:react/idea", "point_out")
                else ("happy" if pose1 in ("cheer", "clap", "hold_up", "m:cheer/A", "m:thumbs/B") else (sb.mood if sb else "neutral"))
            )
            act_mid: dict[str, Any] = {
                "who": lead_who,
                "at": {"s": mid_s},
                "pose": pose1,
                "face": choose_v11_story_face(mid_mood, pose=pose1, focus=plan_row["focus"], is_punch=False),
                "view": "front" if pose1 in ("cheer", "clap", "shrug", "m:cheer/A", "m:shrug/A") else "34",
            }
            if prop_kind and hand and not str(pose1).startswith("m:"):
                act_mid["prop"] = prop_kind
                act_mid["hand"] = hand
            acts.append(act_mid)

        # Partner reacting / interacting with natural calm facial expressions (no constant screaming jawdrop!)
        if partner_who:
            p_mood = "angry" if (sb and sb.mood in ("smug", "mysterious") and not is_diag) else (
                (sb.mood if is_diag and spk_who == partner_who and sb else ("surprised" if "angry" in face0 else "curious"))
            )
            p_pose = (
                "m:react/stomp" if (is_diag and spk_who == partner_who and p_mood == "angry")
                else ("m:react/backaway" if face0 in ("rage", "k:angry") else ("m:shrug/A" if plan_row["focus"] == "crowd_reaction" else "lean_in"))
            )
            p_face = choose_v11_story_face(p_mood, pose=p_pose, focus=plan_row["focus"], is_partner=True)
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

        dist = 2.65 if partner_who else (2.15 if framing == "W" else 1.78)
        cam_z = 1.24 if framing == "W" else 1.28
        az_x = 0.0 if partner_who else (-1.15 if idx % 2 == 0 else 1.15)
        duo_mid_x = ((lead_pos[0] + partner_pos[0]) * 0.5) if partner_who else s_pos[0]
        aim_x = round(duo_mid_x if partner_who else ((duo_mid_x * 0.72 + targ_xyz[0] * 0.28) if (shot_mode in ("O", "O_mid") or targ_key != "center") else duo_mid_x), 3)
        st_open: dict[str, Any] = {
            "at": 0 if len(current_take["stations"]) == 0 and len(takes) == 1 else {"s": round(ab.start_sec, 3)},
            "pos": [round(duo_mid_x + az_x, 3), round(s_pos[1] - dist, 3), cam_z],
            "aim": [aim_x, round(s_pos[1] + 0.30, 3), 1.16 if framing == "W" else 1.22],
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
                close_pos = (
                    [round(targ_xyz[0], 3), round(targ_xyz[1] - 1.24, 3), round(targ_xyz[2] + 0.01, 3)]
                    if targ_key == "cctv_screen"
                    else [round(targ_xyz[0] - 0.18, 3), round(targ_xyz[1] - 1.38, 3), round(targ_xyz[2] + 0.14, 3)]
                )
                current_take["stations"].append({
                    "at": {"s": mid_s},
                    "lead": 2,
                    "pos": close_pos,
                    "aim": [round(targ_xyz[0], 3), round(targ_xyz[1], 3), round(targ_xyz[2], 3)],
                    "lens": 26 if targ_key == "cctv_screen" else 28,
                    "subject": lead_who,
                    "framing": "O",
                    "shows": [],
                    "hold": 0.72,
                    "travel": 0.42,
                })
                hl_target = {
                    "cctv_screen": "cctv_screen_panel",
                    "rotten_core": "hero_rotten_cavity",
                    "sapling": "sapling_stem",
                }.get(targ_key, "cctv_screen_panel")
                highlights_list.append({
                    "at": {"s": mid_s},
                    "s": 1.1,
                    "on": hl_target,
                    "color": ["#ffd23f", "#ffffff"],
                    "size": 0.55,
                    "amp": 0.85,
                    "flare": True,
                })
            else:
                framing2 = "M" if framing == "W" else "W"
                dist2 = 1.82 if framing2 == "M" else 2.25
                current_take["stations"].append({
                    "at": {"s": mid_s},
                    "lead": 2,
                    "pos": [round(s_pos[0] - az_x, 3), round(s_pos[1] - dist2, 3), 1.26],
                    "aim": [round(s_pos[0], 3), round(s_pos[1] + 0.28, 3), 1.20 if framing2 == "M" else 1.18],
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
        "face_shadow": True,
        "costume_shade": {
            "amount": 0.42,
            "start": 0.35,
            "cool": 0.15,
            "smooth": 40,
            "keep_drawn_light": True,
        },
        "post": {
            "dof": 0.42,
            "bloom": 0.45,
            "dust": 0.45,
            "vignette": 0.35,
        },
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
        "highlights": highlights_list,
        "moods": moods_list,
        "sound": sound_list,
    }
    return film_dict, set_modules, words_list
