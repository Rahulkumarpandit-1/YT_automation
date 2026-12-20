"""Story-to-RicksClips V1.1 Scene & Performance Architect (threejs_film + look3d + poses + vector2d_characters)."""
from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_ASSETS_MANIFEST_PATH = Path(__file__).resolve().parents[2] / "assets" / "models" / "manifest.json"


def _load_glb_manifest_models() -> dict[str, dict[str, Any]]:
    """Return `models` dict from `assets/models/manifest.json` (key -> entry)."""
    try:
        data = json.loads(_ASSETS_MANIFEST_PATH.read_text(encoding="utf-8"))
        models = data.get("models")
        if isinstance(models, dict):
            return models
    except Exception:
        pass
    return {}


def _preload_glbs_for_story(
    script: VideoScript,
    places: dict[str, Any] | None = None,
    place_specs: dict[str, Any] | None = None,
) -> list[str]:
    """Select CC0 `.glb` keys from `assets/models/manifest.json` needed by this story for synchronous film.js preload."""
    models = _load_glb_manifest_models()
    if not models:
        return []
    parts: list[str] = [str(script.topic or "")]
    for b in script.beats or []:
        parts.append(str(getattr(b, "narration", "") or ""))
        parts.append(str(getattr(b, "setting", "") or ""))
        parts.extend(str(o) for o in (getattr(b, "story_objects", None) or []))
    for pk, pv in (place_specs or {}).items():
        if isinstance(pv, dict):
            parts.append(f"{pk} {pv.get('biome', '')} {pv.get('set_brief', '')}")
            for pr in (pv.get("props") or []):
                if isinstance(pr, dict):
                    parts.append(f"{pr.get('name', '')} {pr.get('desc', '')}")
    for pk in (places or {}):
        parts.append(str(pk))
    hay = " ".join(parts).lower()
    matched: list[str] = []
    for key, entry in models.items():
        if not isinstance(entry, dict) or not entry.get("file"):
            continue
        aliases = [key.replace("_", " ")] + [str(a).lower() for a in (entry.get("aliases") or [])]
        if any(re.search(rf"\b{re.escape(al)}s?\b", hay) for al in aliases if len(al) >= 3):
            if key not in matched:
                matched.append(key)
    if any(k in hay for k in ("airplane", "airliner", "flight", "aircraft", "aircraft_cabin", "window seat", "हवाई जहाज", "विमान")) and "airplane" in models and "airplane" not in matched:
        matched.insert(0, "airplane")
    if any(k in hay for k in ("deep_ocean", "deep ocean", "submersible", "mariana trench")):
        matched = [k for k in matched if k not in {"tv_screen", "monitor", "desk", "chair", "sofa", "bed", "table"}]
    return matched[:8]

from creatoros.config import Settings
from creatoros.fallbacks import record_fallback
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
    (("driver", "trucker", "commuter", "motorist", "taxi", "bus_driver"), "railway", 1.76),
    (("engineer", "worker", "builder", "miner", "foreman", "contractor", "electrician", "technician", "grid", "signal"), "construction", 1.78),
    (("mechanic",), "mechanic", 1.78),
    (("blacksmith", "woodcut", "lumber", "chopper"), "blacksmith", 1.82),
    (("farmer", "villager", "peasant", "gardener", "planter"), "farmer", 1.76),
    (("teacher", "librarian", "scholar", "historian", "archivist"), "scholar", 1.76),
    (("judge", "lawyer", "magistrate"), "judge", 1.80),
    (("boss", "manager", "ceo", "banker", "billionaire", "owner", "merchant"), "form:dad", 1.78),
    (("chef", "cook"), "chef", 1.76),
    (("barista", "waiter", "clerk", "cashier", "shopkeeper", "vendor"), "dokandar", 1.74),
    (("coder", "developer", "programmer", "hacker", "intern"), "programmer", 1.74),
    (("gamer", "gaming", "video game", "console", "controller", "streamer"), "gamer", 1.64),
    (("scout", "girl scout", "cookie", "campfire"), "scout", 1.32),
    (("kid", "child", "boy", "student", "teen"), "form:kid", 1.48),
    (("old", "elder", "grandpa", "baba", "chacha"), "chacha", 1.70),
    (("soccer mom", "soccer_mom", "sports mom"), "soccermom", 1.70),
    (("mom", "mother", "woman", "lady", "shopper"), "form:lady", 1.68),
    (("girl", "daughter", "influencer"), "cast:influencer", 1.66),
    (("wizard", "mage", "sorcerer"), "wizard", 1.80),
    (("robot", "ai", "android"), "robot", 1.78),
    (("alien",), "alien", 1.72),
    (("ghost", "spirit"), "ghost", 1.74),
    (("burglar", "thief", "robber", "chor"), "burglar", 1.76),
    (("swindler", "conman", "scammer"), "swindler", 1.76),
    (("bystander", "stranger", "crowd", "friend", "neighbor", "neighbour", "man", "guy"), "form:standard", 1.74),
]

_BG_CROWD_ROTATION: list[tuple[str, float]] = [
    ("cast:dokandar", 1.72),
    ("cast:business", 1.78),
    ("cast:construction", 1.78),
    ("cast:barista", 1.68),
    ("form:dad", 1.76),
    ("cast:chacha", 1.68),
    ("cast:knitgran", 1.66),
    ("cast:fishgramps", 1.70),
    ("cast:influencer", 1.66),
    ("cast:teacher", 1.72),
    ("cast:nurse", 1.70),
    ("cast:doctor", 1.76),
    ("cast:plumber", 1.76),
    ("form:standard", 1.74),
    ("form:lady", 1.68),
    ("form:elder", 1.70),
]

_HISTORICAL_CROWD_ROTATION: list[tuple[str, float]] = [
    ("cast:blacksmith", 1.80),
    ("cast:monk", 1.74),
    ("cast:outlaw", 1.76),
    ("form:standard", 1.74),
    ("form:lady", 1.68),
    ("form:elder", 1.70),
    ("form:kid", 1.42),
]


def _is_historical_era(blob: str) -> bool:
    low = (blob or "").lower()
    if re.search(r"\b(?:1[0-7]\d{2}|18[0-6]\d)\b", low):
        return True
    return any(k in low for k in ("medieval", "ancient", "century", "plague", "empire", "kingdom", "victorian", "renaissance"))


def _is_diner_story(blob: str) -> bool:
    low = (blob or "").lower()
    return any(k in low for k in ("diner", "cafe", "coffee", "restaurant", "latte", "espresso", "waitress", "tea stall", "chai"))

