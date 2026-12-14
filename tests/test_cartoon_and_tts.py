"""Tests for 30fps Cartoon Puppet Animation Engine, Expressive Gemini TTS, and continuous alignment."""

import base64
from pathlib import Path

import httpx
import numpy as np
import respx
import soundfile as sf

from creatoros.aligner import AudioAligner, resolve_beat_cues
from creatoros.cartoon_visuals import CARTOON_STAGE_HTML, compute_frame_rms
from creatoros.config import Settings
from creatoros.llm import _sanitize_storyboard_payload
from creatoros.models import (
    ActionCue,
    CharacterSpec,
    SFXType,
    SceneType,
    StoryboardBeat,
    VideoScript,
    WordTimestamp,
)
from creatoros.sfx import ensure_sfx_pack
from creatoros.tts import ExpressiveVoiceEngine, resolve_story_voice


def test_caper_music_and_cartoon_sfx_pack(tmp_path: Path) -> None:
    paths = ensure_sfx_pack(tmp_path / "sfx")
    assert paths[SFXType.BOING].exists()
    assert paths[SFXType.DING].exists()
    assert paths[SFXType.CASH].exists()
    assert (tmp_path / "sfx" / "ambient_pad.wav").stat().st_size > 100_000


def test_compute_frame_rms_and_continuous_alignment(tmp_path: Path) -> None:
    sr = 24000
    t = np.linspace(0, 2.0, sr * 2, endpoint=False)
    wave = np.concatenate([0.5 * np.sin(2 * np.pi * 220 * t[:sr]), np.zeros(sr, dtype=np.float32)]).astype(np.float32)
    wav = tmp_path / "narration.wav"
    sf.write(str(wav), wave, sr, subtype="PCM_16")

    rms = compute_frame_rms(wav, fps=30, total_duration=2.0)
    assert len(rms) == 60
    assert max(rms[:25]) > 0.7
    assert max(rms[35:]) < 0.01

    beats = [
        StoryboardBeat(beat_id="b1", narration="A man sold the Eiffel Tower.", scene_type=SceneType.HOOK_CARD),
        StoryboardBeat(beat_id="b2", narration="Then he sold it again.", scene_type=SceneType.OUTRO_LOOP),
    ]
    aligned = AudioAligner().align_continuous_narration(beats, wav, use_whisper=False)
    assert len(aligned) == 2
    assert aligned[0].start_sec == 0.0
    assert aligned[-1].end_sec == 2.0
    assert len(aligned[0].words) + len(aligned[1].words) == 11


@respx.mock
def test_expressive_gemini_tts_writes_wav(tmp_path: Path) -> None:
    pcm = (np.sin(2 * np.pi * 440 * np.linspace(0, 0.5, 12000)) * 16000).astype(np.int16).tobytes()
    b64 = base64.b64encode(pcm).decode("ascii")
    respx.post(url__startswith="https://generativelanguage.googleapis.com/").mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000", "data": b64}}]
                        }
                    }
                ]
            },
        )
    )
    settings = Settings(GEMINI_API_KEY="fake-key")
    script = VideoScript(
        topic="Test",
        title_candidates=["Title"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="One.", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="b2", narration="Two.", scene_type=SceneType.STAT_CALLOUT),
            StoryboardBeat(beat_id="b3", narration="Three.", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    wav, provider = ExpressiveVoiceEngine(settings).synthesize_continuous(script, tmp_path / "audio")
    assert provider.startswith("gemini-tts:")
    assert wav.exists() and wav.stat().st_size > 1000


def test_cartoon_canvas_renders_cleanly_without_js_errors(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    beat_payload = {
        "beat_id": "b1",
        "scene_type": "hook_card",
        "headline": "SOLD THE EIFFEL TOWER",
        "subtext": "Paris, 1925",
        "stat_value": "",
        "stat_label": "",
        "setting": "paris_street",
        "camera": "two_shot",
        "mood": "scheming",
        "action": "point",
        "prop": "eiffel_mini",
        "active_speaker": 0,
        "cast": [
            CharacterSpec(name="Lustig", hat="top_hat", outfit_color="#1e293b", shirt_style="suit").model_dump(),
            CharacterSpec(name="Dealer", hat="bowler", outfit_color="#b45309", shirt_style="vest").model_dump(),
        ],
    }
    import json

    cutaway_payload = dict(beat_payload)
    cutaway_payload.update(
        {
            "setting": "outback_plains",
            "shot_type": "cutaway_newspaper",
            "prop_text": "20,000 BIRDS INVADE",
            "scene_palette": "sunset_gold",
        }
    )

    out_png = tmp_path / "frame.png"
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        pg.evaluate(f"window.renderFrame({json.dumps(beat_payload)}, 0.3, 3.0, 0.85, 0.3)")
        pg.screenshot(path=str(out_png))
        b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(cutaway_payload)}, 0.25, 2.5, 0.4, 1.2); return window.captureFrameB64(); }})()")
        b.close()
    assert errors == []
    assert out_png.stat().st_size > 20_000
    assert len(base64.b64decode(b64)) > 10_000


def test_suggest_original_topics_excludes_previous(monkeypatch) -> None:
    from creatoros.llm import suggest_original_topics

    settings = Settings(GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="")
    picks = suggest_original_topics(settings, exclude_topics={"Emu War", "Timothy Dexter"}, count=3, story_mode="true_story")
    assert len(picks) == 3
    assert "Emu War" not in picks
    assert "Timothy Dexter" not in picks

    whatif_picks = suggest_original_topics(settings, exclude_topics=set(), count=2, story_mode="whatif")
    assert len(whatif_picks) == 2


def test_word_gated_lip_sync_zeros_between_words(tmp_path: Path) -> None:
    from creatoros.models import AlignedBeat, WordTimestamp

    sr = 24000
    t = np.linspace(0, 2.0, sr * 2, endpoint=False)
    # Continuous tone across whole 2.0s; word only covers [0.0..0.5], gap in [0.6..2.0]
    wave = (0.4 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    wav = tmp_path / "tone.wav"
    sf.write(str(wav), wave, sr, subtype="PCM_16")
    beats = [
        AlignedBeat(
            beat_id="b1",
            start_sec=0.0,
            end_sec=2.0,
            duration_sec=2.0,
            audio_path=str(wav),
            words=[WordTimestamp(word="Hello", start=0.0, end=0.5)],
        )
    ]
    rms = compute_frame_rms(wav, fps=30, total_duration=2.0, aligned_beats=beats)
    assert max(rms[:15]) > 0.4
    assert max(rms[25:]) == 0.0


def test_hindi_alignment_preserves_devanagari_and_selects_nirmala_font(tmp_path: Path, monkeypatch) -> None:
    from creatoros.aligner import write_kinetic_ass_subtitles

    sr = 24000
    wav = tmp_path / "hi.wav"
    sf.write(str(wav), np.zeros(sr * 4, dtype=np.float32), sr, subtype="PCM_16")

    class _W:
        def __init__(self, word: str, start: float, end: float) -> None:
            self.word = word
            self.start = start
            self.end = end

    class _Seg:
        words = [_W("गरिब्", 0.2, 1.5), _W("बकवास", 1.6, 3.7)]

    aligner = AudioAligner()
    monkeypatch.setattr(aligner, "_transcribe_16k", lambda *a, **kw: [_Seg()])
    beats = [
        StoryboardBeat(beat_id="b1", narration="अरे सुनो भाई!", scene_type=SceneType.HOOK_CARD, requires_citation=False),
        StoryboardBeat(beat_id="b2", narration="सबके घर पैसे का पेड़।", scene_type=SceneType.OUTRO_LOOP, requires_citation=False),
    ]
    aligned = aligner.align_continuous_narration(beats, wav, use_whisper=True, language="hi")
    all_text = " ".join(w.word for b in aligned for w in b.words)
    assert "अरे" in all_text
    assert "पेड़।" in all_text

    ass_out = write_kinetic_ass_subtitles(aligned, tmp_path / "hi.ass", words_per_chunk=2)
    ass_text = ass_out.read_text(encoding="utf-8")
    assert "Style: Default,Noto Sans Devanagari,88," in ass_text
    assert ",60,60,500,1" in ass_text
    assert r"\t(0,80,\fscx118\fscy118)" in ass_text


def test_continuous_alignment_rejects_sparse_whisper_output(tmp_path: Path, monkeypatch) -> None:
    sr = 24000
    wav = tmp_path / "narration.wav"
    sf.write(str(wav), np.zeros(sr * 10, dtype=np.float32), sr, subtype="PCM_16")

    class _W:
        def __init__(self, word: str, start: float, end: float) -> None:
            self.word = word
            self.start = start
            self.end = end

    class _Seg:
        words = [_W("Only", 0.0, 0.3), _W("two", 0.3, 9.8)]

    aligner = AudioAligner()
    monkeypatch.setattr(aligner, "_transcribe_16k", lambda *a, **kw: [_Seg()])
    beats = [
        StoryboardBeat(beat_id="b1", narration="One two three four five six.", scene_type=SceneType.HOOK_CARD),
        StoryboardBeat(beat_id="b2", narration="Seven eight nine ten eleven twelve.", scene_type=SceneType.OUTRO_LOOP),
    ]
    aligned = aligner.align_continuous_narration(beats, wav, use_whisper=True)
    # Sparse 2/12 output with a 9.5s single word gap must fall back cleanly to all 12 words
    assert len(aligned[0].words) + len(aligned[1].words) == 12
    assert 3.0 < aligned[0].duration_sec < 7.0


def test_custom_script_zero_token_director_preserves_exact_words() -> None:
    from creatoros.llm import build_custom_script_storyboard

    raw = "\n".join(
        [
            "रात के दो बजे मेरे पड़ोसी ने फिर से प्लास्टिक के पौधों को पानी दिया।",
            "मुझे लगा वो पागल हो गया है, इसलिए मैंने छत से वीडियो बनाया।",
            "पर जब मैंने ज़ूम किया, तो गमले में मिट्टी नहीं, किसी के जूते छिपे थे।",
            "तभी उसने ऊपर देखा और मुस्कुरा कर बोला — अगली बारी तुम्हारी।",
        ]
    )
    script = build_custom_script_storyboard(
        raw,
        "2 AM Neighbour",
        Settings(GEMINI_API_KEY=""),
        language="hi",
        preserve_exact_words=True,
        use_llm_director=False,
    )
    assert script.llm_provider_used == "custom_script_local"
    assert len(script.beats) == 4
    assert [b.narration for b in script.beats] == raw.splitlines()
    assert len({(b.setting, b.camera) for b in script.beats}) >= 3
    assert any(b.bg_crowd > 0 for b in script.beats)


def test_new_worlds_npcs_camera_angles_and_transitions_render_cleanly(tmp_path: Path) -> None:
    import json
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    scenarios = [
        {
            "setting": "apartment_room",
            "staging": "spy_balcony",
            "story_objects": ["balcony_railing", "potted_plant", "watering_can", "zoom_reticle_hud"],
            "camera": "establishing_crane",
            "transition": "iris_pop",
            "bg_crowd": 0,
            "action": "film",
            "prop": "phone",
        },
        {
            "setting": "apartment_room",
            "staging": "bed_danger",
            "story_objects": ["drip_pipe", "bed_frame", "acid_bottle"],
            "camera": "dutch_tilt",
            "transition": "whip_left",
            "bg_crowd": 0,
            "action": "recoil",
            "prop": "none",
        },
        {
            "setting": "village_square",
            "staging": "money_harvest",
            "story_objects": ["money_tree"],
            "camera": "orbit_pan",
            "transition": "zoom_punch",
            "bg_crowd": 4,
            "action": "walk",
            "prop": "cash_stack",
        },
        {
            "setting": "office_desk",
            "staging": "desk_work",
            "story_objects": ["coding_desk"],
            "camera": "over_shoulder",
            "transition": "fade_black",
            "bg_crowd": 2,
            "action": "type",
            "prop": "coffee",
        },
        {
            "setting": "train_car",
            "weather": "snow",
            "speak_mode": "narrator",
            "custom_props": [
                {"shape": "cylinder", "color": "#38bdf8", "x": 0.0, "y": 1.4, "z": -1.2, "sx": 1.2, "sy": 1.8, "sz": 1.2, "motion": "spin"},
                {"shape": "vehicle", "color": "#475569", "x": 0.0, "y": 0.4, "z": -3.0, "sx": 0.9, "sy": 0.9, "sz": 0.9, "motion": "glide"},
            ],
            "camera": "tracking_shot",
            "transition": "whip_right",
            "bg_crowd": 3,
            "action": "shiver",
            "prop": "none",
        },
        {
            "setting": "snowy_rails",
            "weather": "snow",
            "speak_mode": "dialogue",
            "camera": "establishing_crane",
            "transition": "iris_pop",
            "bg_crowd": 0,
            "action": "run",
            "prop": "megaphone",
        },
        {
            "setting": "train_car",
            "arch_theme": "luxury_gold",
            "split_view": {
                "left_setting": "train_car",
                "left_theme": "gritty_slum",
                "left_label": "THE TAIL",
                "right_setting": "train_car",
                "right_theme": "luxury_gold",
                "right_label": "LUXURY",
            },
            "weather": "none",
            "speak_mode": "narrator",
            "camera": "two_shot",
            "transition": "whip_left",
            "bg_crowd": 2,
            "action": "shiver",
            "prop": "none",
        },
        {
            "setting": "city_avenue",
            "staging": "desk_work",
            "story_objects": ["camera", "laptop", "desk_lamp", "street_lamp", "street_bench", "mirror"],
            "camera": "close_up",
            "transition": "zoom_punch",
            "bg_crowd": 1,
            "action": "film",
            "prop": "camera",
            "mood": "shocked",
            "speak_mode": "narrator",
        },
        {
            "setting": "apartment_room",
            "staging": "desk_work",
            "story_objects": ["laptop", "desk_lamp"],
            "camera": "over_shoulder",
            "transition": "cut",
            "bg_crowd": 0,
            "action": "type",
            "prop": "laptop",
            "mood": "worried",
            "speak_mode": "dialogue",
        },
    ]
    cast = [
        CharacterSpec(name="Hero", hat="none", hair_style="short", skin_tone="tan", outfit_color="#2563eb", shirt_style="hoodie", accessory="glasses").model_dump(),
        CharacterSpec(name="Rival", hat="none", hair_style="bun", skin_tone="warm", outfit_color="#dc2626", shirt_style="casual", accessory="none").model_dump(),
    ]
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, sc in enumerate(scenarios):
            payload = {
                "beat_id": f"s_{idx}",
                "scene_type": "timeline_card",
                "headline": "",
                "subtext": "",
                "stat_value": "",
                "stat_label": "",
                "shot_type": "character_scene",
                "prop_text": "",
                "scene_palette": "sunset_gold" if idx % 2 == 0 else "noir_night",
                "mood": "shocked" if idx == 2 else "smug",
                "action": "walk" if idx == 0 else "point",
                "active_speaker": idx % 2,
                "cast": cast,
                **sc,
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(payload)}, 0.12, 3.0, 0.72, 1.5); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 15_000
        b.close()
    assert errors == []


