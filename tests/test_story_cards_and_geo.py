"""Tests for Phase S2: Story visual cards, non-blank held props, bundled assets/geo, and CREDITS.md."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from creatoros.asset_library import (
    AssetLibraryStore,
    BUILTIN_STORY_OBJECTS,
    load_bundled_geo_catalog,
    resolve_and_cache_missing_assets,
)
from creatoros.cartoon_visuals import CARTOON_STAGE_HTML
from creatoros.models import CharacterSpec, SceneType, StoryboardBeat, VideoScript
from creatoros.story_cards import enrich_beat_dict_with_visual_cards, enrich_script_with_visual_cards


def test_bundled_geo_catalog_and_credits_exist(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    credits = (root / "assets" / "CREDITS.md").read_text(encoding="utf-8")
    assert "assets/geo/catalog.json" in credits
    assert "CC0" in credits
    assert "Three.js" in credits

    cat = load_bundled_geo_catalog()
    assert {"car", "server_rack", "thermometer", "oak_tree", "ruler"}.issubset(cat.keys())
    assert "document" in BUILTIN_STORY_OBJECTS

    # Poison cache with stale "document" entry; BUILTIN_STORY_OBJECTS must prevent cross-story leak
    store = AssetLibraryStore(tmp_path)
    store.save_object("document", [{"shape": "box", "label": "loan agreement", "color": "#fff"}], source="stale")

    payload = {
        "topic": "1932 Great Emu War",
        "beats": [
            {"beat_id": "b1", "story_objects": ["document", "server_rack"]},
        ],
    }
    res = resolve_and_cache_missing_assets(payload, type("Cfg", (), {"cache_dir": tmp_path})(), router=None)
    assert res["injected"] == 1
    labels = [p.get("label", "") for p in payload["beats"][0]["custom_props"]]
    assert "loan agreement" not in labels
    assert any(p.get("shape") == "screen" for p in payload["beats"][0]["custom_props"])


def test_phase_s2_auto_story_cards_and_zero_blank_held_props() -> None:
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "audit_videos", Path(__file__).resolve().parents[1] / "scripts" / "audit_videos.py"
    )
    assert spec and spec.loader
    av = importlib.util.module_from_spec(spec)
    sys.modules["audit_videos"] = av
    spec.loader.exec_module(av)

    sc = VideoScript(
        topic="1932 Great Emu War",
        title_candidates=["Great Emu War"],
        description="History short.",
        hook_summary="20,000 birds beat machine guns.",
        style_profile="history",
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narration="20,000 wild emus wiped out the wheat farms.",
                caption="20,000 emus wiped out farms",
                scene_type=SceneType.HOOK_CARD,
                prop="document",
                prop_text="",
                headline="RETREAT ORDER",
                cast=[CharacterSpec(name="General")],
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narration="Eleven lines of code froze half the servers.",
                caption="11 lines of code froze servers",
                scene_type=SceneType.STAT_CALLOUT,
                prop="blueprint",
                prop_text="",
                cast=[CharacterSpec(name="Engineer")],
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narration="Backyard trees grew crisp $100 bills every morning.",
                caption="$100 bills on backyard tree",
                scene_type=SceneType.OUTRO_LOOP,
                prop="book",
                prop_text="",
                cast=[CharacterSpec(name="Hero")],
            ),
        ],
    )
    enrich_script_with_visual_cards(sc, topic=sc.topic, story_mode="history")

    assert av._count_blank_held_props(sc) == 0
    assert sc.beats[0].prop_text == "RETREAT ORDER"
    assert sc.beats[1].prop_text
    assert sc.beats[2].prop_text

    assert sc.beats[0].custom_props[0].shape == "story_card"
    assert "[bird]" in sc.beats[0].custom_props[0].label
    assert "[code]" in sc.beats[1].custom_props[0].label
    assert "[money]" in sc.beats[2].custom_props[0].label

    # Existing custom_props are preserved untouched
    b_existing = {"narration": "Test", "prop": "none", "custom_props": [{"shape": "box", "color": "#fff"}]}
    enrich_beat_dict_with_visual_cards(b_existing, topic="Test")
    assert len(b_existing["custom_props"]) == 1


def test_phase_s2_webgl_textured_held_props_story_cards_and_entity_standee() -> None:
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                headless=True,
                args=["--use-gl=angle", "--use-angle=d3d11", "--enable-webgl", "--ignore-gpu-blocklist"],
            )
        except Exception:
            browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.set_content(CARTOON_STAGE_HTML, wait_until="load")

            for idx, (held_prop, card_lbl, so) in enumerate(
                [
                    ("document", "[bird] 20K EMUS", ["unknown_radar_beacon"]),
                    ("blueprint", "[code] 11 LINES", ["document"]),
                    ("book", "[money] $100 BILLS", ["briefcase"]),
                    ("newspaper", "[scale] 5 CM RULE", ["server_tower"]),
                ]
            ):
                beat = {
                    "beat_id": f"s2_{idx}",
                    "is_beat_zero": idx == 0,
                    "setting": "city_avenue",
                    "scene_palette": "warm_day",
                    "camera": "two_shot",
                    "action": "hold_card",
                    "mood": "shocked",
                    "prop": held_prop,
                    "prop_text": f"TEST {held_prop.upper()}",
                    "story_objects": so,
                    "custom_props": [
                        {
                            "shape": "story_card",
                            "color": "#16a34a",
                            "label": card_lbl,
                            "x": 1.4,
                            "y": 2.4,
                            "z": -1.5,
                            "motion": "bob",
                        }
                    ]
                    if idx % 2 == 0
                    else [],
                    "cast": [{"name": "Hero", "character_style": "pill_stickman", "outfit_color": "#2563eb"}],
                }
                b64 = page.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.4, 2.5, 0.5, 0.4); return window.captureFrameB64(); }})()")
                assert len(base64.b64decode(b64)) > 6000
        finally:
            browser.close()
    assert errors == [], f"JS errors during Phase S2 render: {errors}"