# Verified motion_styles move IDs in ricksclips-v11-kit/templates/motion_styles/library.mjs
_TRAINED_MOVES: dict[str, tuple[str, str]] = {
    "chop": ("m:hammer/A", "m:hammer/B"),
    "inspect": ("point_out", "m:react/idea"),
    "clue": ("m:inspect/B+props", "m:react/idea"),
    "plant": ("kneel_work", "m:cheer/A"),
    "money": ("hold_out", "m:thumbs/B"),
    "phone": ("m:phone/A+props", "m:phone/B+props"),
    "film": ("m:phone/A+props", "m:phone/B+props"),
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
    "wait": ("hands_hips", "m:shrug/A"),
    "kneel": ("m:kneel/B", "m:react/idea"),
    "button": ("m:button/A", "m:button/B"),
    "sit": ("sit_chair", "m:sit/A"),
    "gaming": ("sit_chair", "cheer"),
    "game": ("sit_chair", "cheer"),
    "laptop": ("sit_chair", "m:desk/A"),
    "code": ("sit_chair", "m:desk/A"),
    "coding": ("sit_chair", "m:desk/A"),
    "type": ("sit_chair", "m:write/A"),
    "desk": ("m:desk/A", "m:desk/B"),
    "bored": ("m:shrug/A", "hands_hips"),
    "clock": ("point_up", "hold_watch"),
    "watch": ("hold_watch", "press_watch"),
    "market": ("m:counter/A", "m:push/A"),
    "shop": ("m:counter/A", "m:push/A"),
    "buy": ("m:counter/A", "hold_out"),
    "cart": ("m:push/A", "hold_out"),
    "brain": ("m:react/idea", "point_up"),
    "control": ("m:react/idea", "point_out"),
    "focus": ("m:react/idea", "point_up"),
    "eat": ("m:eat/A", "m:cheer/A"),
    "drink": ("m:drink/A", "hold_out"),
    "coffee": ("m:drink/A", "hold_out"),
    "carry": ("m:carry/A", "hold_out"),
    "handshake": ("m:handshake/A", "m:wave/A"),
    "queue": ("m:phone/A+props", "hands_hips"),
    "drive": ("m:drive/A", "m:turn/A"),
    "truck": ("m:drive/A", "point_out"),
    "sleep": ("m:sleep/A", "m:idle/A"),
    "dig": ("m:dig/A", "kneel_work"),
    "sweep": ("m:sweep/A", "hands_hips"),
    "pour": ("m:pour/A", "hold_out"),
    "bike": ("m:bike/A", "m:cheer/A"),
    "ladder": ("m:ladder/A", "reach_up"),
    "sunset": ("m:sunset/A", "point_out"),
    "explain": ("m:board/A", "point_out"),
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
    hist = _is_historical_era(f"{blob} {topic}")
    for keys, cast_name, height in _CAST_BY_ROLE:
        if any(_has_kw(blob, k) for k in keys):
            if cast_name.startswith("form:"):
                return cast_name, height
            if hist and cast_name in ("bepari", "khoddeder2", "soccermom", "aviator"):
                return "form:standard", height
            return f"cast:{cast_name}", height
    if _has_kw(blob, "hero") or _has_kw(blob, "protagonist") or _has_kw(blob, "narrator") or _has_kw(blob, "main"):
        if hist:
            return "form:standard", 1.74
        # Pick story-appropriate lead from topic keywords before defaulting cleanly
        t_idx = sum(ord(ch) for ch in (topic or name or "hero")) % 4
        return [("cast:business", 1.76), ("form:standard", 1.74), ("cast:influencer", 1.68), ("cast:construction", 1.78)][t_idx]
    tlow = (topic or "").lower()
    for keys, cast_name, height in _CAST_BY_ROLE:
        if any(_has_kw(tlow, k) for k in keys):
            if cast_name.startswith("form:"):
                return cast_name, height
            if hist and cast_name in ("bepari", "khoddeder2", "soccermom", "aviator"):
                return "form:standard", height
            return f"cast:{cast_name}", height
    return "form:standard", 1.74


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

    if a in ("pour", "drink", "sip") or _has_w("sip", "drink", "coffee", "tea", "chai", "mug"):
        return "m:drink/A", "hold_out", prop or "tea", "R"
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
    if _has_w("laptop", "code", "coding", "type", "typing", "program", "programmer", "keyboard", "computer", "लैपटॉप"):
        return "sit_chair", "m:write/A", None, None
    if _has_w("gaming", "video game", "controller", "console", "gamer", "arcade", "गेम", "वीडियो गेम") or (
        _has_w("play", "playing", "played", "खेल", "खेला") and _has_w("game", "games", "गेम")
    ):
        return "sit_chair", "cheer", None, None
    if a in ("sit", "wait") or _has_w("sit", "sits", "sat", "seated", "chair", "sofa", "couch", "बैठ", "बैठा", "बैठते", "कुर्सी", "सोफा", "सोफ़ा"):
        if _has_w("phone", "mobile"):
            return "sit_chair", "m:wait/C", "phone", "R"
        return "sit_chair", "m:wait/C" if _has_w("wait", "waiting", "bored", "इंतज़ार", "बोर") else "m:sit/C", None, None
    if _has_w("lie", "lying", "lied", "fallen", "collapsed", "unconscious", "sleeping", "asleep", "bed", "लेट", "लेटा", "गिर"):
        return ("lie_back" if _has_w("back", "asleep", "sleep", "up", "sky", "आसमान") else "lie_front"), "flinch", None, None
    if _has_w("swim", "swimming", "drown", "drowning", "underwater", "dive", "diving", "river", "ocean", "pool", "तैर", "डूब", "पानी"):
        return "lie_front", "flinch", None, None
    if a in ("phone", "call", "text"):
        return "hold_watch", "point_out", "phone", "R"
    if _has_w("watch", "clock", "timer", "countdown", "hour", "hours", "घड़ी"):
        return "hold_watch", "press_watch", "watch", "R"
    if a in ("dance", "dancing", "boogie") or _has_w("dance", "dancing", "danced", "naach", "nach") or "नाच" in txt:
        return "m:react/dance", "m:cheer/A", None, None
    if a in ("celebrate", "cheer", "eureka", "discover", "idea"):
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

    # Keep scenes brightly lit in RicksClips daylight unless beat literally specifies storm/sunset/night!
    storm_words = ("storm", "toofan", "thunder", "lightning", "rain", "barish", "dark sky", "aasman kala", "bijli")
    sunrise_words = ("sunrise", "dawn", "daybreak", "morning sun", "सूर्योदय", "सुबह")
    sunset_words = ("sunset", "dusk", "evening", "shaam", "twilight", "golden hour", "सूर्यास्त")
    is_storm = weather in ("rain", "storm") or any(w in beat_txt for w in storm_words)
    is_night = pal == "noir_night" or any(w in beat_txt for w in ("night", "raat", "midnight", "3 am", "3:14"))
    if is_storm:
        light = "night" if is_night else "golden"
        sky_kind = "night-storm" if light == "night" else "dusk-storm"
    elif is_night:
        light, sky_kind = "night", "night-storm"
    elif any(w in beat_txt for w in sunrise_words):
        light, sky_kind = "sunrise", "sunrise"
    elif any(w in beat_txt for w in sunset_words):
        light, sky_kind = "golden", "golden-sunset"
    else:
        light, sky_kind = "day", "clear-day"

    # Prioritize explicit scene / object signals BEFORE sb.biome so stale LLM biome tags never force rooms onto streets!
    biome = (getattr(sb, "biome", "") or "").strip().lower() if sb else ""
    if biome == "xray_cutaway" or setting == "xray_cutaway" or any(k in beat_txt for k in ("xray_cutaway", "cutaway", "x-ray", "xray", "cross section", "cross-section", "three panes", "3 panes", "three layers", "3 layers", "acrylic pane", "bleed hole", "inner pane", "outer pane", "middle pane", "breather hole", "equalizes cabin pressure", "pressure equal", "तीन लेयर", "केबिन प्रेशर")):
        return {"kind": "xray_cutaway", "light": "studio_dark", "sky_kind": "night-storm", "biome": "xray_cutaway"}
    if biome == "aircraft_cabin" or setting == "aircraft_cabin" or (
        any(k in beat_txt for k in ("airplane window", "plane window", "aircraft window", "cabin", "passenger seat", "inflight", "in-flight", "mid-air", "mid air", "35,000 feet", "cruising altitude", "aisle seat", "window seat", "हवाई जहाज", "विमान"))
        and not any(t in beat_txt for t in ("terminal", "check-in", "check_in", "boarding gate", "baggage", "airport lobby"))
    ):
        return {"kind": "aircraft_cabin", "light": "interior", "sky_kind": "clear-day", "biome": "aircraft_cabin"}
    if any(k in beat_txt for k in ("pulled into the screen", "inside the game", "game world", "video_game_screen", "gold_coin", "shiny_trophy", "explosions", "rewards", "arcade", "गेम की दुनिया")):
        return {"kind": "game_world", "light": "day", "sky_kind": "sunrise", "biome": "game_world"}
    if any(k in beat_txt for k in ("shopping mall", "shopping_mall", "mall plaza", "escalator", "department store", "boutique", "food court", "mall ", "मॉल", "शॉपिंग")):
        return {"kind": "shopping_mall", "light": "interior", "sky_kind": "clear-day", "biome": "shopping_mall"}
    if any(k in beat_txt for k in ("airport", "terminal", "boarding gate", "runway", "check-in", "check_in", "luggage", "baggage", "departure", "airplane", "airliner", "एयरपोर्ट", "हवाई अड्ड")):
        return {"kind": "airport_terminal", "light": "interior", "sky_kind": "clear-day", "biome": "airport_terminal"}
    if any(k in beat_txt for k in ("hospital", "clinic", "emergency room", "medical ward", "icu", "hospital bed", "अस्पताल", "हॉस्पिटल")):
        return {"kind": "hospital_clinic", "light": "interior", "sky_kind": "clear-day", "biome": "hospital_clinic"}
    if any(k in beat_txt for k in ("video game", "gaming", "controller", "console", "playstation", "xbox", "gaming_chair", "computer_monitor", "गेमिंग", "गेम ", "वीडियो गेम", "कंट्रोलर")):
        return {"kind": "gaming_bedroom", "light": "interior", "sky_kind": "clear-day", "biome": "gaming_bedroom"}
    if any(k in beat_txt for k in ("waiting room", "empty room", "living room", "sofa", "couch", "वेटिंग", "लाइन में वेट", "इंतज़ार")):
        return {"kind": "living_room", "light": "interior", "sky_kind": "clear-day", "biome": "living_room"}
    if setting in ("apartment_room", "office_interior") or any(k in beat_txt for k in ("mechanical_wall_clock", "wall clock in my room", "my room", "laptop", "coding", "code ", "programming", "keyboard")):
        if any(k in f"{beat_txt} {topic}".lower() for k in ("game", "gaming", "clock", "bedroom", "apartment_room")) and not any(
            k in beat_txt for k in ("laptop", "coding", "programming", "office")
        ):
            return {"kind": "gaming_bedroom", "light": "interior", "sky_kind": "clear-day", "biome": "gaming_bedroom"}
        return {"kind": "office", "light": "interior", "sky_kind": "clear-day", "biome": "office_interior"}

    if biome == "xray_cutaway":
        return {"kind": "xray_cutaway", "light": "studio_dark", "sky_kind": "night-storm", "biome": "xray_cutaway"}
    if biome == "aircraft_cabin":
        return {"kind": "aircraft_cabin", "light": "interior", "sky_kind": "clear-day", "biome": "aircraft_cabin"}
    if biome == "shopping_mall":
        return {"kind": "shopping_mall", "light": "interior", "sky_kind": "clear-day", "biome": "shopping_mall"}
    if biome == "airport_terminal":
        return {"kind": "airport_terminal", "light": "interior", "sky_kind": "clear-day", "biome": "airport_terminal"}
    if biome == "hospital_clinic":
        return {"kind": "hospital_clinic", "light": "interior", "sky_kind": "clear-day", "biome": "hospital_clinic"}
    if biome == "gaming_bedroom":
        return {"kind": "gaming_bedroom", "light": "interior", "sky_kind": "clear-day", "biome": "gaming_bedroom"}
    if biome == "living_room":
        return {"kind": "living_room", "light": "interior", "sky_kind": "clear-day", "biome": "living_room"}
    if biome == "game_world":
        return {"kind": "game_world", "light": "day", "sky_kind": "sunrise", "biome": "game_world"}
    if biome == "diner_interior":
        return {"kind": "diner", "light": "interior", "sky_kind": "clear-day", "biome": "diner_interior"}
    if biome == "workshop_garage":
        return {"kind": "garage", "light": "interior", "sky_kind": "clear-day", "biome": "workshop_garage"}
    if biome == "highway_road":
        return {"kind": "highway", "light": light, "sky_kind": sky_kind, "biome": "highway_road"}
    if biome == "snow_mountain":
        return {"kind": "snow", "light": light, "sky_kind": sky_kind, "biome": "snow_mountain"}
    if biome == "police_precinct":
        return {"kind": "police", "light": "interior", "sky_kind": "clear-day", "biome": "police_precinct"}
    if biome == "office_interior":
        return {"kind": "office", "light": "interior", "sky_kind": "clear-day", "biome": "office_interior"}
    if biome == "market_square":
        return {"kind": "village", "light": light, "sky_kind": sky_kind, "biome": "market_square"}
    if biome == "town_street":
        return {"kind": "street", "light": light, "sky_kind": sky_kind, "biome": "town_street"}

    # Match rich place archetypes (police/diner/highway checked cleanly with word boundaries)
    has_diner_indoor_clue = any(
        k in beat_txt
        for k in ("inside the diner", "diner_interior", "diner booth", "inside a highway diner", "into his table", "broken_table", "coffee_mug", "through the glass window", "diner_window")
    )
    if has_diner_indoor_clue or (any(k in beat_txt for k in ("diner", "cafe", "coffee", "counter", "waitress", "sip")) and not any(k in beat_txt for k in ("highway", "road", "tire", "wheel"))):
        return {"kind": "diner", "light": "interior", "sky_kind": "clear-day", "biome": "diner_interior"}
    if setting in ("earth_crust", "underground", "volcano", "borehole") or any(k in txt for k in ("borehole", "magma", "crust", "drill")):
        return {"kind": "earth_crust", "light": "golden", "sky_kind": "dusk-storm"}
    if setting == "desert_pipeline" or any(k in txt for k in ("desert", "pipeline", "sand", "canyon")):
        return {"kind": "desert", "light": "golden", "sky_kind": "dusk-storm"}
    if setting in ("forest_woods", "forest", "woods", "garden", "park") or re.search(r"\b(?:tree|ped|pedh|sapling|paudha|forest|woodcut|lumber)\b", txt):
        return {"kind": "forest", "light": light, "sky_kind": sky_kind}
    if setting == "airfield_sky" or any(k in txt for k in ("biplane", "triplane", "airfield", "hangar", "runway", "cockpit")):
        return {"kind": "airfield", "light": light, "sky_kind": sky_kind}
    if setting in ("deep_ocean",) or any(k in beat_txt + " " + txt for k in ("deep_ocean", "deep ocean", "underwater", "mariana", "abyss", "trench", "submersible", "submarine", "ocean floor", "seabed", "hydrothermal", "गहरे समुद्र")):
        return {"kind": "deep_ocean", "light": "day", "sky_kind": "clear-day", "biome": "deep_ocean"}
    if setting in ("space_cosmos",) or any(k in beat_txt + " " + txt for k in ("space_cosmos", "black hole", "nebula", "galaxy", "outer space", "cosmos", "supernova", "अंतरिक्ष")):
        return {"kind": "space_cosmos", "light": "day", "sky_kind": "clear-day", "biome": "space_cosmos"}
    if setting in ("ocean_ship",) or any(k in txt for k in ("ocean", "ship", "sea", "wave")):
        return {"kind": "ocean", "light": light, "sky_kind": sky_kind, "biome": "deep_ocean" if "deep" in topic.lower() else "outback_open"}
    if setting == "police_station_office" or any(k in txt for k in ("police", "thief", "arrest", "cctv", "thana", "chor", "jail", "lockup", "precinct", "handcuff")):
        return {"kind": "police", "light": "interior", "sky_kind": "clear-day"}
    if setting == "snowy_rails" or any(k in beat_txt for k in ("train", "rail", "railway", "snow", "train station")):
        return {"kind": "station", "light": light, "sky_kind": sky_kind}
    if setting == "library_hall" or any(k in txt for k in ("library", "librarian", "bookshelf", "archive")):
        return {"kind": "library", "light": "interior", "sky_kind": "clear-day"}
    if setting == "science_lab" or any(k in txt for k in ("lab", "microscope", "test tube", "reactor")):
        return {"kind": "lab", "light": "interior", "sky_kind": "clear-day"}
    if setting in ("office_desk", "courtroom", "bank_vault") and not (
        setting == "office_desk" and any(k in beat_txt for k in ("street", "town", "road", "highway", "outdoor", "sunrise", "sunset", "outside", "park", "village"))
    ):
        return {"kind": "office", "light": "interior", "sky_kind": "clear-day"}
    if setting in ("apartment_room",):
        return {"kind": "room", "light": "interior", "sky_kind": "clear-day"}
    if setting in ("outback_plains", "village_square") or any(k in txt for k in ("village", "gaon", "bazaar", "market", "plaza")):
        return {"kind": "village", "light": light, "sky_kind": sky_kind}
    if setting == "grocery_aisle" or any(k in beat_txt for k in ("grocery", "store", "shop", "market", "stall")):
        return {"kind": "shopping_mall" if "mall" in beat_txt else "shop", "light": "interior", "sky_kind": "clear-day", "biome": "shopping_mall" if "mall" in beat_txt else "market_square"}
    # Dynamic unseen custom setting/venue support (`museum`, `gym`, `bakery`, `bank`, `cinema`, `stadium`, `beach`, etc.)
    custom_indoor_venues = ("museum", "gym", "bakery", "bank", "cinema", "theater", "hotel", "restaurant", "salon", "classroom", "school", "temple", "subway", "metro", "elevator", "lobby")
    for cv in custom_indoor_venues:
        if cv in beat_txt:
            return {"kind": cv, "light": "interior", "sky_kind": "clear-day", "biome": cv}
    clean_slug = re.sub(r"[^a-z0-9_]+", "_", setting).strip("_")[:24]
    if clean_slug and clean_slug not in ("city_avenue", "default", "scene", "auto", "unknown", "town_street", "outback_plains"):
        is_custom_in = any(k in beat_txt for k in ("inside", "room", "hall", "interior", "lobby", "floor", "indoor", "building"))
        return {"kind": clean_slug, "light": "interior" if is_custom_in else light, "sky_kind": "clear-day" if is_custom_in else sky_kind, "biome": clean_slug}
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
    has_cut_tree = bool(re.search(r"\b(?:tree|ped|pedh|chop|axe|katwaya|stump)\b", blob))
    has_sapling = bool(re.search(r"\b(?:sapling|paudha|seedling)\b", blob))
    has_lightning = (
        sky_kind in ("night-storm", "dusk-storm")
        or bool(re.search(r"\b(?:storm|toofan|lightning|thunder|bijli|spark)\b", blob))
    )
    has_lever = bool(re.search(r"\b(?:lever|switch|valve|machine|meter|control|drill)\b", blob))
    has_cart = bool(re.search(r"\b(?:cart|trolley|wagon|barrel|crate)\b", blob))
    has_police = kind == "police" or bool(re.search(r"\b(?:police|thief|cctv|arrest|thana|chor|jail|footage)\b", blob))

    # Use modular zones3d + sculpt3d tools for general stories / unseen biomes (keep oak-tree/police showcases intact)
    hint_biome = str(place_spec.get("biome") or next((getattr(b, "biome", "") for b in beat_hints if getattr(b, "biome", "")), "") or "").lower()
    hint_wfx = str(place_spec.get("weather_fx") or next((getattr(b, "weather_fx", "") for b in beat_hints if getattr(b, "weather_fx", "")), "") or "none").lower()
    place_own_sig = f"{place_key} {place_spec.get('kind', '')} {place_spec.get('set_brief', '')}".lower()
    place_light_low = str(place_spec.get("light") or "").lower()
    place_sig = f"{place_own_sig} {blob}".lower()
    beat_deep_ocean = any(
        "deep_ocean" in f"{getattr(b, 'biome', '') or ''} {getattr(b, 'setting', '') or ''}".lower()
        for b in beat_hints
    )
    beat_space = any(
        "space_cosmos" in f"{getattr(b, 'biome', '') or ''} {getattr(b, 'setting', '') or ''}".lower()
        for b in beat_hints
    )
    # Explicit cutaway, control-room, or specialized interior place_key MUST override generic topic `town_street` leaks!
    if any(w in f"{place_key} {place_spec.get('kind', '')} {place_light_low}".lower() for w in ("xray_cutaway", "cutaway", "studio_dark")):
        hint_biome = "xray_cutaway"
    elif any(w in place_own_sig for w in ("submersible_cockpit", "sub_cockpit", "submarine_interior", "submarine_cabin", "research_deck")):
        hint_biome = "submersible_cockpit"
    elif any(w in place_own_sig for w in ("deep_ocean", "underwater", "mariana", "abyss", "trench", "submersible", "ocean_floor", "seabed")) or (beat_deep_ocean and not any(w in place_own_sig for w in ("lab", "office", "room", "interior", "cutaway", "cockpit", "deck"))):
        hint_biome = "deep_ocean"
    elif any(w in place_own_sig for w in ("space_cosmos", "black_hole", "nebula", "cosmos", "supernova", "galaxy", "outer_space")) or (beat_space and not any(w in place_own_sig for w in ("lab", "office", "room", "interior", "cutaway"))):
        hint_biome = "space_cosmos"
    elif re.search(r"\b(?:control(?:_room|_center)?|power_grid|substation|server_room|bunker|mission_control)\b", place_own_sig):
        hint_biome = "control_room"
    elif any(w in place_own_sig for w in ("aircraft_cabin", "airplane window", "plane window", "cabin")):
        hint_biome = "aircraft_cabin"
    elif any(w in place_own_sig for w in ("gaming_bedroom", "gaming", "game_room")):
        hint_biome = "gaming_bedroom"
    elif any(w in place_own_sig for w in ("living_room", "waiting_room", "lounge")):
        hint_biome = "living_room"
    elif any(w in place_own_sig for w in ("office", "lab", "laboratory", "desk", "studio")):
        hint_biome = "office_interior"
    elif any(w in place_own_sig for w in ("hospital", "clinic", "ward")):
        hint_biome = "hospital_clinic"
    elif any(w in place_own_sig for w in ("airport", "terminal")):
        hint_biome = "airport_terminal"
    elif any(w in place_own_sig for w in ("shopping_mall", "mall")):
        hint_biome = "shopping_mall"
    elif any(w in place_own_sig for w in ("garage", "workshop")):
        hint_biome = "workshop_garage"
    elif any(w in place_own_sig for w in ("diner", "cafe", "coffee")):
        hint_biome = "diner_interior"
    elif (not hint_biome) or hint_biome == "town_street":
        if place_light_low == "interior":
            hint_biome = "control_room" if any(w in place_sig for w in ("grid", "control", "signal", "power", "relay", "server")) else "office_interior"
        elif any(w in place_sig for w in ("xray_cutaway", "cutaway", "x-ray", "cross section", "three panes", "3 panes", "bleed hole", "equalizes cabin pressure")):
            hint_biome = "xray_cutaway"
        elif any(w in place_sig for w in ("deep ocean", "deep_ocean", "underwater", "mariana", "abyss", "ocean trench", "submersible", "submarine", "ocean floor", "seabed", "hydrothermal", "गहरे समुद्र", "समुद्र के नीचे")):
            hint_biome = "deep_ocean"
        elif any(w in place_sig for w in ("black hole", "nebula", "galaxy", "outer space", "cosmos", "solar system", "asteroid", "supernova", "अंतरिक्ष", "ब्लैक होल")):
            hint_biome = "space_cosmos"
        elif any(w in place_sig for w in ("aircraft_cabin", "airplane window", "plane window", "cabin", "mid-air", "window seat")):
            hint_biome = "aircraft_cabin"
        elif any(w in blob for w in ("snow", "ice", "winter", "mountain", "frost", "arctic", "बर्फ")):
            hint_biome = "snow_mountain"
        elif any(w in blob for w in ("shopping mall", "mall", "escalator", "boutique", "department store")):
            hint_biome = "shopping_mall"
        elif any(w in blob for w in ("airport", "terminal", "runway", "boarding", "check-in", "airplane", "flight")):
            hint_biome = "airport_terminal"
        elif any(w in blob for w in ("hospital", "clinic", "ward", "emergency room")):
            hint_biome = "hospital_clinic"
        elif any(w in blob for w in ("garage", "workshop", "weld", "mechanic", "repair")):
            hint_biome = "workshop_garage"
        elif any(w in place_sig for w in ("bus stop", "bus_stop", "bus-stop")):
            hint_biome = "bus_stop"
        elif any(w in blob for w in ("highway", "freeway", "expressway", "truck", "tire", "tyre")):
            hint_biome = "highway_road"
        elif any(w in blob for w in ("market", "bazaar", "stall", "grocery")):
            hint_biome = "market_square"
        elif any(w in blob for w in ("game world", "pulled into the screen", "explosions", "arcade")):
            hint_biome = "game_world"
        elif any(w in blob for w in ("video game", "gaming", "controller", "console")):
            hint_biome = "gaming_bedroom"
        elif any(w in blob for w in ("waiting room", "empty room", "sofa", "couch")):
            hint_biome = "living_room"
        elif any(w in blob for w in ("laptop", "coding", "code", "programming")):
            hint_biome = "office_interior"
        elif not hint_biome and any(w in blob for w in ("town", "street", "city", "neighborhood", "painter", "roof")):
            hint_biome = "town_street"
    place_blob = " ".join([b.narration for b in beat_hints] + [" ".join(b.story_objects or []) for b in beat_hints]).lower()
    is_cutaway_stage = hint_biome == "xray_cutaway" or place_light_low == "studio_dark"
    is_indoor_biome = hint_biome in ("workshop_garage", "diner_interior", "office_interior", "police_precinct", "scholar_study", "gaming_bedroom", "living_room", "shopping_mall", "airport_terminal", "hospital_clinic", "aircraft_cabin", "control_room", "submersible_cockpit")
    is_explicit_outdoor = (not is_cutaway_stage) and (not is_indoor_biome) and (place_light_low != "interior") and any(
        k in f"{place_key} {kind} {hint_biome}".lower()
        for k in ("street", "avenue", "road", "highway", "town", "village", "square", "market", "park", "mountain", "snow", "outback", "exterior", "game_world", "deep_ocean", "space_cosmos", "ocean")
    )
    beat_indoor_hint = any(
        str(getattr(b, "setting", "") or "").lower() in ("library_hall", "office_desk", "office_interior", "apartment_room", "workshop_lab", "blacksmith_shop", "courtroom", "vault_bank", "study", "gaming_bedroom", "living_room", "aircraft_cabin", "control_room", "submersible_cockpit")
        or str(getattr(b, "biome", "") or "").lower() in ("scholar_study", "office_interior", "diner_interior", "workshop_garage", "police_precinct", "gaming_bedroom", "living_room", "aircraft_cabin", "control_room", "submersible_cockpit")
        for b in beat_hints
    )
    is_indoor_place = (not is_explicit_outdoor) and (
        is_cutaway_stage
        or hint_biome in ("workshop_garage", "diner_interior", "office_interior", "police_precinct", "scholar_study", "gaming_bedroom", "living_room", "shopping_mall", "airport_terminal", "hospital_clinic", "aircraft_cabin", "control_room", "submersible_cockpit")
        or place_light_low == "interior"
        or beat_indoor_hint
        or any(k in place_key.lower() for k in ("control", "command", "substation", "telemetry", "bunker", "server", "lab", "office", "garage", "diner", "cafe", "interior", "police", "room", "study", "archive", "library", "hall", "apartment", "gaming", "living", "waiting", "mall", "airport", "terminal", "hospital", "clinic", "museum", "gym", "bakery", "bank", "hotel", "cinema", "school", "cabin", "cockpit", "cutaway"))
    )
    if any(k in place_blob for k in ("pulled into", "inside the game", "explosions", "rewards", "colourful", "colorful")) and hint_biome != "gaming_bedroom":
        hint_biome = "game_world"
        is_indoor_place = False
    elif any(k in place_blob for k in ("video game", "gaming", "controller")) and is_indoor_place:
        hint_biome = "gaming_bedroom"
    elif any(k in place_blob for k in ("coffee", "cafe", "diner", "sip", "mug", "cup")) and is_indoor_place and _is_diner_story(f"{place_blob} {script.topic}"):
        hint_biome = "diner_interior"
    elif is_indoor_place and any(k in f"{place_blob} {script.topic} {place_key}".lower() for k in ("ocean", "deep sea", "deep_ocean", "submersible", "submarine", "mariana", "trench")):
        hint_biome = "submersible_cockpit" if hint_biome not in ("control_room", "office_interior") else hint_biome
    elif is_indoor_place and any(k in f"{place_blob} {script.topic} {place_key}".lower() for k in ("scholar", "library", "librarian", "book", "archive", "histor", "study", "1518", "medieval", "parchment", "लाइब्रेरी", "किताब")):
        hint_biome = "scholar_study"
    elif not hint_biome and not (has_cut_tree or has_sapling or has_police):
        if is_indoor_place:
            hint_biome = "control_room" if any(k in f"{place_blob} {script.topic}".lower() for k in ("sonar", "grid", "signal", "power", "lab", "research", "depth", "pressure")) else "office_interior"
        else:
            hint_biome = "town_street"
    if hint_biome and not (has_cut_tree or has_sapling or has_police):
        hist_era = _is_historical_era(f"{place_blob} {script.topic}")
        want_snow = (not is_indoor_place) and (
            hint_biome == "snow_mountain"
            or hint_wfx == "snow"
            or bool(re.search(r"\b(?:snow|snowy|winter|frost|arctic)\b|बर्फ", place_blob))
        )
        want_truck = (not is_indoor_place) and (not hist_era) and bool(re.search(r"\b(?:truck|lorry|van|pickup|semi-truck)\b", place_blob))
        want_car = (not is_indoor_place) and (not hist_era) and bool(re.search(r"\b(?:stopped_car|car|cars|sedan|taxi|suv|automobile)\b", place_blob))
        want_weld = (hint_biome == "workshop_garage" or any(w in place_blob for w in ("weld", "torch", "spark", "वेल्ड")))
        want_coffee = _is_diner_story(place_blob) and any(w in place_blob for w in ("coffee", "mug", "cup", "chai", "tea"))
        want_tire = (not is_indoor_place) and bool(re.search(r"\b(?:tire|tyre|wheel|tires|tyres|wheels)\b", place_blob))
        want_fountain = (not is_indoor_place) and ("fountain" in place_blob or "फव्वारा" in place_blob)
        want_flock = (not is_indoor_place) and bool(re.search(r"\b(?:bird|birds|crow|crows|raven|pigeon|flock)\b|कौव|पक्षी", place_blob))
        want_traffic_signal = (not is_indoor_place) and (not hist_era) and any(
            w in f"{place_blob} {script.topic}".lower()
            for w in ("traffic light", "traffic_light", "traffic signal", "traffic_signal", "red signal", "stoplight", "सिग्नल", "ट्रैफिक लाइट")
        )
        want_two_clocks = bool(re.search(r"\btwo\s+clocks\b|dual\s*clock|दो\s*घड़", place_blob))
        want_clock = want_two_clocks or (
            bool(re.search(r"\b(?:wall_clock|clock_face|broken_clock|room clock)\b|घड़ी", place_blob))
            and hint_biome not in ("gaming_bedroom", "living_room", "xray_cutaway")
            and not want_traffic_signal
            and not any(w in place_blob for w in ("traffic", "grid", "blackout", "signal", "gear_box", "gearbox"))
        )
        want_laptop = ("laptop" in place_blob or "coding" in place_blob) and hint_biome != "office_interior"
        want_brain_holo = any(k in place_blob for k in ("brain", "mind", "dimaag", "neuro"))
        want_mall_cart = any(k in place_blob for k in ("shopping cart", "trolley", "groceries")) and hint_biome != "shopping_mall"
        # Collect bespoke custom_props blueprints generated dynamically by asset_library, filtering out fake human blobs
        custom_parts_payload: list[dict[str, Any]] = []
        _human_part_rx = re.compile(r"\b(?:driver|person|human|bystander|pedestrian|character|actor|head|body|torso|face|arm|leg)\b", re.IGNORECASE)
        for b_h in beat_hints:
            for cp in (getattr(b_h, "custom_props", None) or [])[:6]:
                cp_d = cp.model_dump() if hasattr(cp, "model_dump") else (dict(cp) if isinstance(cp, dict) else None)
                if not cp_d:
                    continue
                if _human_part_rx.search(str(cp_d.get("label") or "")):
                    continue
                custom_parts_payload.append(cp_d)
        custom_parts_payload = custom_parts_payload[:8]
        clean_key = re.sub(r"^(?:place|scene|room|zone)_+", "", place_key.strip(), flags=re.IGNORECASE)
        label_raw = re.sub(r"[^A-Z0-9 &]", "", (clean_key if clean_key and clean_key != "station" else script.topic).replace("_", " ").upper())[:18] or "SCENE"
        if label_raw in ("STREET DAY", "VILLAGE DAY", "TOWN DAY", "PLACE A", "PLACE B", "PLACE STREET", "PLACE EXTERIOR", "SCENE"):
            label_str = "TOWN HALL"
        elif label_raw in ("PLACE INTERIOR", "PLACE ROOM", "APARTMENT ROOM", "LIVING ROOM"):
            label_str = "LOUNGE"
        elif label_raw in ("OFFICE INTERIOR", "OFFICE ROOM", "PLACE OFFICE"):
            label_str = "WORKSPACE"
        elif label_raw in ("CONTROL ROOM", "PLACE CONTROL"):
            label_str = "CONTROL BAY"
        elif hint_biome == "scholar_study" and any(w in label_raw for w in ("OFFICE", "DINER", "PLACE", "TOWN HALL", "MARKET", "VILLAGE")):
            label_str = "ARCHIVE"
        else:
            label_str = re.sub(r"\s+(?:INTERIOR|ROOM)$", "", label_raw).strip() or "WORKSPACE"
        extra_blocks: list[str] = []
        if want_traffic_signal:
            extra_blocks.append("""  if (typeof sculpt.trafficSignal === 'function') {
    const tSig = sculpt.trafficSignal({ label: 'SIGNAL 04', openPanel: true, blackoutStart: 0.0, blackoutEnd: 3.0 });
    tSig.group.position.copy(B2T([0.85, 2.30, 0.0]));
    scene.add(tSig.group);
    anchors.traffic_light = [0.35, 2.30, 2.65];
    anchors.red_traffic_light = [0.35, 2.30, 2.65];
    anchors.street_pole = [0.85, 2.30, 1.50];
    anchors.control_panel = [1.03, 2.14, 1.08];
    anchors.gear_box = [1.03, 2.14, 1.08];
    anchors.mechanical_timer = [1.03, 2.14, 1.08];
    customAnimated.push(tSig);
  }""")
        if want_truck:
            extra_blocks.append("""  const trk = sculpt.truck({ color: '#2563eb', label: 'TRUCK' });
  trk.group.name = 'hero_vehicle';
  trk.group.position.copy(B2T([2.45, 3.35, 0]));
  scene.add(trk.group);
  anchors.hero_vehicle = [2.45, 3.35, 0];
  anchors.truck = [2.45, 3.35, 0];
  anchors.driver_door = [1.45, 2.65, 0];""")
        elif want_car:
            extra_blocks.append("""  const sed = sculpt.sedan({ color: '#dc2626' });
  sed.group.name = 'hero_vehicle';
  sed.group.position.copy(B2T([2.15, 2.55, 0]));
  scene.add(sed.group);
  anchors.hero_vehicle = [2.15, 2.55, 0];
  anchors.car = [2.15, 2.55, 0];
  anchors.driver_door = [1.22, 2.05, 0];""")
        if want_weld:
            extra_blocks.append("""  const torch = sculpt.weldingTorch({ bodyColor: '#ef4444' });
  torch.group.name = 'welding_torch';
  torch.group.position.copy(B2T([-0.6, 1.35, 0.85]));
  scene.add(torch.group);
  anchors.welding_torch = [-0.6, 1.35, 0.85];""")
        if want_coffee:
            extra_blocks.append("""  if (!anchors.coffee_mug) {
    const mug = sculpt.coffeeMug({ color: '#f8fafc' });
    mug.group.name = 'coffee_mug';
    mug.group.position.copy(B2T([-0.35, 2.95, 0.92]));
    scene.add(mug.group);
    anchors.coffee_mug = [-0.35, 2.95, 0.92];
  }""")
        if want_tire:
            extra_blocks.append("""  const tireObj = sculpt.tire({ radius: 0.42 });
  tireObj.group.name = 'truck_tire';
  tireObj.group.position.copy(B2T([-1.6, 2.35, 0.0]));
  scene.add(tireObj.group);
  anchors.truck_tire = [-1.6, 2.35, 0.0];
  anchors.loose_tire = [-1.6, 2.35, 0.0];""")
        if want_fountain:
            extra_blocks.append("""  if (typeof sculpt.fountain === 'function') {
    const ftn = sculpt.fountain({ radius: 1.35 });
    ftn.group.name = 'fountain';
    ftn.group.position.copy(B2T([0.0, 3.85, 0.0]));
    scene.add(ftn.group);
    anchors.fountain = [0.0, 3.85, 0.0];
  }""")
        if want_flock:
            extra_blocks.append("""  if (typeof sculpt.flock === 'function') {
    const flockObj = sculpt.flock({ count: 5, color: '#111827', radius: 3.1, height: 3.8 });
    scene.add(flockObj.group);
    customAnimated.push(flockObj);
  }""")
        if want_two_clocks:
            extra_blocks.append("""  if (typeof sculpt.wallClock === 'function') {
    const cFast = sculpt.wallClock({ radius: 0.44, hour: 4.0, label: 'FUN: 3 HRS' });
    cFast.group.position.copy(B2T([-0.68, 2.35, 1.82]));
    cFast.group.name = 'clock_fast';
    const cSlow = sculpt.wallClock({ radius: 0.44, hour: 4.0, label: 'WAIT: 30s' });
    cSlow.group.position.copy(B2T([0.68, 2.35, 1.82]));
    cSlow.group.name = 'clock_slow';
    scene.add(cFast.group, cSlow.group);
    anchors.clock_fast = [-0.68, 2.35, 1.82];
    anchors.clock_slow = [0.68, 2.35, 1.82];
    customAnimated.push({ update: (f, t) => { cFast.spinFast(t, 3.2); cSlow.setClockHours(4.0 + t * 0.008); } });
  }""")
        elif want_clock:
            extra_blocks.append("""  if (typeof sculpt.wallClock === 'function') {
    const cHero = sculpt.wallClock({ radius: 0.44, hour: 4.0, label: '4:00 PM' });
    cHero.group.position.copy(B2T([0.0, 2.55, 1.95]));
    cHero.group.name = 'wall_clock';
    scene.add(cHero.group);
    anchors.wall_clock = [0.0, 2.55, 1.95];
    customAnimated.push({ update: (f, t) => { cHero.spinFast(t, 0.35); } });
  }""")
        if want_laptop:
            extra_blocks.append("""    if (!anchors.chair_seat && typeof sculpt.desk === 'function' && typeof sculpt.laptop === 'function' && typeof sculpt.chair === 'function') {
    const lpDesk = sculpt.desk({ width: 1.7, depth: 0.8, height: 0.78, color: '#9c6b3e' });
    lpDesk.group.position.copy(B2T([0.95, 1.62, 0.0]));
    lpDesk.group.rotation.y = -0.32;
    const lp = sculpt.laptop({ title: 'WORKSPACE', mode: 'code' });
    lp.group.position.copy(B2T([0.88, 1.52, 0.78]));
    lp.group.rotation.y = -0.32;
    const ch = sculpt.chair({ seatColor: '#2563eb' });
    ch.group.position.copy(B2T([0.08, 0.92, 0.0]));
    ch.group.rotation.y = 0.25;
    scene.add(lpDesk.group, lp.group, ch.group);
    anchors.desk_center = [0.95, 1.62, 0.80];
    anchors.laptop = [0.88, 1.52, 0.86];
    anchors.chair_seat = [0.08, 0.92, 0.46];
  }""")
        if want_brain_holo:
            extra_blocks.append("""  if (typeof sculpt.brainHolo === 'function') {
    const br = sculpt.brainHolo({ scale: 1.0 });
    br.group.name = 'brain_holo';
    br.group.position.copy(B2T([1.45, 2.05, 0.0]));
    scene.add(br.group);
    anchors.brain = [1.45, 2.05, 0.5];
    customAnimated.push(br);
  }""")
        if want_mall_cart:
            extra_blocks.append("""  if (typeof sculpt.shoppingCart === 'function') {
    const scart = sculpt.shoppingCart({ filled: true });
    scart.group.name = 'shopping_cart';
    scart.group.position.copy(B2T([1.55, 1.85, 0.0]));
    scene.add(scart.group);
    anchors.shopping_cart = [1.55, 1.85, 0.5];
  }""")
        env_spec_js = json.dumps({"indoor": is_indoor_place, "biome": hint_biome}, ensure_ascii=False)
        is_airplane_cutaway = any(
            k in f"{place_blob} {script.topic}".lower()
            for k in ("airplane", "aircraft", "pinhole", "bleed_hole", "bleed hole", "three panes", "3 panes", "acrylic pane", "cabin pressure", "हवाई जहाज")
        )
        if is_cutaway_stage and is_airplane_cutaway:
            extra_blocks.append("""  if (typeof sculpt.layeredWindowCutaway === 'function') {
    const cutWin = sculpt.layeredWindowCutaway({ accent: '#38bdf8', layers: 3 });
    cutWin.group.name = 'layered_window';
    cutWin.group.position.copy(B2T([0.0, 1.80, 0.0]));
    scene.add(cutWin.group);
    anchors.layered_window = [0.0, 1.80, 1.15];
    anchors.bleed_hole = [0.0, 1.80, 0.72];
    anchors.cabin_pressure = [0.0, 1.80, 1.15];
    const airflow = typeof sculpt.flowParticles === 'function' ? sculpt.flowParticles({ from: [0, 1.12, -1.25], to: [0, 0.72, -2.28], color: '#38bdf8', count: 20 }) : null;
    if (airflow) scene.add(airflow.group);
    const pressureArr = typeof sculpt.forceArrows === 'function' ? sculpt.forceArrows({ count: 5, color: '#ef4444', yBase: 1.25, zStart: -0.95, zEnd: -1.42, flipDir: true }) : null;
    if (pressureArr) scene.add(pressureArr.group);
    customAnimated.push({
      update: (f, t) => {
        const uExplode = 0.85 + 0.45 * Math.sin(t * 0.9);
        cutWin.setExplode(uExplode);
        cutWin.setStress(true, t);
        if (airflow) airflow.update(f, t);
        if (pressureArr) pressureArr.update(f, t);
      }
    });
  }""")
        elif is_cutaway_stage:
            mech_title = re.sub(r"[^A-Z0-9 ]", "", (script.topic or "INTERNAL MECHANISM").upper()).strip()[:20] or "INTERNAL SYSTEM"
            is_pressure_cut = any(
                k in f"{place_blob} {script.topic}".lower()
                for k in ("pressure", "crush", "atm", "mariana", "trench", "deep_ocean", "deep ocean", "submersible", "submarine", "ocean", "दबाव", "समुद्र")
            )
            if is_pressure_cut:
                extra_blocks.append("""  if (typeof sculpt.pressureCutaway === 'function') {
    const pres = sculpt.pressureCutaway({ title: '1100 ATM CRUSH ZONE', accent: '#38bdf8', warnColor: '#ef4444' });
    pres.group.position.copy(B2T([0.0, 1.80, 0.0]));
    scene.add(pres.group);
    anchors.pressure_hull = [0.0, 1.80, 1.05];
    anchors.pressure_cutaway = [0.0, 1.80, 1.05];
    anchors.crushed_metal = [0.0, 1.80, 1.05];
    anchors.depth_gauge = [0.0, 1.80, 1.95];
    customAnimated.push(pres);
  }""")
            else:
                extra_blocks.append(f"""  if (typeof sculpt.mechanismCutaway === 'function') {{
    const mech = sculpt.mechanismCutaway({{ title: {json.dumps(mech_title)}, accent: '#38bdf8', sparks: true }});
    mech.group.position.copy(B2T([0.0, 1.80, 0.0]));
    scene.add(mech.group);
    anchors.mechanism_cutaway = [0.0, 1.80, 1.05];
    anchors.control_panel = [0.0, 1.80, 1.05];
    anchors.gear_box = [0.0, 1.80, 1.05];
    anchors.mechanical_timer = [0.0, 1.80, 1.05];
    customAnimated.push(mech);
  }}""")
        elif custom_parts_payload and (not want_traffic_signal) and hint_biome not in ("deep_ocean", "space_cosmos"):
            extra_blocks.append(f"""  const customParts = {json.dumps(custom_parts_payload, ensure_ascii=False)};
  if (customParts.length && typeof sculpt.fromParts === 'function') {{
    const dynObj = sculpt.fromParts(customParts, {{ name: 'story_custom_prop', scale: 0.9 }});
    dynObj.group.position.copy(B2T([-1.65, 2.35, 0.0]));
    scene.add(dynObj.group);
    anchors.story_custom_prop = [-1.65, 2.35, 0.0];
    customAnimated.push(dynObj);
  }}""")
        if not is_indoor_place and not is_cutaway_stage and hint_biome == "deep_ocean":
            extra_blocks.append("""  if (typeof sculpt.submersible === 'function') {
    const sub = sculpt.submersible({ color: '#facc15', accent: '#38bdf8' });
    sub.group.name = 'submersible';
    sub.group.position.copy(B2T([-0.35, 3.35, 0.95]));
    scene.add(sub.group);
    anchors.submersible = [-0.35, 3.35, 1.45];
    anchors.submarine = [-0.35, 3.35, 1.45];
    customAnimated.push(sub);
  }
  if (typeof sculpt.seaCreature === 'function') {
    const angler = sculpt.seaCreature({ color: '#1e293b', glow: '#22d3ee' });
    angler.group.name = 'sea_creature';
    angler.group.position.copy(B2T([2.05, 3.75, 1.65]));
    scene.add(angler.group);
    anchors.sea_creature = [2.05, 3.75, 1.65];
    anchors.anglerfish = [2.05, 3.75, 1.65];
    customAnimated.push(angler);
  }""")
        if not is_cutaway_stage and hint_biome not in ("deep_ocean", "space_cosmos", "submersible_cockpit"):
            extra_blocks.append("""  if (typeof sculpt.autoStoryGlbs === 'function') {
    const ex = ['chair', 'desk', 'sofa', 'laptop', 'lamp_post', 'tree_broadleaf'];
    const glbAuto = sculpt.autoStoryGlbs(scene, anchors, B2T, { exclude: ex });
    if (glbAuto && typeof glbAuto.update === 'function') customAnimated.push(glbAuto);
  }""")
        extra_js = "\n".join(extra_blocks)
        return f"""// Modular Zones3D + Sculpt3D set ({place_key} / biome={hint_biome})
export function build(THREE, scene, film, ctx) {{
  const {{ B2T, toon, sculpt, zones }} = ctx;
  const zoneRes = zones.build({{ zone: {json.dumps(hint_biome)}, weather: {json.dumps('snow' if want_snow else hint_wfx)}, label: {json.dumps(label_str)}, envSpec: {env_spec_js} }});
  const anchors = {{ ...(zoneRes.anchors || {{}}) }};
  const customAnimated = [];
{extra_js}
  return {{
    anchors,
    update: (f, t) => {{
      if (zoneRes && zoneRes.update) zoneRes.update(f, t);
      for (const co of customAnimated) {{
        if (typeof co.animate === 'function') co.animate(t);
        if (typeof co.update === 'function') co.update(f, t);
      }}
    }},
  }};
}}
"""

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
    "ears/A", "ears/B", "ears/C", "smoke/A", "smoke/B", "smoke/C",
    "board/A", "board/B", "board/C", "lie/A", "lie/B", "lie/C",
    "bin/A", "bin/B", "bin/C", "freefall/A", "freefall/B", "freefall/C",
    "thrown/A", "thrown/B", "thrown/C", "dragged/A", "dragged/B", "dragged/C",
    "crawl/A", "crawl/B", "crawl/C", "fall/A", "fall/B", "fall/C",
    "bike/A", "bike/B", "bike/C", "ladder/A", "ladder/B", "ladder/C",
    "laugh/A", "laugh/B", "laugh/C", "peek/A", "peek/B", "peek/C",
    "drive/A", "drive/B", "drive/C", "wheel/A", "wheel/B", "wheel/C",
    "horse/A", "horse/B", "horse/C", "fish/A", "fish/B", "fish/C",
    "lantern/A", "lantern/B", "lantern/C", "pour/A", "pour/B", "pour/C",
    "revolver/A", "revolver/B", "revolver/C", "sword/A", "sword/B", "sword/C",
    "spear/A", "spear/B", "spear/C", "rope/A", "rope/B", "rope/C",
    "jail/A", "jail/B", "jail/C", "window/A", "window/B", "window/C",
    "handshake/A", "handshake/B", "handshake/C", "counter/A", "counter/B", "counter/C",
    "queue/A", "queue/B", "queue/C", "sunset/A", "sunset/B", "sunset/C",
    "sleep/A", "sleep/B", "sleep/C", "carry/A", "carry/B", "carry/C",
    "dig/A", "dig/B", "dig/C", "sweep/A", "sweep/B", "sweep/C",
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
        m_phase = re.match(r"^([^@+]+)(@=?[-\d.]+)?(\+props)?$", mid)
        if m_phase:
            base_id, phase_tok, props_tok = m_phase.group(1), m_phase.group(2) or "", m_phase.group(3) or ""
            full_id = f"{base_id}{props_tok}"
            if full_id in _VALID_MOVE_IDS:
                return f"m:{base_id}{phase_tok}{props_tok}"
            if base_id in _VALID_MOVE_IDS:
                return f"m:{base_id}{phase_tok}"
        if mid in _VALID_MOVE_IDS:
            return p
        base = mid.split("+")[0].split("@")[0]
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


_DYNAMIC_SHEET_CAST_CACHE: set[str] | None = None


def _resolve_dynamic_sheet_cast(short: str) -> bool:
    """Dynamically verify if `short` matches any cast character across sheet01..sheet17 (.mjs)."""
    global _DYNAMIC_SHEET_CAST_CACHE
    if _DYNAMIC_SHEET_CAST_CACHE is None:
        names: set[str] = set()
        sheets_dir = Path(__file__).resolve().parents[2] / "ricksclips-v11-kit" / "templates" / "vector2d_characters" / "code" / "sheets"
        if sheets_dir.exists():
            for p in sheets_dir.glob("sheet*.mjs"):
                try:
                    names.update(re.findall(r"name:\s*'([^']+)'", p.read_text(encoding="utf-8")))
                except Exception:
                    pass
        _DYNAMIC_SHEET_CAST_CACHE = names
    return short in _DYNAMIC_SHEET_CAST_CACHE


def _sanitize_v11_puppet(raw_puppet: str | None, name: str = "", topic: str = "") -> str:
    rp = (raw_puppet or "").strip()
    ctx_low = f"{name} {topic}".lower()
    is_young_or_gamer = any(w in ctx_low for w in ("boy", "kid", "child", "teen", "gamer", "gaming", "video game", "student")) and not any(
        w in ctx_low for w in ("old", "elder", "grandpa", "baba", "grandfather")
    )
    if rp.startswith("form:") and rp[5:] in {"standard", "dad", "lady", "kid", "elder"}:
        if rp == "form:elder" and is_young_or_gamer:
            return "cast:gamer" if any(w in ctx_low for w in ("gamer", "gaming", "video game", "laptop", "pc")) else "form:kid"
        return rp
    short = rp[5:] if rp.startswith("cast:") else rp
    if _is_historical_era(ctx_low):
        # Prevent modern/out-of-region props (ninja, "$999.99 BILL", "MOM" visor, headset bepari, modern cafe barista) in pre-1870 historical scenes
        modern_or_comedy = {"soccermom", "khoddeder2", "bepari", "aviator", "barista", "programmer", "influencer", "punk", "disco", "business", "scientist"}
        if short in modern_or_comedy or (short == "doctor" and "plague" in ctx_low):
            return "cast:plague" if "plague" in ctx_low else ("cast:monk" if "man" in ctx_low else "form:elder")
    if short == "scholar" and not any(w in ctx_low for w in ("korea", "joseon", "asian", "china")):
        if is_young_or_gamer:
            return "cast:gamer" if any(w in ctx_low for w in ("gamer", "gaming", "video game", "laptop")) else "form:kid"
        return "form:dad" if any(w in ctx_low for w in ("boss", "ceo", "manager", "office")) else (
            "form:elder" if any(w in ctx_low for w in ("old", "elder", "grandpa", "ancient")) else "form:standard"
        )
    if short == "captain" and not any(w in ctx_low for w in ("pirate", "treasure", "galleon", "buccaneer", "corsair", "17th", "18th", "समुद्री डाकू")):
        return "cast:scientist" if any(w in ctx_low for w in ("science", "scientist", "ocean", "deep", "lab", "research", "submersible")) else "form:dad"
    if short == "sheriff" and not any(w in ctx_low for w in ("west", "cowboy", "sheriff", "ranch", "saloon", "texas")):
        return "cast:police_inspector" if any(w in ctx_low for w in ("guard", "security", "police", "cop", "inspector", "watchman")) else "form:standard"
    if short == "knight" and not (_is_historical_era(ctx_low) or any(w in ctx_low for w in ("knight", "armor", "armour", "castle", "sword", "king", "queen"))):
        return "form:standard"
    if short == "ninja" and not any(w in ctx_low for w in ("ninja", "shinobi", "japan", "katana", "stealth", "samurai")):
        return "cast:outlaw" if _is_historical_era(ctx_low) else "form:standard"
    if short == "soccermom" and not any(w in ctx_low for w in ("soccer", "football", "sports mom")):
        return "cast:knitgran" if "old" in ctx_low else "form:lady"
    if short == "khoddeder2" and not any(w in ctx_low for w in ("bill", "shop", "market", "bazaar", "receipt", "store")):
        return "form:standard"
    if short == "skater" and not any(w in ctx_low for w in ("skate", "skateboard", "skatepark", "ollie", "स्केट")):
        return "form:standard"
    if short == "gamer" and not any(w in ctx_low for w in ("game", "gaming", "video game", "console", "arcade", "esports", "stream", "गेम")):
        return "form:standard"
    if short == "programmer" and not any(w in ctx_low for w in ("code", "coding", "program", "developer", "software", "hacker", "app", "कोड")):
        return "form:standard"
    if short == "farmer" and not any(w in ctx_low for w in ("farm", "crop", "wheat", "emu", "fence", "village")):
        return "form:standard"
    if short == "bepari" and not any(w in ctx_low for w in ("driver", "trucker", "commuter", "motorist", "headset", "office", "call")):
        return "form:standard"
    if short == "mechanic" and any(w in ctx_low for w in ("driver", "trucker", "commuter", "motorist")) and not any(
        w in ctx_low for w in ("mechanic", "weld", "repair", "garage")
    ):
        return "cast:railway" if any(w in ctx_low for w in ("train", "rail", "locomotive", "station")) else "cast:bepari"
    if short == "police":
        return "cast:police_inspector"
    if short in _VALID_CAST_NAMES:
        return f"cast:{short}"
    # Also accept any character puppet defined directly across sheet*.mjs even if newly added
    if short and _resolve_dynamic_sheet_cast(short):
        return f"cast:{short}"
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
    critique_image_paths: list[Path] | None = None,
) -> str:
    """Author a story-tailored PBR `sets/<place>.js` module via LLM following `CB_RULES` & `look3d.mjs`."""
    has_key = bool(settings and (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key))
    if not has_key:
        record_fallback("set_js", f"no_llm_key (place={place_key})", detail="No Gemini/Groq/OpenRouter key; using deterministic set.")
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
    prev_js_snippet = f"\nPREVIOUS SET MODULE CODE TO IMPROVE/FIX:\n```js\n{prev_js.strip()[:5500]}\n```\n" if prev_js.strip() else ""
    repair_blk = f"\nFIX THIS PREVIOUS JS SYNTAX/RUNTIME ERROR OR VISION CRITIQUE (look at the attached rendered frames if supplied):{prev_js_snippet}\n{error_feedback}\n" if (error_feedback or prev_js_snippet) else ""
    light_mode = str(place_spec.get("light") or (blueprint_place or {}).get("light") or "day")
    sky_kind = str(place_spec.get("sky_kind") or (blueprint_place or {}).get("sky_kind") or "clear-day")
    biome_hint = str((blueprint_place or {}).get("biome") or place_spec.get("biome") or "town_street")
    weather_hint = str((blueprint_place or {}).get("weather_fx") or place_spec.get("weather_fx") or "none")
    if not _is_diner_story(f"{script.topic} {place_key} {beat_summary}"):
        code_no_diner_fix = True
    else:
        code_no_diner_fix = False
    is_outdoor_hostile = biome_hint in ("deep_ocean", "space_cosmos")
    indoor_flag = (biome_hint not in ("deep_ocean", "space_cosmos", "snow_mountain", "highway_road", "town_street", "market_square", "outback_open", "game_world")) and (
        light_mode in ("interior", "studio_dark")
        or any(
            w in f"{place_key} {biome_hint}".lower()
            for w in (
                "room", "office", "police", "desk", "interior", "notebook", "shop", "lab", "court",
                "diner", "cafe", "kitchen", "house", "garage", "workshop", "cabin", "cockpit", "clinic", "store", "hall",
                "mall", "airport", "terminal", "hospital", "museum", "gym", "bakery", "bank", "hotel", "cinema", "school",
                "aircraft_cabin", "submersible_cockpit", "xray_cutaway", "cutaway",
            )
        )
    )
    _out_only = ("asphalt", "highway", "median", "storefront", "axle", "truck", "sedan", "street", "road", "fence", "market_stall")
    _in_only = ("booth", "office_desk", "dining", "counter")
    filtered_bp_props = []
    for p in bp_props:
        if not isinstance(p, dict) or not p.get("name"):
            continue
        pnm_l = str(p.get("name")).lower()
        if indoor_flag and any(tok in pnm_l for tok in _out_only):
            continue
        if (not indoor_flag) and any(tok in pnm_l for tok in _in_only):
            continue
        filtered_bp_props.append(p)
    props_contract = "\n".join(
        f"  - anchors.{p.get('name')}: pos={p.get('pos')} | desc={p.get('desc')}"
        + (f" | canvas_text={json.dumps(p.get('canvas_text'))}" if p.get("canvas_text") else "")
        for p in filtered_bp_props
    )
    events_contract = "\n".join(
        f"  - t={ev.get('t0')}..{ev.get('t1')}s: target={ev.get('target')} | behavior={ev.get('behavior')} | {ev.get('detail', '')}"
        for ev in bp_events if isinstance(ev, dict)
    )
    indoor_rule = (
        "\n   - **STRICT INDOOR ROOM SEPARATION (indoor=true):** Keep this scene 100% INSIDE an enclosed room via `ctx.zones.build({ zone: '"
        + biome_hint
        + "' })`. **FORBIDDEN indoors:** NEVER place `sculpt.truck`, `sculpt.sedan`, exterior asphalt highway stripes/roads, `sculpt.streetShop` building facades, or outdoor trees inside an indoor room! Vehicles belong ONLY in outdoor highway/street places; indoor sets contain only booths/counters/tables/coffee mugs/monitors/windows looking out."
        if indoor_flag
        else ""
    )
    story_prop_ctx = f"{script.topic} {beat_summary} {props_contract} {events_contract}".lower()
    show_vehicle_prompts = (not indoor_flag) and any(
        w in story_prop_ctx for w in ("truck", "lorry", "car", "sedan", "tire", "tyre", "wheel", "highway", "traffic", "weld", "mechanic", "garage", "गाड़ी", "ट्रक", "कार", "टायर", "पहिया")
    )
    vehicle_prompt_lines = (
        "\n     - **Military / Cargo Truck:** `const trk = sculpt.truck({ color: '#4d5d2b', label: 'ARMY' }); trk.group.position.copy(B2T([x, y, 0])); scene.add(trk.group);` -> cab + windshield + wood bed + headlights + 6 MakeWheels flush on `y=0`!"
        "\n     - **Car / Sedan:** `const car = sculpt.sedan({ color: '#3b78b8' }); car.group.position.copy(B2T([2.15, 2.05, 0])); scene.add(car.group);` -> sculpted ExtrudeGeometry body, 5-spoke wheels, red valve stem, `car.setChalkProgress(0..1)` & `car.quiverAt(f, hitFrame)`!"
        "\n     - **Vehicle Tools:** `sculpt.weldingTorch({ bodyColor: '#2563eb' })`, `sculpt.wrenchTool()`, `sculpt.tire({ radius: 0.42 })`."
        if show_vehicle_prompts
        else "\n     - **STRICT PROP DISCIPLINE:** ONLY build objects requested by `EXACT WORLD PROPS` or the spoken beats above! NEVER invent random `sculpt.tire`, `sculpt.truck`, `sculpt.sedan`, or `sculpt.weldingTorch` if the story is not about vehicles or mechanics."
    )

    prompt = f"""You are the Lead 3D Set Builder for RicksClips V1.1 Three.js engine (`templates/threejs_film/look3d.mjs`).
Write ONE complete, rich, bug-free ES module `export function build(THREE, scene, film, ctx)` for place "{place_key}" (biome="{biome_hint}", weather="{weather_hint}", light="{light_mode}", sky_kind="{sky_kind}", indoor={str(indoor_flag).lower()}).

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
   - `const {{ B2T, toon, pbr, relief, sky, trees, fx, sculpt, partFx, zones }} = ctx;`
- **COMPOSABLE BIOME & WEATHER FOUNDATION (RECOMMENDED):** Start with `const zoneRes = zones.build({{ zone: {json.dumps(biome_hint)}, weather: {json.dumps(weather_hint)}, label: {json.dumps(re.sub(r'^(?:place|scene|room|zone)_+', '', str(place_key).strip(), flags=re.IGNORECASE).replace('_', ' ').upper()[:14] or 'SCENE')}, envSpec: {{ indoor: {str(indoor_flag).lower()} }} }});` (`zone` in `'deep_ocean'|'space_cosmos'|'town_street'|'bus_stop'|'snow_mountain'|'highway_road'|'workshop_garage'|'diner_interior'|'office_interior'|'gaming_bedroom'|'living_room'|'game_world'|'shopping_mall'|'airport_terminal'|'aircraft_cabin'|'xray_cutaway'|'hospital_clinic'|'police_precinct'|'outback_open'|'market_square'|'<any_custom_venue_slug>'`), keep the central actor corridor clear, and ALWAYS call `zoneRes.update(f, t);` inside `update(f, t)` so snow/rain/dust/bubbles/clocks/escalators animate! Merge `...zoneRes.anchors` into your returned `anchors`.
   - **NO DUPLICATE INTERIORS / NO FLOATING DESKS / SAFE APIs:** For enclosed interior zones (`gaming_bedroom`, `office_interior`, `living_room`, `diner_interior`, `scholar_study`, `workshop_garage`, `shopping_mall`, `airport_terminal`, `aircraft_cabin`, `xray_cutaway`, `hospital_clinic`, `police_precinct`, and `auto_environment`), `zones.build()` ALREADY builds the complete furnished room, sky window, floor, chair, desk/counters/escalator/airplane/bed/cutaway-pedestal, and lighting without clipping! NEVER build duplicate custom floors, walls, ceilings, or extra desks (`sculpt.desk`, `BoxGeometry` tabletops) over `zones.build()`. Place tabletop items (`laptop`, `coffeeMug`, `controller`) at desk surface `z = 0.78` (`anchors.desk_center`), NEVER at `z = 0.0` (floor) and NEVER floating above `z = 1.0`. NEVER call `partFx.sparkBurst` (it does not exist); always guard `if (typeof obj.animate === 'function') obj.animate(t);`.
   - **NEW SCULPTED, GLB & CUTAWAY BUILDERS AVAILABLE (`sculpt.*`):** `sculpt.submersible({{ color: '#facc15', accent: '#38bdf8' }})`, `sculpt.seaCreature({{ color: '#1e293b', glow: '#22d3ee' }})`, `sculpt.glbModel('<any_cached_key_from_manifest>', {{ targetHeight, toonify: true }})`, `sculpt.trafficSignal({{ label: 'SIGNAL 04', openPanel: true, blackoutStart: 0.0, blackoutEnd: 3.0 }})`, `sculpt.mechanismCutaway({{ title: 'INTERNAL MECHANISM', accent: '#38bdf8', sparks: true }})`, `sculpt.layeredWindowCutaway({{ accent: '#38bdf8', layers: 3 }})`, `sculpt.flowParticles({{ from, to, color, count }})`, `sculpt.forceArrows({{ count, color, yBase }})`, `sculpt.midAirSplash({{ mugColor: '#f8fafc', liquidColor: '#6f4e37' }})`, `sculpt.photonField({{ count: 24, color: '#fde047', accent: '#38bdf8' }})`, `sculpt.moleculeCloud({{ count: 16, color: '#38bdf8' }})`, `sculpt.airplane(...)`, `sculpt.mallShowcase(...)`, `sculpt.escalator(...)`, `sculpt.checkInCounter(...)`, `sculpt.luggageCart(...)`, `sculpt.shelfAisle(...)`, `sculpt.hospitalBed(...)`, `sculpt.brainHolo(...)`, `sculpt.shoppingCart(...)`, `sculpt.dualClocks(...)`, plus `sculpt.fromParts([...], {{ name }})` ONLY for inorganic machinery/props (NEVER create sphere/box fake human bodies or heads!).
   - **BRIGHT LIGHTING, SITTING SEATS, LAPTOPS, GAMING & CLOCKS:** Keep indoor rooms well-lit (`#f5efe6`, `#e2e8f0`, `#ffffff`). Outdoor scenes automatically get sunlit sky + clouds (`sunrise`, `golden-sunset`, `clear-day`). Whenever adding seats/clocks not already in `zoneRes.anchors`, place `sculpt.chair` at `[0.08, 0.92, 0]`, `sculpt.desk` at `[0.95, 1.62, 0]`, use `sculpt.wallClock(...)` ONLY if the story explicitly features a wall clock (NEVER substitute a clock for a traffic light or control box!), **CRITICAL FOR `xray_cutaway`:** NEVER assemble tiny flat pancake gears with `fromParts` — ALWAYS instantiate `sculpt.mechanismCutaway({{ title: 'SYSTEM CUTAWAY', accent: '#38bdf8', sparks: true }})` at `B2T([0.0, 1.80, 0.0])` (or `sculpt.layeredWindowCutaway` strictly for airplane windows), and `sculpt.gameWorldVfx(...)`!
   - **GROUNDED `z = 0.0` & TRANSPARENT WINDOWS & BRIGHT PALETTE:** ALL `sculpt.desk`, `sculpt.crate`, `sculpt.fence`, `sculpt.tire`, `sculpt.truck`, `sculpt.sedan`, `sculpt.streetShop` ALREADY sit on `y=0` — place every booth, desk, table, truck, and tire on the floor at `B2T([x, y, 0.0])` (NEVER `z=0.8`!). NEVER build a window out of opaque dark `toon('#1e293b')` boxes (use transparent blue pane `transparent: true, opacity: 0.35`, or rely on `zones.build`). Keep rooms brightly lit (`#f5efe6`, `#fef3c7`).{indoor_rule}
   - **`relief(kind, hex, opts)`**: 1st arg MUST be a preset string `'stone'|'cobble'|'brick'|'wood'|'mud'|'bark'|'grass'|'tile'|'plaster'`, 2nd arg hex `'#888888'`, 3rd optional `{{ scale: 1.4 }}`.
   - **`pbr.metal(preset)`**: arg MUST be a preset string `'iron'|'steel'|'bronze'|'gold'|'brass'|'wet'` — NEVER pass an object `{{...}}`!
    - **NEVER TELEPORT PROPS TO `z=0` OR USE `anchors.*[1]` AS HEIGHT (`Y`):** Store `const fooBase = B2T(anchors.foo);` and ONLY animate by offsetting from `fooBase` (e.g. `foo.group.position.x = fooBase.x + Math.sin(t * 2) * 0.18;`), **NEVER** assign `foo.group.position.z = Math.sin(...)` (that puts the prop at `z=0` right in front of the camera lens blocking the actor's face!).
   - **NEVER FLOAT OR USE `anchors.*[1]` AS VERTICAL HEIGHT (`Y`):** `ctx.B2T([x, y, z])` maps plan `[x, y, z]` (`y = depth away`, `z = height above floor`) -> Three.js `[x, z, -y]`. In `update(f, t)`, if you animate a group placed via `B2T(anchors.foo)`, NEVER write `foo.position.y = anchors.foo[1]` (that lifts it 2m into the sky!) — vertical base is `anchors.foo[2] || 0` (`y = 0` on the ground!).
   - **`ctx.sculpt` Curved/Beveled Grounded Builders (USE THESE INSTEAD OF RAW BOXES/SPHERES!):**
     - **Animal / Bird / Emu / Ostrich (ONLY FOR REAL BIRDS/ANIMALS — NEVER FOR HUMANS/PAINTERS/WORKERS!):** `const bird = sculpt.bird({{ scale: 1.0, bodyColor: '#46372d' }}); bird.group.position.copy(B2T([x, y, 0])); scene.add(bird.group);`. All human characters/painters/workers are ALREADY rendered by `film.js` 2D cast cards!
     - **DO NOT LAYER DUPLICATE GROUND OR SUMMER TREES OVER SNOWY ZONES:** `ctx.zones.build(...)` ALREADY builds the ground road, snowy pine trees, buildings, and weather! Only add bespoke story props (`newsBoard`, `wallClock`, `kioskScreen`, `signBoard`, `coffeeMug`, `crate`) matching this scene.{vehicle_prompt_lines}
     - **Newspaper / Breaking News / Media Signboard:** `const board = sculpt.newsBoard({{ headline: 'BREAKING!', subhead: 'STORY UPDATE', tag: 'PRESS' }}); board.group.position.copy(B2T([x, y, 0])); scene.add(board.group);` -> grounded easel + `512x640` front-page CanvasTexture + `board.redraw(...)`!
     - **Fence / Barrier:** `const fnc = sculpt.fence({{ length: 3.2, panels: 4 }}); fnc.group.position.copy(B2T([x, y, 0])); scene.add(fnc.group);` -> `fnc.setBuiltProgress(0..1)` to rise smoothly on construction beats!
     - **Supply / Prop Crate:** `const crt = sculpt.crate({{ label: 'AMMO', color: '#9a6534' }}); crt.position.copy(B2T([x, y, 0])); scene.add(crt);`
     - **Town / Village Houses:** `sculpt.cottage({{ width: 3.4, height: 3.0, depth: 2.6, wallColor: '#efe7d6', roofColor: '#b45309', signText: '' }})` -> pitched-roof home with chimney & glowing window! For towns/villages, place multiple houses along the back (`y >= 4.8`) and sides so towns look full of homes.
     - **Water Fountain:** `sculpt.fountain({{ radius: 1.45, waterColor: '#38bdf8' }})` -> sculpted stone basin, sparkling water & top spout (NEVER use `sculpt.streetShop` to represent a fountain!).
     - **Upright Sign / Diagnostic Board:** `sculpt.signBoard({{ title: 'WARNING', lines: ['LINE 1'], accent: '#dc2626', standHeight: 1.65 }})` -> freestanding upright board facing the camera (NEVER lay signs flat on the ground!).
     - **Shatterable Glass Window:** `sculpt.windowPane({{ width: 2.2, height: 1.55, frameColor: '#451a03' }})` -> `win.setCracked(true)` triggers stress-fracture crack lines on impact!
     - **Wristwatch / Small Prop:** `sculpt.wristwatch()` -> sleek wrist prop (`0.14m`) instead of blocky boxes! NEVER build fake human crowds out of raw `BoxGeometry` (`R.cards` spawns all crowd actors!).
     - **Bird / Crow Flock:** `const flk = sculpt.flock({{ count: 5, color: '#111827', radius: 3.1, height: 3.8 }}); scene.add(flk.group);` -> call `flk.update(f, t)` inside `update(f, t)` whenever birds/crows/ravens appear!
     - **Universal Custom Procedural Objects (`sculpt.fromParts`):** If a beat needs ANY bespoke object not listed above (e.g. parchment chart, moldy bread, helicopter, crystal, anvil), build it dynamically with `const propObj = sculpt.fromParts([{{ shape: 'box'|'cylinder'|'sphere'|'cone'|'torus'|'sign_board', color: '#...', x: 0, y: 0.5, z: 0, sx: 0.8, sy: 0.5, sz: 0.8, motion: 'bob'|'spin'|'static'|'pulse' }}], {{ name: '<prop_name>' }}); propObj.group.position.copy(B2T([x, y, 0])); scene.add(propObj.group);` and call `propObj.animate(t)` in `update(f, t)`!
     - **Architecture & Street Props (`sculpt.*`):** `sculpt.coffeeMug({{ color: '#f8fafc' }})`, `sculpt.streetShop({{ wallColor, roofColor, signText, snowCap }})`, `sculpt.pineTree({{ scale, snowCap }})`, `sculpt.streetLamp({{ height, snowCap }})`! **IMPORTANT:** NEVER chain `.position.set(...)` inside `scene.add(...)` (`scene.add(mesh.position.set(...))` breaks because `.set()` returns a `Vector3`!). NEVER render coffee steam or smoke as a solid `ConeGeometry` pyramid (`coffeeMug` already animates subtle steam!).
     - **CRITICAL FOR `film.verbs`:** ALWAYS set `obj.name = '<prop_name>'` (matching `anchors.<prop_name>`) on every animated prop/vehicle/tool so `verbs.mjs` physics verbs locate and move/throw/emit particles from it!
     - **Live telemetry / monitor / kiosk:** `const kiosk = sculpt.kioskScreen({{ title: 'SCANNER', lines: ['NO VIOLATION'], accent: '#0ea5e9' }}); kiosk.position.copy(B2T([x, y, 0])); scene.add(kiosk);` (`kiosk.redraw(...)` inside `update`!)
     - **Parking meter / dial pole:** `const meter = sculpt.parkingMeter({{ label: '2H LIMIT' }}); meter.position.copy(B2T([x, y, 0])); scene.add(meter);`
     - **CRITICAL:** `zones.build(...)` returns `{{ zone, anchors, update }}` (NOT a `THREE.Object3D` and has NO `.group`) — NEVER pass `zoneRes` to `scene.add(...)`!
     - **Desk / beveled block:** `sculpt.desk({{ color: '#9c6b3e' }})` and `sculpt.extrudeBox(w, h, d, r, mat)` for custom curved shapes!
     - **Spring impact recoil inside `update(f, t)`:** call `sculpt.quiverMesh(mesh, f, hitFrame, amp);` as a standalone statement (never multiply numbers by it!) and highlight pulses via `partFx.strongBlink(f, {{ f0, n: 3, len: 8 }})`!
   - **BEAT-BY-BEAT PROP VISIBILITY & MOTION (SO SCENES EVOLVE WITH THE STORY!):** Toggle story-specific props inside `update(f, t)` by beat timestamp (`t >= beatStart`), e.g. hide Beat 3's `newsBoard` until Beat 3 (`newsBoard.visible = t >= 8.0`), animate `fence.setBuiltProgress(...)` on fencing beats, move birds/vehicles smoothly along `x` while staying grounded (`y = 0`), instead of leaving one static crate frozen for all beats!
   - **CRITICAL EXACT RETURN VALUES (NEVER `.group` ON `sky.clouds` OR `[0]` ON `B2T`!):**
     - `const clouds = sky.clouds({{ kind: {json.dumps(sky_kind)}, seed: 5 }});` -> **ALREADY adds to `scene`** and returns a `THREE.Group` directly! Use `clouds.position.x = ...`, **NEVER** `clouds.group` and **NEVER** `scene.add(clouds.group)`!
     - `trees.tree({{ kind: 'oak'|'cypress'|'olive'|'blossom', at: [x, y, 0], seed: N, height: 6.2 }})` -> **ALREADY adds to `scene`** directly!
     - `B2T([x, y, z])` returns a **`THREE.Vector3`** (`B2T(...).x`, `.y`, `.z`) — **NEVER** write `B2T(...)[0]`!
     - Painted metals/cars/plastics use `toon('#5b9bd5')`.
     - If you use `sculpt.sedan(...)`, use **`sedanObj.heroWheel`**, **`sedanObj.setChalkProgress(0..1)`**, and **`sedanObj.quiverAt(f, hitFrame)`** directly — do NOT spawn a second disconnected cylinder wheel floating on the street!
     - Never add `THREE.BackSide` ink shells, raw single-box placeholders, or `new THREE.ShaderMaterial(...)` (`relief(...)` and `pbr.metal(...)` ALREADY return finished `THREE.Material` objects — NEVER pass them inside `map:` or `normalMap:`!).
4. Dynamic 2D Illustrations (`THREE.CanvasTexture`): Whenever a prop has `canvas_text`, signage, dials, clocks, screens, tickets, or notebooks (and not already drawn via `sculpt.kioskScreen`), draw a crisp high-res `512x320` or `512x512` `CanvasTexture` (`colorSpace = THREE.SRGBColorSpace`, `MeshBasicMaterial({{ map: tex, toneMapped: false, side: THREE.DoubleSide }})`), AND redraw inside `update(f, t)` when its visual phase changes (remembering `tex.needsUpdate = true` only when state changes)!
5. Guard against NaN or zero-scale (`scale.setScalar(Math.max(0.01, ...))`), never use external image URLs (`fetch`/textures must be procedural or `ctx.*`), and return `{{ anchors: {{ center: [0, 0.5, 0], ...all prop coordinates... }}, update: (f, t) => {{ ... }} }}`.
6. Output ONLY raw valid JavaScript ES module code starting with `export function build(THREE, scene, film, ctx) {{` — zero markdown prose."""

    router = LLMRouter(settings)  # type: ignore[arg-type]
    try:
        sys_txt = "Output strictly executable browser ES module JS for Three.js r165 using ctx.zones, ctx.sculpt, ctx.partFx, ctx.relief, ctx.pbr, ctx.trees, ctx.sky, and CanvasTexture. No markdown prose."
        if critique_image_paths and hasattr(router, "complete_text_with_images"):
            raw, _ = router.complete_text_with_images(sys_txt, prompt, critique_image_paths)
        else:
            raw, _ = router.complete_text(sys_txt, prompt)
        code = _JS_FENCE_RE.sub(lambda m: m.group(1), raw).strip()
        if "```" in code:
            m = _JS_FENCE_RE.search(raw)
            if m:
                code = m.group(1).strip()
        has_pascal_hallucination = bool(re.search(r"\b(?:THree|Ctx|Zones\.Build|Sculpt\.\w+)\b", code))
        if ("export function build" not in code or code.count("{") != code.count("}") or has_pascal_hallucination) and getattr(settings, "gemini_api_key", "") and hasattr(router, "_call_gemini"):
            try:
                raw_g = router._call_gemini(sys_txt, prompt, json_mode=False)
                code_g = _JS_FENCE_RE.sub(lambda m: m.group(1), raw_g).strip()
                if "export function build" in code_g and code_g.count("{") == code_g.count("}") and not re.search(r"\b(?:THree|Zones\.Build)\b", code_g):
                    code = code_g
            except Exception:
                pass
        if re.search(r"\b(?:THree|Zones\.Build)\b", code):
            for _src, _dst in (
                (r"\bTHree\b", "THREE"),
                (r"\bCtx\b", "ctx"),
                (r"\bScene\b", "scene"),
                (r"\bFilm\b", "film"),
                (r"\bZones\.Build\b", "zones.build"),
                (r"\bToon\b", "toon"),
                (r"\bPbr\b", "pbr"),
                (r"\bRelief\b", "relief"),
                (r"\bSculpt\b", "sculpt"),
                (r"\bPartFX\b", "partFx"),
                (r"\bSkies\b", "sky"),
                (r"\bTrees\b", "trees"),
                (r"\bZoneRes\b", "zoneRes"),
            ):
                code = re.sub(_src, _dst, code)
        if indoor_flag:
            code = re.sub(r"""(['"])OFFICE INTERIOR\1""", r"\1WORKSPACE\1", code, flags=re.IGNORECASE)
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
            record_fallback("set_js", f"llm_returned_invalid_module (place={place_key})", detail=code[:200])
            return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
        has_material_or_zone = any(
            tok in code for tok in ("relief(", "pbr.metal(", "toon(", "zones.build(", "sculpt.", "trees.")
        )
        if not has_material_or_zone:
            record_fallback("set_js", f"llm_module_has_no_materials (place={place_key})", detail=code[:200])
            return build_deterministic_set_js(place_key, place_spec, script, beat_hints, beat_timings=beat_timings)
        # Sanitize common Three.js API mistakes (clouds.group / B2T(...)[0] / anchors.*[1] float / bare position.z overwrite)
        code = re.sub(r"scene\.add\(\s*([A-Za-z_]\w*)\.group\s*\)\s*;?", lambda m: "" if "cloud" in m.group(1).lower() else m.group(0), code)
        code = re.sub(r"\b(clouds\w*)\.group\b", r"\1", code)
        code = re.sub(r"B2T\(([^)]+)\)\[0\]", r"B2T(\1).x", code)
        code = re.sub(r"B2T\(([^)]+)\)\[1\]", r"B2T(\1).y", code)
        code = re.sub(r"B2T\(([^)]+)\)\[2\]", r"B2T(\1).z", code)
        code = re.sub(r"\.position\.y\s*=\s*anchors\.([A-Za-z_]\w*)\[1\]", r".position.y = (anchors.\1[2] || 0)", code)
        # Clamp accidental z>0.15 elevation on floor-standing desks/booths/tables/tires/fences back to floor z=0
        code = re.sub(
            r"((?:booth|desk|officeDesk|table\w*|brokenTable|tire\w*|truckTire|highwayMedian|streetShop|marketStall|storefront|fountain)\w*(?:\.group)?\.position\.copy\(\s*B2T\(\[[^,\]]+,[^,\]]+,\s*)(?:0\.[2-9]\d*|[1-9]\d*(?:\.\d+)?)\s*(\]\)\s*\))",
            r"\g<1>0.0\2",
            code,
        )
        # Push parked/street vehicles out of the actor corridor (y < 2.3) so cars never sit under characters' feet!
        code = re.sub(
            r"((?:sedan\w*|car\w*|truck\w*|van\w*|bus\w*|taxi\w*)(?:\.group)?\.position\.copy\(\s*B2T\(\[\s*[^,\]]+,\s*)(?:0(?:\.\d+)?|1(?:\.\d+)?|2\.[0-2]\d*)(,\s*[^,\]]+\]\)\s*\))",
            r"\g<1>2.65\2",
            code,
        )
        # Keep foreground actor stage (y < 3.0) clear of buildings & fountains so characters never clip into shops or stone basins
        code = re.sub(
            r"((?:streetShop|dinerStorefront|market\w*|stall\w*|shop\w*)(?:\.group)?\.position\.copy\(\s*B2T\(\[\s*[^,\]]+,\s*)(?:[0-3](?:\.\d+)?)(,\s*[^,\]]+\]\)\s*\))",
            r"\g<1>4.8\2",
            code,
        )
        code = re.sub(
            r"((?:fountain\w*|well\w*|stage\w*)(?:\.group)?\.position\.copy\(\s*B2T\(\[\s*[^,\]]+,\s*)(?:[0-2](?:\.\d+)?)(,\s*[^,\]]+\]\)\s*\))",
            r"\g<1>3.8\2",
            code,
        )
        if _is_historical_era(f"{script.topic} {place_key}"):
            code = re.sub(
                r"sculpt\.(?:sedan|truck)\s*\(\s*\{[^}]*\}\s*\)",
                "(() => { const g = new THREE.Group(); g.group = g; return g; })()",
                code,
            )
            code = re.sub(r"""(['"])#facc15\1""", r"\1#78716c\1", code)
        if indoor_flag:
            # Never spawn an exterior sculpt.streetShop building facade or streetLamp inside an enclosed indoor room!
            code = re.sub(
                r"sculpt\.(?:streetShop|streetLamp)\s*\(\s*\{?[^)]*\}?\s*\)",
                "(() => { const g = new THREE.Group(); g.group = g; return g; })()",
                code,
            )
            # When zones.build() already builds an indoor chair/desk room, suppress duplicate manual chairs over the actor seat
            if "zones.build(" in code and any(z in code for z in ("gaming_bedroom", "office_interior", "living_room", "diner_interior", "scholar_study")):
                code = re.sub(
                    r"sculpt\.chair\s*\(\s*\{?[^)]*\}?\s*\)",
                    "(() => { const g = new THREE.Group(); g.group = g; g.userData.__skipDup = true; return g; })()",
                    code,
                )
                code = re.sub(
                    r"const\s+(chair\w*|gamingChair\w*|deskObj\w*)\s*=\s*new\s+THREE\.Group\(\)\s*;",
                    r"const \1 = new THREE.Group(); \1.userData.__skipDup = true;",
                    code,
                )
                code = re.sub(
                    r"(export\s+function\s+build\s*\(\s*THREE\s*,\s*scene\s*,\s*film\s*,\s*ctx\s*\)\s*\{)",
                    r"\1\n  const __inDupRoom = true;",
                    code,
                    count=1,
                )
            if biome_hint == "gaming_bedroom" or "gaming" in place_key.lower():
                code = re.sub(r"""(['"])scholar_study\1""", r"\1gaming_bedroom\1", code)
            if _is_historical_era(f"{script.topic} {place_key}"):
                code = re.sub(r"""(['"])office_interior\1""", r"\1scholar_study\1", code)
                code = re.sub(r"""(['"])OFFICE INTERIOR\1""", r"\1ARCHIVE\1", code, flags=re.IGNORECASE)
            hints_low_pol = f"{script.topic} {' '.join(b.narration or '' for b in beat_hints)}".lower()
            if not re.search(r"\b(?:police|cop|detective|arrest|jail|crime|theft|precinct|thana|murder|court)\b", hints_low_pol):
                code = re.sub(r"""(['"])police_precinct\1""", r"\1office_interior\1", code)
                code = re.sub(r"""(['"])POLICE PRECINC[T]?\1""", r"\1WORKSPACE\1", code, flags=re.IGNORECASE)
        # Prevent `.position.z = Math.sin(...)` from overwriting B2T depth & teleporting props in front of camera at z=0!
        code = re.sub(
            r"([A-Za-z_]\w*(?:\.group)?)\.position\.z\s*=\s*Math\.(?:sin|cos)\([^;]+\)\s*[^;]*;",
            r"/* depth z locked at B2T anchor */ \1.rotation.y = Math.sin(t * 1.4) * 0.04;",
            code,
        )
        # Prevent multiplying by void return of sculpt.quiverMesh(...) which yields NaN and vanishes props!
        code = re.sub(
            r"\*\s*sculpt\.quiverMesh\s*\([^)]*\)",
            "",
            code,
        )
        # Fix broken JS: scene.add(expr.position.set(...)) passes a Vector3 instead of Mesh!
        code = re.sub(
            r"scene\.add\(\s*([A-Za-z0-9_.()]+\.(?:extrudeBox|Mesh)\([^;]+?\))\.position\.set\(([^)]+)\)\s*\)\s*;",
            r"/* sanitized broken scene.add(.position.set) */",
            code,
        )
        # Guard `.group.position.copy(...)`, illegal material maps (`map: relief(...)`), and `scene.add(...)`
        code = re.sub(r"\b(?:map|normalMap|roughnessMap|bumpMap)\s*:\s*(?:relief|pbr\.metal)\([^)]*\)", r"color: '#94a3b8'", code)
        code = re.sub(r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\.group\.position\.copy\(([^)]+)\)", r"__setPos(\1, \2)", code)
        if "const __safeAdd" not in code:
            code = re.sub(r"(?<![.\w])scene\.add\s*\(", "__safeAdd(", code)
            code = re.sub(
                r"(export\s+function\s+build\s*\(\s*THREE\s*,\s*scene\s*,\s*film\s*,\s*ctx\s*\)\s*\{)",
                r"\1\n  const __safeAdd = (...xs) => xs.forEach(x => { const t = x && x.group ? x.group : x; if (t && t.isObject3D && !(t.userData && t.userData.__skipDup) && !(typeof __inDupRoom !== 'undefined' && /chair|sofa|seat|bench/i.test(t.name || ''))) scene.add(t); });\n  const __setPos = (o, v) => { const t = o && o.group ? o.group : o; if (t && t.position && v) t.position.copy(v); };",
                code,
                count=1,
            )
        # Auto-shim any undeclared prop identifiers touched in update() so ReferenceError never aborts a frame render
        declared_ids = set(re.findall(r"(?:const|let|var|function)\s+([A-Za-z_]\w*)", code))
        declared_ids.update({
            "THREE", "scene", "film", "ctx", "pbr", "zones", "sculpt", "partFx", "anchors",
            "B2T", "zoneRes", "Math", "window", "document", "console", "Object", "Array",
            "Number", "String", "Boolean", "Set", "Map", "Promise", "Date", "JSON",
            "new", "null", "true", "false", "undefined", "NaN", "Infinity", "typeof", "void",
            "delete", "in", "instanceof", "if", "else", "for", "while", "do", "switch",
            "case", "return", "try", "catch", "finally", "throw", "class", "extends", "super",
            "const", "let", "var", "function", "async", "await", "yield", "import", "export",
            "default", "from", "as", "of", "with", "break", "continue",
            "f", "t", "L", "g", "m", "a", "b", "c", "e", "i", "k", "n",
            "o", "p", "q", "r", "s", "u", "v", "w", "x", "y", "z", "this", "arguments",
            "heroTruck", "storyFlock", "crowdGroup", "sky", "sun", "clouds",
        })
        used_props = set(
            re.findall(r"(?<![.\w])([A-Za-z_]\w*)\.(?:position|rotation|scale|visible|animate|children|group|material|traverse|userData)\b", code)
        )
        used_props.update(
            re.findall(r"(?:__safeAdd|__setPos)\(\s*([A-Za-z_]\w+)\b(?!\.)", code)
        )
        missing_props = sorted(uid for uid in used_props if uid not in declared_ids and len(uid) >= 2)[:14]
        if missing_props:
            shim_lines = "\n".join(
                f"  var {uid} = (typeof scene !== 'undefined' && scene.getObjectByName && scene.getObjectByName('{uid}')) || (() => {{ const _g = new THREE.Group(); _g.group = _g; _g.animate = () => {{}}; return _g; }})();"
                for uid in missing_props
            )
            code = re.sub(
                r"(const __setPos = [^\n]+\n)",
                r"\1" + shim_lines + "\n",
                code,
                count=1,
            )
        # Strip fake raw-BoxGeometry crowd monoliths (crowd actors come from R.cards!)
        code = re.sub(
            r"const\s+crowdGroup\s*=\s*new\s+THREE\.Group\(\);[\s\S]{0,420}?(?:scene\.add|__safeAdd)\(\s*crowdGroup\s*\)\s*;?",
            "const crowdGroup = new THREE.Group(); /* actors handled cleanly by R.cards */",
            code,
        )
        # Stand upright any floor-flattened signs (rotation.x = -Math.PI / 2 on sign meshes)
        code = re.sub(
            r"(sign\w*)\.rotation\.x\s*=\s*-Math\.PI\s*/\s*2\s*;",
            r"\1.rotation.x = 0;",
            code,
        )
        # Guarantee outdoor truck/highway sets actually include a sculpted semi/cargo truck when beats mention one
        hints_txt = " ".join(
            f"{b.narration or ''} {' '.join(b.story_objects or [])}" for b in beat_hints
        ).lower()
        # Strip off-topic hallucinated vehicle/tire sculpt calls when neither story nor place props mention them
        if not any(w in story_prop_ctx for w in ("tire", "tyre", "wheel", "टायर", "पहिया")):
            code = re.sub(
                r"sculpt\.tire\s*\([^)]*\)",
                "sculpt.fromParts([{ shape: 'sphere', color: '#78716c', x: 0, y: 0.45, z: 0, sx: 0.72, sy: 0.62, sz: 0.65, motion: 'static' }], { name: 'story_stone' })",
                code,
            )
        if not any(w in story_prop_ctx for w in ("truck", "lorry", "delivery", "cargo", "highway", "ट्रक", "गाड़ी")):
            code = re.sub(
                r"sculpt\.truck\s*\([^)]*\)",
                "(() => { const g = new THREE.Group(); return { group: g, animate() {} }; })()",
                code,
            )
        if not indoor_flag and any(w in hints_txt for w in ("semi-truck", "semi truck", "truck", "lorry")) and "sculpt.truck" not in code:
            truck_patch = (
                "\n  const heroTruck = sculpt.truck({ color: '#2563eb', label: 'CARGO' });\n"
                "  heroTruck.group.position.copy(B2T([2.65, 4.1, 0.0]));\n"
                "  heroTruck.group.name = 'semi_truck';\n"
                "  anchors.semi_truck = [2.65, 4.1, 0.0];\n"
                "  scene.add(heroTruck.group);\n"
            )
            code = re.sub(r"(return\s*\{\s*\n?\s*anchors)", truck_patch + r"  \1", code, count=1)
        if not indoor_flag and bool(re.search(r"\b(?:bird|birds|crow|crows|raven|pigeon|flock)\b|कौव|पक्षी", hints_txt)) and "sculpt.flock" not in code and "sculpt.bird" not in code:
            flock_patch = (
                "\n  const storyFlock = sculpt.flock({ count: 5, color: '#111827', radius: 3.1, height: 3.8 });\n"
                "  scene.add(storyFlock.group);\n"
            )
            code = re.sub(r"(return\s*\{\s*\n?\s*anchors)", flock_patch + r"  \1", code, count=1)
            code = re.sub(r"(zoneRes\.update\([^)]*\)\s*;?)", r"\1\n      if (typeof storyFlock !== 'undefined') storyFlock.update(f, t);", code, count=1)
        if code_no_diner_fix:
            code = re.sub(r"""(['"])diner_interior\1""", r"\1control_room\1", code)
            code = re.sub(r"""(['"])DINER INTERIOR\1""", r"\1OCEAN LAB\1", code, flags=re.IGNORECASE)
        if biome_hint in ("deep_ocean", "space_cosmos"):
            # Never drop desktop monitors, desks, or floor pedestals onto ocean trenches or cosmos!
            code = re.sub(
                r"sculpt\.(?:tv_screen|kioskScreen|desk|chair|sofa)\s*\([^)]*\)",
                "(() => { const g = new THREE.Group(); g.group = g; g.animate = () => {}; return g; })()",
                code,
            )
        if light_mode != "studio_dark" and not is_outdoor_hostile and "autoStoryGlbs" not in code:
            ex_list = "['chair', 'desk', 'sofa', 'laptop', 'lamp_post', 'tree_broadleaf', 'car_sedan', 'truck', 'airplane', 'helicopter', 'rocket', 'boat', 'fountain']" if indoor_flag else "['chair', 'desk', 'sofa', 'laptop', 'lamp_post', 'tree_broadleaf']"
            glb_patch = (
                f"\n  const __glbAuto = (sculpt && typeof sculpt.autoStoryGlbs === 'function') ? sculpt.autoStoryGlbs(scene, anchors, B2T, {{ exclude: {ex_list} }}) : null;\n"
            )
            code = re.sub(r"(return\s*\{\s*\n?\s*anchors)", glb_patch + r"  \1", code, count=1)
            code = re.sub(r"(update:\s*\(\s*f\s*,\s*t\s*\)\s*=>\s*\{)", r"\1\n      if (__glbAuto && __glbAuto.update) __glbAuto.update(f, t);", code, count=1)
        return code
    except Exception as exc:
        record_fallback("set_js", f"llm_call_failed (place={place_key})", detail=f"{type(exc).__name__}: {exc}")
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
Convert THIS EXACT STORY + AUDIO WORD TIMINGS into a complete word-synced Picture Plan + shot-by-shot JSON directing blueprint so EVERY action, prop detail, camera cut/glide, and closeup synchronizes cleanly to the exact spoken words!

