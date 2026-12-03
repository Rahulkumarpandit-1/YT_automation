"""Unit tests for LLM two-pass script generation and grounded template fallback."""

import json

import httpx
import respx

from creatoros.config import Settings
from creatoros.llm import (
    _extract_json_block,
    _sanitize_storyboard_payload,
    build_grounded_template_script,
    classify_story_mode,
    generate_grounded_script,
    suggest_original_topics,
)
from creatoros.models import MediaCandidate, ResearchDossier, SourceFact


def _sample_dossier() -> ResearchDossier:
    return ResearchDossier(
        topic="Tacoma Narrows Bridge",
        canonical_title="Tacoma Narrows Bridge (1940)",
        summary="Suspension bridge that collapsed in 42 mph winds.",
        facts=[
            SourceFact(
                fact_id="f1",
                source_name="Wikipedia",
                source_url="https://en.wikipedia.org/wiki/Tacoma_Narrows_Bridge_(1940)",
                claim="On November 7, 1940, the bridge collapsed in 42 mph winds due to aeroelastic flutter.",
            ),
            SourceFact(
                fact_id="f2",
                source_name="Wikipedia",
                source_url="https://en.wikipedia.org/wiki/Tacoma_Narrows_Bridge_(1940)",
                claim="Its solid plate girders caught the wind instead of letting air pass through.",
            ),
        ],
        media_candidates=[
            MediaCandidate(
                asset_id="commons_1",
                provider="wikimedia",
                media_type="image",
                url="https://example.com/bridge.jpg",
                title="Bridge",
                license_name="Public domain",
                local_path="/tmp/bridge.jpg",
            )
        ],
    )


def test_extract_json_block_handles_fences() -> None:
    parsed = _extract_json_block("Here is the JSON:\n```json\n{\"a\": 1}\n```")
    assert parsed == {"a": 1}


def test_grounded_fallback_script_respects_word_and_citation_bounds() -> None:
    script = build_grounded_template_script(_sample_dossier())
    assert script.llm_provider_used == "grounded_template"
    assert 40 <= script.total_words <= 140
    assert all(b.source_fact_ids for b in script.beats)


@respx.mock
def test_two_pass_llm_normalizes_invalid_ids() -> None:
    settings = Settings(GEMINI_API_KEY="fake-gemini")
    dossier = _sample_dossier()

    bad_draft = {
        "topic": dossier.canonical_title,
        "title_candidates": ["One Wind Gust Destroyed This Bridge"],
        "description": "Engineering breakdown.",
        "hashtags": ["#engineering"],
        "hook_summary": "Hook",
        "beats": [
            {
                "beat_id": "b1",
                "narration": "On November 7, 1940, a 42 mile per hour wind tore apart a steel bridge.",
                "scene_type": "hook_card",
                "headline": "42 MPH COLLAPSE",
                "media_asset_id": "nonexistent",
                "source_fact_ids": ["f999"],
                "sfx": "impact",
            },
            {
                "beat_id": "b2",
                "narration": "Solid plate girders trapped wind like a wing.",
                "scene_type": "archival_media",
                "media_asset_id": "commons_1",
                "source_fact_ids": ["f2"],
                "sfx": "whoosh",
            },
            {
                "beat_id": "b3",
                "narration": "That failure permanently changed bridge aerodynamics.",
                "scene_type": "outro_loop",
                "media_asset_id": "nonexistent",
                "source_fact_ids": ["f1"],
                "sfx": "impact",
            },
        ],
    }

    respx.post(url__startswith="https://generativelanguage.googleapis.com/").mock(
        side_effect=[
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(bad_draft)}]}}]}),
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(bad_draft)}]}}]}),
        ]
    )

    script = generate_grounded_script(
        dossier,
        settings,
        allow_template_fallback=False,
        visual_style="documentary",
    )
    assert script.llm_provider_used == "gemini"
    assert script.beats[0].media_asset_id == "commons_1"
    assert script.beats[0].source_fact_ids == ["f1"]
    assert script.beats[1].media_asset_id == "commons_1"
    assert script.beats[2].media_asset_id is None