def test_resolve_story_voice_adapts_to_story_mood() -> None:
    comedy_script = VideoScript(
        topic="What if awkward silence became money?",
        title_candidates=["Silence Is Bitcoin"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(
                beat_id="b1",
                narration="Introverts accidentally crashed Wall Street with one awkward silence.",
                scene_type=SceneType.HOOK_CARD,
            ),
            StoryboardBeat(
                beat_id="b2",
                narration="Nobody spoke a word and Bitcoin dropped to zero.",
                scene_type=SceneType.TIMELINE_CARD,
            ),
            StoryboardBeat(
                beat_id="b3",
                narration="Even talk show hosts sat quietly staring at the floor.",
                scene_type=SceneType.OUTRO_LOOP,
            ),
        ],
    )
    what_if_voice = resolve_story_voice(comedy_script, story_mode="what_if", requested_voice="auto", language="en")
    assert what_if_voice["profile"] == "lively_story"
    assert what_if_voice["gemini_voice"] == "Puck"
    assert what_if_voice["edge_voice"] == "en-US-RogerNeural"
    assert what_if_voice["kokoro_voice"] == "am_puck"

    horror_script = VideoScript(
        topic="What happened outside my window at 3 AM?",
        title_candidates=["3 AM Shadow"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(
                beat_id="b1",
                narration="At 3:14 AM a pale ghost stood outside the haunted corridor whispering.",
                scene_type=SceneType.HOOK_CARD,
            ),
            StoryboardBeat(
                beat_id="b2",
                narration="I froze near the window while footsteps scraped below.",
                scene_type=SceneType.TIMELINE_CARD,
            ),
            StoryboardBeat(
                beat_id="b3",
                narration="When I turned around the shadow was inside my room.",
                scene_type=SceneType.OUTRO_LOOP,
            ),
        ],
    )
    horror_voice = resolve_story_voice(horror_script, story_mode="horror", requested_voice="auto", language="en")
    assert horror_voice["profile"] == "horror"
    assert horror_voice["gemini_voice"] == "Fenrir"
    assert horror_voice["edge_voice"] == "en-US-ChristopherNeural"
    assert horror_voice["kokoro_voice"] == "am_fenrir"
    assert horror_voice["edge_pitch"] == "-12Hz"

    manual_voice = resolve_story_voice(horror_script, story_mode="horror", requested_voice="Puck", language="en")
    assert manual_voice["gemini_voice"] == "Puck"
    assert manual_voice["edge_voice"] == "en-US-RogerNeural"
    assert manual_voice["profile"] == "horror"

    always_on_fable = resolve_story_voice(comedy_script, requested_voice="Fable", language="en")
    assert always_on_fable["gemini_voice"] == "kokoro:bm_fable"
    always_on_roger = resolve_story_voice(comedy_script, requested_voice="Roger", language="en")
    assert always_on_roger["gemini_voice"] == "edge:en-US-RogerNeural"