WORD-TO-VISUAL PICTURE PLAN RULE (`PICTURE_PLAN` discipline):
- Decide ON PAPER what is shown on every spoken line BEFORE placing props and cameras.
- Every concrete spoken noun/event (`clock ticking`, `truck stopping`, `crow flying`, `sipping hot coffee`, `crowd dancing`) MUST map to a visible object + kinetic verb in `picture_plan` and appear inside `places[].props` and `shots[]`!
- NEVER leave a character just standing and talking when the narration mentions an object, vehicle, creature, weather, or location!

TOPIC: {script.topic}
TOTAL DURATION: {total_end_sec:.2f}s (fps=30)
SCRIPT CHARACTERS: {', '.join(cast_lines) or 'Hero, Companion'}

EXACT TIMED BEATS & WORDS:
{chr(10).join(beat_lines)}

AVAILABLE PUPPETS (choose exact names — NEVER use `police_inspector` unless the story has police; for boys/gamers use `gamer` or `form:standard` — ONLY use `skater` for skateboarding stories!; for soldiers use `captain`, `aviator`, or `knight`!):
gamer, skater, programmer, khoddeder2, farmer, aviator, captain, knight, sheriff, outlaw, police_inspector, mechanic, burglar, scientist, doctor, dokandar, chacha, soccermom, judge, construction, chef, scholar, cowboy, ninja, wizard, robot, alien