@respx.mock
def test_story_modes_route_setting_safety_and_user_direction() -> None:
    assert classify_story_mode("Apollo 13", "auto") == "true_story"
    assert classify_story_mode("Intern deletes production", "auto") == "comedy_skit"
    assert classify_story_mode("3 AM whisper outside door", "auto") == "horror"
    assert classify_story_mode("Snowpiercer tail section", "auto") == "movie_series"
    assert classify_story_mode("What if silence paid $10k?", "auto") == "whatif"

    payload = {
        "topic": "Mansion Mystery",
        "beats": [
            {"beat_id": "b1", "narration": "A.", "setting": "library_corridor"},
            {"beat_id": "b2", "narration": "B.", "setting": "kitchen_island"},
            {"beat_id": "b3", "narration": "C.", "setting": "snowy_arctic_rails"},
        ],
    }
    _sanitize_storyboard_payload(payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    assert payload["beats"][0]["setting"] == "apartment_room"
    assert payload["beats"][1]["setting"] == "apartment_room"
    assert payload["beats"][2]["setting"] == "snowy_rails"

    # Offline fallback pools stay faithful to selected genre
    offline_cfg = Settings()
    comedy_pick = suggest_original_topics(offline_cfg, count=2, story_mode="comedy_skit")
    horror_pick = suggest_original_topics(offline_cfg, count=2, story_mode="horror")
    assert comedy_pick != horror_pick
    assert any("boss" in t.lower() or "developer" in t.lower() or "vendor" in t.lower() or "pizza" in t.lower() for t in comedy_pick)
    assert any("3:14" in t.lower() or "house-sitter" in t.lower() or "mannequin" in t.lower() or "plastic" in t.lower() for t in horror_pick)

    # Comedy prompt carries COMEDY_SKIT + USER STORY DIRECTION context cleanly
    captured_prompts: list[str] = []
    sample_out = {
        "topic": "Office Coffee",
        "title_candidates": ["Coffee Disaster"],
        "description": "Funny.",
        "hashtags": ["#comedy"],
        "hook_summary": "Hook",
        "beats": [
            {"beat_id": "b1", "narration": "The boss yelled at the broken espresso machine.", "scene_type": "hook_card", "setting": "office_desk"},
            {"beat_id": "b2", "narration": "Wait, I did not touch production, said Sam.", "scene_type": "timeline_card", "setting": "office_desk", "speak_mode": "dialogue"},
            {"beat_id": "b3", "narration": "Then the coffee machine emailed the board.", "scene_type": "outro_loop", "setting": "office_desk"},
        ],
    }

    def _capture(request: httpx.Request) -> httpx.Response:
        captured_prompts.append(request.content.decode("utf-8"))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(sample_out)}]}}]})

    respx.post(url__startswith="https://generativelanguage.googleapis.com/").mock(side_effect=_capture)
    dossier = ResearchDossier(
        topic="Office Coffee",
        canonical_title="Office Coffee",
        summary="Creative story direction: Make the intern blame the printer!",
        facts=[SourceFact(fact_id="premise", source_name="User Direction", source_url="", claim="USER STORY DIRECTION: Make the intern blame the printer!")],
    )
    settings = Settings(GEMINI_API_KEY="fake-gemini")
    script = generate_grounded_script(dossier, settings, story_mode="comedy_skit", visual_style="cartoon")
    assert script.llm_provider_used == "gemini"
    assert "COMEDY_SKIT" in captured_prompts[0]
    assert "Make the intern blame the printer!" in captured_prompts[0]
    assert "[COMEDY_SKIT]" in captured_prompts[1]


