"""Genre & sub-genre style profile system (palettes, lighting, props, captions, music mood, character style)."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from creatoros.models import CharacterSpec, StoryMode, VideoScript


class StyleProfile(BaseModel):
    """Configuration bundle controlling visual look, captions, music mood, and character archetype."""

    profile_id: str
    display_name: str
    story_mode: str = "auto"
    scene_palette: str = "warm_day"
    arch_theme: str = "default"
    palette_spec: dict[str, Any] = Field(default_factory=dict)
    lighting: dict[str, Any] = Field(default_factory=dict)
    color_grade: dict[str, str] = Field(default_factory=dict)
    setting_pool: list[str] = Field(default_factory=list)
    prop_pool: list[str] = Field(default_factory=list)
    camera_tendencies: list[str] = Field(default_factory=list)
    fx_set: list[str] = Field(default_factory=list)
    particle_type: str = "dust"
    weather: str = "auto"
    caption_colors: dict[str, str] = Field(default_factory=dict)
    music_mood: str = "neutral_pulse"
    default_character_style: str = "pill_stickman"
    alt_character_style: str = "pill_stickman"


_PROFILES_PATH = Path(__file__).resolve().parents[2] / "assets" / "style_profiles.json"

_MONEY_SUB_PAT = re.compile(
    r"(?:\b(?:money|cash|dollar|dollars|rupee|rupees|crore|lakh|bank|loan|salary|tax|economy|inflation|billionaire|wealth|rich|coin)\b|"
    r"पैसा|पैसे|रुपय|बैंक|लोन|सैलरी|करोड़|लाख|अमीर|ब्याज|कमाई)",
    re.IGNORECASE,
)
_TECH_SUB_PAT = re.compile(
    r"(?:\b(?:code|developer|programmer|software|internet|server|cloud|algorithm|ai|robot|cyber|hack|bug|app|"
    r"wifi|smartwatch|browser|outage|npm|git|laptop)\b|"
    r"कोड|इंटरनेट|सर्वर|ऐप|रोबोट|स्मार्टवॉच|कंप्यूटर)",
    re.IGNORECASE,
)
_HISTORY_SUB_PAT = re.compile(
    r"(?:\b(?:1[0-9]{3}s?|war|empire|battle|king|queen|ancient|century|museum|colonial|expedition|treaty|histor\w*|emu\s+war)\b|"
    r"युद्ध|इतिहास|राजा|महाराजा|सदी|प्राचीन|साम्राज्य)",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def load_style_profiles() -> dict[str, StyleProfile]:
    """Load all genre and sub-genre style profiles from assets/style_profiles.json."""
    raw = json.loads(_PROFILES_PATH.read_text(encoding="utf-8"))
    return {str(k): StyleProfile(**v) for k, v in raw.items()}


def list_style_profiles() -> list[StyleProfile]:
    """Return ordered list of all configured style profiles."""
    return list(load_style_profiles().values())


def get_style_profile(profile_id: str | None) -> StyleProfile | None:
    """Lookup a configured style profile by exact ID (case-insensitive)."""
    if not profile_id:
        return None
    key = str(profile_id).strip().lower()
    return load_style_profiles().get(key)


def classify_sub_profile(topic: str, resolved_story_mode: str = "auto") -> str | None:
    """Detect keyword-matched sub-profile (`money_economy`, `tech`, `history`) without overriding horror/movie modes."""
    mode = (resolved_story_mode or "auto").strip().lower()
    if mode in ("horror", "movie_series", "custom"):
        return None
    txt = (topic or "").strip()
    if not txt:
        return None
    if _TECH_SUB_PAT.search(txt):
        return "tech"
    if _MONEY_SUB_PAT.search(txt):
        return "money_economy"
    if _HISTORY_SUB_PAT.search(txt):
        return "history"
    return None


def select_style_profile(
    topic: str,
    story_mode: str = "auto",
    *,
    has_custom_script: bool = False,
    style_override: str | None = None,
) -> StyleProfile:
    """Resolve the active StyleProfile via Smart Mix (explicit override -> keyword sub-profile -> genre profile)."""
    profiles = load_style_profiles()

    ov = (style_override or "").strip().lower()
    if ov and ov != "auto" and ov in profiles:
        return profiles[ov]

    mode = (story_mode or "auto").strip().lower()
    if mode == "auto":
        from creatoros.llm import classify_story_mode

        mode = classify_story_mode(topic, "auto", has_custom_script=has_custom_script)

    sub = classify_sub_profile(topic, mode)
    if sub and sub in profiles:
        return profiles[sub]

    if mode in profiles:
        return profiles[mode]
    return profiles[StoryMode.AUTO.value]


_SHADOW_NAME_PAT = re.compile(r"\b(shadow|ghost|demon|phantom|monster|creature|stalker|killer|saaya|bhoot|chudail)\b", re.IGNORECASE)
_BOT_NAME_PAT = re.compile(r"\b(bot|robot|android|drone|ai)\b", re.IGNORECASE)


def apply_style_profile_to_script(
    script: VideoScript,
    profile: StyleProfile,
    *,
    apply_visual_defaults: bool = False,
) -> VideoScript:
    """Bind Smart-Mix style profile metadata, music mood, and character archetype onto a VideoScript."""
    script.style_profile = profile.profile_id
    script.music_mood = profile.music_mood
    default_cs = profile.default_character_style or "pill_stickman"

    for beat in script.beats:
        if apply_visual_defaults:
            beat.scene_palette = profile.scene_palette
            beat.arch_theme = profile.arch_theme
            if (beat.weather or "auto").lower() == "auto":
                beat.weather = profile.weather
        for ch in beat.cast or []:
            cname = str(getattr(ch, "name", "") or "")
            if _BOT_NAME_PAT.search(cname):
                ch.character_style = "bot"
            elif _SHADOW_NAME_PAT.search(cname):
                ch.character_style = "noir_silhouette"
            elif apply_visual_defaults or not getattr(ch, "character_style", None):
                ch.character_style = default_cs
    return script