def test_word_anchored_cues_resolve_and_render_cleanly() -> None:
    import json
    from playwright.sync_api import sync_playwright

    beat = StoryboardBeat(
        beat_id="cue_b1",
        narration="The red king raised his unstoppable spear, then the teal king flashed his shield.",
        scene_type=SceneType.TIMELINE_CARD,
        setting="medieval_bridge",
        cues=[
            ActionCue(trigger_phrase="unstoppable spear", actor=0, action="raise_weapon", prop="spear", mood="smug", sfx=SFXType.RISER),
            ActionCue(trigger_phrase="flashed", actor=1, action="block", prop="shield", prop_fx="sparkle", camera="impact_shake", sfx=SFXType.IMPACT),
        ],
    )
    words = [
        WordTimestamp(word=w, start=round(i * 0.32, 2), end=round((i + 1) * 0.32, 2))
        for i, w in enumerate(beat.narration.split())
    ]
    resolved = resolve_beat_cues(beat, words, beat_start=0.0, beat_dur=4.8)
    assert len(resolved) == 2
    assert resolved[0].action == "raise_weapon"
    assert resolved[0].t_offset_sec == round(5 * 0.32, 2)
    assert resolved[1].prop_fx == "sparkle"
    assert resolved[1].sfx == SFXType.IMPACT
    assert resolved[1].t_offset_sec == round(11 * 0.32, 2)

    raw_payload = {
        "topic": "Spear vs Shield",
        "beats": [
            {
                "beat_id": "b1",
                "narration": beat.narration,
                "setting": "medieval bridge battlefield",
                "camera": "crane pullback",
                "action": "throw spear",
                "cues": [
                    {"trigger_phrase": "flashed", "actor": 1, "action": "shield block", "prop": "shield", "prop_fx": "sparkle", "sfx": "ding"}
                ],
            }
        ],
    }
    _sanitize_storyboard_payload(raw_payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    b0 = raw_payload["beats"][0]
    assert b0["setting"] == "medieval_bridge"
    assert b0["camera"] == "crane_pullback"
    assert b0["action"] == "thrust"
    assert b0["cues"][0]["action"] == "block"
    assert b0["cues"][0]["prop_fx"] == "sparkle"

    cast = [
        CharacterSpec(name="RedKing", hat="crown", skin_tone="cartoon_white", outfit_color="#dc2626", shirt_style="suit", accessory="mustache").model_dump(),
        CharacterSpec(name="TealKing", hat="crown", skin_tone="cartoon_white", outfit_color="#0f766e", shirt_style="casual", accessory="beard").model_dump(),
    ]
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for setting, cam, t_sec, shot in [
            ("medieval_bridge", "crane_pullback", 3.6, "character_scene"),
            ("blacksmith_shop", "two_shot", 1.2, "character_scene"),
            ("royal_tent", "desk_closeup", 0.9, "cutaway_blueprint"),
        ]:
            payload = {
                "beat_id": setting,
                "scene_type": "timeline_card",
                "headline": "PIERCES ANYTHING",
                "subtext": "Spear & Shield",
                "stat_value": "",
                "stat_label": "",
                "setting": setting,
                "shot_type": shot,
                "prop_text": "PIERCES: ANYTHING",
                "scene_palette": "noir_night" if setting == "blacksmith_shop" else "warm_day",
                "camera": cam,
                "mood": "sweating" if setting == "medieval_bridge" else "wide_eyed",
                "action": "raise_weapon",
                "prop": "spear",
                "active_speaker": 0,
                "cast": cast,
                "cues": [c.model_dump(mode="json") for c in resolved] + [
                    {"t_offset_sec": 0.4, "actor": 0, "action": "lean_in", "mood": "wide_eyed", "camera": "", "prop": "candle", "prop_fx": "nest", "sfx": "none", "speak_mode": ""},
                ],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(payload)}, {t_sec}, 4.8, 0.4, {t_sec}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 15_000
        b.close()
    assert errors == []


def test_cartoon_stage_disposes_ephemeral_webgl_geometries() -> None:
    import json
    from playwright.sync_api import sync_playwright

    cast = [
        CharacterSpec(name="Hero", hat="none", skin_tone="warm", outfit_color="#2563eb", shirt_style="hoodie").model_dump(),
        CharacterSpec(name="Partner", hat="bowler", skin_tone="fair", outfit_color="#475569", shirt_style="suit").model_dump(),
    ]
    payload = {
        "beat_id": "dispose_check",
        "scene_type": "timeline_card",
        "headline": "",
        "subtext": "",
        "stat_value": "",
        "stat_label": "",
        "setting": "city_avenue",
        "shot_type": "character_scene",
        "scene_palette": "tension_red",
        "camera": "two_shot",
        "mood": "smug",
        "action": "walk",
        "prop": "money",
        "bg_crowd": 3,
        "active_speaker": 0,
        "cast": cast,
        "story_objects": ["mirror", "clock"],
        "custom_props": [{"shape": "box", "color": "#f59e0b", "motion": "bob"}],
        "cues": [],
    }
    bj = json.dumps(payload)
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        counts = []
        for idx in range(12):
            t = idx / 30.0 + 0.35
            h = pg.evaluate(
                f"(() => {{ window.renderFrame({bj}, {t:.3f}, 3.0, 0.5, {t:.3f}); return window.getStageHealth(); }})()"
            )
            assert h["lost"] is False
            counts.append(int(h["geometries"]))
        b.close()
    assert abs(counts[-1] - counts[2]) <= 4
    assert counts[-1] < 250


@respx.mock
def test_gemini_tts_retries_transient_429_instead_of_dropping_to_edge(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("creatoros.tts.time.sleep", lambda _s: None)
    pcm = (np.sin(2 * np.pi * 440 * np.linspace(0, 0.4, 9600)) * 16000).astype(np.int16).tobytes()
    b64 = base64.b64encode(pcm).decode("ascii")
    route = respx.post(url__startswith="https://generativelanguage.googleapis.com/").mock(
        side_effect=[
            httpx.Response(429, json={"error": "rate_limited"}),
            httpx.Response(503, json={"error": "busy"}),
            httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000", "data": b64}}]
                            }
                        }
                    ]
                },
            ),
        ]
    )
    settings = Settings(GEMINI_API_KEY="fake-key")
    script = VideoScript(
        topic="What if luck was a battery",
        title_candidates=["Battery"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="She screamed at my luck meter.", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="b2", narration="It dropped to zero.", scene_type=SceneType.STAT_CALLOUT),
            StoryboardBeat(beat_id="b3", narration="Should have taken the stairs.", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    spec = resolve_story_voice(script, story_mode="auto", requested_voice="auto", language="en")
    assert spec["gemini_voice"] == "Puck"
    wav, provider = ExpressiveVoiceEngine(settings).synthesize_continuous(
        script, tmp_path / "audio", story_mode="auto", voice="auto", language="en"
    )
    assert route.call_count == 3
    assert provider == "gemini-tts:Puck(lively_story)"
    assert wav.exists()


@respx.mock
def test_voice_preview_synthesizes_and_caches_wav_and_api_serves_audio(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from creatoros.web import create_app

    pcm = (np.sin(2 * np.pi * 440 * np.linspace(0, 0.3, 7200)) * 16000).astype(np.int16).tobytes()
    b64 = base64.b64encode(pcm).decode("ascii")
    route = respx.post(url__startswith="https://generativelanguage.googleapis.com/").mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000", "data": b64}}]
                        }
                    }
                ]
            },
        )
    )
    settings = Settings(
        GEMINI_API_KEY="fake-key",
        db_path=tmp_path / "c.db",
        cache_dir=tmp_path / ".cache",
        output_dir=tmp_path / "out",
    )
    client = TestClient(create_app(settings))
    r1 = client.get("/api/voices/preview?voice=Fenrir&language=en&story_mode=horror")
    assert r1.status_code == 200
    assert r1.headers["content-type"] == "audio/wav"
    assert r1.headers["x-voice-engine"] == "gemini-tts:Fenrir(horror)"
    assert len(r1.content) > 4000

    # Second request for same voice/mode hits disk cache cleanly without calling Gemini again
    r2 = client.get("/api/voices/preview?voice=Fenrir&language=en&story_mode=horror")
    assert r2.status_code == 200
    assert r2.content == r1.content
    assert route.call_count == 1


def test_custom_story_objects_candy_lie_detector_coffee_fridge_pizza_render(tmp_path: Path) -> None:
    import json
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    beat = {
        "setting": "office_desk",
        "scene_palette": "warm_day",
        "story_objects": ["candy_jar", "lie_detector", "coffee_machine"],
        "prop": "candy",
        "action": "point",
        "camera": "two_shot",
        "cast": [
            {"name": "Boss", "hat": "none", "hair_style": "short", "skin_tone": "warm", "outfit_color": "#1e293b", "shirt_style": "suit", "accessory": "glasses"},
            {"name": "Sam", "hat": "none", "hair_style": "parted", "skin_tone": "tan", "outfit_color": "#2563eb", "shirt_style": "casual", "accessory": "none"},
        ],
    }
    beat2 = {
        "setting": "apartment_room",
        "scene_palette": "warm_day",
        "story_objects": ["fridge", "pizza"],
        "prop": "pizza",
        "action": "celebrate",
        "camera": "wide_shot",
        "cast": [
            {"name": "Alex", "hat": "none", "hair_style": "spiky", "skin_tone": "warm", "outfit_color": "#16a34a", "shirt_style": "hoodie", "accessory": "none"},
        ],
    }
    out_png = tmp_path / "story_props.png"
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        pg.evaluate(f"window.renderFrame({json.dumps(beat)}, 0.4, 3.0, 0.7, 0.4)")
        pg.screenshot(path=str(out_png))
        b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat2)}, 0.5, 3.0, 0.6, 1.5); return window.captureFrameB64(); }})()")
        b.close()
    assert errors == []
    assert out_png.stat().st_size > 15_000
    assert len(base64.b64decode(b64)) > 15_000


def test_dynamic_voice_direction_reflects_moods_and_dialogue() -> None:
    from creatoros.tts import build_dynamic_voice_direction

    sc = VideoScript(
        topic="Secret Vault",
        title_candidates=["Secret Vault"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="Wait!", scene_type=SceneType.HOOK_CARD, mood="shocked", action="recoil"),
            StoryboardBeat(beat_id="b2", narration="Quiet...", scene_type=SceneType.TIMELINE_CARD, mood="scheming", action="whisper", speak_mode="dialogue"),
            StoryboardBeat(beat_id="b3", narration="Oops!", scene_type=SceneType.OUTRO_LOOP, mood="embarrassed", action="facepalm"),
        ],
    )
    cue = build_dynamic_voice_direction(sc, "Base cue.")
    assert "surprise" in cue.lower()
    assert "lower tone" in cue.lower()
    assert "character quotes" in cue.lower()


def test_hindi_voice_resolution_never_routes_to_english_kokoro() -> None:
    from creatoros.tts import resolve_story_voice

    hi_sc = VideoScript(
        topic="जादुई टॉफ़ी",
        title_candidates=["जादुई टॉफ़ी"],
        description="Hindi",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="अरे सुनो—क्या हो अगर कैंडी पुरानी यादें लौटा दे!", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="b2", narration="मीरा ने जार खोला और चौंक गई।", scene_type=SceneType.TIMELINE_CARD),
            StoryboardBeat(beat_id="b3", narration="आखिर में राज़ खुल गया।", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    for req_v in ("Puck", "KPuck", "Fable", "Ava", "Fenrir"):
        sp = resolve_story_voice(hi_sc, requested_voice=req_v, language="hi")
        assert str(sp["edge_voice"]).startswith("hi-IN-")
        assert not str(sp["gemini_voice"]).startswith("kokoro:")
        if req_v == "Ava":
            assert sp["edge_voice"] == "hi-IN-SwaraNeural"


def test_procedural_world_spec_costumes_actions_and_hero_props_render(tmp_path: Path) -> None:
    import json
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    paint_cell = {
        "setting": "courtroom",
        "scene_palette": "noir_night",
        "camera": "two_shot",
        "action": "paint_wall",
        "prop": "paint_roller",
        "world_spec": {
            "room_type": "hallway_catwalk",
            "wall_color": "#38bdf8",
            "wall_pattern": "brick",
            "floor_color": "#475569",
            "floor_pattern": "concrete",
            "window_bars": True,
            "light_shaft": True,
            "ceiling_fixture": "fluorescent",
            "sign_text": "POD C",
            "inner_door_color": "#ec4899",
        },
        "custom_props": [
            {"shape": "paint_roller_wall", "color": "#ec4899", "x": -1.4, "y": 0.2, "z": -3.2, "motion": "paint_stroke"},
            {"shape": "floor_crack", "color": "#64748b", "x": 0.4, "y": 0.05, "z": 0.2},
            {"shape": "stopwatch_dial", "color": "#ef4444", "x": 1.6, "y": 1.6, "z": 0.1, "motion": "tick"},
            {"shape": "swatch_card", "color": "#f472b6", "label": "P-618", "x": -1.2, "y": 1.8, "z": 0.4},
        ],
        "cast": [
            {"name": "Guard", "hat": "cap", "hair_style": "short", "skin_tone": "fair", "outfit_color": "#1e3a8a", "shirt_style": "uniform", "accessory": "mustache", "body_build": "average"},
            {"name": "Inmate", "hat": "none", "hair_style": "bald", "skin_tone": "warm", "outfit_color": "#e2e8f0", "shirt_style": "tank_top", "accessory": "none", "body_build": "heavy"},
        ],
    }
    paint_mix = {
        "setting": "workshop_lab",
        "scene_palette": "warm_day",
        "camera": "top_down",
        "action": "pour",
        "prop": "paint_can",
        "world_spec": {
            "room_type": "shop_counter",
            "wall_color": "#cbd5e1",
            "wall_pattern": "brick",
            "floor_color": "#64748b",
            "floor_pattern": "tile",
            "sign_text": "PAINT SHOP",
        },
        "custom_props": [
            {"shape": "shelf_rack", "color": "#78350f", "x": -1.5, "y": 2.1, "z": -3.5},
            {"shape": "liquid_pour", "color": "#dc2626", "label": "RED PAINT", "x": 0.0, "y": 1.4, "z": -0.2, "motion": "pour"},
        ],
        "cast": [
            {"name": "Scientist", "hat": "none", "hair_style": "parted", "skin_tone": "fair", "outfit_color": "#f8fafc", "shirt_style": "suit", "accessory": "none", "body_build": "slim"},
        ],
    }
    out_png = tmp_path / "proc_cell.png"
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        pg.evaluate(f"window.renderFrame({json.dumps(paint_cell)}, 0.5, 3.0, 0.4, 0.5)")
        pg.screenshot(path=str(out_png))
        b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(paint_mix)}, 0.6, 3.0, 0.5, 1.8); return window.captureFrameB64(); }})()")
        b.close()
    assert errors == []
    assert out_png.stat().st_size > 20_000
    assert len(base64.b64decode(b64)) > 20_000