def test_creative_fallback_never_repeats_topic_and_attaches_story_objects() -> None:
    from creatoros.llm import _sanitize_storyboard_payload, build_grounded_template_script
    from creatoros.models import ResearchDossier, SourceFact

    dossier = ResearchDossier(
        topic="A strict boss installs an AI lie detector in the meeting room on April Fools Day",
        canonical_title="A strict boss installs an AI lie detector",
        summary="Creative story premise",
        facts=[
            SourceFact(
                fact_id="premise",
                source_name="Creative Story Premise",
                source_url="",
                claim="A strict boss installs an AI lie detector in the meeting room on April Fools Day",
            )
        ],
    )
    script = build_grounded_template_script(dossier)
    assert len(script.beats) >= 5
    narrations = [b.narration.strip() for b in script.beats]
    assert len(set(narrations)) == len(narrations)
    assert all(b.cast for b in script.beats)
    assert any(b.cues for b in script.beats)
    assert any("lie_detector" in b.story_objects for b in script.beats)

    payload = {
        "topic": "Memory Mints",
        "title_candidates": ["Memory Mints"],
        "description": "Sweet twist.",
        "hashtags": ["#story"],
        "hook_summary": "Hook",
        "beats": [
            {
                "beat_id": "b1",
                "narration": "He opened a glowing jar of sweet candy mints on the shelf.",
                "scene_type": "hook_card",
                "setting": "apartment_room",
            }
        ],
    }
    _sanitize_storyboard_payload(payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    assert "candy_jar" in payload["beats"][0]["story_objects"]
    assert payload["beats"][0]["prop"] == "candy"
    assert payload["beats"][0]["cues"]

    # Hindi fallback & Hindi topic suggestions produce fluent Devanagari Hindi (never English!)
    offline_cfg = Settings(GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="")
    hi_topics = suggest_original_topics(offline_cfg, count=2, story_mode="comedy_skit", language="hi")
    assert all(any("\u0900" <= ch <= "\u097f" for ch in t) for t in hi_topics)
    hi_dossier = ResearchDossier(
        topic=hi_topics[0],
        canonical_title=hi_topics[0],
        summary="Hindi premise",
        facts=[SourceFact(fact_id="premise", source_name="Original Story", source_url="", claim=hi_topics[0])],
    )
    hi_script = build_grounded_template_script(hi_dossier, language="hi")
    assert len(hi_script.beats) >= 5
    assert all(any("\u0900" <= ch <= "\u097f" for ch in b.narration) for b in hi_script.beats)
    assert hi_script.beats[0].narration != hi_script.beats[1].narration

    # Procedural world_spec, custom_props shapes, body_build, costume & top_down/paint_wall actions sanitize cleanly
    proc_payload = {
        "topic": "Pink Prison Cell",
        "title_candidates": ["Pink Cell Experiment"],
        "description": "True experiment.",
        "hook_summary": "Hook",
        "beats": [
            {
                "beat_id": "b1",
                "narration": "Guards painted the entire brick cell bright bubblegum pink.",
                "scene_type": "hook_card",
                "camera": "top_down",
                "action": "paint_wall",
                "prop": "paint_roller",
                "world_spec": {
                    "room_type": "hallway_catwalk",
                    "wall_color": "#38bdf8",
                    "wall_pattern": "brick",
                    "floor_color": "#475569",
                    "floor_pattern": "concrete",
                    "window_bars": True,
                    "sign_text": "POD C",
                    "inner_door_color": "#ec4899",
                },
                "custom_props": [
                    {"shape": "paint_roller_wall", "color": "#ec4899", "motion": "paint_stroke"},
                    {"shape": "liquid_pour", "color": "#dc2626", "label": "RED PAINT", "motion": "pour"},
                    {"shape": "swatch_card", "color": "#f472b6", "label": "P-618"},
                ],
                "cast": [
                    {"name": "Guard", "hat": "cap", "shirt_style": "uniform", "body_build": "heavy"},
                ],
            }
        ],
    }
    _sanitize_storyboard_payload(proc_payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    b0 = proc_payload["beats"][0]
    assert b0["camera"] == "top_down"
    assert b0["action"] == "paint_wall"
    assert b0["world_spec"]["sign_text"] == "POD C"
    assert b0["world_spec"]["window_bars"] is True
    assert [cp["shape"] for cp in b0["custom_props"]] == ["paint_roller_wall", "liquid_pour", "swatch_card"]
    assert b0["cast"][0]["body_build"] == "heavy"
    assert b0["cast"][0]["shirt_style"] == "uniform"
    assert b0["cast"][0]["hat"] == "cap"
