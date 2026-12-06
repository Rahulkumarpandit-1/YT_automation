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


@respx.mock
def test_phase_s7_hook_candidates_validation_and_qa_retry(tmp_path) -> None:
    from creatoros.llm import regenerate_opening_hook_beat0, validate_opening_hook
    from creatoros.qa import check_first_line_hook

    # Deterministic hook validator rejects dates, Ek/A woman setups, long lines, passive scenes
    assert validate_opening_hook("In 1932 Australia fought giant emus.")[0] is False
    assert validate_opening_hook("Ek ladka subah uth kar office gaya.")[0] is False
    assert validate_opening_hook("A woman walked calmly into a bank.")[0] is False
    assert validate_opening_hook("One two three four five six seven eight nine ten eleven?")[0] is False
    assert validate_opening_hook("रात तीन बजे मेरी घड़ी बोली—कमरे में दो सांसें!", genre="horror", language="hinglish")[0] is True
    assert validate_opening_hook("Why did 20,000 birds defeat machine guns?", genre="true_story", language="en")[0] is True

    # Script generator keeps the highest-scoring valid candidate & attaches t=0 visual element
    scored_payload = {
        "topic": "3 AM Fridge",
        "title_candidates": ["3 AM Fridge Shock"],
        "description": "Horror short.",
        "hashtags": ["#horror"],
        "hook_summary": "Hook",
        "pinned_comment": "Aap kholte ya bhaagte?",
        "chosen_opener": "फ्रिज से 3 बजे किसी की सांस आई!",
        "hook_candidates": [
            {
                "opener": "Ek din raat ko fridge se awaaz aayi.",
                "visual_element": "fridge door",
                "curiosity": 9, "curiosity_reason": "x",
                "specificity": 9, "specificity_reason": "x",
                "clarity": 9, "clarity_reason": "x",
                "emotional_pull": 9, "emotional_pull_reason": "x",
            },
            {
                "opener": "फ्रिज से 3 बजे किसी की सांस आई!",
                "caption": "Fridge se 3 baje kisi ki saans aayi!",
                "visual_element": "glowing_fridge_lock",
                "rank": 1,
                "rank_reason": "Strongest 3 AM threat",
                "curiosity": 9, "curiosity_reason": "oddity",
                "specificity": 8, "specificity_reason": "3 AM time",
                "clarity": 9, "clarity_reason": "instant",
                "emotional_pull": 9, "emotional_pull_reason": "dread",
            },
            {
                "opener": "क्यों मेरे पुराने फ्रिज में ताला लगा है?",
                "caption": "Kyun mere fridge mein taala laga hai?",
                "visual_element": "padlock",
                "rank": 2,
                "rank_reason": "Clear question",
                "curiosity": 7, "curiosity_reason": "q",
                "specificity": 7, "specificity_reason": "lock",
                "clarity": 8, "clarity_reason": "clear",
                "emotional_pull": 7, "emotional_pull_reason": "tense",
            },
            {
                "opener": "सुबह तक फ्रिज का तापमान -40 हो गया!",
                "caption": "Temp -40 ho gaya!",
                "visual_element": "frost -40",
                "rank": 3,
                "rank_reason": "Frost detail",
                "curiosity": 6, "curiosity_reason": "cold",
                "specificity": 8, "specificity_reason": "-40",
                "clarity": 7, "clarity_reason": "ok",
                "emotional_pull": 6, "emotional_pull_reason": "mild",
            },
            {
                "opener": "A man opened a noisy door peacefully.",
                "caption": "A man",
                "visual_element": "door",
                "curiosity": 10, "curiosity_reason": "bad",
                "specificity": 10, "specificity_reason": "bad",
                "clarity": 10, "clarity_reason": "bad",
                "emotional_pull": 10, "emotional_pull_reason": "bad",
            },
        ],
        "beats": [
            {"beat_id": "beat_1", "narration": "A man opened the fridge calmly.", "camera": "dramatic_zoom", "action": "recoil", "mood": "shocked", "setting": "apartment_room"},
            {"beat_id": "beat_2", "narration": "तभी अंदर से ठंडी उंगली ने हाथ पकड़ा!", "camera": "close_up", "action": "panic", "mood": "wide_eyed", "setting": "apartment_room"},
            {"beat_id": "beat_3", "narration": "बर्फ के बीच आईने में दूसरी आँख थी—आप क्या करते?", "camera": "reaction_cut", "action": "sweat", "mood": "shocked", "setting": "apartment_room"},
        ],
    }

    asset_resp = {"objects": {"glowing_fridge_lock": [{"shape": "box", "color": "#f59e0b", "emissive": "#f59e0b"}]}}
    retry_hooks = {
        "hook_candidates": scored_payload["hook_candidates"],
    }
    respx.post(url__startswith="https://generativelanguage.googleapis.com/").mock(
        side_effect=[
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(scored_payload)}]}}]}),
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(scored_payload)}]}}]}),
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(asset_resp)}]}}]}),
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(retry_hooks)}]}}]}),
        ]
    )
    settings = Settings(GEMINI_API_KEY="fake-gemini", cache_dir=tmp_path)
    dossier = ResearchDossier(topic="3 AM Fridge", canonical_title="3 AM Fridge", summary="Horror", facts=[SourceFact(fact_id="p", source_name="S", source_url="", claim="Horror")])
    sc = generate_grounded_script(dossier, settings, story_mode="horror", visual_style="cartoon", language="hinglish")
    # Candidate #0 ("Ek din...") and #4 ("A man...") must be rejected despite high self-scores; Candidate #1 wins!
    assert len(sc.hook_candidates) == 5
    assert sc.hook_candidates[0].valid is False
    assert sc.chosen_opener == "फ्रिज से 3 बजे किसी की सांस आई!"
    assert sc.beats[0].narration == "फ्रिज से 3 बजे किसी की सांस आई!"
    assert "glowing_fridge_lock" in sc.beats[0].story_objects
    assert sc.beats[0].transition == "cut"

    # Bad first-line script fails check_first_line_hook & is fixed by 1x regenerate_opening_hook_beat0
    sc.beats[0].narration = "Ek din ek ladka kamre mein gaya."
    ok_bad, _ = check_first_line_hook(sc, genre="horror", language="hinglish")
    assert ok_bad is False
    repaired = regenerate_opening_hook_beat0(sc, settings, genre="horror", language="hinglish")
    assert check_first_line_hook(repaired, genre="horror", language="hinglish", settings=settings)[0] is True