def test_expressive_hindi_voice_prosody_mapping_and_per_beat_stitch(monkeypatch, tmp_path: Path) -> None:
    import numpy as np
    import soundfile as sf
    from creatoros.tts import ExpressiveVoiceEngine, _beat_edge_prosody, resolve_story_voice

    hi_script = VideoScript(
        topic="जादुई कॉफ़ी मशीन",
        title_candidates=["कॉफ़ी मशीन का राज़"],
        description="Hindi test",
        hook_summary="एक कॉफ़ी मशीन ने पूरा ऑफिस हिला दिया।",
        beats=[
            StoryboardBeat(
                beat_id="s1",
                narration="भाई सुनो! ऑफिस की कॉफ़ी मशीन आज बोल पड़ी!",
                scene_type=SceneType.HOOK_CARD,
                mood="excited",
                action="panic",
            ),
            StoryboardBeat(
                beat_id="s2",
                narration="धीरे सुनो... डेटाबेस उसी ने उड़ाया था।",
                scene_type=SceneType.STAT_CALLOUT,
                mood="worried",
                action="whisper",
            ),
            StoryboardBeat(
                beat_id="s3",
                narration="मैं बेगुनाह हूँ, चाय तो बॉस ने गिराई थी!",
                scene_type=SceneType.OUTRO_LOOP,
                mood="smug",
                speak_mode="dialogue",
                active_speaker=1,
            ),
        ],
    )

    swara_spec = resolve_story_voice(hi_script, requested_voice="Swara", language="hi")
    madhur_spec = resolve_story_voice(hi_script, requested_voice="Madhur", language="hi")
    andrew_spec = resolve_story_voice(hi_script, requested_voice="Andrew", language="hinglish")
    hinglish_spec = resolve_story_voice(hi_script, requested_voice="Ava", language="hinglish")
    assert swara_spec["edge_voice"] == "hi-IN-SwaraNeural"
    assert madhur_spec["edge_voice"] == "hi-IN-MadhurNeural"
    assert andrew_spec["edge_voice"] == "en-US-AndrewMultilingualNeural"
    assert hinglish_spec["edge_voice"] != "en-IN-NeerjaExpressiveNeural"

    r0, p0, pause0 = _beat_edge_prosody(hi_script.beats[0], 0, 3, "+8%", "+4Hz")
    r1, p1, pause1 = _beat_edge_prosody(hi_script.beats[1], 1, 3, "+8%", "+4Hz")
    r2, p2, _ = _beat_edge_prosody(hi_script.beats[2], 2, 3, "+8%", "+4Hz")
    assert int(r0.rstrip("%")) > int(r1.rstrip("%"))
    assert int(p0.rstrip("Hz")) > int(p1.rstrip("Hz"))
    assert pause1 >= pause0
    assert r2 != r1 or p2 != p1

    engine = ExpressiveVoiceEngine(Settings(GEMINI_API_KEY=""))
    captured: dict[str, object] = {}

    def _fake_per_beat(self, script_arg, work_dir, *, edge_voice, base_rate, base_pitch, language="hi"):
        captured["edge_voice"] = edge_voice
        captured["beat_count"] = len(script_arg.beats)
        captured["base_rate"] = base_rate
        captured["base_pitch"] = base_pitch
        return np.zeros(4800, dtype=np.float32), 24000, edge_voice

    monkeypatch.setattr(ExpressiveVoiceEngine, "_call_edge_story_per_beat", _fake_per_beat)
    wav_path, used_eng = engine.synthesize_continuous(
        hi_script,
        tmp_path / "audio",
        language="hi",
        voice="Swara",
    )
    assert wav_path.exists()
    data, sr = sf.read(str(wav_path))
    assert sr == 24000 and len(data) > 4800
    assert captured["edge_voice"] == "hi-IN-SwaraNeural"
    assert captured["beat_count"] == 3
    assert used_eng.startswith("edge-tts:hi-IN-SwaraNeural")


def test_narrator_vs_character_voice_switching_and_upgraded_3d_stage(tmp_path: Path) -> None:
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.models import CharacterSpec
    from creatoros.tts import _beat_edge_voice, _split_narrator_and_quotes

    female_ch = CharacterSpec(name="Priya", hair_style="bun", outfit_color="#ec4899")
    male_ch = CharacterSpec(name="Boss", hair_style="short", outfit_color="#1e293b")
    narr_beat = StoryboardBeat(
        beat_id="s1",
        narration='He leaned across the desk and whispered, "Hide the golden jar now!"',
        scene_type=SceneType.HOOK_CARD,
        speak_mode="narrator",
        active_speaker=0,
        cast=[female_ch, male_ch],
    )
    diag_fem = StoryboardBeat(
        beat_id="s2",
        narration='"Wait—that jar belongs in the vault!"',
        scene_type=SceneType.STAT_CALLOUT,
        speak_mode="dialogue",
        active_speaker=0,
        cast=[female_ch, male_ch],
    )
    diag_male = StoryboardBeat(
        beat_id="s3",
        narration='"Too late, I already ate the glowing mint."',
        scene_type=SceneType.OUTRO_LOOP,
        speak_mode="dialogue",
        active_speaker=1,
        cast=[female_ch, male_ch],
    )

    assert _beat_edge_voice(narr_beat, "hi-IN-MadhurNeural", language="hi") == "hi-IN-MadhurNeural"
    assert _beat_edge_voice(diag_fem, "hi-IN-MadhurNeural", language="hi") == "hi-IN-SwaraNeural"
    assert _beat_edge_voice(diag_male, "hi-IN-MadhurNeural", language="hi") == "en-IN-PrabhatNeural"
    diag_hi_male = StoryboardBeat(
        beat_id="s3_hi",
        narration="'ये तो जादू है!'",
        scene_type=SceneType.OUTRO_LOOP,
        speak_mode="dialogue",
        active_speaker=1,
        cast=[female_ch, male_ch],
    )
    assert _beat_edge_voice(diag_hi_male, "hi-IN-MadhurNeural", language="hi") == "hi-IN-MadhurNeural"
    assert _beat_edge_voice(diag_fem, "en-US-GuyNeural", language="en") == "en-US-JennyNeural"
    male_char_voice = _beat_edge_voice(diag_male, "en-US-GuyNeural", language="en")
    assert male_char_voice == "en-US-SteffanNeural"
    assert male_char_voice != "en-US-GuyNeural"

    segs = _split_narrator_and_quotes(narr_beat.narration, "narrator")
    assert segs == [(False, "He leaned across the desk and whispered"), (True, "Hide the golden jar now!")]

    errors: list[str] = []
    scenes = [
        {
            "setting": "apartment_room",
            "scene_palette": "sunset_gold",
            "camera": "establishing_crane",
            "action": "point",
            "mood": "smug",
            "prop": "candy",
            "speak_mode": "dialogue",
            "active_speaker": 0,
            "world_spec": {
                "room_type": "enclosed_room",
                "wall_color": "#475569",
                "wall_pattern": "brick",
                "floor_color": "#78350f",
                "floor_pattern": "wood",
                "sign_text": "CANDY VAULT",
            },
            "custom_props": [
                {"shape": "vehicle", "color": "#ef4444", "x": 1.6, "y": 0.0, "z": -1.5},
                {"shape": "tree", "color": "#16a34a", "x": -2.0, "y": 0.0, "z": -2.5},
            ],
            "cast": [female_ch.model_dump(), male_ch.model_dump()],
        },
        {
            "setting": "city_avenue",
            "scene_palette": "noir_night",
            "camera": "orbit_pan",
            "action": "hold_card",
            "mood": "excited",
            "prop": "coffee",
            "speak_mode": "narrator",
            "world_spec": {"room_type": "outdoor_street", "wall_color": "#334155", "floor_color": "#475569"},
            "cast": [female_ch.model_dump(), male_ch.model_dump()],
        },
        {
            "setting": "office_desk",
            "scene_palette": "warm_day",
            "camera": "tracking_shot",
            "action": "type",
            "mood": "worried",
            "prop": "laptop",
            "speak_mode": "dialogue",
            "active_speaker": 1,
            "cast": [female_ch.model_dump(), male_ch.model_dump()],
        },
        {
            "setting": "vault_bank",
            "scene_palette": "royal_interior",
            "camera": "crane_pullback",
            "action": "celebrate",
            "mood": "shocked",
            "prop": "money_bag",
            "cues": [{"t_offset_sec": 0.2, "prop_fx": "shake"}],
            "cast": [male_ch.model_dump()],
        },
    ]

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, sc in enumerate(scenes):
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(sc)}, 0.55, 2.5, 0.78, {1.2 + idx}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 15_000
        b.close()
    assert errors == []


def test_character_actions_stay_grounded_to_narration_instead_of_random_dancing() -> None:
    from creatoros.llm import _sanitize_storyboard_payload

    payload = {
        "topic": "Secret Candy Shop",
        "description": "Test",
        "hook_summary": "Test",
        "title_candidates": ["Secret Candy Shop"],
        "beats": [
            {
                "beat_id": "b1",
                "narration": "He opened the glowing mint jar inside his small apartment room.",
                "setting": "apartment_room",
                "action": "celebrate",
                "speak_mode": "narrator",
            },
            {
                "beat_id": "b2",
                "narration": "She sat quietly at her desk reading a recipe book.",
                "setting": "apartment_room",
                "action": "shiver",
                "speak_mode": "narrator",
            },
            {
                "beat_id": "b3",
                "narration": "Suddenly he froze and stared at the hidden note.",
                "setting": "apartment_room",
                "action": "panic",
                "speak_mode": "narrator",
            },
        ],
    }
    _sanitize_storyboard_payload(
        payload,
        valid_facts=set(),
        valid_media=[],
        visual_style="cartoon",
        is_creative=True,
    )
    b1, b2, b3 = payload["beats"]
    assert b1["action"] == "hold_card"
    assert b1["bg_crowd"] == 0
    assert all(c["action"] != "celebrate" for c in b1["cues"])
    assert b2["action"] == "talk"
    assert b3["action"] == "recoil"


