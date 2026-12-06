"""Tests for Phase S1 Genre Style Profiles, Smart Mix selection, ASS caption theming, and Three.js character archetypes."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from creatoros.aligner import _hex_to_ass_color, write_kinetic_ass_subtitles
from creatoros.config import Settings
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    CharacterSpec,
    SceneType,
    StoryMode,
    StoryboardBeat,
    VideoScript,
    WordTimestamp,
)
from creatoros.style_profiles import (
    apply_style_profile_to_script,
    classify_sub_profile,
    get_style_profile,
    load_style_profiles,
    select_style_profile,
)


def test_all_story_modes_and_subprofiles_configured() -> None:
    profiles = load_style_profiles()
    for mode in StoryMode:
        assert mode.value in profiles, f"Missing profile for StoryMode.{mode.name}"
    for sub in ("money_economy", "tech", "history"):
        assert sub in profiles, f"Missing sub-profile {sub}"

    for pid, prof in profiles.items():
        assert prof.profile_id == pid
        assert prof.palette_spec.get("top")
        assert prof.caption_colors.get("highlight_hex")
        assert prof.music_mood
        assert prof.setting_pool
        assert prof.prop_pool
        assert prof.camera_tendencies


def test_smart_mix_selection_subprofiles_and_user_override() -> None:
    assert classify_sub_profile("What if every family grew a real money tree") == "money_economy"
    assert classify_sub_profile("Why a developer's 11-line code broke half the internet") == "tech"
    assert classify_sub_profile("The 1932 Great Emu War when Australia fought birds") == "history"
    assert classify_sub_profile("Raat 3 baje jab roommate ne fridge khola", "horror") is None
    assert classify_sub_profile("Padosi har raat 2 baje plastic ke paudhon ko paani kyun deta hai", "twist_story") is None

    assert select_style_profile("What if every family grew a real money tree", "whatif").profile_id == "money_economy"
    assert select_style_profile("Why a developer's 11-line code broke half the internet", "mystery").profile_id == "tech"
    assert select_style_profile("The 1932 Great Emu War", "true_story").profile_id == "history"
    assert select_style_profile("Raat 3 baje fridge", "horror").profile_id == "horror"
    assert select_style_profile("Boss se late aane ka bahana", "comedy_skit").profile_id == "comedy_skit"
    assert select_style_profile("Snowpiercer tail vs front", "movie_series").profile_id == "movie_series"

    # Explicit user override wins cleanly over topic/genre heuristics
    overridden = select_style_profile("Raat 3 baje fridge", "horror", style_override="money_economy")
    assert overridden.profile_id == "money_economy"


def test_style_profile_caption_theming_and_script_binding(tmp_path: Path) -> None:
    assert _hex_to_ass_color("#FF4D4D", "&H00FFFFFF") == "&H004D4DFF"
    beats = [
        AlignedBeat(
            beat_id="beat_1",
            start_sec=0.0,
            end_sec=1.5,
            duration_sec=1.5,
            audio_path="a.wav",
            words=[
                WordTimestamp(word="dark", start=0.1, end=0.5),
                WordTimestamp(word="NOW!", start=0.6, end=1.2),
            ],
        )
    ]
    prof = get_style_profile("horror")
    assert prof is not None
    ass_file = write_kinetic_ass_subtitles(
        beats,
        tmp_path / "horror.ass",
        aspect_ratio=AspectRatio.SHORTS,
        caption_colors=prof.caption_colors,
    )
    txt = ass_file.read_text(encoding="utf-8")
    assert "&H004D4DFF&" in txt  # Horror crimson highlight (#FF4D4D -> &H004D4DFF)
    assert "&H00FCD37D&" in txt  # Horror key-word ice-blue (#7DD3FC -> &H00FCD37D)

    sc = VideoScript(
        topic="Money tree",
        title_candidates=["Money Tree"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="One.", scene_type=SceneType.HOOK_CARD, cast=[CharacterSpec(name="Alex")]),
            StoryboardBeat(beat_id="b2", narration="Two.", scene_type=SceneType.STAT_CALLOUT),
            StoryboardBeat(beat_id="b3", narration="Three.", scene_type=SceneType.OUTRO_LOOP, cast=[CharacterSpec(name="AI Bot")]),
        ],
    )
    m_prof = get_style_profile("money_economy")
    assert m_prof is not None
    apply_style_profile_to_script(sc, m_prof, apply_visual_defaults=True)
    assert sc.style_profile == "money_economy"
    assert sc.music_mood == "cash_groove"
    assert sc.beats[0].cast[0].character_style == "pill_stickman"
    assert sc.beats[2].cast[0].character_style == "bot"


def test_phase_s1_style_profiles_and_character_archetypes_render_cleanly() -> None:
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    cfg = Settings(render_quality="fast")
    assert cfg.render_quality == "fast"

    errors: list[str] = []
    profiles_to_check = [
        ("money_economy", "pill_stickman", "cash", "city_avenue"),
        ("tech", "bot", "code", "office_desk"),
        ("horror", "noir_silhouette", "embers", "apartment_room"),
        ("comedy_skit", "stickman", "sparks", "cafe_street"),
    ]
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True, args=["--use-gl=angle", "--use-angle=d3d11", "--enable-webgl", "--ignore-gpu-blocklist"])
        except Exception:
            browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.set_content(CARTOON_STAGE_HTML, wait_until="load")

            for pid, cstyle, ptype, setting in profiles_to_check:
                prof = get_style_profile(pid)
                assert prof is not None
                beat = {
                    "beat_id": f"b_{pid}",
                    "is_beat_zero": True,
                    "setting": setting,
                    "scene_palette": prof.scene_palette,
                    "arch_theme": prof.arch_theme,
                    "weather": prof.weather,
                    "camera": "two_shot",
                    "action": "point",
                    "mood": "shocked",
                    "style_profile": {
                        "profile_id": prof.profile_id,
                        "palette_spec": prof.palette_spec,
                        "lighting": prof.lighting,
                        "color_grade": prof.color_grade,
                        "particle_type": ptype,
                        "weather": prof.weather,
                        "render_quality": "fast",
                    },
                    "cast": [
                        {"name": "Hero", "character_style": cstyle, "outfit_color": "#ea580c", "shirt_style": "vest", "hat": "cap"},
                        {"name": "Pal", "character_style": "chibi", "outfit_color": "#2563eb", "shirt_style": "hoodie"},
                    ],
                }
                b64 = page.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.4, 2.5, 0.5, 0.4); return window.captureFrameB64(); }})()")
                assert len(base64.b64decode(b64)) > 6000
        finally:
            browser.close()
    assert errors == [], f"JS runtime errors in Phase S1 stage: {errors}"
