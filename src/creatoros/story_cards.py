"""Story-illustrative visual cards & non-blank held prop derivation (Phase S2)."""

from __future__ import annotations

import re
from typing import Any

from creatoros.models import PropPrimitive, StoryboardBeat, VideoScript

_PRINTABLE_HELD_PROPS = {
    "document", "book", "blueprint", "swatch_card", "clipboard",
    "newspaper", "letter", "passport", "ticket", "tablet", "sign_board",
}

_CARD_CATEGORY_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("money", "#16a34a", re.compile(r"money|cash|dollar|rupee|crore|lakh|wealth|rich|price|bank|loan|tax|gold|\$|₹|पैस|रुपय|करोड़|लाख", re.I)),
    ("bird", "#d97706", re.compile(r"emu|bird|ostrich|flock|wing|feather|beak|पक्षी|चिड़िया|एमू", re.I)),
    ("scale", "#7c3aed", re.compile(r"\bcm\b|centimeter|inch|tiny|shrink|shrunk|giant|tall|short|size|meter|छोट|सेमी|सेंटीमीटर|इंच|लंबाई", re.I)),
    ("code", "#0891b2", re.compile(r"\bcode\b|\bbug\b|\bapp\b|server|internet|software|line|npm|script|glitch|crash|कोड|इंटरनेट|सर्वर", re.I)),
    ("train", "#0284c7", re.compile(r"train|rail|engine|carriage|luxury|tail|track|ट्रेन|रेल|डिब्ब", re.I)),
    ("clock", "#eab308", re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|baje|hr|hrs|min|sec)\b|late|night|morning|सुबह|रात|बजे|देर|घंट", re.I)),
    ("plant", "#15803d", re.compile(r"plant|tree|leaf|leaves|plastic|water|garden|backyard|पौध|पेड़|पत्त|पानी", re.I)),
    ("warning", "#dc2626", re.compile(r"scream|danger|threat|retreat|freeze|locked|died|dead|ghost|shadow|afraid|डर|खतर|चीख|भाग|बच", re.I)),
    ("chart", "#2563eb", re.compile(r"\d+(?:\.\d+)?\s*(?:%|km/h|mph|x|times|million|thousand)", re.I)),
    ("clue", "#6366f1", re.compile(r"\?|secret|why|weird|odd|twist|discover|राज़|क्यों|अजीब", re.I)),
)

_CARD_FALLBACK_BY_GENRE: dict[str, tuple[str, str, str]] = {
    "horror": ("warning", "#dc2626", "3 AM ALERT"),
    "comedy_skit": ("clue", "#eab308", "WHAT?!"),
    "twist_story": ("clue", "#7c3aed", "PLOT TWIST"),
    "mystery": ("clue", "#0891b2", "CLUE FILE"),
    "whatif": ("scale", "#2563eb", "WHAT IF"),
    "money_economy": ("money", "#16a34a", "CASH FLOW"),
    "tech": ("code", "#0891b2", "SYS ERROR"),
    "history": ("warning", "#d97706", "ARCHIVE"),
    "movie_series": ("train", "#0284c7", "SCENE FILE"),
    "alt_world": ("scale", "#7c3aed", "NEW RULE"),
    "true_story": ("chart", "#2563eb", "TRUE FACT"),
}

_STOP_WORDS = {
    "THE", "AND", "FOR", "WITH", "THAT", "THIS", "FROM", "INTO", "WHEN", "WHAT", "THEN", "THEY",
    "THEIR", "THERE", "WERE", "WAS", "ARE", "NOT", "BUT", "OUT", "ALL", "HIS", "HER", "SHE", "HIM",
    "YOU", "YOUR", "OUR", "HAD", "HAS", "HAVE", "ONE", "WHO", "HOW", "WHY", "JUST",
    "और", "है", "हैं", "था", "थी", "थे", "में", "से", "को", "की", "का", "के", "ने", "पर", "एक", "यह", "वह",
}


def _short_card_title(beat_dict: dict[str, Any], topic: str = "", default_txt: str = "STORY CLUE") -> str:
    stat = str(beat_dict.get("stat_value") or "").strip()
    head = str(beat_dict.get("headline") or "").strip()
    vf = str(beat_dict.get("visual_focus") or "").strip()
    narr = str(beat_dict.get("narration") or "").strip()

    for cand in (stat, head, vf):
        if cand and cand not in ("0", "1"):
            words = re.findall(r"[A-Za-z0-9₹$%+\-/\.]+", cand.upper())
            if words:
                return " ".join(words[:3])[:18]

    cap = str(beat_dict.get("caption") or "").strip()
    source_txt = cap or narr or topic
    tokens = re.findall(r"[A-Za-z0-9₹$%+\-]+", source_txt.upper())
    chosen = [t for t in tokens if len(t) >= 2 and t not in _STOP_WORDS]
    if not chosen and source_txt:
        # Preserve short Hindi phrase cleanly when caption lacks Latin words
        hi_words = [w.strip(".,!?'\"।") for w in narr.split() if len(w.strip(".,!?'\"।")) >= 2]
        if hi_words:
            return " ".join(hi_words[:3])[:18]
    if chosen:
        return " ".join(chosen[:3])[:18]
    return default_txt[:18]