def test_story_matched_props_preserve_dance_and_strip_anachronistic_candy_coffee() -> None:
    from creatoros.llm import _sanitize_storyboard_payload

    payload = {
        "topic": "Dancing Plague of 1518",
        "description": "Historical story",
        "hook_summary": "Hook",
        "title_candidates": ["Dancing Plague 1518"],
        "beats": [
            {
                "beat_id": "b1",
                "narration": "A woman danced nonstop in the cobblestone village square.",
                "setting": "village_square",
                "action": "dance",
                "prop": "candy",
                "story_objects": ["candy_jar", "fountain", "coffee_machine"],
                "speak_mode": "narrator",
            },
            {
                "beat_id": "b2",
                "narration": "By midnight four hundred people danced near the plaza stage.",
                "setting": "village_square",
                "action": "boogie",
                "prop": "coffee",
                "story_objects": ["stage", "coffee_cup"],
                "speak_mode": "narrator",
            },
        ],
    }
    _sanitize_storyboard_payload(
        payload,
        valid_facts=set(),
        valid_media=[],
        visual_style="cartoon",
        is_creative=False,
    )
    b1, b2 = payload["beats"]
    assert b1["action"] == "dance"
    assert b1["prop"] == "none"
    assert b1["story_objects"] == ["fountain"]
    assert b2["action"] == "dance"
    assert b2["prop"] == "none"
    assert b2["story_objects"] == ["stage"]


def test_upgraded_worlds_dance_action_and_new_story_objects_render_cleanly() -> None:
    import json
    from playwright.sync_api import sync_playwright

    errors: list[str] = []
    cast = [
        CharacterSpec(
            name="Dancer",
            hat="beret",
            hair_style="curly",
            skin_tone="warm",
            outfit_color="#e11d48",
            shirt_style="vest",
            accessory="none",
        ).model_dump(),
        CharacterSpec(
            name="Mayor",
            hat="top_hat",
            hair_style="short",
            skin_tone="tan",
            outfit_color="#1d4ed8",
            shirt_style="suit",
            accessory="mustache",
        ).model_dump(),
    ]
    scenes = [
        {
            "beat_id": "v1",
            "narration": "People danced uncontrollably in the cobblestone square!",
            "setting": "village_square",
            "scene_palette": "sunset_gold",
            "camera": "two_shot",
            "action": "dance",
            "mood": "excited",
            "prop": "none",
            "bg_crowd": 4,
            "story_objects": ["fountain", "stage"],
            "cast": cast,
        },
        {
            "beat_id": "v2",
            "narration": "The live lottery winner alert flashed on TV and the doorbell cam!",
            "setting": "apartment_room",
            "scene_palette": "noir_night",
            "camera": "close_up",
            "action": "recoil",
            "mood": "shocked",
            "prop": "phone",
            "bg_crowd": 0,
            "story_objects": ["television", "doorbell_camera", "lottery_ticket"],
            "cast": cast,
        },
        {
            "beat_id": "v3",
            "narration": "On the projector screen, every express delivery bag vanished!",
            "setting": "office_desk",
            "scene_palette": "warm_day",
            "camera": "over_shoulder",
            "action": "point",
            "mood": "worried",
            "prop": "document",
            "bg_crowd": 1,
            "story_objects": ["projector", "delivery_bag", "smartphone"],
            "cast": cast,
        },
        {
            "beat_id": "v4",
            "narration": "Twenty thousand emus invaded the wheat farms!",
            "caption": "20,000 emus invaded farms in Western Australia!",
            "setting": "outback_plains",
            "shot_type": "cutaway_tag",
            "prop_text": "20,000 EMUS",
            "scene_palette": "sunset_gold",
            "camera": "two_shot",
            "action": "recoil",
            "mood": "shocked",
            "bg_crowd": 2,
            "story_objects": ["emu", "wheat_crop", "army_truck"],
            "cast": [],
        },
    ]

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, sc in enumerate(scenes):
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(sc)}, 0.45, 3.0, 0.72, {1.0 + idx * 0.7}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 15_000
        b.close()
    assert errors == []


def test_sanitizer_upgrades_poster_cutaways_and_fixes_farm_setting() -> None:
    payload = {
        "topic": "Emu War",
        "description": "True story",
        "hook_summary": "Hook",
        "title_candidates": ["Emu War"],
        "beats": [
            {
                "beat_id": "beat_1",
                "narration": "Australia declared war on giant birds!",
                "caption": "Australia lost to emus!",
                "setting": "outback_plains",
                "shot_type": "character_scene",
                "cast": [{"name": "Commander", "outfit_color": "#1e293b"}],
            },
            {
                "beat_id": "beat_2",
                "narration": "20,000 emus invaded wheat farms in Australia!",
                "caption": "20,000 emus invaded farms!",
                "setting": "workshop_lab",
                "shot_type": "cutaway_tag",
                "prop_text": "20,000 EMUS",
                "cast": [],
                "story_objects": [],
            },
        ],
    }
    _sanitize_storyboard_payload(
        payload,
        valid_facts=set(),
        valid_media=[],
        visual_style="cartoon",
        is_creative=False,
    )
    b2 = payload["beats"][1]
    assert b2["shot_type"] == "character_scene"
    assert b2["setting"] == "outback_plains"
    assert "emu" in b2["story_objects"]
    assert "wheat_crop" in b2["story_objects"]
    assert len(b2["cast"]) == 1


def test_popular_hindi_voices_preserve_deep_pitch_and_studio_bass_mastering(tmp_path: Path) -> None:
    from creatoros.tts import _beat_edge_prosody, _master_voice_wav

    base_script = VideoScript(
        topic="Office Mystery",
        title_candidates=["Office Mystery"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="बॉस का मग लाल जल उठा!", scene_type=SceneType.HOOK_CARD, mood="shocked"),
            StoryboardBeat(beat_id="b2", narration="सब सन्न रह गए...", scene_type=SceneType.TIMELINE_CARD, mood="worried"),
            StoryboardBeat(beat_id="b3", narration="यही सच था!", scene_type=SceneType.OUTRO_LOOP, mood="smug"),
        ],
    )

    kabir = resolve_story_voice(base_script, requested_voice="Kabir", language="hinglish")
    assert kabir["edge_voice"] == "hi-IN-MadhurNeural"
    assert kabir["edge_pitch"] == "-14Hz"
    assert float(kabir["bass_db"]) >= 7.0

    brian = resolve_story_voice(base_script, requested_voice="Brian", language="hinglish")
    assert brian["edge_voice"] == "en-US-BrianMultilingualNeural"
    assert brian["edge_pitch"] == "-8Hz"

    neerja = resolve_story_voice(base_script, requested_voice="Neerja", language="hi")
    assert neerja["edge_voice"] == "en-IN-NeerjaExpressiveNeural"

    # Deep baritone beat prosody keeps rich low pitch instead of shifting thin/squeaky
    _, p_hook, _ = _beat_edge_prosody(base_script.beats[0], 0, 3, "+5%", "-14Hz")
    _, p_whisper, pause_ell = _beat_edge_prosody(base_script.beats[1], 1, 3, "+5%", "-14Hz")
    assert int(p_hook.replace("Hz", "")) <= 2
    assert int(p_whisper.replace("Hz", "")) == -20
    assert pause_ell >= 0.15

    # Real FFmpeg vocal bass & warmth mastering produces valid boosted mono 24kHz WAV
    sr = 24000
    t = np.linspace(0, 1.0, sr, endpoint=False)
    tone = (0.15 * np.sin(2 * np.pi * 125 * t) + 0.10 * np.sin(2 * np.pi * 320 * t)).astype(np.float32)
    wav_p = tmp_path / "voice.wav"
    sf.write(str(wav_p), tone, sr, subtype="PCM_16")
    ffmpeg_bin = Settings().resolve_ffmpeg()
    _master_voice_wav(wav_p, ffmpeg_bin, bass_db=7.5)
    out_samples, out_sr = sf.read(str(wav_p), dtype="float32")
    assert out_sr == 24000
    assert float(np.sqrt(np.mean(out_samples ** 2))) > 0.10