@respx.mock
def test_s7_followup_tighten_premise_rank_script_and_factcheck(tmp_path) -> None:
    from creatoros.llm import _score_hook_candidates_list, _verify_hook_claims_against_sources, validate_opening_hook

    cfg = Settings(GEMINI_API_KEY="fake-gemini", cache_dir=tmp_path, hook_max_words_en=10, hook_max_words_hi=12)
    assert cfg.hook_word_limit("en") == 10
    assert cfg.hook_word_limit("hinglish") == 12
    assert cfg.hook_word_limit("hi") == 12

    # 1. Word limit difference (11 words passes Hindi/Hinglish <=12, fails English <=10)
    hi_11 = "आज सुबह हमारे शहर में इंसान पाँच सेंटीमीटर छोटा होकर उठा कैसे!"
    assert validate_opening_hook(hi_11, genre="alt_world", language="hinglish", topic="इस शहर में लोग हर सुबह 5 सेंटीमीटर छोटे होकर उठते हैं", settings=cfg)[0] is True
    en_11 = "One two three four five six seven eight nine ten eleven!"
    assert validate_opening_hook(en_11, genre="mystery", language="en", settings=cfg)[0] is False

    # 2. Standalone premise check rejects disconnected side-gags (drops "5 cm shrink" rule)
    prem = "इस शहर में लोग हर सुबह 5 सेंटीमीटर छोटे होकर उठते हैं"
    assert validate_opening_hook("मेरी शर्ट आज मुझे पैराशूट की तरह पहननी पड़ी!", genre="alt_world", language="hinglish", topic=prem, settings=cfg)[0] is False
    assert validate_opening_hook("इस शहर में लोग हर सुबह 5 सेमी घटते क्यों हैं?", genre="alt_world", language="hinglish", topic=prem, settings=cfg)[0] is True

    # 3. Studio script check rejects pure Roman Hinglish spoken narration in 'hinglish' mode
    ok_roman, reasons_roman = validate_opening_hook("Padosi har raat nakli paudhon ko paani kyun pilata hai?", genre="twist_story", language="hinglish", settings=cfg)
    assert ok_roman is False
    assert any("devanagari" in r.lower() for r in reasons_roman)

    # 4. Length-only reject gets tightened once by LLM and wins via forced ranking (no identical 9/10 ties)
    overlong_cand = {
        "opener": "इस शहर में हर सुबह उठते ही इंसान पांच सेंटीमीटर छोटा होकर उठता क्यों है!",
        "caption": "Is shehar mein har subah 5 cm kam kyun hota hai?",
        "visual_element": "tiny human beside shoe",
        "rank": 1,
        "rank_reason": "Keeps exact 5cm shrink premise",
    }
    short_cand = {
        "opener": "हर सुबह 5 सेमी घटने से शहर घबरा गया!",
        "caption": "Har subah 5 cm ghatne se shahar ghabra gaya!",
        "visual_element": "tiny house door",
        "rank": 1,
        "rank_reason": "Tied initial rank",
    }
    tighten_resp = {"tightened": [{"idx": 0, "opener": "इस शहर में लोग रोज़ सुबह 5 सेमी छोटे क्यों होते हैं?", "caption": "Har subah 5 cm chote kyun?"}]}
    rank_resp = {"ranked": [{"idx": 0, "rank": 1, "reason": "Clearer direct question & premise hook"}, {"idx": 1, "rank": 2, "reason": "Good urgency but less direct"}]}

    respx.post(url__startswith="https://generativelanguage.googleapis.com/").mock(
        side_effect=[
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(tighten_resp)}]}}]}),
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(rank_resp)}]}}]}),
            httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "supported": False,
                                                "issue": "Source never confirms half the internet failed",
                                                "verified_opener": "Eleven lines of deleted code crashed thousands of apps.",
                                                "verified_caption": "11 lines crashed thousands of apps",
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            ),
        ]
    )
    from creatoros.llm import LLMRouter

    router = LLMRouter(cfg)
    try:
        cands, best = _score_hook_candidates_list(
            [overlong_cand, short_cand],
            genre="alt_world",
            language="hinglish",
            topic=prem,
            router=router,
            settings=cfg,
        )
        assert best is not None
        assert best["opener"] == "इस शहर में लोग रोज़ सुबह 5 सेमी छोटे क्यों होते हैं?"
        assert {c["rank"] for c in cands if c["valid"]} == {1, 2}

        # 5. Factual verification rewrites unsupported overclaims in mystery / true_story
        verified = _verify_hook_claims_against_sources(
            router,
            chosen_hook={"opener": "Eleven lines of text paralyzed half the internet.", "caption": "Half internet", "rank": 1, "rank_reason": "Punchy"},
            topic="Left-pad npm incident",
            context="Fact f1: Deleting an 11-line npm package broke thousands of Node.js builds globally.",
            genre="mystery",
            language="en",
            word_limit=10,
            lang_block="",
            settings=cfg,
        )
        assert "half the internet" not in verified["opener"].lower()
        assert "thousands of apps" in verified["opener"].lower()
    finally:
        router.close()