AVAILABLE KINETIC MOVES (`m:<id>`) & IK POSES (PREFER `m:pieces/*` FOR OBJECT CONTACT!):
- **Frame-Synced Object Contact Moves (`hand_at_prop` locks tip to prop surface):**
  - `m:pieces/stroke+props` (live chalking, wiping, drawing, marking along surface!)
  - `m:pieces/tap+props` (exact double-tap / inspection / gauge-check on two spoken beats!)
  - `m:pieces/hit+props` (windup, strike arc, palm/tool impact slap/stamp on prop!)
  - `m:pieces/gotit+props` (quiet aha / realisation chin-tap beat!)
  - `m:pieces/toldyou+props` (calm smug payoff finale!)
  - `m:pieces/hop+props`, `m:pieces/laugh+props`
- **General Kinetic Moves:** `m:sit/A`, `m:sit/C`, `m:desk/A`, `m:desk/B`, `m:wait/C` (seated ONLY), `m:react/dance`, `m:inspect/A+props`, `m:inspect/B+props`, `m:write/A`, `m:write/B`, `m:phone/A`, `m:whisper/A`, `m:peek/A`, `m:shrug/A`, `m:cheer/A`, `m:sneak/A`, `m:react/idea`, `m:react/backaway`, `m:react/stomp`, `m:react/fury`, `m:facepalm/A`, `m:hammer/A`, `m:kneel/B`, `m:push/A`, `m:walk/A`, `m:walk/B`, `m:run/A`, `m:lean/A`
- IK Poses: `sit_chair`, `sit`, `stand`, `hold_out`, `hold_up`, `point_out`, `hands_hips`, `bend_down`, `kneel_work`, `write`, `knock`, `hold_watch`, `press_watch`, `lean_in`, `shrug`, `flinch`, `cheer`, `cool`
- Held Props (`prop`): key, coin, bottle, letter, notebook, watch, box, phone, pen, sword, net, bowl, tea, fish, wage, khata
- Calm Faces (`face`): `k:standard`, `k:open`, `k:happy`, `k:sad`, `k:angry`, `k:surprised`, `k:smirk` (use `omg`, `delight`, `evil` ONLY for brief <1.5s punch reactions!)

SPATIAL & CAMERA RULES:
- Plan coordinates: metres, Z up (`z=0` is ground), +Y deeper away from camera, X left(-)/right(+). Standing characters have `z=0` (`~1.75m` tall, `y` around `0.25..1.05`).
- **OPEN ACTOR STAGE CORRIDOR:** Keep standing actors inside `x in [-1.05, 0.35], y in [0.25, 1.05]`. Place large vehicles, counters, or desks cleanly to the RIGHT-BACK (`x >= 1.75, y >= 1.85`) or behind actors (`y >= 2.20`) so actors NEVER stand inside a hull, shop wall, or fountain! Place buildings & `streetShop` back at `y >= 4.6`, and fountains/monuments at `y >= 3.6` or `|x| >= 2.4` so foreground dancers (`y = 0.5..1.8`) are 100% unclipped! Keep interactive prop points (the hero prop the character touches, a screen, a notebook) on the actor-facing edge around `x in [0.25, 0.85], y in [1.20, 1.65]`.
- Places (`places`): Design **2 to 5** visually distinct story locations/lighting changes matching the script progression. Whenever a story shifts between indoor (`aircraft_cabin`/`gaming_bedroom`/`living_room`/`diner_interior`/`office_interior`/`workshop_garage` with `light: "interior"`, `sky_kind: "clear-day"`), outdoor (`town_street`/`highway_road`/`game_world` with bright daylight/sunrise/sunset `light: "day"|"sunrise"|"golden"`), or a **characterless internal cutaway/mechanism explainer stage** (`xray_cutaway` with `light: "studio_dark"`, `sky_kind: "night-storm"` when explaining inner layers, pinholes, pressure, physics, or how an object works internally), ALWAYS create SEPARATE `places` entries — NEVER put an indoor cabin/desk and an outdoor road in the same place! Keep regular visuals bright & vivid (use `studio_dark` ONLY for `xray_cutaway` hero mechanism shots).
- **VISUAL MODE & PHYSICS PLAUSIBILITY DIRECTOR (`no_actors` & `visual_mode`):** Decide for EACH shot whether humans physically belong in it:
  - **`world_only` (`"no_actors": true`, `"visual_mode": "world_only"`):** Use for hostile/gigantic worlds where an unsuited human cannot stand (deep ocean abyss/trench, Mariana Trench, outer space/black hole, erupting volcano, submarine exterior, cosmic views). Keep camera framing `"W"` or `"M"` so the whole submersible, ocean trench, sea creature, or planet shines without random bystanders!
  - **`physics_cutaway` (`"no_actors": true`, `"visual_mode": "physics_cutaway"`):** Use inside `"xray_cutaway"` (`light: "studio_dark"`) when explaining how internal mechanisms, water pressure (`1,100 atm`), pinholes, gears, light absorption, or biological systems work! Characters NEVER stand in front of an X-ray cutaway diagram.
  - **`host_demo` / `character_action`:** Keep 2D characters ONLY where physically logical (inside `submersible_cockpit` looking out panoramic ocean porthole, research lab console `control_room`, ship deck, or room/street/cabin). NEVER drop a character barefoot onto the deep ocean floor or floating in outer space! Always start Shot 1 (`t=0.0s`) or alternating beats with a relatable human reaction inside a cockpit/lab (`~45–60%` of runtime) interleaved with `world_only` / `physics_cutaway` beats so viewers stay hooked!