def test_alt_world_genre_traits_sanitize_and_render_3d_cleanly() -> None:
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.llm import classify_story_mode
    from creatoros.models import StoryMode

    assert StoryMode.ALT_WORLD.value == "alt_world"
    assert classify_story_mode("In this world tiny humans have electric powers", "auto") == "alt_world"
    assert classify_story_mode("In this town money rainfall happens every Friday", "auto") == "alt_world"

    payload = {
        "topic": "In this world tiny humans rent sneaker boxes next to superpower giants",
        "title_candidates": ["Tiny Humans vs Giant Shoes"],
        "description": "Alt world story",
        "beats": [
            {
                "beat_id": "aw1",
                "narration": "A five centimeter renter climbed a sneaker lace while an electric guardian hovered overhead!",
                "scene_type": "hook_card",
                "setting": "city_avenue",
                "shot_type": "character_scene",
                "camera": "two_shot",
                "action": "walk",
                "mood": "shocked",
                "cast": [
                    {
                        "name": "Milo",
                        "outfit_color": "#2563eb",
                        "scale": 0.35,
                        "power_aura": "",
                        "float_y": 0.0,
                        "badge_text": "5 CM",
                    },
                    {
                        "name": "Volt",
                        "outfit_color": "#0ea5e9",
                        "scale": 1.35,
                        "power_aura": "electric",
                        "float_y": 0.75,
                        "badge_text": "VOLT 99",
                    },
                    {
                        "name": "Shielder",
                        "outfit_color": "#10b981",
                        "scale": 5.0,  # clamped to 2.2
                        "power_aura": "shield",
                        "float_y": -1.0,  # clamped to 0.0
                        "badge_text": "AEGIS",
                    },
                ],
            }
        ],
    }
    _sanitize_storyboard_payload(payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    b0 = payload["beats"][0]
    assert b0["cast"][0]["scale"] == 0.35
    assert b0["cast"][0]["badge_text"] == "5 CM"
    assert b0["cast"][1]["power_aura"] == "electric"
    assert b0["cast"][1]["float_y"] == 0.75
    assert b0["cast"][2]["scale"] == 2.2
    assert b0["cast"][2]["float_y"] == 0.0
    assert b0["cast"][2]["power_aura"] == "shield"

    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        b64 = pg.evaluate(
            f"(() => {{ window.renderFrame({json.dumps(b0)}, 0.55, 3.0, 0.75, 1.4); return window.captureFrameB64(); }})()"
        )
        assert len(base64.b64decode(b64)) > 15_000
        b.close()
    assert errors == []


def test_sanitizer_strips_name_badges_and_ungrounded_auras_and_viral_ass_subtitles(tmp_path: Path) -> None:
    from creatoros.aligner import write_kinetic_ass_subtitles
    from creatoros.models import AlignedBeat, AspectRatio, WordTimestamp

    payload = {
        "topic": "Boss fired Rahul in office comedy",
        "title_candidates": ["Boss Ne Kaha Kal Se Mat Aana"],
        "description": "Office comedy",
        "beats": [
            {
                "beat_id": "b1",
                "narration": "Kal se office mat aana!",
                "scene_type": "hook_card",
                "setting": "office_desk",
                "shot_type": "character_scene",
                "cast": [
                    {"name": "Rahul", "badge_text": "Rahul", "power_aura": "electric"},
                    {"name": "Boss", "badge_text": "Boss", "power_aura": "fire"},
                ],
            }
        ],
    }
    _sanitize_storyboard_payload(payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    c0, c1 = payload["beats"][0]["cast"]
    assert c0["badge_text"] == ""
    assert c1["badge_text"] == ""
    assert c0["power_aura"] == ""
    assert c1["power_aura"] == ""

    # Viral Shorts ASS subtitles default to <= 2 words per chunk with bold outline
    aligned = [
        AlignedBeat(
            beat_id="b1",
            start_sec=0.0,
            end_sec=2.0,
            duration_sec=2.0,
            audio_path="x.wav",
            words=[
                WordTimestamp(word="Is", start=0.0, end=0.4),
                WordTimestamp(word="shehar", start=0.4, end=0.8),
                WordTimestamp(word="mein", start=0.8, end=1.2),
                WordTimestamp(word="log", start=1.2, end=1.6),
            ],
        )
    ]
    ass_file = write_kinetic_ass_subtitles(aligned, tmp_path / "viral.ass", aspect_ratio=AspectRatio.SHORTS)
    txt = ass_file.read_text(encoding="utf-8")
    assert "Style: Default,Montserrat,96," in txt
    assert "Dialogue: 0," in txt
    assert ",10,4,2,60,60,500,1" in txt
    assert r"\fscx75\fscy75\t(0,80,\fscx118\fscy118)" in txt
    # Each dialogue line contains at most 2 words ("Is shehar", "mein log")
    dialogue_lines = [ln for ln in txt.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogue_lines) == 4
    assert "mein" not in dialogue_lines[0]


def test_structured_custom_script_and_persistent_asset_library_render(tmp_path: Path) -> None:
    import json
    from fastapi.testclient import TestClient
    from playwright.sync_api import sync_playwright
    from creatoros.asset_library import AssetLibraryStore
    from creatoros.llm import build_custom_script_storyboard
    from creatoros.web import create_app

    sun_script = """# YOU'RE NEVER SEEING THE SUN LIVE
### Scene 1 — The hook (0–4 sec)
**Voiceover:**
"Here's something weird... You're never actually seeing the Sun as it is RIGHT NOW."
**Animation:**
- Start with a completely black screen.
- Camera zooms out to reveal a person looking at the bright Sun.
**On-screen text:** YOU'RE SEEING THE PAST.

### Scene 2 — The reveal (4–10 sec)
**Voiceover:**
"Because sunlight takes about 8 minutes and 20 seconds to reach your eyes."
**Animation:**
- Reveal the massive Sun and tiny Earth.
- A glowing particle of light travels from the Sun towards Earth.
- Add a moving timer: 08:20.
**On-screen text:** 150 MILLION KM.

### Scene 3 — Make it bigger (10–18 sec)
**Voiceover:**
"Even the Moon is about 1.3 seconds behind. And distant stars? Their light can take YEARS to reach us."
**Animation:**
- Moon appears beside Earth and stars form a galaxy with glowing trails.
**On-screen text:** 1.3 SECONDS → YEARS.
"""
    cfg = Settings(db_path=tmp_path / "lib.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    script = build_custom_script_storyboard(
        sun_script,
        "YOU'RE NEVER SEEING THE SUN LIVE",
        cfg,
        use_llm_director=False,
    )
    assert len(script.beats) == 3
    assert script.beats[0].narration.startswith("Here's something weird")
    assert "YOU'RE SEEING THE PAST" in script.beats[0].headline
    assert script.beats[1].setting == "space_cosmos"
    assert "sun" in script.beats[1].story_objects
    assert "earth" in script.beats[1].story_objects
    assert len(script.beats[1].custom_props) >= 2

    # Assets are persisted to procedural_assets.json for reuse in any future video
    store = AssetLibraryStore(cfg.cache_dir)
    saved = store.list_all()
    assert "sun" in saved["objects"]
    assert "earth" in saved["objects"]
    assert "moon" in saved["objects"]

    # Web API exposes & deletes saved procedural assets cleanly
    client = TestClient(create_app(cfg))
    lib_res = client.get("/api/assets/library")
    assert lib_res.status_code == 200
    assert "sun" in lib_res.json()["objects"]

    # New procedural shapes/motions (ring, star_cluster, travel_x, orbit, flicker_fade, trail) render cleanly in 3D
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        b64 = pg.evaluate(
            f"(() => {{ window.renderFrame({json.dumps(script.beats[1].model_dump())}, 0.45, 3.0, 0.72, 1.5); return window.captureFrameB64(); }})()"
        )
        assert len(base64.b64decode(b64)) > 12_000
        b.close()
    assert errors == []


def test_phase2_determinism_on_twos_springs_and_phoneme_lip_sync() -> None:
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.aligner import build_lip_sync_and_stress_track, classify_word_viseme, extract_stressed_word_times
    from creatoros.models import AlignedBeat, WordTimestamp

    # 1. 7-shape phoneme viseme mapping & stressed-word extraction (>= 0.5s spacing)
    assert classify_word_viseme("boom", 0.0) == 6  # pressed MBP
    assert classify_word_viseme("flash", 0.0) == 5  # FV bite
    assert classify_word_viseme("moon", 0.5) == 3  # OO round
    words = [
        WordTimestamp(word="BOOM!", start=0.0, end=0.3),
        WordTimestamp(word="100", start=0.25, end=0.5),  # too close (<0.5s) -> skipped
        WordTimestamp(word="MILLION!", start=0.9, end=1.3),
    ]
    st = extract_stressed_word_times(words, min_spacing=0.5)
    assert st == [0.0, 0.9]
    aligned = [AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=1.5, duration_sec=1.5, audio_path="x.wav", words=words)]
    env, vis, s_age = build_lip_sync_and_stress_track(aligned, [0.8] * 45, fps=30)
    assert len(env) == 45 and len(vis) == 45 and len(s_age) == 45
    assert s_age[0] == 0.0
    assert any(v in (5, 6, 3) for v in vis)

    # 2. Pure determinism: identical inputs produce byte-for-byte identical JPEG frames,
    # and on-twos mode renders smirk/laughing moods + viseme shapes cleanly without JS errors.
    beat_sc = {
        "beat_id": "det_b1",
        "setting": "office_desk",
        "shot_type": "character_scene",
        "camera": "close_up",
        "mood": "smirk",
        "action": "thrust",
        "animate_on_twos": True,
        "cast": [{"name": "Hero", "hat": "cap", "outfit_color": "#2563eb"}],
    }
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        b64_a = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat_sc)}, 0.40, 2.5, 0.70, 1.40, {{viseme: 5, stressAge: 0.12}}); return window.captureFrameB64(); }})()")
        b64_b = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat_sc)}, 0.40, 2.5, 0.70, 1.40, {{viseme: 5, stressAge: 0.12}}); return window.captureFrameB64(); }})()")
        assert b64_a == b64_b
        assert len(base64.b64decode(b64_a)) > 12_000
        b.close()
    assert errors == []


def test_phase3_camera_cue_cadence_and_effects_render() -> None:
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.aligner import resolve_beat_cues
    from creatoros.models import StoryboardBeat, WordTimestamp

    # Beat > 2.2s with zero explicit cues gets automatic alternating camera cues <= 2.0s apart
    long_beat = StoryboardBeat(
        beat_id="p3_b1",
        narration="Suddenly the vault door swung open and cash flew across the room",
        camera="two_shot",
        scene_type=SceneType.STAT_CALLOUT,
        stat_value="₹500",
        cues=[],
    )
    words = [
        WordTimestamp(word=w, start=round(i * 0.42, 2), end=round((i + 1) * 0.42, 2))
        for i, w in enumerate(long_beat.narration.split())
    ]
    resolved = resolve_beat_cues(long_beat, words, beat_start=0.0, beat_dur=5.0)
    cam_cues = [c for c in resolved if c.camera]
    assert len(cam_cues) >= 2
    times = [0.0] + [c.t_offset_sec for c in cam_cues] + [5.0]
    assert all((times[k + 1] - times[k]) <= 2.05 for k in range(len(times) - 1))
    cams = [long_beat.camera] + [c.camera for c in cam_cues]
    assert all(cams[k] != cams[k + 1] for k in range(len(cams) - 1))

    # Render stat_callout counter + speed_lines + whip_left cleanly in Playwright
    sc = {
        "beat_id": "p3_b1",
        "setting": "vault_bank",
        "shot_type": "character_scene",
        "scene_type": "stat_callout",
        "stat_value": "₹500",
        "camera": "dramatic_zoom",
        "transition": "whip_left",
        "cast": [{"name": "Hero", "outfit_color": "#2563eb"}],
        "cues": [c.model_dump(mode="json") for c in resolved],
    }
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(sc)}, 0.40, 5.0, 0.50, 0.40); return window.captureFrameB64(); }})()")
        assert len(base64.b64decode(b64)) > 12_000
        b.close()
    assert errors == []