def derive_held_prop_label(beat_dict: dict[str, Any], topic: str = "", genre: str = "auto") -> str:
    """Derive a non-empty story-grounded label for held printable props so no held card/book is blank."""
    existing = str(beat_dict.get("prop_text") or "").strip()
    if existing:
        return existing[:24]

    prop_name = str(beat_dict.get("prop") or "none").lower()
    head = str(beat_dict.get("headline") or "").strip()
    stat = str(beat_dict.get("stat_value") or "").strip()
    cap = str(beat_dict.get("caption") or "").strip()

    if head:
        return head.upper()[:24]
    if stat:
        return stat.upper()[:24]

    _, _, fb_title = _CARD_FALLBACK_BY_GENRE.get(genre, ("clue", "#2563eb", "BRIEF"))
    if prop_name == "blueprint":
        return (_short_card_title(beat_dict, topic, "BLUEPRINT") or "BLUEPRINT")[:24]
    if prop_name == "book":
        return (_short_card_title(beat_dict, topic, "FIELD GUIDE") or "FIELD GUIDE")[:24]
    if cap or beat_dict.get("narration"):
        return _short_card_title(beat_dict, topic, fb_title)[:24]
    return fb_title[:24]


def _pick_card_category(beat_dict: dict[str, Any], genre: str = "auto") -> tuple[str, str, str]:
    text = " ".join(
        str(beat_dict.get(k) or "")
        for k in ("visual_focus", "headline", "stat_value", "caption", "narration")
    )
    for icon, col, pat in _CARD_CATEGORY_RULES:
        if pat.search(text):
            _, _, fb_txt = _CARD_FALLBACK_BY_GENRE.get(genre, ("clue", col, "STORY"))
            return icon, col, fb_txt
    return _CARD_FALLBACK_BY_GENRE.get(genre, ("clue", "#2563eb", "STORY"))


def enrich_beat_dict_with_visual_cards(
    beat_dict: dict[str, Any],
    *,
    topic: str = "",
    story_mode: str = "auto",
    beat_index: int = 0,
) -> dict[str, Any]:
    """Populate blank held `prop_text` and attach context-matched `story_card` fallback visuals."""
    prop_name = str(beat_dict.get("prop") or "none").lower()
    held_printable = prop_name in _PRINTABLE_HELD_PROPS or any(
        str(o).lower() in _PRINTABLE_HELD_PROPS for o in (beat_dict.get("story_objects") or [])
    )
    if held_printable and not str(beat_dict.get("prop_text") or "").strip():
        beat_dict["prop_text"] = derive_held_prop_label(beat_dict, topic=topic, genre=story_mode)

    cues = beat_dict.get("cues") or []
    for c in cues:
        if isinstance(c, dict):
            c_prop = str(c.get("prop") or "none").lower()
            if c_prop in _PRINTABLE_HELD_PROPS and not str(beat_dict.get("prop_text") or "").strip():
                beat_dict["prop_text"] = derive_held_prop_label(beat_dict, topic=topic, genre=story_mode)

    narr_low = str(beat_dict.get("narration") or "").lower()
    topic_low = (topic or "").lower()
    raw_props = list(beat_dict.get("custom_props") or [])
    existing_props = [
        p for p in raw_props
        if not (
            isinstance(p, dict)
            and str(p.get("label") or "").strip().lower() == "loan agreement"
            and "loan" not in narr_low
            and "loan" not in topic_low
        )
    ]
    beat_dict["custom_props"] = existing_props
    has_story_objs = bool([o for o in (beat_dict.get("story_objects") or []) if str(o).strip()])
    if len(existing_props) == 0 and not has_story_objs:
        icon, col, fb_txt = _pick_card_category(beat_dict, genre=story_mode)
        title = _short_card_title(beat_dict, topic=topic, default_txt=fb_txt)
        side_x = 1.45 if (beat_index % 2 == 0) else -1.45
        card = PropPrimitive(
            shape="story_card",
            color=col,
            label=f"[{icon}] {title}"[:24],
            x=side_x,
            y=2.05,
            z=-2.15,
            sx=0.80,
            sy=0.80,
            sz=0.80,
            motion="bob",
        ).model_dump()
        existing_props.append(card)
        beat_dict["custom_props"] = existing_props

    return beat_dict


def enrich_script_with_visual_cards(
    script: VideoScript,
    *,
    topic: str = "",
    story_mode: str = "auto",
) -> VideoScript:
    """Apply Phase S2 held-prop labels and auto story visual cards across all beats of a VideoScript."""
    t = topic or script.topic
    g = (getattr(script, "style_profile", "") or story_mode or "auto").lower()
    for idx, beat in enumerate(script.beats):
        raw = beat.model_dump()
        enrich_beat_dict_with_visual_cards(raw, topic=t, story_mode=g, beat_index=idx)
        updated = StoryboardBeat.model_validate(raw)
        beat.prop_text = updated.prop_text
        beat.custom_props = updated.custom_props
    return script