- **NO SUDDEN DISAPPEARING CHARACTERS & TRUE SITTING POSES:** Keep `actor_0` (the protagonist) CONTINUOUSLY visible across non-cutaway shots inside the same place — NEVER blink characters `visible: false` then `visible: true` mid-scene! Only hide secondary characters cleanly on a place cut or on `"no_actors": true` cutaway shots. Whenever narration describes **sitting**, **gaming**, **typing on a laptop**, or **coding at a desk**, ALWAYS pose the character seated (`sit_chair` / `m:sit/A` / `m:desk/B`) in front of `chair_seat` + `desk` / `laptop` / `gaming_rig` rather than standing!
- Props (`places[k].props`): Define EVERY physical object needed to ACT OUT the words (`emu`, `truck`, `news_board`, `fence`, `car`, `tire`, `sign`, `notebook`, `door`, `clock`, `bucket`, `monitor`, `evidence`, etc.) with exact `[x, y, z]` coordinates grounded at `z=0.0` (ground surface) and within actor reach (`0.6–1.4m` beside actors, `y=1.3..4.2`!) + `canvas_text` for any readable newspaper/sign/monitor/clock!
- Animated Story Staging (`places[k].animated_events` + `shots`): Make characters WALK between beats (`pos` changes by `0.5–1.1m` with `walk: true` on `acts`), interact with each beat's prop (`hand_at_prop`), and swap/animate props by beat timestamp (`show` / `build` / `walk` / `redraw`)!
- **SMART SCENE-BY-SCENE CHARACTER CASTING & OUTFITS (CRITICAL):**
  - Do NOT randomly drop extra characters into private solo scenes (bedrooms, gaming rooms, studies) unless narration explicitly brings someone there!
  - In **public/social places** (bus stops, streets, town squares, cafes, parks, offices), ALWAYS include 1–2 story-appropriate commuters/friends/bystanders (`actor_1`, `actor_2`) visibly staggered (`>= 0.95m` apart) reacting or waiting naturally (`m:phone/A`, `m:shrug/A`, `hands_hips`)!
  - Switch character puppets/outfits cleanly when context changes (e.g., `gamer` indoors/gaming vs `skater` / `khoddeder2` at a bus stop or street so a boy isn't wearing gaming headsets on a city street unless stated!).
- **CROWD & GROUP STORIES (CRITICAL):** Whenever narration describes a group of people, crowd, villagers, dancers, soldiers, students, or bystanders (`e.g. '400 people danced', 'others joined in', 'everyone stopped/froze'`), define **4 to 5** characters in `actors` (`actor_0..actor_4`) AND animate ALL of them visibly together on screen in `shots[].acts` using group poses (`m:react/dance`, `m:cheer/A`, `m:walk/A`) — NEVER render a crowd story with only 1 lone standing figure! NEVER put human crowds or ground surfaces (`crowd`, `people`, `cobblestone street`) inside `verbs` (`move_along_path`).
- **TIME-FREEZE / CROWD-STOP STORIES (CRITICAL):** Whenever the story is about **time stopping/freezing for everyone except you**, stage **5 characters** (`actor_0` hero + `actor_1..actor_4` varied bystanders across bright colorful `town_street` / `diner_interior` cafe / `market_square` + high-contrast `xray_cutaway` `studio_dark` ONLY for stopped light-photons darkness). In Shot 1 (`0.0..0.9s`), have crowd pedestrians walking/checking phones naturally, then **LOCK crowd acts cleanly** (`"frozen": true`, mid-action phase poses `"m:walk/A@=0.32"`, `"m:phone/A@=0.40+props"`, `"m:drink/A@=0.48"`, `"m:run/B@=0.38"`, `"m:cheer/A@=0.36"`) across Beat 1->payoff while ONLY `actor_0` keeps walking (`"frozen": false`), blinking, and inspecting frozen props (`mid_air_splash` / `coffee_mug`, `photon_field`, `molecule_cloud`, `sedan`) until time resumes at the finale!
- `shots`: **MANDATORY FULL TIMELINE COVERAGE!** Output **10 to 16 continuous sequential shots** spanning EVERY SINGLE SECOND from `0.00s` ALL THE WAY TO `{total_end_sec:.2f}s` (cover EVERY beat; final shot MUST have `"t_end": {total_end_sec:.2f}`! NEVER stop early after 2–3 shots!). Each shot `1.6s to 3.8s`.
  - Every shot has BOTH `cam_start` (`pos`, `aim`, `lens`, `hold`) AND `cam_end` (`pos`, `aim`, `lens`, `travel`) so the camera is ALWAYS moving/pushing/drifting smoothly!
  - Mix framings: mostly `W` (whole body, `cam_z ~ 1.15–1.35`, distance `2.4–3.1m`) and `M` (`cam_z ~ 1.25`, distance `2.1–2.4m`), plus **2 to 3 `O` macro close-ups (`lens: 28–38mm`, aimed straight at `prop.pos` from `y = prop_y - 1.35..1.65`)** landing ON the exact spoken proof/object word! Keep `O` shots under 22% of total runtime and make sure non-acting foreground characters are hidden (`visible: false`) or stood behind `prop.y` so no head gets closer than `1.8m` to the macro lens!
  - Use high/POV angles when looking down at objects (`cam_z ~ 1.9`, `O` framing) or low heroic angles (`cam_z ~ 0.98`) when appropriate, while keeping standing character shots at chest/eye height (`1.15–1.35m`).
  - Specify `hand_at_prop` on any act where a character inspects, touches, points at, writes on, or cleans a world prop!
  - Only set `say: true` on beats/clauses where a character is ACTUALLY speaking quoted dialogue! Narrator voiceover lines use `say: false` (mouth closed, body acting!).

EXAMPLE NOTE: every <placeholder> and name in the JSON example below is only a format illustration. Invent place, prop and verb names that come from THIS story's narration. NEVER output angle brackets or reuse example names unless the story really contains that object. Keep puppet roles strictly authentic to the story's era & culture (do NOT cast 'ninja' or modern props in European/modern non-Japanese stories).

Return STRICT COMPACT JSON (omit null optional keys) covering `[0.0 .. {total_end_sec:.2f}]` ("shots" array MUST include 6 to 14 sequential shots spanning every beat from 0.0 to {total_end_sec:.2f}, NEVER output only 1 shot!) matching:
{{
  "camera_idea": {{"name": "...", "why": "...", "signature": "..."}},
  "actors": [
    {{"who": "actor_0", "name": "...", "puppet": "<cast_or_form_matching_era>", "height": 1.76}},
    {{"who": "actor_1", "name": "...", "puppet": "<cast_or_form_matching_era>", "height": 1.74}}
  ],
  "places": {{
    "place_a": {{
      "biome": "<deep_ocean|submersible_cockpit|space_cosmos|town_street|highway_road|diner_interior|scholar_study|office_interior|workshop_garage|snow_mountain|market_square|police_precinct|aircraft_cabin|control_room|xray_cutaway>",
      "weather_fx": "none",
      "light": "day",
      "sky_kind": "clear-day",
      "backdrop": 12.0,
      "set_brief": "...",
      "props": [
        {{"name": "<big_story_object>", "pos": [2.15, 2.35, 0.0], "desc": "<what it is, its color and size, where it stands>"}},
        {{"name": "<hand_prop>", "pos": [0.95, 1.45, 0.0], "desc": "<the object the hero touches or uses, with one visible detail>"}},
        {{"name": "<readable_prop>", "pos": [-1.25, 2.35, 1.55], "desc": "<sign, screen or paper that shows text>", "canvas_text": "<text taken from THIS story>"}}
      ],
      "animated_events": [
        {{"t0": 0.0, "t1": 2.4, "target": "<prop_name>", "behavior": "<verb_from_story>", "detail": "<what visibly changes on screen>"}}
      ]
    }}
  }},
  "shots": [
    {{
      "place": "place_a",
      "t_start": 0.0,
      "t_end": 2.4,
      "spoken_words": "<exact clause shown here>",
      "framing": "W",
      "target_prop": "<hand_prop>",
      "subject": "actor_0",
      "cam_start": {{"pos": [-0.95, -2.05, 1.18], "aim": [-0.10, 0.95, 0.96], "lens": 24, "hold": 0.55}},
      "cam_end": {{"pos": [-0.45, -1.85, 1.16], "aim": [0.05, 1.0, 0.98], "lens": 24, "travel": 0.65}},
      "acts": [
        {{"who": "actor_0", "at_s": 0.0, "pos": [-0.35, 0.80, 0.0], "view": "34", "dir": 1, "pose": "<story_pose>", "face": "k:smirk", "say": false, "hand_at_prop": "<hand_prop>"}},
        {{"who": "actor_1", "at_s": 0.0, "visible": false}}
      ],
      "fx": [{{"at_s": 1.6, "kind": "glint", "target": "<hand_prop>"}}],
      "highlights": [{{"at_s": 1.4, "s": 0.9, "on": "<hand_prop>", "color": ["#ffffff", "#ffd23f"], "flare": true}}]
    }}
  ],
  "verbs": [
    {{"kind": "move_along_path", "place": "place_a", "obj": "<moving_object>", "from": [3.5, 2.2, 0], "to": [1.8, 2.2, 0], "at_s": 0.0, "until_s": 1.8, "brake_dip": true}},
    {{"kind": "point_or_inspect", "place": "place_a", "who": "actor_0", "target": "<hand_prop>", "at_s": 0.4, "until_s": 2.3}}
  ]
}}"""

# Supported biome hints & physics verb compiler helper:
# Valid verb kinds: hold_tool | emit_at_tip | launch_and_hit | move_along_path | point_or_inspect | react | intercept_and_land

    from creatoros.llm import _extract_json_block

    router = LLMRouter(settings)
    try:
        for _bp_try in range(2):
            try:
                sys_msg = "You are a precision RicksClips 3D Film Director. Output strictly valid JSON matching the exact schema with numeric coordinates and valid pose/puppet IDs."
                if _bp_try == 1 and getattr(settings, "gemini_api_key", "") and hasattr(router, "_call_gemini"):
                    bp = _extract_json_block(router._call_gemini(sys_msg, prompt))
                else:
                    bp, _ = router.complete_json(sys_msg, prompt)
                if isinstance(bp, dict) and "places" not in bp:
                    for wrap_k in ("blueprint", "episode", "film", "data"):
                        if isinstance(bp.get(wrap_k), dict) and "places" in bp[wrap_k]:
                            bp = bp[wrap_k]
                            break
                if isinstance(bp, dict) and isinstance(bp.get("places"), dict) and bp["places"] and isinstance(bp.get("shots"), list) and len(bp["shots"]) >= 3:
                    return bp
                bp_info = f"keys={list(bp.keys()) if isinstance(bp, dict) else type(bp).__name__}, shots={len(bp.get('shots') or []) if isinstance(bp, dict) else 0}"
                record_fallback("blueprint", "llm_blueprint_incomplete", detail=f"Blueprint missing places or <3 shots ({bp_info}).")
            except Exception as exc:
                logger.warning("Episode blueprint attempt %d failed (%s)", _bp_try + 1, exc)
                if _bp_try == 1:
                    record_fallback("blueprint", "llm_blueprint_failed", detail=f"{type(exc).__name__}: {exc}")
                if _bp_try == 0:
                    import time
                    time.sleep(1.5)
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

        # Keep foreground actor stage corridor clear: buildings back at y>=4.5, desks/large props y>=1.75, seats y>=0.85
        nm_desc_l = f"{nm} {desc}".lower()
        if any(k in nm_desc_l for k in ("building", "house", "shop", "storefront", "bakery", "stall", "shelter", "depot", "warehouse", "cottage")):
            min_y_allowed = 4.6
        elif any(k in nm_desc_l for k in ("chair", "sofa", "couch", "stool", "bench")):
            min_y_allowed = 0.85
        else:
            min_y_allowed = 2.55 if hx >= 1.8 else (1.85 if hy >= 0.5 else (1.05 if is_small_reach else 1.75))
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
    *,
    is_seated: bool = False,
) -> list[float]:
    """Keep character standing cleanly on `z=0.0` inside `[x in -1.65..1.15, y in 0.22..1.45]` clear of props."""
    ax = round(max(-1.65, min(1.15, float(pos_xyz[0]))), 3)
    ay = round(max(0.22, min(1.45, float(pos_xyz[1]))), 3)
    az = 0.0
    for _ in range(3):
        moved = False
        for p_nm, p_pt in pcoords.items():
            low_nm = p_nm.lower()
            if p_nm == "center" or "clock" in low_nm or "lamp" in low_nm:
                continue
            if is_seated and any(s_tok in low_nm for s_tok in ("seat", "chair", "sofa", "couch", "bench", "stool")):
                continue
            hx, hy = _prop_footprint(p_nm, prop_descs.get(p_nm, ""))
            pad_x = hx + 0.62
            pad_y = hy + 0.62
            if abs(ax - p_pt[0]) < pad_x and abs(ay - p_pt[1]) < pad_y:
                front_y = p_pt[1] - (hy + 0.66)
                if front_y >= 0.22:
                    ay = round(min(1.40, front_y), 3)
                else:
                    side_x = (p_pt[0] - hx - 0.66) if p_pt[0] >= ax else (p_pt[0] + hx + 0.66)
                    if -1.65 <= side_x <= 1.15:
                        ax = round(side_x, 3)
                    else:
                        ay = 0.22
                moved = True
        if not moved:
            break
    if not is_seated:
        # Never stand directly in front of a room chair/sofa in the camera sightline (projects feet onto the seat cushion!)
        for p_nm, p_pt in pcoords.items():
            if any(s_tok in p_nm.lower() for s_tok in ("seat", "chair", "sofa", "couch", "bench", "stool")):
                if abs(ax - p_pt[0]) < 0.78 and ay <= p_pt[1] + 0.35:
                    left_x = round(max(-1.55, p_pt[0] - 0.96), 3)
                    right_x = round(min(1.45, p_pt[0] + 0.96), 3)
                    ax = left_x if abs(left_x - p_pt[0]) >= 0.78 else right_x
                    ay = round(max(0.45, min(1.30, p_pt[1] - 0.12)), 3)
                    break
    return [ax, ay, az]


def _compile_verbs_list(
    raw_verbs: list[dict[str, Any]] | None,
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    beat_place_key: dict[str, str],
    prop_coords_by_place: dict[str, dict[str, list[float]]],
    cast: dict[str, Any],
    default_pkey: str,
    total_end_sec: float,
) -> list[dict[str, Any]]:
    """Compile validated Three.js `verbs.mjs` specs from LLM blueprint + StoryboardBeat shot-table."""
    out: list[dict[str, Any]] = []
    valid_kinds = {
        "hold_tool", "emit_at_tip", "launch_and_hit", "move_along_path",
        "point_or_inspect", "react", "intercept_and_land",
    }
    valid_fx = {"sparks", "steam", "smoke", "dust", "snow", "water"}
    default_who = next((w for w in cast if not str(w).startswith("extra_")), "actor_0")

    static_bad_objs = {
        "ground", "floor", "wall", "roof", "sky", "snow", "town", "street", "road",
        "air", "camera", "painter1", "painter2", "painters",
        "window", "diner_window", "door", "glass", "barrier", "counter", "booth", "median",
        "cobblestone", "cobblestone street", "cobblestone_street", "sidewalk", "pavement", "plaza", "square",
        "crowd", "exhausted_dancing_crowd", "dancing_crowd", "group", "people", "dancers", "victims", "townspeople", "villagers",
    }
    for rv in (raw_verbs or []):
        if not isinstance(rv, dict):
            continue
        k = str(rv.get("kind") or "").strip().lower()
        if k not in valid_kinds:
            continue
        if k == "launch_and_hit":
            hit_ctx = f"{script.topic or ''} " + " ".join(f"{b.narration or ''} {getattr(b, 'action_target', '') or ''}" for b in script.beats)
            if not any(w in hit_ctx.lower() for w in ("hit", "throw", "thrown", "crash", "smash", "bounce", "tire", "tyre", "ball", "rock", "brick", "struck", "fell", "drop", "टक्कर", "गिरा", "फेंक")):
                continue
        if k in ("move_along_path", "launch_and_hit", "hold_tool"):
            obj_raw = str(rv.get("obj") or "").strip().lower()
            bad_move = ("crowd", "people", "dancer", "victim", "cobblestone", "street", "road", "plaza", "square", "sidewalk", "fountain", "building", "shop", "house", "tree", "stone", "rock", "mountain")
            if not obj_raw or obj_raw in static_bad_objs or (k == "move_along_path" and any(t in obj_raw for t in bad_move)):
                continue
        if k == "intercept_and_land":
            fall_ctx = f"{script.topic or ''} " + " ".join(
                f"{b.narration or ''} {getattr(b, 'action_target', '') or ''}" for b in script.beats
            )
            if not any(w in fall_ctx.lower() for w in ("fall", "fell", "drop", "sky", "catch", "rescue", "parachut", "roof", "गिर", "आसमान", "बचा", "दबोच")):
                k = "point_or_inspect"
            elif not rv.get("falling"):
                fall_cast = [w for w in cast if not str(w).startswith("extra_") and w != default_who]
                if fall_cast:
                    rv = {**rv, "falling": fall_cast[:2]}
        try:
            t0 = round(max(0.0, min(total_end_sec - 0.2, float(rv.get("at_s", rv.get("at", 0.0))))), 3)
            t1 = round(max(t0 + 0.35, min(total_end_sec, float(rv.get("until_s", rv.get("until", t0 + 2.2))))), 3)
        except Exception:
            continue
        item: dict[str, Any] = {
            "kind": k,
            "at": {"s": t0} if t0 > 0 else 0,
            "until": {"s": t1},
        }
        pl = str(rv.get("place") or default_pkey).strip().lower()
        item["place"] = pl if pl in prop_coords_by_place else default_pkey
        if rv.get("who") and str(rv["who"]) in cast:
            item["who"] = str(rv["who"])
        elif k in ("hold_tool", "point_or_inspect", "react", "intercept_and_land"):
            item["who"] = default_who
        for field in ("obj", "target", "hit_who", "hit_obj", "style", "color", "falling"):
            if rv.get(field):
                item[field] = rv[field]
        for vec_field in ("from", "to", "at_pos", "catch_at", "land_at"):
            val = rv.get(vec_field)
            if isinstance(val, list) and len(val) >= 2:
                item[vec_field] = [float(val[0]), float(val[1]), float(val[2]) if len(val) > 2 else 0.0]
        if k == "emit_at_tip":
            fk = str(rv.get("fx_kind") or "sparks").lower()
            item["fx_kind"] = fk if fk in valid_fx else "sparks"
        for opt_b in ("brake_dip", "face_motion"):
            if opt_b in rv:
                item[opt_b] = bool(rv[opt_b])
        for opt_n in ("arc_h", "sky_height", "catch_u", "radius"):
            if rv.get(opt_n) is not None:
                try:
                    item[opt_n] = float(rv[opt_n])
                except Exception:
                    pass
        out.append(item)

    # Merge beat-matched physics verbs whenever blueprint missed beat-level actions
    by_id = {b.beat_id: b for b in script.beats}
    for idx, ab in enumerate(aligned_beats):
        sb = by_id.get(ab.beat_id)
        if not sb:
            continue
        av = str(getattr(sb, "action_verb", "") or "").strip().lower()
        tgt = str(getattr(sb, "action_target", "") or sb.prop or "").strip()
        wfx = str(getattr(sb, "weather_fx", "") or "").strip().lower()
        pl = beat_place_key.get(ab.beat_id, default_pkey)
        pcoords = prop_coords_by_place.get(pl, {})
        first_prop = next((k for k in pcoords if k.lower() not in static_bad_objs and k != "center"), "")
        obj_name = "" if tgt.lower() in (static_bad_objs | {"center"}) else tgt
        obj_name = obj_name or first_prop
        t0 = round(max(0.0, ab.start_sec), 3)
        t1 = round(max(t0 + 0.4, ab.end_sec), 3)
        if not av:
            nar_l = sb.narration.lower()
            if any(w in nar_l for w in ("weld", "spark", "steam", "smoke", "coffee", "boiler", "वेल्ड", "कॉफ़ी", "चाय")):
                av = "emit_at_tip"
            elif any(w in nar_l for w in ("catch", "rescue", "falling", "saved", "दबोच", "पकड़", "लपट")):
                av = "intercept_and_land"
            elif any(w in nar_l for w in ("hit", "tire", "tyre", "struck", "throw", "thrown", "bounced", "टक्कर")):
                av = "launch_and_hit"
            elif any(w in nar_l for w in ("drove", "stopped", "truck", "car", "rolled", "convoy", "train", "रुका")):
                av = "move_along_path"
            elif any(w in nar_l for w in ("check", "inspect", "pointed", "looked")):
                av = "point_or_inspect"
            elif idx > 0 and idx % 2 == 1:
                av = "react"
        if av == "intercept_and_land":
            fall_b_ctx = f"{sb.narration or ''} {getattr(sb, 'action_target', '') or ''}".lower()
            if not any(w in fall_b_ctx for w in ("fall", "fell", "drop", "sky", "catch", "rescue", "parachut", "roof", "गिर", "आसमान", "बचा", "दबोच")):
                av = "point_or_inspect"
        if av not in valid_kinds:
            continue
        already_covered = any(
            (0.0 if o.get("at") == 0 else float((o.get("at") or {}).get("s", 0.0))) <= t0 + 1.0
            and float((o.get("until") or {}).get("s", 0.0)) >= t0 + 0.5
            and (o.get("kind") == av or len(out) >= 5 and av == "react")
            for o in out
        )
        if already_covered:
            continue
        spec: dict[str, Any] = {
            "kind": av,
            "place": pl,
            "at": 0 if t0 <= 0.05 else {"s": t0},
            "until": {"s": t1},
        }
        if av == "emit_at_tip":
            spec["who"] = default_who
            ctx_l = (obj_name + " " + sb.narration).lower()
            is_weld = any(k in ctx_l for k in ("weld", "spark", "torch", "metal", "grind", "वेल्ड", "चिंगार"))
            if is_weld:
                spec["obj"] = "welding_torch" if "welding_torch" in pcoords else (obj_name or "welding_torch")
                spec["fx_kind"] = "sparks"
            else:
                spec["obj"] = obj_name or "coffee_mug"
                spec["fx_kind"] = "steam" if any(k in ctx_l for k in ("coffee", "tea", "mug", "cup", "cop", "chai")) else (wfx if wfx in valid_fx and wfx != "snow" else "sparks")
        elif av == "move_along_path":
            bad_move_terms = ("crowd", "people", "dancer", "victim", "cobblestone", "street", "road", "plaza", "square", "sidewalk", "fountain", "building", "shop", "house", "tree")
            explicit_tgt = "" if tgt.lower() in (static_bad_objs | {"center"}) else tgt
            veh_prop = explicit_tgt if (explicit_tgt and not any(t in explicit_tgt.lower() for t in bad_move_terms)) else ""
            nar_low = (sb.narration or "").lower()
            if not veh_prop and not any(v in nar_low for v in ("truck", "car", "bus", "train", "bike", "tire", "tyre", "wheel", "cart", "wagon", "plane", "boat", "ship")):
                continue
            spec["obj"] = veh_prop or first_prop or "hero_vehicle"
            spec["from"] = [-2.8, 2.2, 0.0]
            spec["to"] = [1.8, 2.2, 0.0]
            spec["brake_dip"] = True
        elif av == "launch_and_hit":
            bad_proj = {
                "ground", "floor", "wall", "roof", "sky", "town", "street", "road",
                "window", "diner_window", "door", "glass", "barrier", "counter", "booth", "median",
                "coffee_mug", "coffee", "mug", "cup", "broken_table", "table",
            }
            nar_l_proj = (sb.narration or "").lower()
            proj_priority = ("tire", "tyre", "wheel", "rock", "stone", "ball", "bottle", "bomb", "missile", "debris", "bolt", "car", "crate")
            cands = [obj_name] + [str(x) for x in (sb.story_objects or [])] + list(pcoords.keys())
            picked_proj = ""
            for pk_kw in proj_priority:
                if pk_kw in nar_l_proj or any(pk_kw in c.lower() for c in cands if c):
                    match_c = next((c for c in cands if c and pk_kw in c.lower() and c.lower() not in bad_proj and c in pcoords), "")
                    if not match_c:
                        match_c = next((c for c in cands if c and pk_kw in c.lower() and c.lower() not in bad_proj), "")
                    if match_c:
                        picked_proj = match_c
                        break
            if not picked_proj:
                cand_proj = obj_name if (obj_name and obj_name.lower() not in bad_proj) else first_prop
                picked_proj = cand_proj if (cand_proj and cand_proj.lower() not in bad_proj) else "loose_tire"
            spec["obj"] = picked_proj
            spec["from"] = [-1.4, 2.6, 0.35]
            spec["target"] = [0.45, 0.95, 0.35]
            spec["hit_who"] = default_who
            hit_win = next((k for k in pcoords if any(w in k.lower() for w in ("window", "glass", "booth", "table", "counter"))), "")
            if hit_win:
                spec["hit_obj"] = hit_win
            spec["arc_h"] = 1.4
        elif av == "hold_tool":
            spec["who"] = default_who
            bad_actors = {"mechanic", "worker", "painter", "farmer", "officer", "driver", "person", "hero", "partner"}
            tool_cand = obj_name if (obj_name and obj_name not in cast and obj_name.lower() not in bad_actors) else ""
            ctx_tool = (obj_name + " " + sb.narration).lower()
            if not tool_cand and any(k in ctx_tool for k in ("watch", "wristwatch", "timepiece", "घड़ी")):
                tool_cand = next((k for k in pcoords if "watch" in k.lower()), "wristwatch")
            elif not tool_cand and any(k in ctx_tool for k in ("coffee", "tea", "mug", "cup", "sip", "कॉफ़ी", "चाय")):
                tool_cand = next((k for k in pcoords if any(m in k.lower() for m in ("coffee", "mug", "cup"))), "coffee_mug")
            elif not tool_cand and any(k in ctx_tool for k in ("weld", "torch", "spark", "वेल्ड")):
                tool_cand = "welding_torch"
            spec["obj"] = tool_cand or (first_prop or "wrench_tool")
        elif av == "point_or_inspect":
            spec["who"] = default_who
            spec["target"] = obj_name if obj_name in pcoords else (first_prop or [0.4, 1.4, 0.0])
        elif av == "react":
            spec["who"] = default_who
        elif av == "intercept_and_land":
            spec["who"] = default_who
            fall_cast = [w for w in cast if not str(w).startswith("extra_") and w != default_who]
            if fall_cast:
                spec["falling"] = fall_cast[:2]
            spec["catch_at"] = [0.0, 0.7, 1.45]
            spec["land_at"] = [0.0, 0.7, 0.0]
            spec["sky_height"] = 6.5
        out.append(spec)
    return out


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
    crowd_action_txt = " ".join(
        f"{b.action or ''} {b.narration or ''}" for b in script.beats
    ).lower()
    crowd_scan_txt = re.sub(
        r"(?:लोग\s+कहते|log\s+kehte|people\s+say|people\s+think|everyone\s+says)",
        "",
        f"{script.topic or ''} {crowd_action_txt}".lower(),
    )
    is_time_freeze_story = bool(
        re.search(
            r"\b(?:time\s+stop|time\s+stopped|time\s+freeze|freeze\s+time|everyone\s+except\s+you|waqt\s+ruk|samay\s+ruk|sab\s+ruk|freeze\s+ho)\b|समय\s*रुक|वक्त\s*रुक|फ्रीज़",
            full_story_low,
        )
    )
    wants_crowd = is_time_freeze_story or any(len(b.cast or []) >= 3 for b in script.beats) or bool(
        re.search(
            r"\b(?:log|logon|people|crowd|group|public|everyone|dancers|danced|dance|villagers|townspeople|soldiers|army|students|workers|joined)\b|लोग|भीड़|सभी|नाच|शामिल",
            crowd_scan_txt,
        )
    )
    extra_whos: list[str] = []
    is_solo_story = bool(re.search(r"\b(?:alone|solo|by himself|by herself|empty diner)\b", full_story_low))
    has_public_place = (not is_solo_story) and any(
        any(k in f"{pk} {pv.get('biome', '')} {pv.get('set_brief', '')}".lower() for k in ("bus_stop", "bus stop", "bus", "street", "town", "market", "bazaar", "park", "plaza", "station", "square", "bank", "queue", "aircraft_cabin", "cabin", "airport", "mall"))
        for pk, pv in (bp.get("places") or {}).items()
        if isinstance(pv, dict)
    )
    has_cabin_or_flight = any(
        any(k in f"{pk} {pv.get('biome', '')} {pv.get('set_brief', '')}".lower() for k in ("aircraft_cabin", "airplane", "flight", "cabin"))
        for pk, pv in (bp.get("places") or {}).items()
        if isinstance(pv, dict)
    )
    if (not is_solo_story) and has_cabin_or_flight and len(cast) < 3:
        for role_pup, role_h in (("form:lady", 1.68), ("cast:khoddeder2", 1.76), ("cast:aviator", 1.78)):
            if role_pup not in used_puppets:
                rw = f"actor_{len(cast)}"
                cast[rw] = {"puppet": role_pup, "height": role_h, "heads_tall": 2.9}
                used_puppets.add(role_pup)
                extra_whos.append(rw)
            if len(cast) >= 3:
                break
    hero_gear_map = {
        "cast:gamer": "cast:khoddeder2",
        "cast:programmer": "form:standard",
        "cast:chef": "cast:khoddeder2",
        "cast:doctor": "cast:khoddeder2",
        "cast:scientist": "cast:khoddeder2",
        "cast:mechanic": "cast:khoddeder2",
        "cast:astronaut": "cast:khoddeder2",
    }
    hero_street_who: str | None = None
    primary_pup = str((cast.get(primary_who) or {}).get("puppet") or "")
    if primary_pup in hero_gear_map and has_public_place:
        street_pup = hero_gear_map[primary_pup]
        if street_pup in used_puppets:
            street_pup = "cast:band" if "cast:band" not in used_puppets else "cast:rafi"
        hero_street_who = f"{primary_who}_street"
        cast[hero_street_who] = {"puppet": street_pup, "height": (cast[primary_who].get("height") or 1.76), "heads_tall": 2.9}
        used_puppets.add(street_pup)

    target_cast_total = 5 if wants_crowd else (4 if has_public_place else len(cast))
    crowd_rotation = _HISTORICAL_CROWD_ROTATION if _is_historical_era(full_story_low) else [
        ("form:lady", 1.68),
        ("form:standard", 1.74),
        ("form:dad", 1.76),
        ("cast:influencer", 1.66),
        ("form:chad", 1.78),
    ]
    if (wants_crowd or has_public_place) and len(cast) < max(target_cast_total, len(cast) + 2):
        for ex_pup, ex_h in crowd_rotation:
            if ex_pup in used_puppets:
                continue
            ew = f"extra_{len(extra_whos)}"
            cast[ew] = {"puppet": ex_pup, "height": ex_h, "heads_tall": 2.9}
            used_puppets.add(ex_pup)
            extra_whos.append(ew)
            if len(extra_whos) >= (4 if wants_crowd else 2):
                break

    raw_places = bp.get("places") or {}
    places: dict[str, dict[str, Any]] = {}
    place_specs: dict[str, dict[str, Any]] = {}
    prop_coords_by_place: dict[str, dict[str, list[float]]] = {}
    prop_descs_by_place: dict[str, dict[str, str]] = {}
    allow_diner = _is_diner_story(full_story_low)
    allow_office = any(k in full_story_low for k in ("office", "laptop", "coding", "program", "boss", "meeting", "employee", "accountant", "computer", "workplace"))
    prefer_garage_over_office = any(k in full_story_low for k in ("truck", "car", "tire", "tyre", "mechanic", "garage", "engine", "workshop", "brake", "wheel"))

    for pkey_raw, pinfo in raw_places.items():
        if not isinstance(pinfo, dict):
            continue
        pkey = re.sub(r"[^a-zA-Z0-9_]+", "_", str(pkey_raw).strip()).strip("_").lower() or f"place_{len(places) + 1}"
        # Redirect hallucinated diner_interior OR office_interior in non-diner/non-office stories into authentic story sets!
        if not allow_diner and any(k in f"{pkey} {pinfo.get('biome', '')}".lower() for k in ("diner", "cafe", "restaurant")):
            pkey = "scholar_study" if any(k in full_story_low for k in ("expert", "historian", "scientist", "study", "doctor", "research")) else "town_square"
            pinfo = {
                **pinfo,
                "biome": "scholar_study" if pkey == "scholar_study" else "town_street",
                "set_brief": pinfo.get("set_brief") or "Historical town / scholar study interior with archive books and street map",
            }
        elif prefer_garage_over_office and (not allow_office) and pinfo.get("biome") == "office_interior":
            pkey = "workshop_garage"
            pinfo = {**pinfo, "biome": "workshop_garage", "set_brief": "Bright service garage bay with workbench, hydraulic tools, diagnostics display, and spare tire"}
        elif _is_historical_era(full_story_low) and pinfo.get("biome") == "office_interior":
            pinfo = {**pinfo, "biome": "scholar_study", "set_brief": pinfo.get("set_brief") or "16th-century candlelit wooden scholar study with bookshelves and chronicle parchment"}
        light = str(pinfo.get("light") or "day").lower()
        if light not in ("day", "morning", "sunrise", "golden", "night", "interior", "studio_dark"):
            light = "day"
        sky_kind = str(pinfo.get("sky_kind") or ("night-storm" if light in ("night", "studio_dark") else ("sunrise" if light == "sunrise" else ("golden-sunset" if light == "golden" else "clear-day")))).lower()
        if sky_kind not in ("clear-day", "sunrise", "golden-sunset", "dusk-storm", "night-storm"):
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
    # Enforce clean indoor/outdoor/cutaway set separation
    beat_pclasses = [classify_v11_place(b, script.topic) for b in script.beats]
    indoor_biomes = [p for p in beat_pclasses if p.get("light") == "interior"]
    outdoor_biomes = [p for p in beat_pclasses if p.get("light") not in ("interior", "studio_dark")]
    cutaway_biomes = [p for p in beat_pclasses if p.get("biome") == "xray_cutaway" or p.get("light") == "studio_dark"]
    has_indoor_key = any(v.get("light") == "interior" for v in places.values())
    has_outdoor_key = any(v.get("light") not in ("interior", "studio_dark") for v in places.values())
    has_cutaway_key = any(v.get("light") == "studio_dark" or "xray_cutaway" in f"{k} {place_specs.get(k, {}).get('biome', '')}".lower() for k, v in places.items())
    if indoor_biomes and not has_indoor_key:
        in_b = indoor_biomes[0].get("biome") or "diner_interior"
        in_key = re.sub(r"[^a-zA-Z0-9_]+", "_", in_b).lower()
        if in_key in places:
            in_key = f"{in_key}_room"
        places[in_key] = {"set": in_key, "light": "interior", "sky_kind": "clear-day", "backdrop": 7.5}
        place_specs[in_key] = {
            "biome": in_b,
            "weather_fx": "none",
            "kind": "interior",
            "light": "interior",
            "sky_kind": "clear-day",
            "set_brief": f"Bright enclosed indoor {in_b.replace('_', ' ')} room with counters, booths, coffee mug, and framed window looking outside",
            "props": [p for p in place_specs[next(iter(place_specs))].get("props", []) if any(k in str(p.get("name", "")).lower() for k in ("mug", "coffee", "cup", "watch", "desk", "booth", "table", "window", "clock"))],
        }
        prop_coords_by_place[in_key] = {p["name"]: list(p.get("pos") or [0.0, 1.5, 0.0]) for p in place_specs[in_key]["props"] if isinstance(p, dict) and p.get("name")}
        prop_descs_by_place[in_key] = {p["name"]: str(p.get("desc") or "") for p in place_specs[in_key]["props"] if isinstance(p, dict) and p.get("name")}
    for spec_b in ("deep_ocean", "space_cosmos"):
        wants_spec = any((p.get("biome") or p.get("kind")) == spec_b for p in beat_pclasses)
        has_spec = any(
            spec_b in f"{k} {place_specs.get(k, {}).get('biome', '')} {place_specs.get(k, {}).get('set_brief', '')}".lower()
            for k in places
        )
        if wants_spec and not has_spec:
            places[spec_b] = {"set": spec_b, "light": "day", "sky_kind": "clear-day", "backdrop": 14.0}
            place_specs[spec_b] = {
                "biome": spec_b,
                "weather_fx": "none",
                "kind": spec_b,
                "light": "day",
                "sky_kind": "clear-day",
                "set_brief": "Vast deep ocean abyssal trench with submersible, hydrothermal vents, and bioluminescent life" if spec_b == "deep_ocean" else "Deep space starfield with planet, asteroids, and probe",
                "props": [{"name": "submersible", "pos": [-0.35, 3.35, 0.95], "desc": "Yellow deep-sea research submersible"}, {"name": "hydrothermal_vent", "pos": [-3.1, 3.5, 1.8], "desc": "Glowing hydrothermal vent"}, {"name": "sea_creature", "pos": [2.05, 3.75, 1.65], "desc": "Bioluminescent abyssal anglerfish"}] if spec_b == "deep_ocean" else [],
            }
            prop_coords_by_place[spec_b] = (
                {"submersible": [-0.35, 3.35, 1.45], "hydrothermal_vent": [-3.1, 3.5, 1.8], "sea_creature": [2.05, 3.75, 1.65], "abyss_floor": [0.0, 2.0, 0.0]}
                if spec_b == "deep_ocean"
                else {"center": [0.0, 2.5, 1.0]}
            )
            prop_descs_by_place[spec_b] = {"submersible": "Yellow deep-sea research submersible"} if spec_b == "deep_ocean" else {}
        if spec_b == "deep_ocean" and wants_spec:
            has_cockpit = any(
                k_b in f"{k} {place_specs.get(k, {}).get('biome', '')}".lower()
                for k in places
                for k_b in ("submersible_cockpit", "control_room")
            )
            if not has_cockpit:
                places["submersible_cockpit"] = {"set": "submersible_cockpit", "light": "interior", "sky_kind": "clear-day", "backdrop": 8.0}
                place_specs["submersible_cockpit"] = {
                    "biome": "submersible_cockpit",
                    "weather_fx": "none",
                    "kind": "interior",
                    "light": "interior",
                    "sky_kind": "clear-day",
                    "set_brief": "Pressurized research submersible cabin with panoramic ocean viewport, sonar monitor, and pilot seat",
                    "props": [{"name": "chair_seat", "pos": [0.08, 1.05, 0.46], "desc": "Pilot seat"}],
                }
                prop_coords_by_place["submersible_cockpit"] = {"chair_seat": [0.08, 1.05, 0.46], "sonar_screen": [1.15, 2.25, 1.38], "desk_center": [1.05, 1.95, 0.76]}
                prop_descs_by_place["submersible_cockpit"] = {"chair_seat": "Pilot seat"}
            if not any(v.get("light") == "studio_dark" or "xray" in k for k, v in places.items()):
                places["xray_cutaway"] = {"set": "xray_cutaway", "light": "studio_dark", "sky_kind": "night-storm", "backdrop": 9.0}
                place_specs["xray_cutaway"] = {
                    "biome": "xray_cutaway",
                    "weather_fx": "none",
                    "kind": "xray_cutaway",
                    "light": "studio_dark",
                    "sky_kind": "night-storm",
                    "set_brief": "Dark studio cutaway showing extreme hydrostatic pressure arrows crushing a submersible hull sphere",
                    "props": [{"name": "pressure_hull", "pos": [0.0, 1.80, 1.05], "desc": "Pressurized submersible test sphere under 1100 atm crush arrows"}],
                }
                prop_coords_by_place["xray_cutaway"] = {"pressure_hull": [0.0, 1.80, 1.05], "pressure_cutaway": [0.0, 1.80, 1.05]}
                prop_descs_by_place["xray_cutaway"] = {"pressure_hull": "Pressurized sphere pressure cutaway"}
    if outdoor_biomes and not has_outdoor_key:
        out_b = outdoor_biomes[0].get("biome") or "highway_road"
        out_key = re.sub(r"[^a-zA-Z0-9_]+", "_", out_b).lower()
        if out_key in places:
            out_key = f"{out_key}_out"
        places[out_key] = {"set": out_key, "light": "day", "sky_kind": "clear-day", "backdrop": 13.0}
        place_specs[out_key] = {
            "biome": out_b,
            "weather_fx": outdoor_biomes[0].get("weather_fx", "none"),
            "kind": "street",
            "light": "day",
            "sky_kind": "clear-day",
            "set_brief": f"Bright daylight outdoor {out_b.replace('_', ' ')} with asphalt road, truck, and loose rolling tire",
            "props": [p for p in place_specs[next(iter(place_specs))].get("props", []) if any(k in str(p.get("name", "")).lower() for k in ("tire", "truck", "bolt", "axle", "median", "road", "car", "wheel", "storefront"))],
        }
        prop_coords_by_place[out_key] = {p["name"]: list(p.get("pos") or [0.0, 2.0, 0.0]) for p in place_specs[out_key]["props"] if isinstance(p, dict) and p.get("name")}
        prop_descs_by_place[out_key] = {p["name"]: str(p.get("desc") or "") for p in place_specs[out_key]["props"] if isinstance(p, dict) and p.get("name")}
    if any(p.get("biome") == "workshop_garage" for p in beat_pclasses) and not any(
        "workshop" in f"{k} {v.get('biome', '')}".lower() or "garage" in f"{k} {v.get('biome', '')}".lower() for k, v in place_specs.items()
    ):
        places["workshop_garage"] = {"set": "workshop_garage", "light": "interior", "sky_kind": "clear-day", "backdrop": 7.5}
        place_specs["workshop_garage"] = {
            "biome": "workshop_garage",
            "weather_fx": "none",
            "kind": "workshop",
            "light": "interior",
            "sky_kind": "clear-day",
            "set_brief": "Bright enclosed mechanical garage bay with workbench, tire, diagnostic display, and tools",
            "props": [p for p in place_specs[next(iter(place_specs))].get("props", []) if any(k in str(p.get("name", "")).lower() for k in ("tire", "wheel", "gauge", "valve", "wrench", "chalk"))],
        }
        prop_coords_by_place["workshop_garage"] = {p["name"]: list(p.get("pos") or [0.4, 1.45, 0.0]) for p in place_specs["workshop_garage"]["props"] if isinstance(p, dict) and p.get("name")}
        prop_descs_by_place["workshop_garage"] = {p["name"]: str(p.get("desc") or "") for p in place_specs["workshop_garage"]["props"] if isinstance(p, dict) and p.get("name")}
    if any(p.get("biome") == "game_world" for p in beat_pclasses) and not any(
        "game_world" in f"{k} {v.get('biome', '')}".lower() for k, v in place_specs.items()
    ):
        places["game_world"] = {"set": "game_world", "light": "day", "sky_kind": "sunrise", "backdrop": 12.0}
        place_specs["game_world"] = {
            "biome": "game_world",
            "weather_fx": "none",
            "kind": "game_world",
            "light": "day",
            "sky_kind": "sunrise",
            "set_brief": "Vibrant colorful glowing 3D video game world with bonus crates, portal arch, and floating gold reward orbs",
            "props": [{"name": "game_portal", "pos": [0.0, 3.8, 1.4], "desc": "Glowing arcade portal arch and gold coin rewards"}],
        }
        prop_coords_by_place["game_world"] = {"game_portal": [0.0, 3.8, 1.4]}
        prop_descs_by_place["game_world"] = {"game_portal": "Glowing arcade portal arch and gold coin rewards"}
    if cutaway_biomes and not has_cutaway_key:
        places["xray_cutaway"] = {"set": "xray_cutaway", "light": "studio_dark", "sky_kind": "night-storm", "backdrop": 9.0}
        place_specs["xray_cutaway"] = {
            "biome": "xray_cutaway",
            "weather_fx": "none",
            "kind": "xray_cutaway",
            "light": "studio_dark",
            "sky_kind": "night-storm",
            "set_brief": "Dark studio cyclorama stage showcasing unobstructed 3D cutaway mechanism assembly, bleed hole airflow particles, and pressure arrows",
            "props": [{"name": "layered_window", "pos": [0.0, 1.35, 1.05], "desc": "Exploded 3-pane aircraft window cutaway with pinhole breather and animated pressure flow"}],
        }
        prop_coords_by_place["xray_cutaway"] = {"layered_window": [0.0, 1.35, 1.05], "bleed_hole": [0.0, 1.35, 1.05]}
        prop_descs_by_place["xray_cutaway"] = {"layered_window": "Exploded 3-pane cutaway assembly"}
    # If LLM emitted only 1 place for a uniform-biome >= 5 beat story, synthesize a distinct chapter lighting variation
    if len(places) == 1 and len(aligned_beats) >= 5 and len(bp.get("shots") or []) >= 2:
        only_key = next(iter(places.keys()))
        mid_key = f"{only_key.rsplit('_', 1)[0]}_morning" if not only_key.endswith("_morning") else f"{only_key.rsplit('_', 1)[0]}_golden"
        mid_light = "morning" if places[only_key]["light"] != "morning" else "day"
        mid_sky = "clear-day"
        places[mid_key] = {
            "set": only_key,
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
        alt_poses = ["m:board/A", "point_out", "m:write/A", "hands_hips", "lean_in", "m:react/idea", "hold_out", "m:react/stomp"]
        alt_faces = ["k:standard", "k:smirk", "k:open", "k:surprised", "k:happy", "k:sad"]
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
            if any(k in narr_low for k in ("sip", "coffee", "tea", "mug", "cup", "drink")):
                syn_pose = "m:drink/A"
            elif any(k in narr_low for k in ("chalk", "wipe", "scrub", "draw", "scribbl", "mark", "write", "sign")):
                syn_pose = "m:pieces/stroke+props"
            elif any(k in narr_low for k in ("tap", "scan", "point", "inspect", "meter", "valve", "check", "rim", "tire")):
                syn_pose = "m:pieces/tap+props"
            elif any(k in narr_low for k in ("slap", "slam", "hit", "stamp", "bang", "ticket", "crash", "smash")):
                syn_pose = "m:pieces/hit+props"
            elif any(k in narr_low for k in ("drop", "shock", "rebound", "panic", "fell", "fall")):
                syn_pose = "flinch"
            elif any(k in narr_low for k in ("realiz", "aha", "idea", "clue", "knew", "caught")):
                syn_pose = "m:pieces/gotit+props"
            elif is_final and not any(k in narr_low for k in ("drop", "shock", "panic", "crash")):
                syn_pose = "m:pieces/toldyou+props"
            syn_face = choose_v11_story_face(sb.mood if sb else "neutral", pose=syn_pose, is_punch=is_final)
            syn_acts: list[dict[str, Any]] = [
                {
                    "who": subj_pick,
                    "at_s": round(b_st, 3),
                    "pos": pos_main,
                    "view": "34",
                    "dir": 1 if pos_main[0] < 0 else -1,
                    "pose": syn_pose,
                    "face": syn_face,
                    "say": is_dlg,
                    "hand_at_prop": t_prop if t_prop != "center" and ("aim" in narr_low or "chalk" in narr_low or "tire" in narr_low or "rim" in narr_low or "pen" in narr_low or syn_pose.startswith("m:pieces/")) else "",
                }
            ]
            if any(k in narr_low for k in ("sip", "coffee", "tea", "mug", "cup", "drink")):
                syn_acts[0]["prop"] = "tea"
                syn_acts[0]["hand"] = "R"
            if second_who:
                syn_acts.append({
                    "who": second_who,
                    "at_s": round(b_st, 3),
                    "pos": [0.15, 0.82, 0.0] if subj_pick != primary_who else [-1.15, 0.90, 0.0],
                    "view": "34",
                    "dir": -1 if subj_pick != primary_who else 1,
                    "pose": "flinch" if any(k in narr_low for k in ("drop", "shock", "crash", "hit")) else ("hands_hips" if b_idx % 2 == 0 else "lean_in"),
                    "face": choose_v11_story_face("shocked" if any(k in narr_low for k in ("drop", "shock", "crash", "hit")) else (sb.mood if sb else "curious"), is_partner=True),
                    "say": False,
                })
            # Mid-beat pose/expression beat preserving story emotion
            if (b_en - b_st) >= 1.7:
                syn_acts.append({
                    "who": subj_pick,
                    "at_s": round(b_st + (b_en - b_st) * 0.48, 3),
                    "pos": pos_main,
                    "view": "34",
                    "dir": 1 if b_idx % 2 == 0 else -1,
                    "pose": "hand_mouth" if syn_pose == "flinch" else alt_poses[(b_idx + 3) % len(alt_poses)],
                    "face": syn_face,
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
            # Carry the active acting pose & emotion across subdivided chunks so climax flinch/shock never resets to point_out!
            if not chunk_acts and orig_acts:
                seed_act = dict(orig_acts[-1])
                seed_act["at_s"] = round(c_t0, 3)
                chunk_acts = [seed_act]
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
    prev_shot_pkey: str | None = None
    last_pos_by_who: dict[str, list[float]] = {}
    currently_visible: dict[str, list[float]] = {}
    frozen_whos: set[str] = set()
    last_act_time_by_who: dict[str, float] = {}
    prev_cam_pos: list[float] | None = None
    prev_cam_aim: list[float] | None = None
    prev_t_start = -1.0
    o_frames_used = 0.0
    max_cuts_allowed = max(1, int(total_end_sec * 0.78 / 10.0))

    for s_idx, sh in enumerate(raw_shots):
        pk_cand = raw_pkey_map.get(str(sh.get("place") or "").strip().lower(), default_pkey)
        pkey = pk_cand if pk_cand in places else default_pkey
        sh_mid = 0.5 * (float(sh.get("t_start") or 0.0) + float(sh.get("t_end") or 0.0))
        mid_ab = next((ab for ab in aligned_beats if ab.start_sec <= sh_mid <= ab.end_sec), None)
        if mid_ab and beat_pclasses:
            ab_idx = aligned_beats.index(mid_ab) if mid_ab in aligned_beats else 0
            b_cls = beat_pclasses[min(ab_idx, len(beat_pclasses) - 1)]
            want_int = b_cls.get("light") == "interior"
            cur_int = places[pkey].get("light") == "interior"
            want_biome = str(b_cls.get("biome") or b_cls.get("kind") or "").lower()
            cur_biome = f"{pkey} {place_specs.get(pkey, {}).get('biome', '')}".lower()
            # Ensure multi-beat hostile ocean/space stories mix pressurized cockpit host beats, X-ray pressure cutaways, and world-only abyss exteriors
            if (want_biome == "deep_ocean" or "deep_ocean" in cur_biome) and (sh.get("visual_mode") != "world_only") and not (s_idx == 0 and sh.get("no_actors") is True):
                nar_m_l = (cur_sb_pre.narration if (beat_map_chk := {b.beat_id: b for b in script.beats}).get(mid_ab.beat_id) else "")
                nar_m_l = ((beat_map_chk[mid_ab.beat_id].narration or "") if mid_ab.beat_id in beat_map_chk else "").lower()
                if any(kw in nar_m_l for kw in ("pressure", "crush", "mega", "atm", "signal", "gps", "दबाव", "सिग्नल", "तोड़")) and "xray_cutaway" in places:
                    pkey = "xray_cutaway"
                elif s_idx % 2 == 0 and ("submersible_cockpit" in places or "control_room" in places):
                    pkey = "submersible_cockpit" if "submersible_cockpit" in places else "control_room"
                elif "deep_ocean" in places:
                    pkey = "deep_ocean"
            elif want_biome == "xray_cutaway" and "xray_cutaway" not in cur_biome:
                match_cw = next((k for k, v in places.items() if v.get("light") == "studio_dark" or "xray_cutaway" in f"{k} {place_specs.get(k, {}).get('biome', '')}".lower()), None)
                if match_cw:
                    pkey = match_cw
            elif want_biome in ("aircraft_cabin", "deep_ocean", "space_cosmos") and want_biome not in cur_biome:
                match_cb = next((k for k in places if want_biome in f"{k} {place_specs.get(k, {}).get('biome', '')}".lower()), None)
                if match_cb:
                    pkey = match_cb
            elif want_int != cur_int or (want_biome == "game_world" and "game_world" not in cur_biome):
                match_k = next(
                    (
                        k
                        for k, v in places.items()
                        if (v.get("light") == "interior") == want_int
                        and (not want_biome or want_biome.split("_")[0] in f"{k} {place_specs.get(k, {}).get('biome', '')}".lower())
                    ),
                    None,
                ) or next((k for k, v in places.items() if (v.get("light") == "interior") == want_int), None)
                if match_k:
                    pkey = match_k
        elif len(places) == 2 and pkey == default_pkey and (len(raw_shots) // 3) <= s_idx < (2 * len(raw_shots) // 3):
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
            if (o_frames_used + dur) / max(1.0, total_end_sec) > 0.135 or s_idx == len(raw_shots) - 1:
                framing = "M"
            else:
                o_frames_used += dur

        subj_who = str(sh.get("subject") or primary_who).strip()
        if subj_who not in cast:
            subj_who = primary_who

        beat_by_id_pre = {b.beat_id: b for b in script.beats}
        cur_sb_pre = beat_by_id_pre.get(mid_ab.beat_id) if mid_ab else None
        place_biome_l = (pkey + " " + str(place_specs.get(pkey, {}).get("biome", "")) + " " + str(place_specs.get(pkey, {}).get("set_brief", ""))).lower()
        place_light_l = str(place_specs.get(pkey, {}).get("light") or "day").lower()
        cur_nar_l = (cur_sb_pre.narration or "").lower() if cur_sb_pre else ""
        is_hostile_world = any(hb in place_biome_l for hb in ("deep_ocean", "space_cosmos"))
        has_suited_or_swim_ctx = any(
            sk in f"{cur_nar_l} {place_biome_l}"
            for sk in ("swim", "drown", "scuba", "diving suit", "spacesuit", "astronaut", "cockpit", "deck", "submerged", "तैर")
        )
        visual_mode_l = str(sh.get("visual_mode") or "").strip().lower()
        is_xray_stage = bool(place_light_l == "studio_dark" or "xray_cutaway" in place_biome_l or visual_mode_l == "physics_cutaway")
        shot_is_cutaway = bool(
            sh.get("no_actors") is True
            or is_xray_stage
            or visual_mode_l == "world_only"
            or (is_hostile_world and not has_suited_or_swim_ctx)
        )
        is_private_room = (not shot_is_cutaway) and (place_light_l == "interior" or any(bk in place_biome_l for bk in ("gaming", "bedroom", "living_room", "study", "bathroom")))
        is_public_place = (not shot_is_cutaway) and (not is_private_room) and ("alone" not in cur_nar_l and "empty" not in cur_nar_l) and any(
            bk in place_biome_l for bk in ("bus_stop", "bus stop", "street", "town", "market", "park", "plaza", "station", "square", "aircraft_cabin", "cabin", "airport", "mall")
        )
        # Switch hero outfit cleanly between gaming/gear rooms and everyday street/bank/market scenes
        active_hero = primary_who
        if hero_street_who and any(bk in place_biome_l for bk in ("bus", "street", "town", "market", "bazaar", "cafe", "diner", "park", "living", "waiting", "bank", "queue", "station")):
            nar_gear = cur_sb_pre and any(gk in (cur_sb_pre.narration or "").lower() for gk in ("headset", "headphones", "controller", "gaming chair", "गेम खेलते"))
            if not nar_gear and not any(gk in place_biome_l for gk in ("gaming", "bedroom")):
                active_hero = hero_street_who
        if subj_who == primary_who:
            subj_who = active_hero

        is_place_cut = bool(s_idx > 0 and prev_shot_pkey is not None and pkey != prev_shot_pkey)
        cut_pre_at = round(max(0.0, t_start - 0.10), 3) if is_place_cut else round(t_start, 3)

        # Ensure inactive hero outfit swaps cleanly OFF-stage before place cut so two hero clones never overlap,
        # and prevent secondary room characters from teleporting into an unrelated next room unless explicitly staged there.
        if is_place_cut:
            raw_whos_next = {str(ra.get("who") or "").strip() for ra in (sh.get("acts") or []) if isinstance(ra, dict) and ra.get("visible", True)}
            for cv_who in list(currently_visible.keys()):
                if cv_who not in (primary_who, hero_street_who, subj_who) and cv_who not in raw_whos_next:
                    currently_visible.pop(cv_who, None)
                    acts.append({"who": cv_who, "at": {"s": cut_pre_at}, "visible": False})
        if hero_street_who and is_place_cut:
            inactive_hero = hero_street_who if active_hero == primary_who else primary_who
            if inactive_hero in currently_visible:
                currently_visible.pop(inactive_hero, None)
                acts.append({"who": inactive_hero, "at": {"s": cut_pre_at}, "visible": False})
        prev_shot_pkey = pkey

        # Role-aware secondary character visibility: hide partners unless they belong in this beat/place
        cur_beat_cast_roles = " ".join(f"{getattr(c, 'name', '')} {getattr(c, 'role', '')}" for c in ((cur_sb_pre.cast if cur_sb_pre else None) or [])).lower()
        allow_secondary_in_scene = (not is_private_room) or (len((cur_sb_pre.cast if cur_sb_pre else None) or []) >= 2) or any(
            kw in f"{cur_beat_cast_roles} {cur_nar_l}" for kw in ("friend", "partner", "boss", "mom", "dad", "officer", "cop", "waiter", "barista", "crowd", "people", "everyone")
        )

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
        seat_claimed_by: str | None = None
        if shot_is_cutaway:
            if is_xray_stage:
                framing = "O"
            for cv_w in list(cast.keys()):
                if s_idx == 0 or cv_w in currently_visible:
                    currently_visible.pop(cv_w, None)
                    acts.append({"who": cv_w, "at": 0 if s_idx == 0 else {"s": cut_pre_at}, "visible": False})
        for a_idx, raw_act in enumerate([] if shot_is_cutaway else (sh.get("acts") or [])):
            if not isinstance(raw_act, dict):
                continue
            who = str(raw_act.get("who") or subj_who).strip()
            if who == primary_who and active_hero != primary_who:
                who = active_hero
            if who not in cast:
                continue
            seen_whos_in_shot.add(who)
            visible = bool(raw_act.get("visible", True))
            if who != active_hero and who not in extra_whos and not allow_secondary_in_scene and not is_public_place:
                visible = False
            raw_at_f = float(raw_act.get("at_s") or t_start)
            at_s = cut_pre_at if (is_place_cut and (a_idx == 0 or raw_at_f <= t_start + 0.06)) else round(max(t_start, min(t_end - 0.15, raw_at_f)), 3)
            at_val: Any = 0 if (s_idx == 0 and a_idx == 0 and at_s <= 0.08) else {"s": at_s}

            # Fix sudden character appear/disappear popping: keep hero continuously visible; never drag unneeded extras into private rooms!
            if not visible:
                if who == active_hero or (who not in extra_whos and allow_secondary_in_scene and who in currently_visible and current_take is not None and current_take["place"] == pkey):
                    visible = True
                else:
                    currently_visible.pop(who, None)
                    acts.append({"who": who, "at": at_val, "visible": False})
                    continue

            pose = _sanitize_v11_pose(raw_act.get("pose"))
            if pose.startswith("m:inspect") and not any(k in cur_nar_l for k in ("clue", "detective", "magnif", "forensic", "fingerprint", "सुराग", "जांच")):
                pose = "point_out"
            is_chair_room = any(bk in place_biome_l for bk in ("gaming", "office", "study", "desk", "living", "bedroom", "waiting", "bus_stop", "bus stop"))
            if cur_sb_pre is not None and who == subj_who and pose in ("stand", "hands_hips", "point_out", "lean_in", "wait", "m:wait/C", "m:idle/A", "hold_watch"):
                pre_txt = f"{getattr(cur_sb_pre, 'action', '') or ''} {cur_sb_pre.narration or ''} {' '.join(getattr(cur_sb_pre, 'story_objects', None) or [])}".lower()
                if is_chair_room and (
                    getattr(cur_sb_pre, "action", "").lower() == "sit"
                    or re.search(r"\b(?:sit|sat|chair|sofa|couch|bench)\b", pre_txt)
                    or any(k in pre_txt for k in ("laptop", "code", "coding", "type", "typing", "video game", "gaming", "controller", "sits down", "sitting", "seated", "बैठ", "बैठा", "बैठते", "कुर्सी", "सोफा", "सोफ़ा", "गेम"))
                ):
                    pose = "sit_chair"

            pos_xyz = _vec3(raw_act.get("pos"), last_pos_by_who.get(who, [-0.65 if who == active_hero else 0.35, 0.68, 0.0]))
            # Zones3D built-in rooms place chair_seat=[0.08, 0.92, 0.46], sofa_seat=[0.25, 1.05, 0.44], bus_stop bench=[-0.15, 1.12, 0.50].
            if "living" in place_biome_l:
                seat_pt = [0.25, 1.05, 0.44]
            elif "bus" in place_biome_l and "stop" in place_biome_l:
                seat_pt = [-0.15, 1.12, 0.50]
            elif is_chair_room:
                seat_pt = [0.08, 0.92, 0.46]
            else:
                seat_pt = pcoords.get("chair_seat") or pcoords.get("sofa_seat") or pcoords.get("bench_seat")
                if not seat_pt:
                    for ck, cv in pcoords.items():
                        if any(st in ck.lower() for st in ("chair", "sofa", "couch", "bench", "stool")):
                            seat_pt = cv
                            break
            if pose == "sit" and is_chair_room and seat_pt:
                pose = "sit_chair"
            if pose in ("sit_chair", "sit", "m:sit/A", "m:sit/B", "m:sit/C") and not seat_pt:
                # Never sit in thin air outdoors / in game_world when there is no seat prop!
                pose = "cheer" if "game_world" in place_biome_l else "stand"
            # m:wait/* animations assume a chair seat (y=190 crouch in emo_wait.mjs); standing waits shrink/sink the character!
            if pose.startswith("m:wait") and pose not in ("sit_chair", "sit"):
                pose = "m:shrug/A" if who == subj_who else "hands_hips"
            if seat_pt and pose in ("sit_chair", "sit", "m:sit/A", "m:sit/B", "m:sit/C") and seat_claimed_by in (None, who):
                # Only ONE actor may occupy a single room seat per shot; clamp cleanly onto front lip
                if who == subj_who or not any(str(ra.get("who") or subj_who) == subj_who and "sit" in str(ra.get("pose") or "") for ra in (sh.get("acts") or []) if isinstance(ra, dict)):
                    seat_claimed_by = who
                    pos_xyz = [round(float(seat_pt[0]), 3), round(max(0.25, float(seat_pt[1]) - 0.28), 3), 0.0]
                else:
                    pose = "stand"
                    clr_coords = dict(pcoords)
                    if is_chair_room and "chair_seat" not in clr_coords and "sofa_seat" not in clr_coords and seat_pt:
                        clr_coords["chair_seat"] = seat_pt
                    pos_xyz = _push_actor_clear_of_props(pos_xyz, clr_coords, pdescs, is_seated=False)
                    if seat_pt and abs(pos_xyz[0] - seat_pt[0]) < 0.85 and abs(pos_xyz[1] - seat_pt[1]) < 0.85:
                        pos_xyz = [round(max(-1.35, float(seat_pt[0]) - 0.96), 3), round(max(0.45, float(seat_pt[1]) - 0.16), 3), 0.0]
            else:
                if pose in ("sit_chair", "sit", "m:sit/A", "m:sit/B", "m:sit/C") and seat_claimed_by not in (None, who):
                    pose = "stand"
                # Merge canonical chair_seat into clearance props AND push standing actors clear to the LEFT of the chair/bench!
                clr_coords = dict(pcoords)
                if is_chair_room and "chair_seat" not in clr_coords and "sofa_seat" not in clr_coords and seat_pt:
                    clr_coords["chair_seat"] = seat_pt
                pos_xyz = _push_actor_clear_of_props(pos_xyz, clr_coords, pdescs, is_seated=pose in ("sit_chair", "sit", "m:sit/A", "m:sit/B", "m:sit/C"))
                if seat_pt and abs(pos_xyz[0] - seat_pt[0]) < 0.85 and (abs(pos_xyz[1] - seat_pt[1]) < 0.85 or pos_xyz[1] < seat_pt[1] + 0.25):
                    pos_xyz = [round(max(-1.45, float(seat_pt[0]) - 0.98), 3), round(max(0.45, float(seat_pt[1]) - 0.12), 3), 0.0]
            # Snap character directly beside interactive world props so inspect/kneel/bend poses touch real geometry (never empty air!)
            tprop_raw = str(raw_act.get("hand_at_prop") or sh.get("target_prop") or "").strip()
            tprop_act = tprop_raw.lower()
            snapped_to_prop: str | None = None
            if who == subj_who and not (seat_pt and pose in ("sit_chair", "sit", "m:sit/A", "m:sit/B", "m:sit/C")):
                if any(k in tprop_act for k in ("car", "sedan", "vehicle", "driver")) and (pcoords.get("driver_door") or pcoords.get("hero_vehicle")):
                    vp = pcoords.get("driver_door") or pcoords.get("hero_vehicle")
                    pos_xyz = [round(max(-1.35, min(1.35, float(vp[0]) - 0.15)), 3), round(max(0.45, float(vp[1]) - 0.18), 3), 0.0]
                    snapped_to_prop = "driver_door" if "driver_door" in pcoords else "hero_vehicle"
                elif any(k in tprop_act for k in ("traffic", "control", "gear", "panel", "timer")) and (pcoords.get("control_panel") or pcoords.get("traffic_light")):
                    tp = pcoords.get("control_panel") or pcoords.get("traffic_light")
                    pos_xyz = [round(max(-1.35, min(1.35, float(tp[0]) - 0.68)), 3), round(max(0.45, float(tp[1]) - 0.55), 3), 0.0]
                    snapped_to_prop = "control_panel" if "control_panel" in pcoords else "traffic_light"
                elif (pose in ("bend_down", "kneel_work", "m:inspect/A", "m:inspect/A+props", "reach_up", "heave") or raw_act.get("hand_at_prop")) and pcoords:
                    tp_key = next((k for k in pcoords if k.lower() == tprop_act or (tprop_act and tprop_act in k.lower())), None)
                    if not tp_key and len(tprop_act) > 3:
                        tp_key = next((k for k in pcoords if any(tok in k.lower() for tok in ("tire", "wheel", "gauge", "valve", "chalk", "truck", "lever", "switch", "knob"))), None)
                    if tp_key and tp_key != "center":
                        tp = pcoords[tp_key]
                        if -2.4 <= float(tp[0]) <= 2.4 and 0.6 <= float(tp[1]) <= 3.6:
                            pos_xyz = [round(max(-1.55, min(1.35, float(tp[0]) - 0.56)), 3), round(max(0.45, min(2.25, float(tp[1]) - 0.16)), 3), 0.0]
                            snapped_to_prop = tp_key
            # Keep multiple visible actors cleanly separated horizontally (>= 0.85m X even at different Y depths) so they never stack behind each other!
            for ow, op in currently_visible.items():
                if ow != who and abs(op[0] - pos_xyz[0]) < 0.85 and abs(op[1] - pos_xyz[1]) < 1.95:
                    shift = 0.95 if pos_xyz[0] >= op[0] else -0.95
                    cand_x = op[0] + shift
                    if cand_x > 1.55:
                        cand_x = op[0] - 0.95
                    elif cand_x < -1.55:
                        cand_x = op[0] + 0.95
                    pos_xyz[0] = round(max(-1.60, min(1.55, cand_x)), 3)
            prev_p = last_pos_by_who.get(who)
            is_frozen_act = bool(raw_act.get("frozen", False)) or (
                is_time_freeze_story and who != active_hero and (raw_act.get("frozen") is not False) and t_start >= 0.75 and "@=" in str(pose)
            )
            if is_frozen_act:
                frozen_whos.add(who)
            elif raw_act.get("frozen") is False:
                frozen_whos.discard(who)
            # Ensure characters walk dynamically between beats/props instead of staying frozen on one coordinate (unless seated or intentionally time-frozen!)
            is_seated_pose = pose in ("sit_chair", "sit", "m:sit/A", "m:sit/B", "m:sit/C", "m:desk/A", "m:desk/B", "m:desk/C")
            if (not is_seated_pose) and (not is_frozen_act) and s_idx > 0 and prev_p and abs(prev_p[0] - pos_xyz[0]) <= 0.12 and abs(prev_p[1] - pos_xyz[1]) <= 0.12 and who == subj_who and at_s > 0.25:
                step_dir = -0.46 if prev_p[0] > 0.15 else 0.46
                cand_xyz = _push_actor_clear_of_props([prev_p[0] + step_dir, prev_p[1] + (0.18 if s_idx % 2 == 1 else -0.18), 0.0], pcoords, pdescs)
                if not any(abs(op[0] - cand_xyz[0]) < 0.92 and abs(op[1] - cand_xyz[1]) < 0.65 for ow, op in currently_visible.items() if ow != who):
                    pos_xyz = cand_xyz
            should_walk = bool((not is_seated_pose) and (not is_frozen_act) and prev_p and (abs(prev_p[0] - pos_xyz[0]) > 0.20 or abs(prev_p[1] - pos_xyz[1]) > 0.20) and (at_s > 0.15))
            last_pos_by_who[who] = list(pos_xyz)
            currently_visible[who] = list(pos_xyz)
            if who not in shot_visible_whos:
                shot_visible_whos.append(who)
                shot_visible_pos.append(pos_xyz)

            face = _sanitize_v11_face(raw_act.get("face"), is_punch=(s_idx == len(raw_shots) - 1))
            # Sync facial expression strictly to beat mood + narration so random teeth-gritting never leaks onto calm/waiting/happy beats!
            beat_by_id_lk = {b.beat_id: b for b in script.beats}
            cur_sb_lk = beat_by_id_lk.get(mid_ab.beat_id) if mid_ab else None
            if cur_sb_lk is not None:
                sb_mood_l = (cur_sb_lk.mood or "").lower()
                sb_nar_l = (cur_sb_lk.narration or "").lower()
                is_genuinely_angry = sb_mood_l in ("angry", "furious", "annoyed", "frustrated") or any(
                    k in sb_nar_l for k in ("angry", "furious", "mad ", "annoy", "rage", "hate", "गुस्सा", "नाराज़", "चिढ़")
                )
                if face in ("k:angry", "rage") and not is_genuinely_angry:
                    face = "k:standard"
                is_climax_shock = sb_mood_l in ("shock", "shocked", "panic", "wide_eyed", "stunned") or any(
                    k in sb_nar_l for k in ("crash", "smash", "shatter", "scream", "terror", "vanish", "disappear", "horror", "गायब", "हैरान", "दंग")
                )
                is_fun_happy = sb_mood_l in ("happy", "excited", "celebrate", "laughing") or any(
                    k in sb_nar_l for k in ("fun", "laugh", "happy", "enjoy", "reward", "coin", "trophy", "game world", "मज़ा", "मज़े", "खुश", "इनाम", "हँस", "सोने", "रंगीन")
                )
                is_bored_wait = any(
                    k in sb_nar_l for k in ("wait", "waiting", "bored", "empty room", "slow second", "barely moves", "five years", "इंतज़ार", "बोर", "धीम", "गिनते", "सालों जैसा")
                )
                is_curious_q = any(
                    k in sb_nar_l for k in ("how ", "why ", "helicopter", "different", "side by side", "कैसे", "क्यों", "हेलिकॉप्टर", "बगल")
                )
                if is_climax_shock:
                    if face in ("k:standard", "k:smirk", "k:happy", "k:sad"):
                        face = choose_v11_story_face("shocked", pose=pose, is_punch=True)
                    if sb_mood_l in ("shock", "shocked", "panic") and pose in ("point_out", "hands_hips", "stand"):
                        pose = "flinch"
                elif is_bored_wait:
                    if face in ("k:angry", "rage", "k:happy", "k:smirk", "k:surprised", "k:open", "k:standard"):
                        face = "k:sad"
                elif is_fun_happy:
                    if face in ("k:angry", "rage", "k:sad", "k:standard"):
                        face = "k:happy"
                elif is_curious_q and face in ("k:angry", "rage", "k:sad"):
                    face = "k:open"
                elif s_idx == len(raw_shots) - 1 and face in ("k:angry", "rage", "k:sad"):
                    face = "k:smirk"
                elif sb_mood_l in ("smug", "calm", "deadpan") and face in ("jawdrop", "scream", "omg", "terrified"):
                    face = choose_v11_story_face(sb_mood_l, pose=pose, is_punch=False)
            # puppets.mjs FORM_SET forms (dad, lady, kid, elder) do not accept k:* calm faces -> map cleanly to memes faces
            who_puppet = str((cast.get(who) or {}).get("puppet") or "")
            if who_puppet in ("form:dad", "form:lady", "form:kid", "form:elder") and face.startswith("k:"):
                face = {
                    "k:standard": "standard",
                    "k:open": "omg",
                    "k:happy": "delight",
                    "k:sad": "awkward",
                    "k:angry": "rage",
                    "k:surprised": "omg",
                    "k:smirk": "sus",
                }.get(face, "standard")
            view = str(raw_act.get("view") or "34").lower()
            if view not in ("front", "34", "side", "back"):
                view = "34"
            dir_v = -1 if int(raw_act.get("dir") or 1) < 0 else 1
            if snapped_to_prop and snapped_to_prop in pcoords:
                dir_v = 1 if pcoords[snapped_to_prop][0] >= pos_xyz[0] else -1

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
            if is_frozen_act:
                act_obj["frozen"] = True
            if should_walk:
                act_obj["walk"] = True
                act_obj["move_s"] = 0.55
            if prop_name in _VALID_PROPS and not pose.startswith("m:"):
                act_obj["prop"] = prop_name
                act_obj["hand"] = "L" if str(raw_act.get("hand") or "").upper() == "L" else "R"

            if raw_act.get("tilt_x") is not None:
                try:
                    act_obj["tilt_x"] = round(float(raw_act["tilt_x"]), 3)
                except Exception:
                    pass
            if raw_act.get("submerge") is not None:
                try:
                    act_obj["submerge"] = round(max(0.0, float(raw_act["submerge"])), 3)
                except Exception:
                    pass
            if raw_act.get("lie_yaw") is not None:
                try:
                    act_obj["lie_yaw"] = round(float(raw_act["lie_yaw"]), 2)
                except Exception:
                    pass
            is_open_water_biome = (not is_private_room) and any(wb in place_biome_l for wb in ("ocean", "river", "lake", "sea", "flood", "deep_ocean"))
            if (
                is_open_water_biome
                and any(w in (sb_nar_l if cur_sb_lk is not None else "") for w in ("swim", "drown", "wade", "sinking", "तैर", "डूब"))
                and "submerge" not in act_obj
            ):
                act_obj["submerge"] = 0.42
            if raw_act.get("say") is True:
                wspan = _find_word_span_for_window(words_list, at_s, t_end)
                if wspan:
                    act_obj["say"] = wspan

            if s_idx == len(raw_shots) - 1 and a_idx == 0:
                act_obj["punch"] = True
                act_obj["punch_s"] = 0.45

            acts.append(act_obj)
            last_act_time_by_who[who] = at_s

            hat_prop = str(raw_act.get("hand_at_prop") or snapped_to_prop or "").strip()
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

        # Resolve Beat context for this shot so dance/crowd beats animate ALL figures on stage!
        beat_by_id = {b.beat_id: b for b in script.beats}
        cur_sb = beat_by_id.get(mid_ab.beat_id) if mid_ab else None
        cur_txt_low = f"{getattr(cur_sb, 'action', '') or ''} {getattr(cur_sb, 'narration', '') or ''}".lower() if cur_sb else ""
        is_dance_beat = bool(
            cur_sb
            and (
                str(getattr(cur_sb, "action", "") or "").strip().lower() in ("dance", "dancing", "celebrate")
                or re.search(r"\b(?:dance|dancing|danced|naach|nach|boogie)\b|नाच", cur_txt_low)
            )
        )
        cur_crowd_scan = re.sub(r"(?:लोग\s+कहते|log\s+kehte|people\s+say|people\s+think)", "", cur_txt_low)
        beat_wants_crowd = bool(
            wants_crowd
            and cur_sb
            and (
                is_dance_beat
                or len(cur_sb.cast or []) >= 3
                or re.search(r"\b(?:group|crowd|people|everyone|log|logon|dancers|shamil|army|soldiers|townspeople|villagers|all|joined)\b|लोग|भीड़|शामिल", cur_crowd_scan)
            )
        )
        if shot_is_cutaway:
            pass
        elif s_idx == 0:
            for cwho in cast:
                if cwho in seen_whos_in_shot:
                    continue
                if beat_wants_crowd or (is_public_place and cwho in extra_whos):
                    continue
                currently_visible.pop(cwho, None)
                acts.append({"who": cwho, "at": 0, "visible": False})
        else:
            wants_magnifier = any(k in cur_txt_low for k in ("clue", "detective", "magnif", "forensic", "fingerprint", "सुराग", "जांच"))
            react_poses = ("m:react/dance", "m:cheer/A", "m:laugh/C", "m:react/dance") if is_dance_beat else (
                ("m:inspect/A+props", "lean_in", "point_out", "m:react/idea") if wants_magnifier else ("lean_in", "hands_hips", "point_out", "m:shrug/A", "shrug", "m:react/idea")
            )
            sb_mood_fb = (cur_sb.mood if cur_sb else "neutral") or "neutral"
            story_safe_face = choose_v11_story_face(sb_mood_fb, pose="hands_hips", is_punch=(s_idx == len(raw_shots) - 1))
            react_faces = ("k:open", "k:surprised", "k:happy", "k:standard") if is_dance_beat else (story_safe_face, "k:open", "k:standard", "k:smirk")
            room_seat_pt = [0.25, 1.05, 0.44] if "living" in place_biome_l else ([-0.15, 1.12, 0.50] if ("bus" in place_biome_l and "stop" in place_biome_l) else ([0.08, 0.92, 0.46] if is_chair_room else None))
            for v_idx, (cwho, cpos) in enumerate(list(currently_visible.items())):
                if cwho in frozen_whos:
                    continue
                if cwho in extra_whos and not (beat_wants_crowd or is_public_place):
                    continue
                if cwho not in seen_whos_in_shot and (is_dance_beat or (t_start - last_act_time_by_who.get(cwho, -9.0)) >= 1.7):
                    r_at = round(t_start + 0.12 * (v_idx + 1), 3)
                    last_act_time_by_who[cwho] = r_at
                    # Never pop seated characters onto standing poses on top of a chair cushion, and never double-sit!
                    is_on_seat = bool(room_seat_pt and abs(cpos[0] - room_seat_pt[0]) < 0.45 and abs(cpos[1] - room_seat_pt[1]) < 0.48 and seat_claimed_by in (None, cwho))
                    if is_on_seat:
                        seat_claimed_by = cwho
                    r_pose = "sit_chair" if is_on_seat else react_poses[(s_idx + v_idx) % len(react_poses)]
                    r_face = choose_v11_story_face(sb_mood_fb, pose=r_pose, is_punch=(s_idx == len(raw_shots) - 1))
                    if r_face == "k:angry" and sb_mood_fb not in ("angry", "furious"):
                        r_face = react_faces[(s_idx + v_idx) % len(react_faces)]
                    acts.append({
                        "who": cwho,
                        "at": {"s": r_at},
                        "pos": list(cpos),
                        "view": "34",
                        "dir": 1 if cpos[0] < 0 else -1,
                        "pose": r_pose,
                        "face": r_face,
                        "visible": True,
                    })
                    if cwho not in shot_visible_whos:
                        shot_visible_whos.append(cwho)
                        shot_visible_pos.append(list(cpos))
            # If hero stayed visible from previous sub-shot and shot has no raw_acts, preserve seated pose on chair/sofa
            if not shot_visible_whos and active_hero in currently_visible:
                hpos = list(currently_visible[active_hero])
                is_hero_seat = bool(room_seat_pt and abs(hpos[0] - room_seat_pt[0]) < 0.45 and abs(hpos[1] - room_seat_pt[1]) < 0.48)
                shot_visible_whos.append(active_hero)
                shot_visible_pos.append(hpos)
                if is_hero_seat:
                    acts.append({
                        "who": active_hero,
                        "at": {"s": round(t_start, 3)},
                        "pos": hpos,
                        "view": "34",
                        "dir": 1,
                        "pose": "sit_chair",
                        "face": choose_v11_story_face(sb_mood_fb, pose="sit_chair", is_punch=(s_idx == len(raw_shots) - 1)),
                        "visible": True,
                    })
        # Stage scene-appropriate commuters/crowd in public places & dance/crowd stories, and hide them cleanly in private rooms!
        show_public_bystanders = bool((not shot_is_cutaway) and is_public_place and framing in ("W", "M") and not beat_wants_crowd)
        crowd_members = list(dict.fromkeys([w for w in cast if w != active_hero and (not hero_street_who or w != primary_who) and (w not in seen_whos_in_shot or (s_idx == 0 and not any(a.get("visible", True) for a in acts[-len(cast):] if a.get("who") == w)))]))
        if (not shot_is_cutaway) and crowd_members and ((beat_wants_crowd and framing in ("W", "M")) or show_public_bystanders):
            if beat_wants_crowd and framing != "W":
                framing = "W"
            crowd_poses = ("m:react/dance", "m:cheer/A", "m:laugh/C", "m:react/dance") if is_dance_beat else (
                ("m:walk/A@=0.32", "m:phone/A@=0.40+props", "m:drink/A@=0.48", "m:run/B@=0.38") if (is_time_freeze_story and t_start >= 0.75) else (
                    ("hands_hips", "m:phone/A+props", "lean_in") if show_public_bystanders else ("point_out", "m:laugh/C", "cheer", "hands_hips")
                )
            )
            crowd_slots = [[0.92, 1.25, 0.0], [-1.18, 1.28, 0.0], [1.22, 2.05, 0.0], [-1.25, 2.08, 0.0]]
            max_bystanders = 2 if (show_public_bystanders and not is_time_freeze_story) else 4
            for e_idx, ew in enumerate(crowd_members[:max_bystanders]):
                if show_public_bystanders and (not is_time_freeze_story) and ew not in extra_whos:
                    continue
                if ew in currently_visible:
                    continue
                cand_grid = [
                    [cx, cy, 0.0]
                    for cy in (1.28, 1.85)
                    for cx in (-1.05, -0.35, 0.35, 1.02)
                ]
                chosen_ex = None
                for base_ex in cand_grid:
                    cand_p = _push_actor_clear_of_props(base_ex, pcoords, pdescs)
                    if not any(abs(op[0] - cand_p[0]) < 0.86 and abs(op[1] - cand_p[1]) < 0.95 for op in currently_visible.values()):
                        chosen_ex = cand_p
                        break
                if chosen_ex is None:
                    continue
                ex_pos = chosen_ex
                currently_visible[ew] = ex_pos
                shot_visible_whos.append(ew)
                shot_visible_pos.append(ex_pos)
                ex_at_s = cut_pre_at if is_place_cut else round(t_start + 0.12 * (e_idx + 1), 3)
                ex_at_val: Any = 0 if s_idx == 0 else {"s": min(t_end - 0.15, ex_at_s)}
                last_act_time_by_who[ew] = ex_at_s
                if s_idx == 0:
                    acts[:] = [a for a in acts if not (a.get("who") == ew and a.get("visible") is False)]
                ex_frozen = bool(is_time_freeze_story and t_start >= 0.75 and s_idx < len(raw_shots) - 1)
                if ex_frozen:
                    frozen_whos.add(ew)
                ex_act = {
                    "who": ew,
                    "at": ex_at_val,
                    "pos": ex_pos,
                    "view": "34",
                    "dir": -1 if ex_pos[0] > 0 else 1,
                    "pose": crowd_poses[(s_idx + e_idx) % len(crowd_poses)],
                    "face": "k:sad" if ("wait" in cur_txt_low or "bus" in place_biome_l) else ("k:surprised" if ex_frozen else ("k:open" if is_dance_beat else "k:standard")),
                    "visible": True,
                }
                if ex_frozen:
                    ex_act["frozen"] = True
                acts.append(ex_act)
        elif extra_whos and (framing == "O" or (not beat_wants_crowd and not is_public_place)):
            for ew in extra_whos:
                if ew in currently_visible:
                    currently_visible.pop(ew, None)
                    acts.append({"who": ew, "at": {"s": cut_pre_at}, "visible": False})
        # On dance beats, also ensure hero/seen actors don't stay stuck on static "stand"
        if is_dance_beat:
            for a_rec in acts[-len(cast) - 2:]:
                if a_rec.get("visible", True) and a_rec.get("pose") in ("stand", "hands_hips", "point_out", "shrug"):
                    a_rec["pose"] = "m:react/dance"
        if not shot_visible_whos and not shot_is_cutaway:
            shot_visible_whos = [subj_who]
            pos0 = list(currently_visible.get(subj_who) or last_pos_by_who.get(subj_who, [-0.35, 0.72, 0.0]))
            shot_visible_pos = [pos0]
            currently_visible[subj_who] = pos0
            fb_mood = cur_sb.mood if cur_sb else "neutral"
            fb_pose = "flinch" if fb_mood in ("shock", "shocked", "panic") else ("m:react/dance" if is_dance_beat else "hands_hips")
            acts.append({
                "who": subj_who,
                "at": 0 if s_idx == 0 else {"s": round(t_start, 3)},
                "pos": pos0,
                "view": "34",
                "dir": 1,
                "pose": fb_pose,
                "face": choose_v11_story_face(fb_mood, pose=fb_pose, is_punch=(s_idx >= len(raw_shots) - 2)),
                "visible": True,
            })

        # Calibrate camera distance/height against ALL currently visible actors so heads NEVER exceed 0.50 frame width!
        cs = sh.get("cam_start") or {}
        ce = sh.get("cam_end") or {}
        targ_prop = str(sh.get("target_prop") or "center").strip()
        targ_xyz = pcoords.get(targ_prop, [0.45, 1.35, 0.75])
        all_vis_positions = list(currently_visible.values()) or shot_visible_pos or [list(targ_xyz)]
        if len(all_vis_positions) > 1:
            xs_vis = [p[0] for p in all_vis_positions]
            ys_vis = [p[1] for p in all_vis_positions]
            vis_span_x = max(xs_vis) - min(xs_vis)
            cx = 0.5 * (max(xs_vis) + min(xs_vis))
            cy = sum(ys_vis) / len(ys_vis)
        elif shot_visible_pos:
            vis_span_x = 0.0
            cx = sum(p[0] for p in shot_visible_pos) / len(shot_visible_pos)
            cy = sum(p[1] for p in shot_visible_pos) / len(shot_visible_pos)
        else:
            vis_span_x = 0.0
            cx, cy = targ_xyz[0], targ_xyz[1]
        if shot_visible_whos and subj_who not in shot_visible_whos:
            subj_who = shot_visible_whos[0]
        shows_others = [] if shot_is_cutaway else [w for w in currently_visible if w != subj_who]

        def _calibrate_station_cam(raw_cam: dict[str, Any], is_end: bool) -> tuple[list[float], list[float], int]:
            if shot_is_cutaway:
                sweep_x = 1.95 if (is_end ^ (s_idx % 2 == 1)) else -1.95
                if is_xray_stage:
                    aim_c = [round(targ_xyz[0], 3), round(targ_xyz[1], 3), round(max(1.05, targ_xyz[2]), 3)]
                    pos_c = [round(aim_c[0] + sweep_x * 0.85, 3), round(aim_c[1] - 2.35, 3), round(aim_c[2] + 0.42, 3)]
                    return pos_c, aim_c, 28
                # World-only biome wide view (deep_ocean submersible/vents or space_cosmos): vary landmark & angle across shots
                world_targets = [
                    pcoords[k]
                    for k in ("submersible", "sea_creature", "anglerfish", "hydrothermal_vent", "submarine", "abyss_floor")
                    if k in pcoords
                ]
                if world_targets:
                    w_target = world_targets[s_idx % len(world_targets)]
                else:
                    w_target = targ_xyz
                aim_c = [round(max(-2.6, min(2.2, float(w_target[0]))), 3), round(max(2.35, float(w_target[1])), 3), round(max(0.95, min(1.85, float(w_target[2]))), 3)]
                cam_z_w = 1.15 if (s_idx % 3 == 1) else 1.85
                cam_d_w = 3.25 if (s_idx % 2 == 1) else 4.15
                pos_c = [round(aim_c[0] + sweep_x, 3), round(aim_c[1] - cam_d_w, 3), cam_z_w]
                return pos_c, aim_c, 24 if (s_idx % 2 == 1) else 22
            if framing == "O":
                # Keep "O" closeups safely framed inside 9:16 so foreground actors are never half-sliced by the screen edge
                has_close_actor = any(((ap[0] - targ_xyz[0]) ** 2 + (ap[1] - targ_xyz[1]) ** 2) ** 0.5 < 1.85 for ap in all_vis_positions)
                raw_p = _vec3(raw_cam.get("pos"), [targ_xyz[0] + (0.25 if is_end else -0.20), targ_xyz[1] - 1.85, max(0.84, targ_xyz[2] + 0.24)])
                dx = raw_p[0] - targ_xyz[0]
                dy = min(-1.45, raw_p[1] - targ_xyz[1])
                d = max(2.45 if has_close_actor else 1.75, min(2.85, (dx * dx + dy * dy) ** 0.5))
                k = d / max(0.01, (dx * dx + dy * dy) ** 0.5)
                pos = [round(targ_xyz[0] + dx * k, 3), round(targ_xyz[1] + dy * k, 3), round(max(1.02 if has_close_actor else 0.88, min(1.65, raw_p[2])), 3)]
                aim_x_o = (cx * 0.62 + targ_xyz[0] * 0.38) if has_close_actor else targ_xyz[0]
                aim_y_o = (cy * 0.55 + targ_xyz[1] * 0.45) if has_close_actor else targ_xyz[1]
                aim_z_o = max(targ_xyz[2], 1.06) if has_close_actor else targ_xyz[2]
                aim = [round(aim_x_o, 3), round(aim_y_o, 3), round(aim_z_o, 3)]
                lens = int(max(22, min(24 if has_close_actor else 30, float(raw_cam.get("lens") or (23 if has_close_actor else 28)))))
                min_actor_clr = max(2.45 if has_close_actor else 2.05, 0.058 * lens)
                for _ in range(10):
                    closest = min(all_vis_positions, key=lambda ap: (pos[0] - ap[0]) ** 2 + (pos[1] - ap[1]) ** 2)
                    cd = ((pos[0] - closest[0]) ** 2 + (pos[1] - closest[1]) ** 2) ** 0.5
                    if cd >= min_actor_clr:
                        break
                    pos[1] = round(pos[1] - 0.32, 3)
                return pos, aim, lens

            multi = len(all_vis_positions) > 1
            if framing == "W":
                base_d = max(3.05, min(3.75, 2.15 + vis_span_x * 0.72)) if multi else 2.85
                aim_z = 0.96
                cam_z_def = 1.20
                lens = 24
            else:  # "M" medium
                base_d = max(2.55, min(3.15, 1.95 + vis_span_x * 0.62)) if multi else 2.38
                aim_z = 1.08
                cam_z_def = 1.22
                lens = int(max(22, min(24, float(raw_cam.get("lens") or 24))))

            if is_end:
                base_d = max(2.35, base_d - 0.12)
            default_az = (0.72 if is_end else -0.72) if s_idx % 2 == 0 else (-0.72 if is_end else 0.72)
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
        elif prev_cam_pos is not None and step_dist > 1.45:
            # Cap continuous within-take camera displacement so sweeps stay dynamic without snapping >55 px/f
            ratio = 1.45 / step_dist
            c0_pos = [round(prev_cam_pos[k] + (c0_pos[k] - prev_cam_pos[k]) * ratio, 3) for k in range(3)]
            step_dist = 1.45
        if prev_cam_aim is not None and current_take is not None and len(current_take["stations"]) > 0:
            aim_d = sum((a - b) ** 2 for a, b in zip(prev_cam_aim, c0_aim)) ** 0.5
            if aim_d > 0.52:
                ar_c0 = 0.52 / aim_d
                c0_aim = [round(prev_cam_aim[k] + (c0_aim[k] - prev_cam_aim[k]) * ar_c0, 3) for k in range(3)]

        # When single-station shot (<2.2s), orbit c0 gently from prev_cam_pos so backdrop glides crisply (>= 8% width/s)
        if prev_cam_pos is not None and step_dist < 0.95:
            orb_dx = (1.18 if s_idx % 2 == 0 else -1.18)
            c0_pos = [round(c0_pos[0] + orb_dx * 0.65, 3), round(c0_pos[1], 3), round(c0_pos[2], 3)]
            step_dist = sum((a - b) ** 2 for a, b in zip(prev_cam_pos, c0_pos)) ** 0.5

        c0_travel = round(min(0.36, max(0.24, step_dist / 5.5)), 2)
        has_st1 = dur >= 2.20
        st0_hold = 0.04 if s_idx == 0 else round(min(0.64, max(0.46, dur * 0.24 if has_st1 else dur * 0.34)), 2)
        if s_idx == 0:
            c0_travel = round(min(0.38, max(0.26, dur * 0.12)), 2)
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
        glide_dx = (2.15 if s_idx == 0 else (2.05 if framing == "W" else 1.85)) * (1 if s_idx % 2 == 0 else -1)
        d01 = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        if d01 < (2.05 if s_idx == 0 else (1.95 if framing == "W" else 1.75)):
            c1_pos = [round(c0_pos[0] + glide_dx, 3), round(c0_pos[1], 3), round(c0_pos[2], 3)]
            d01 = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        elif d01 > 2.45:
            ratio = 2.45 / d01
            c1_pos = [round(c0_pos[k] + (c1_pos[k] - c0_pos[k]) * ratio, 3) for k in range(3)]
            d01 = 2.45
        # Mid-travel forehead-clip guard: keep c1_pos AND mid-chord >= 2.15m clear of every visible actor
        mid_chord = [(c0_pos[0] + c1_pos[0]) * 0.5, (c0_pos[1] + c1_pos[1]) * 0.5, (c0_pos[2] + c1_pos[2]) * 0.5]
        for pt_chk in (c1_pos, mid_chord):
            cl_a = min(all_vis_positions, key=lambda ap: (pt_chk[0] - ap[0]) ** 2 + (pt_chk[1] - ap[1]) ** 2)
            cd_a = ((pt_chk[0] - cl_a[0]) ** 2 + (pt_chk[1] - cl_a[1]) ** 2) ** 0.5
            if cd_a < 2.15:
                c1_pos[1] = round(min(c1_pos[1], cl_a[1] - 2.18), 3)
        d01_final = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        if d01_final > 2.35:
            ratio_f = 2.35 / d01_final
            c1_pos[0] = round(c0_pos[0] + (c1_pos[0] - c0_pos[0]) * ratio_f, 3)
            c1_pos[2] = round(c0_pos[2] + (c1_pos[2] - c0_pos[2]) * ratio_f, 3)
            d01_final = sum((a - b) ** 2 for a, b in zip(c0_pos, c1_pos)) ** 0.5
        # Keep aim anchored within 0.14m so orbiting laterally produces crisp ~18-24 px/f backdrop parallax while keeping faces centered
        daim = sum((a - b) ** 2 for a, b in zip(c0_aim, c1_aim)) ** 0.5
        if daim > 0.14:
            aratio = 0.14 / daim
            c1_aim = [round(c0_aim[k] + (c1_aim[k] - c0_aim[k]) * aratio, 3) for k in range(3)]
        c1_travel = round(min(0.34 if s_idx == 0 else 0.32, max(0.24, d01_final / 6.2)), 2)
        if has_st1:
            mid_s = round(t_start + min(1.85, dur * 0.44), 3) if s_idx == 0 else round(t_start + dur * 0.52, 3)
            st1_framing = st0_framing if st0_framing == "O" else ("M" if st0_framing == "W" else "W")
            st1_hold = 0.28 if s_idx == 0 else round(min(0.62, max(0.45, (dur * 0.45) - 0.56)), 2)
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

    # Generate story-matched set modules for unique set names in `places`
    set_modules: dict[str, str] = {}
    for pkey, pspec in places.items():
        set_key = str(pspec.get("set") or pkey)
        if set_key in set_modules:
            continue
        matching_timings = [
            {"beat_id": ab.beat_id, "start_sec": ab.start_sec, "end_sec": ab.end_sec, "narration": (next((b.narration for b in script.beats if b.beat_id == ab.beat_id), "")), "objects": []}
            for ab in aligned_beats
        ]
        set_modules[set_key] = generate_v11_set_js(
            set_key,
            place_specs[pkey],
            script,
            script.beats,
            settings=settings,
            beat_timings=matching_timings,
            blueprint_place=place_specs[pkey],
        )

    for _pk, _pl in places.items():
        if isinstance(_pl, dict):
            _lt = dict(_pl.get("light_over") or {})
            _lt.setdefault("card_shade", {"amount": 0.28, "style": "rick", "rim_amount": 0.65, "far": {"pos": [-3.0, -4.0, 5.0], "color": "#fff7eb", "k": 0.6}})
            _pl["light_over"] = _lt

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
            "dof": 1.05,
            "bloom": 0.50,
            "dust": 0.35,
            "vignette": 0.14,
            "ink": 0.78,
            "grade": 1.0,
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
        "preload_glbs": _preload_glbs_for_story(script, places, place_specs),
        "sound": _compile_sound_cues(kicks_list, hand_at_list, fx_list, transitions_list, takes, total_end_sec),
    }
    beat_to_place = {
        ab.beat_id: next(iter(places.keys()))
        for ab in aligned_beats
    }
    verbs_list = _compile_verbs_list(
        bp.get("verbs") if isinstance(bp.get("verbs"), list) else None,
        script,
        aligned_beats,
        beat_to_place,
        prop_coords_by_place,
        cast,
        default_pkey,
        total_end_sec,
    )
    unique_set_names = {str(ps.get("set") or pk) for pk, ps in places.items()}
    if len(unique_set_names) <= 1:
        for _vb in verbs_list:
            _vb.pop("place", None)
    if hand_at_list:
        film_dict["hand_at"] = hand_at_list
    if verbs_list:
        film_dict["verbs"] = verbs_list
    hud_events = _build_story_hud_events(script, aligned_beats)
    if hud_events:
        film_dict["hud_events"] = hud_events
    return film_dict, set_modules, words_list


def _compile_sound_cues(
    kicks_list: list[dict[str, Any]],
    hand_at_list: list[dict[str, Any]],
    fx_list: list[dict[str, Any]],
    transitions_list: list[dict[str, Any]],
    takes: list[dict[str, Any]],
    total_end_sec: float,
) -> list[dict[str, Any]]:
    """Build frame-locked SFX cues (`sound` array in film.json: `{at, name, gain}`) from 3D impacts, touches, FX, and cuts."""
    cues: list[dict[str, Any]] = [{"at": {"s": 0.0}, "name": "pop", "gain": -2}]

    def _sec(v: Any) -> float | None:
        if isinstance(v, dict) and v.get("s") is not None:
            return float(v["s"])
        if isinstance(v, (int, float)):
            return float(v) / 30.0
        return None

    def _add(t_s: float, sfx_nm: str, gain: int = -2) -> None:
        t_c = round(max(0.0, min(total_end_sec - 0.1, t_s)), 3)
        if not any(abs(_sec(c["at"]) - t_c) < 0.25 for c in cues if _sec(c["at"]) is not None):  # type: ignore[operator]
            cues.append({"at": {"s": t_c}, "name": sfx_nm, "gain": gain})

    for kk in kicks_list:
        ts = _sec(kk.get("at"))
        if ts is not None:
            _add(ts, "impact")
    for ha in hand_at_list:
        f0 = ha.get("f0")
        if isinstance(f0, (int, float)):
            _add(float(f0) / 30.0, "tick")
    for fx_it in fx_list:
        ts = _sec(fx_it.get("at"))
        if ts is None:
            continue
        k = str(fx_it.get("kind") or "").lower()
        _add(ts, "impact" if any(x in k for x in ("hit", "spark", "clank")) else ("whoosh" if any(x in k for x in ("dust", "steam", "smoke")) else "ding"))
    for tr in transitions_list:
        ts = _sec(tr.get("at"))
        if ts is not None:
            _add(ts, "whoosh")
    for tk in takes[1:]:
        sts = tk.get("stations") or []
        if sts:
            ts = _sec(sts[0].get("at"))
            if ts is not None:
                _add(ts, "whoosh")
    cues.sort(key=lambda c: _sec(c["at"]) or 0.0)
    return cues[:28]


def _build_story_hud_events(script: VideoScript, aligned_beats: list[AlignedBeat]) -> list[dict[str, Any]]:
    """Synthesize clean RicksClips-style top HUD counters, meters, and comparison dials synced to beats."""
    beat_map = {b.beat_id: b for b in script.beats}
    out: list[dict[str, Any]] = []
    for ab in aligned_beats:
        sb = beat_map.get(ab.beat_id)
        if not sb:
            continue
        txt = f"{sb.narration or ''} {sb.caption or ''} {' '.join(sb.story_objects or [])}".lower()
        t0 = round(float(ab.start_sec), 2)
        t1 = round(max(t0 + 0.8, float(ab.end_sec)), 2)
        # Never stack two HUD widgets in overlapping time intervals
        if any(float(e["s"]) < t1 - 0.05 and float(e["until"]) > t0 + 0.05 for e in out):
            continue
        # Only show clock_compare ('FUN TIME' vs 'WAITING') when the beat genuinely contrasts fast fun vs slow waiting (or explicit dual clocks)
        is_explicit_dual = bool(re.search(r"\btwo\s+clocks\b|dual\s*clock|दो\s*घड़", txt))
        has_time_feel_topic = any(w in (script.topic or "").lower() for w in ("fun", "gaming", "time fly", "waiting", "bored", "इंतज़ार", "मज़े"))
        if is_explicit_dual or (
            has_time_feel_topic
            and any(k in txt for k in ("two clock", "3 hour", "three hour", "5 min", "ghadi", "घड़ी", "घंटे"))
            and any(k in txt for k in ("wait", "waiting", "bored", "empty room", "slow second", "इंतज़ार", "बोर", "धीम"))
        ):
            out.append({
                "kind": "clock_compare",
                "s": t0,
                "until": t1,
                "left_label": "FUN TIME",
                "right_label": "WAITING",
                "left_speed": 7.5,
                "right_speed": 0.35,
            })
            continue
        if any(k in txt for k in ("brain", "mind", "neuro", "dopamine", "dimaag", "दिमाग", "ध्यान")):
            out.append({
                "kind": "meter",
                "s": t0,
                "until": t1,
                "label": "BRAIN FOCUS & CONTROL",
                "from": 0.25,
                "to": 0.94,
                "color": "#38bdf8",
            })
            continue
        m_num = re.search(r"\b(\d[\d,]{1,6})\s*(?:gallons?|people|years?|minutes?|hours?|seconds?|times?|%|rs|dollars?)\b", txt)
        if m_num:
            try:
                val = int(m_num.group(1).replace(",", ""))
                out.append({
                    "kind": "counter",
                    "s": t0,
                    "until": t1,
                    "label": (sb.caption or "STORY METRIC").strip()[:16].upper(),
                    "from": max(0, int(val * 0.2)),
                    "to": val,
                })
            except Exception:
                pass
    return out[:6]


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
            record_fallback("blueprint", "blueprint_compile_failed", detail="LLM blueprint could not be compiled to film.json.")
    elif settings is not None:
        record_fallback("blueprint", "no_llm_key", detail="No LLM key: using rule-based shot plan instead of an LLM director.")

    beat_map = {b.beat_id: b for b in script.beats}
    places: dict[str, Any] = {}
    place_specs: dict[str, dict[str, str]] = {}
    place_beats: dict[str, list[StoryboardBeat]] = {}
    beat_place_key: dict[str, str] = {}

    for idx, ab in enumerate(aligned_beats):
        sb = beat_map.get(ab.beat_id)
        pspec = classify_v11_place(sb, script.topic)
        pkey = f"{pspec.get('biome') or pspec['kind']}_{pspec['light']}"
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
    max_beat_cast = max((len(b.cast or []) for b in script.beats), default=1)
    distinct_partner_roles = ("barista", "waiter", "clerk", "police", "cop", "boss", "friend", "thief", "chef", "doctor", "nurse")
    for b in script.beats:
        for cs in (b.cast or [])[:2]:
            ck = str(getattr(cs, "name", "") or "").strip()
            if not ck:
                continue
            key_l = ck.lower()
            if key_l in name_to_who:
                continue
            # Keep single-protagonist continuity when Beat 0 uses role title ("Truck Driver") & later beats use proper name ("Marcus")
            if max_beat_cast <= 1 and actor_num == 1 and not any(r in key_l or r in str(getattr(cs, "role", "") or "").lower() for r in distinct_partner_roles):
                name_to_who[key_l] = "actor_0"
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
        def_p, def_h = resolve_v11_puppet("hero", topic=script.topic)
        cast["actor_0"] = {"puppet": def_p, "height": def_h, "heads_tall": 2.9}
        used_puppets.add(def_p)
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
        is_cutaway_beat = places[pkey].get("light") == "studio_dark" or "xray_cutaway" in pkey
        is_public = (not is_cutaway_beat) and any(k in pkey for k in ("forest", "village", "street", "station", "airfield", "aircraft_cabin", "airport", "shopping_mall"))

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
        place_b_low = str(place_specs.get(pkey, {}).get("biome") or pkey).lower()
        if pose0 in ("sit_chair", "sit", "m:sit/A", "m:sit/B") or (sb and getattr(sb, "action", "") == "sit"):
            if "living" in place_b_low:
                lead_pos = [0.25, 0.77, 0.0]
                pose0 = "sit_chair"
            elif "bus" in place_b_low and "stop" in place_b_low:
                lead_pos = [-0.15, 0.84, 0.0]
                pose0 = "sit_chair"
            elif any(k in place_b_low for k in ("gaming", "office", "study", "desk", "bedroom", "waiting")):
                lead_pos = [0.08, 0.64, 0.0]
                pose0 = "sit_chair"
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
        if is_cutaway_beat:
            cw_at = 0 if idx == 0 else {"s": round(max(0.0, ab.start_sec - 0.08), 3)}
            for c_vis in list(cast.keys()):
                acts.append({"who": c_vis, "at": cw_at, "visible": False})
        else:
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

        # Background crowd extras (`extra_0`, `extra_1`) reacting in sync with beat emotion
        nar_extra_l = (nar or "").lower()
        is_tense_extra = bool(
            (sb and sb.mood in ("shocked", "worried", "scared", "angry", "furious", "panic"))
            or plan_row["focus"] in ("chop_oak", "storm_danger", "rotten_proof")
            or any(w in nar_extra_l for w in ("crash", "hit", "drop", "shock", "fall", "fell", "wheel", "tire", "fire"))
        )
        is_dance_extra = bool(
            (sb and sb.action == "dance")
            or any(w in nar_extra_l for w in ("dance", "dancing", "danced", "naach", "plague"))
        )
        crowd_vis_extra = bool((not is_cutaway_beat) and (is_public or is_dance_extra))
        if not is_cutaway_beat:
            for ei, ew in enumerate(extras_whos):
                ex_x = -1.25 if ei == 0 else 1.25
                ex_y = 1.25 if ei == 0 else 1.40
                acts.append({
                    "who": ew,
                    "at": 0 if idx == 0 else {"s": round(ab.start_sec, 3)},
                    "pos": [ex_x, ex_y, 0.0],
                    "view": "34",
                    "dir": 1 if ex_x < 0 else -1,
                    "pose": ("m:react/dance" if is_dance_extra else ("flinch" if is_tense_extra else ("hands_hips" if idx % 3 == 0 else "point_out"))) if crowd_vis_extra else "stand",
                    "face": "k:surprised" if is_tense_extra else ("k:open" if (is_dance_extra or idx % 2 == 1) else "k:standard"),
                    "visible": crowd_vis_extra,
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
        if is_cutaway_beat:
            cw_aim = [0.0, 1.80, 1.15]
            cw_sw = 1.65 if idx % 2 == 0 else -1.65
            st_open = {
                "at": 0 if len(current_take["stations"]) == 0 and len(takes) == 1 else {"s": round(ab.start_sec, 3)},
                "pos": [cw_sw, -0.45, 1.58],
                "aim": cw_aim,
                "lens": 28,
                "subject": subj_w,
                "framing": "O",
                "shows": [],
                "hold": 0.48,
                "travel": 0.65,
            }
        else:
            st_open = {
                "at": 0 if len(current_take["stations"]) == 0 and len(takes) == 1 else {"s": round(ab.start_sec, 3)},
                "pos": [round(duo_mid_x + az_x, 3), round(s_pos[1] - dist, 3), cam_z],
                "aim": [aim_x, round(s_pos[1] + 0.30, 3), 1.16 if framing == "W" else 1.22],
                "lens": 24,
                "subject": subj_w,
                "framing": framing,
                "shows": [w for w in [partner_who, *(extras_whos[:1] if is_public else [])] if w],
                "hold": 0.04 if idx == 0 else round(min(0.82, max(0.46, ab.duration_sec * 0.40)), 2),
                "travel": 1.15 if idx == 0 else round(min(0.75, max(0.38, ab.duration_sec * 0.28)), 2),
            }
        if len(current_take["stations"]) > 0 or len(takes) > 1:
            st_open["lead"] = 2
        current_take["stations"].append(st_open)

        # Second station inside longer beats -> tight OBJECT CLOSE-UP ("O") on key story evidence/prop!
        if ab.duration_sec >= 2.0:
            mid_s = round(ab.start_sec + ab.duration_sec * 0.50, 3)
            if is_cutaway_beat:
                current_take["stations"].append({
                    "at": {"s": mid_s},
                    "lead": 2,
                    "pos": [-1.55 if idx % 2 == 0 else 1.55, -0.35, 1.48],
                    "aim": [0.0, 1.80, 1.15],
                    "lens": 28,
                    "subject": subj_w,
                    "framing": "O",
                    "shows": [],
                    "hold": 0.48,
                    "travel": 0.65,
                })
            elif shot_mode in ("O", "O_mid"):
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

    fallback_pcoords = {
        pk: {ak: [0.0, 1.5, 0.0] for ak in re.findall(r"anchors\.([a-zA-Z_]\w*)\s*=", js_txt)}
        for pk, js_txt in set_modules.items()
    }
    verbs_list = _compile_verbs_list(
        None,
        script,
        aligned_beats,
        beat_place_key,
        fallback_pcoords,
        cast,
        next(iter(places.keys())),
        total_end_sec,
    )
    for _pk, _pl in places.items():
        if isinstance(_pl, dict):
            _lt = dict(_pl.get("light_over") or {})
            _lt.setdefault("card_shade", {"amount": 0.28, "style": "rick", "rim_amount": 0.65, "far": {"pos": [-3.0, -4.0, 5.0], "color": "#fff7eb", "k": 0.6}})
            _pl["light_over"] = _lt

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
            "dof": 1.05,
            "bloom": 0.50,
            "dust": 0.35,
            "vignette": 0.14,
            "ink": 0.78,
            "grade": 1.0,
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
        "sound": _compile_sound_cues(kicks, [], fx_list, [], takes, total_end_sec),
        "verbs": verbs_list,
        "preload_glbs": _preload_glbs_for_story(script, places, place_specs),
    }
    hud_events_fb = _build_story_hud_events(script, aligned_beats)
    if hud_events_fb:
        film_dict["hud_events"] = hud_events_fb
    return film_dict, set_modules, words_list