def test_scenic_sunrays_nebula_and_asset_library_presets(tmp_path: Path) -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.asset_library import AssetLibraryStore, resolve_and_cache_missing_assets
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    store = AssetLibraryStore(tmp_path)
    parts_14 = [{"shape": "sun_disc", "color": "#facc15", "x": i * 0.2, "y": 2.0, "z": -3.0} for i in range(14)]
    store.save_object("custom_14_part_sun", parts_14, source="test")
    loaded = store.get_object("custom_14_part_sun")
    assert loaded is not None and len(loaded) == 14

    payload = {
        "topic": "Sunrays and Cosmos Nebula",
        "beats": [
            {"beat_id": "sc_1", "story_objects": ["golden_sunrays", "cosmic_nebula", "crystal_water"]},
        ],
    }
    res = resolve_and_cache_missing_assets(payload, type("Cfg", (), {"cache_dir": tmp_path})(), router=None)
    assert res["synthesized"] == 3
    shapes = {p["shape"] for p in payload["beats"][0]["custom_props"]}
    assert {"sun_disc", "light_beam", "glow_halo", "nebula_cloud", "water_ripples"}.issubset(shapes)

    sc = {
        "beat_id": "sc_1",
        "setting": "space_cosmos",
        "scene_palette": "sunset_gold",
        "weather": "clear",
        "shot_type": "character_scene",
        "camera": "dramatic_zoom",
        "transition": "cut",
        "cast": [{"name": "Hero", "outfit_color": "#2563eb", "float_y": 0.4}],
        "custom_props": payload["beats"][0]["custom_props"],
    }
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(sc)}, 0.50, 3.0, 0.40, 0.50); return window.captureFrameB64(); }})()")
        assert len(base64.b64decode(b64)) > 15_000
        b.close()
    assert errors == []


def test_phase_s3_hybrid_stickman_rigs_and_framing_solver() -> None:
    import base64
    import io
    import json
    import numpy as np
    from PIL import Image
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML
    from creatoros.qa import detect_top_edge_head_crop

    shots = [
        ("dramatic_zoom", "deadpan", "top_hat", 1.25),
        ("close_up", "happy", "cap", 1.15),
        ("reaction_cut", "strain", "none", 1.0),
        ("two_shot", "worried", "crown", 1.15),
        ("wide_shot", "shocked", "bowler", 1.10),
    ]
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, (cam, mood, hat, scale) in enumerate(shots):
            beat = {
                "beat_id": f"s3_{idx}",
                "setting": "city_avenue",
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": "character_scene",
                "camera": cam,
                "transition": "cut",
                "speak_mode": "dialogue",
                "speaker": "Alex",
                "mood": mood,
                "action": "drag" if mood == "strain" else "talk",
                "cast": [
                    {"name": "Alex", "character_style": "pill_stickman", "hat": hat, "scale": scale, "outfit_color": "#2563eb", "shirt_style": "overalls", "badge_text": "100% SAFE"},
                    {"name": "Sam", "character_style": "stickman", "hat": "cap", "scale": 1.0, "outfit_color": "#dc2626", "shirt_style": "vest"},
                ],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.65, 2.0, 0.35, {idx * 1.1:.2f}); return window.captureFrameB64(); }})()")
            raw = base64.b64decode(b64)
            assert len(raw) > 15_000
            arr = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.float32)
            cropped, edge_pct = detect_top_edge_head_crop(arr)
            assert not cropped, f"Unexpected top-edge crop on {cam}/{hat}/scale={scale}: {edge_pct}%"
        b.close()
    assert errors == []


def test_phase_s4_instanced_open_town_road_and_quality_budgets() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    scenes = [
        ("city_avenue", "fast", None),
        ("cafe_street", "rich", None),
        ("village_square", "balanced", None),
        ("outback_plains", "balanced", None),
        ("city_avenue", "balanced", {"room_type": "outdoor_street", "wall_color": "#fde68a", "floor_color": "#334155", "sign_text": "MAIN ST"}),
    ]
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, (st, rq, ws) in enumerate(scenes):
            beat = {
                "beat_id": f"s4_{idx}",
                "setting": st,
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": "character_scene",
                "camera": "wide_shot",
                "transition": "cut",
                "world_spec": ws,
                "style_profile": {"profile_id": st, "render_quality": rq},
                "cast": [{"name": "Sam", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#2563eb", "shirt_style": "overalls"}],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.4, 2.5, 0.25, {idx * 1.2:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        inst_count = pg.evaluate(
            "(() => { let n=0; Object.values(worldCache).forEach(w => w.world.traverse(o => { if (o.isInstancedMesh) n++; })); return n; })()"
        )
        assert inst_count >= 12
        b.close()
    assert errors == []


def test_only_active_speaker_animates_mouth_and_pear_bean_rig() -> None:
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    beat = {
        "beat_id": "spk_check",
        "setting": "village_square",
        "scene_palette": "warm_day",
        "weather": "clear",
        "shot_type": "character_scene",
        "camera": "two_shot",
        "transition": "cut",
        "speak_mode": "dialogue",
        "active_speaker": 0,
        "_viseme": 4,
        "mood": "shocked",
        "cast": [
            {"name": "Hero", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#facc15", "shirt_style": "overalls"},
            {"name": "Buddy", "character_style": "pill_stickman", "hat": "hard_hat", "outfit_color": "#22c55e", "shirt_style": "hoodie"},
        ],
    }
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.5, 2.0, 0.85, 0.5); }})()")
        keys = pg.evaluate("Object.keys(faceTexCache)")
        b.close()
    assert errors == []
    # Speaker (actor 0, shocked) uses viseme 4 while silent listener (actor 1, deadpan) stays locked on viseme 0
    assert any(k.startswith("v2_shocked|4|") for k in keys)
    assert any(k.startswith("v2_deadpan|0|") for k in keys)
    assert not any(k.startswith("v2_deadpan|4|") for k in keys)


def test_phase_p1_action_stagings_and_motion_verbs_render_cleanly() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    cases = [
        ("sky_flyover", "low_angle", "fly_across"),
        ("vehicle_move", "tracking_shot", "hover"),
        ("chase", "impact_shake", "shake_impact"),
        ("dramatic_reveal", "dramatic_zoom", "rise"),
    ]
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, (stg, cam, mot) in enumerate(cases):
            beat = {
                "beat_id": f"p1_{idx}",
                "setting": "city_avenue",
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": "character_scene",
                "staging": stg,
                "camera": cam,
                "transition": "cut",
                "speak_mode": "narrator",
                "story_objects": ["planet_ringed" if stg == "sky_flyover" else "delivery_bag"],
                "custom_props": [{"shape": "sphere", "color": "#38bdf8", "x": 0.0, "y": 2.4, "z": -2.0, "motion": mot}],
                "cast": [
                    {"name": "Hero", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#facc15", "shirt_style": "overalls"},
                    {"name": "Friend", "character_style": "pill_stickman", "hat": "none", "outfit_color": "#2563eb", "shirt_style": "hoodie"},
                ],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.55, 2.0, 0.0, {idx * 0.9:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        b.close()
    assert errors == []


def _make_minimal_triangle_glb() -> bytes:
    """Build a valid binary glTF 2.0 (.glb) with one triangle for offline GLTFLoader tests."""
    import json
    import struct

    positions = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.5, 1.0, 0.0)
    bin_pad = (-len(positions)) % 4
    bin_chunk = positions + (b"\x00" * bin_pad)
    gltf_obj = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": len(positions)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(positions), "target": 34962}],
        "accessors": [{
            "bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
            "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 0.0],
        }],
    }
    json_bytes = json.dumps(gltf_obj, separators=(",", ":")).encode("utf-8")
    json_pad = (-len(json_bytes)) % 4
    json_chunk = json_bytes + (b" " * json_pad)
    total_len = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    return (
        struct.pack("<III", 0x46546C67, 2, total_len)
        + struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk
        + struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    )


def test_phase_p2_glb_preload_cel_outline_and_poly_pizza_cache(tmp_path: Path, respx_mock) -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.asset_library import _heuristic_object_blueprint, fetch_free_glb_asset, find_cached_glb
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    glb_bytes = _make_minimal_triangle_glb()
    respx_mock.get("https://api.poly.pizza/v1.1/search/crystal%20orb").respond(
        200, json={"results": [{"Download": "https://cdn.example.test/crystal_orb.glb", "TriCount": 1200}]}
    )
    respx_mock.get("https://cdn.example.test/crystal_orb.glb").respond(200, content=glb_bytes)

    fetched = fetch_free_glb_asset("crystal_orb", poly_pizza_key="free-demo-key", models_dir=tmp_path)
    assert fetched is not None and fetched.exists()
    assert find_cached_glb("crystal_orb", models_dir=tmp_path) == fetched

    # Unknown objects get sculpted 3D silhouettes, never a generic sign_board fallback
    bp = _heuristic_object_blueprint("mysterious_relic")
    assert all(part["shape"] != "sign_board" for part in bp)

    errors: list[str] = []
    b64_glb = base64.b64encode(glb_bytes).decode("ascii")
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        loaded_count = pg.evaluate(f"window.preloadGlbAssets({json.dumps({'crystal_orb': b64_glb})})")
        assert loaded_count == 1
        beat = {
            "beat_id": "glb_1",
            "setting": "city_avenue",
            "scene_palette": "warm_day",
            "weather": "clear",
            "shot_type": "character_scene",
            "staging": "dramatic_reveal",
            "camera": "two_shot",
            "transition": "cut",
            "story_objects": ["crystal_orb"],
            "cast": [{"name": "Hero", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#2563eb"}],
        }
        frame_b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.4, 2.0, 0.2, 0.4); return window.captureFrameB64(); }})()")
        assert len(base64.b64decode(frame_b64)) > 14_000
        has_toon_outline = pg.evaluate(
            "(() => { let ok=false; glbCache['crystal_orb'].traverse(n => { if (n.isMesh && !n.userData.isOutline && n.material && n.material.isMeshToonMaterial && n.children.some(c => c.userData && c.userData.isOutline)) ok=true; }); return ok; })()"
        )
        assert has_toon_outline is True
        b.close()
    assert errors == []


def test_phase_p3_dynamic_open_landscape_and_plaza_world_spec() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    specs = [
        {
            "room_type": "open_landscape",
            "wall_color": "#64748b",
            "floor_color": "#22c55e",
            "floor_pattern": "grass",
            "ground_detail": "river_stream",
            "scatter_type": "trees",
            "landmark_type": "arch_gate",
            "hill_color": "#16a34a",
            "foliage_color": "#15803d",
        },
        {
            "room_type": "open_plaza",
            "wall_color": "#38bdf8",
            "floor_color": "#334155",
            "floor_pattern": "concrete",
            "ground_detail": "runway_strip",
            "scatter_type": "crystals",
            "landmark_type": "dome",
            "hill_color": "#0284c7",
            "foliage_color": "#0ea5e9",
        },
    ]
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, ws in enumerate(specs):
            beat = {
                "beat_id": f"p3_{idx}",
                "setting": "city_avenue",
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": "character_scene",
                "staging": "dramatic_reveal",
                "camera": "wide_shot",
                "transition": "cut",
                "world_spec": ws,
                "cast": [{"name": "Hero", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#2563eb"}],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.5, 2.0, 0.0, {idx * 0.8:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        b.close()
    assert errors == []


def test_phase_p4_animated_25d_cutaways() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, st in enumerate(("cutaway_newspaper", "cutaway_document", "cutaway_blueprint", "cutaway_diagram")):
            beat = {
                "beat_id": f"p4_{idx}",
                "setting": "city_avenue",
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": st,
                "prop_text": "CLASSIFIED ROUTE",
                "headline": "BREAKING DISCOVERY",
                "subtext": "Step by step trajectory",
                "camera": "two_shot",
                "transition": "cut",
                "cast": [],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.35, 2.0, 0.0, {idx * 0.7:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        b.close()
    assert errors == []


def test_step1_post_polish_renders_cleanly() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        for idx, (cam, lsec) in enumerate([("impact_shake", 0.02), ("two_shot", 0.5)]):
            beat = {
                "beat_id": f"polish_{idx}",
                "setting": "city_avenue",
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": "character_scene",
                "staging": "talk_center",
                "camera": cam,
                "transition": "cut",
                "cast": [{"name": "Hero", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#2563eb"}],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, {lsec}, 2.0, 0.0, {idx * 0.7:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        b.close()
    assert errors == []


def test_step2_cc0_glb_pack_and_interaction_sockets() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.asset_library import find_cached_glb, get_model_sockets, load_models_manifest
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    mf = load_models_manifest()
    assert len(mf.get("models") or {}) >= 25
    chair_path = find_cached_glb("armchair")
    car_path = find_cached_glb("sedan")
    assert chair_path is not None and chair_path.name == "chair.glb"
    assert car_path is not None and car_path.name == "car_sedan.glb"
    chair_sk = get_model_sockets("chair")
    car_sk = get_model_sockets("car_sedan")
    assert "seat" in chair_sk
    assert "driver_seat" in car_sk

    glb_map = {
        "chair": base64.b64encode(chair_path.read_bytes()).decode("ascii"),
        "car_sedan": base64.b64encode(car_path.read_bytes()).decode("ascii"),
    }
    sock_map = {"chair": chair_sk, "car_sedan": car_sk}

    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        loaded = pg.evaluate(f"window.preloadGlbAssets({json.dumps(glb_map)}, {json.dumps(sock_map)})")
        assert loaded == 2
        for idx, (obj_name, act) in enumerate([("chair", "sit"), ("car_sedan", "drive")]):
            beat = {
                "beat_id": f"sock_{idx}",
                "setting": "apartment_room" if act == "sit" else "city_avenue",
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": "character_scene",
                "staging": "center_object",
                "story_objects": [obj_name],
                "action": act,
                "camera": "two_shot",
                "transition": "cut",
                "cast": [{"name": "Hero", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#2563eb"}],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.4, 2.0, 0.0, {idx * 0.6:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        b.close()
    assert errors == []


def test_step3_skeletal_rig_and_animation_mixer() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")

        clip_info = pg.evaluate("""(() => {
            const clips = getHumanoidAnimClips();
            const ch = buildCharacter({ name: 'Hero', character_style: 'pill_stickman', outfit_color: '#2563eb' }, { action: 'sit', prevAction: 'walk', cueBlend: 0.5, gt: 0.35, lt: 0.35 });
            return {
                clipCount: Object.keys(clips).length,
                hasWalk: Boolean(clips.walk_confident),
                hasSit: Boolean(clips.sit_chair),
                hasDrive: Boolean(clips.drive_wheel),
                boneCount: ch.root.userData.skeleton ? ch.root.userData.skeleton.bones.length : 0,
                animClip: ch.root.userData.animClip || ''
            };
        })()""")
        assert clip_info["clipCount"] >= 25
        assert clip_info["hasWalk"] and clip_info["hasSit"] and clip_info["hasDrive"]
        assert clip_info["boneCount"] == 17
        assert clip_info["animClip"] == "sit_chair"

        for idx, act in enumerate(("walk", "run", "sit", "drive", "open_door", "throw", "recoil", "celebrate")):
            beat = {
                "beat_id": f"skel_{idx}",
                "setting": "city_avenue",
                "scene_palette": "warm_day",
                "weather": "clear",
                "shot_type": "character_scene",
                "staging": "talk_center",
                "action": act,
                "camera": "two_shot",
                "transition": "cut",
                "cast": [{"name": "Hero", "character_style": "pill_stickman", "hat": "cap", "outfit_color": "#2563eb"}],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.4, 2.0, 0.0, {idx * 0.5:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        b.close()
    assert errors == []


def test_ricks_clips_visual_upgrades() -> None:
    import base64
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML

    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        cases = [
            ("pain_throb", "apartment_room", "warm_day", "clear", "headache_grip", "pain", "none", []),
            ("night_coffee", "city_avenue", "noir_night", "rain", "hold_coffee", "worried", "coffee_cup", ["led_counter"]),
            ("pod_electric", "workshop_lab", "noir_night", "clear", "kneel_work", "shocked", "none", ["glass_pod", "rating_card"]),
        ]
        for idx, (bid, setting, pal, weather, act, mood, prop, objs) in enumerate(cases):
            beat = {
                "beat_id": bid,
                "setting": setting,
                "scene_palette": pal,
                "weather": weather,
                "shot_type": "character_scene",
                "staging": "center_object",
                "story_objects": objs,
                "action": act,
                "mood": mood,
                "prop": prop,
                "prop_text": "TELEPORTS TODAY",
                "camera": "two_shot",
                "transition": "cut",
                "cues": [{"trigger_phrase": "now", "actor": 0, "action": act, "mood": mood, "prop_fx": "electric" if bid == "pod_electric" else ""}],
                "cast": [{"name": "Rick", "character_style": "pill_stickman", "hair_style": "spiky", "outfit_color": "#7c3aed"}],
            }
            b64 = pg.evaluate(f"(() => {{ window.renderFrame({json.dumps(beat)}, 0.15, 2.0, 0.0, {idx * 0.6:.2f}); return window.captureFrameB64(); }})()")
            assert len(base64.b64decode(b64)) > 14_000
        b.close()
    assert errors == []


def test_step3_physics_framing_gate_and_prerender_keyframes(tmp_path: Path) -> None:
    import json
    from playwright.sync_api import sync_playwright
    from creatoros.asset_library import _heuristic_object_blueprint
    from creatoros.cartoon_visuals import CARTOON_STAGE_HTML, CartoonRenderer
    from creatoros.config import Settings
    from creatoros.models import (
        AlignedBeat,
        AspectRatio,
        CharacterSpec,
        PropPrimitive,
        SceneType,
        StoryboardBeat,
        VideoScript,
    )

    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
        beat = {
            "beat_id": "beat_1",
            "is_beat_zero": True,
            "setting": "desert_highway",
            "scene_palette": "sunset_gold",
            "weather": "clear",
            "shot_type": "character_scene",
            "staging": "dialogue_pair",
            "camera": "two_shot",
            "transition": "cut",
            "action": "inspect",
            "mood": "shocked",
            "custom_props": _heuristic_object_blueprint("Deep Earth Crust Drill"),
            "cast": [
                {"name": "Hero", "character_style": "pill_stickman", "outfit_color": "#2563eb"},
                {"name": "Buddy", "character_style": "pill_stickman", "outfit_color": "#dc2626"},
            ],
        }
        phys = pg.evaluate(f"window.checkBeatFramingAndPhysics({json.dumps(beat)}, 2.4)")
        assert phys["passed"] is True
        assert phys["errors"] == []
        assert phys["actorCount"] == 2
        assert phys["objectCount"] >= 5

        # Overly tight dramatic_zoom clipping 2nd actor must be caught and auto-recommend two_shot
        clipped_beat = {**beat, "camera": "dramatic_zoom"}
        clipped_phys = pg.evaluate(f"window.checkBeatFramingAndPhysics({json.dumps(clipped_beat)}, 2.4)")
        assert clipped_phys["passed"] is False
        assert "actor_clipped_x" in clipped_phys["errors"]
        assert clipped_phys["recommendedCamera"] == "two_shot"
        b.close()
    assert errors == []

    settings = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".cache", output_dir=tmp_path / "out")
    drill_parts = [PropPrimitive.model_validate(pt) for pt in _heuristic_object_blueprint("Deep Earth Crust Drill")]
    script = VideoScript(
        topic="Earth Crust Drill",
        title_candidates=["Earth Crust Secret"],
        description="Test",
        hashtags=["#shorts"],
        hook_summary="Hook",
        total_words=10,
        estimated_duration_sec=4.0,
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narration="They drilled straight through the earth crust!",
                scene_type=SceneType.HOOK_CARD,
                camera="dramatic_zoom",
                setting="desert_highway",
                custom_props=drill_parts,
                cast=[
                    CharacterSpec(name="Hero", outfit_color="#2563eb"),
                    CharacterSpec(name="Buddy", outfit_color="#dc2626"),
                ],
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narration="Molten basalt crackled under their boots!",
                scene_type=SceneType.TIMELINE_CARD,
                camera="low_angle",
                setting="moon_surface",
                story_objects=["magma_vent"],
                cast=[CharacterSpec(name="Hero", outfit_color="#2563eb")],
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narration="Would you climb into that tunnel?",
                scene_type=SceneType.OUTRO_LOOP,
                camera="wide_shot",
                setting="moon_surface",
                story_objects=["glowing_crater"],
                cast=[CharacterSpec(name="Hero", outfit_color="#2563eb")],
            ),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=2.0, duration_sec=2.0, audio_path="a.wav"),
        AlignedBeat(beat_id="beat_2", start_sec=2.0, end_sec=4.0, duration_sec=2.0, audio_path="b.wav"),
        AlignedBeat(beat_id="beat_3", start_sec=4.0, end_sec=6.0, duration_sec=2.0, audio_path="c.wav"),
    ]
    vis_dir = tmp_path / "vis"
    preview = CartoonRenderer(settings).render_keyframes_preview(script, aligned, vis_dir, aspect_ratio=AspectRatio.SHORTS)
    assert preview["passed"] is True
    assert "beat_1:two_shot" in preview["auto_repaired_cameras"]
    assert script.beats[0].camera == "two_shot"
    assert (vis_dir / "beat_1_keyframe.jpg").stat().st_size > 8_000
    assert (vis_dir / "beat_1_kf_early.jpg").stat().st_size > 8_000
    assert (vis_dir / "beat_2_keyframe.jpg").stat().st_size > 8_000
    assert (vis_dir / "beat_3_keyframe.jpg").stat().st_size > 8_000





















