"""Unit tests for QualityAssurance evaluation and VideoFactoryPipeline resume logic."""

import json
import subprocess
from pathlib import Path

from creatoros.config import Settings
from creatoros.models import (
    AspectRatio,
    JobStatus,
    QACheck,
    QAReport,
    ResearchDossier,
    SFXType,
    SceneType,
    SourceFact,
    StoryboardBeat,
    VideoScript,
)
from creatoros.pipeline import VideoFactoryPipeline
from creatoros.qa import QualityAssurance


def _sample_dossier() -> ResearchDossier:
    return ResearchDossier(
        topic="Test Topic",
        canonical_title="Test Topic",
        summary="Summary",
        facts=[SourceFact(fact_id="f1", source_name="Wiki", source_url="https://example.com", claim="Fact 1")],
    )


def _sample_script(cited: bool = True) -> VideoScript:
    fids = ["f1"] if cited else []
    return VideoScript(
        topic="Test Topic",
        title_candidates=["Test Title"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="One two three.", scene_type=SceneType.HOOK_CARD, source_fact_ids=fids, sfx=SFXType.IMPACT),
            StoryboardBeat(beat_id="b2", narration="Four five six.", scene_type=SceneType.STAT_CALLOUT, source_fact_ids=fids, sfx=SFXType.POP),
            StoryboardBeat(beat_id="b3", narration="Seven eight nine.", scene_type=SceneType.OUTRO_LOOP, source_fact_ids=fids, sfx=SFXType.WHOOSH),
        ],
    )


def test_qa_evaluates_probe_loudness_silence_and_citations(monkeypatch, tmp_path: Path) -> None:
    ffmpeg = tmp_path / "ffmpeg.exe"
    ffprobe = tmp_path / "ffprobe.exe"
    ffmpeg.write_bytes(b"")
    ffprobe.write_bytes(b"")
    settings = Settings(
        CREATOROS_FFMPEG_BIN=str(ffmpeg),
        CREATOROS_FFPROBE_BIN=str(ffprobe),
    )

    video = tmp_path / "out.mp4"
    video.write_bytes(b"123")
    ass_path = tmp_path / "subs.ass"
    ass_path.write_text("Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Hi\n" * 5, encoding="utf-8")

    def fake_run(cmd, **kwargs):
        cmd_str = " ".join(cmd)
        if str(ffprobe) in cmd[0]:
            payload = {
                "streams": [{"codec_type": "video", "width": 1080, "height": 1920}, {"codec_type": "audio"}],
                "format": {"duration": "38.5"},
            }
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")
        if "loudnorm=" in cmd_str:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr='{"input_i": "-14.1", "input_tp": "-1.6"}')
        if "blackdetect=" in cmd_str or "silencedetect=" in cmd_str:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    qa = QualityAssurance(settings)
    dossier = _sample_dossier()

    ok_report = qa.evaluate(
        video_path=video,
        ass_path=ass_path,
        script=_sample_script(cited=True),
        dossier=dossier,
        aspect_ratio=AspectRatio.SHORTS,
    )
    assert ok_report.passed is True
    assert ok_report.width == 1080
    assert ok_report.height == 1920
    assert ok_report.integrated_lufs == -14.1

    bad_report = qa.evaluate(
        video_path=video,
        ass_path=ass_path,
        script=_sample_script(cited=False),
        dossier=dossier,
        aspect_ratio=AspectRatio.SHORTS,
    )
    assert bad_report.passed is False
    assert [c.name for c in bad_report.checks if not c.passed] == ["citations_grounded"]


def test_pipeline_resumes_from_cached_stage_files(monkeypatch, tmp_path: Path) -> None:
    ffmpeg = tmp_path / "ffmpeg.exe"
    ffprobe = tmp_path / "ffprobe.exe"
    ffmpeg.write_bytes(b"")
    ffprobe.write_bytes(b"")
    settings = Settings(
        workspace_dir=tmp_path,
        db_path=tmp_path / "creatoros.db",
        cache_dir=tmp_path / ".cache",
        output_dir=tmp_path / "output",
        CREATOROS_FFMPEG_BIN=str(ffmpeg),
        CREATOROS_FFPROBE_BIN=str(ffprobe),
    )

    pipeline = VideoFactoryPipeline(settings)
    job_dir = settings.output_dir / "cached-job"
    (job_dir / "audio").mkdir(parents=True)
    (job_dir / "visuals").mkdir(parents=True)
    pipeline.store.create_job("cached-job", "Apollo 13", job_dir, AspectRatio.SHORTS)

    dossier = _sample_dossier()
    script = _sample_script(cited=True)
    (job_dir / "dossier.json").write_text(dossier.model_dump_json(), encoding="utf-8")
    (job_dir / "script.json").write_text(script.model_dump_json(), encoding="utf-8")
    (job_dir / "audio" / "narration.wav").write_bytes(b"wav")
    (job_dir / "subtitles.ass").write_text("Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Hi\n" * 4, encoding="utf-8")
    clip = job_dir / "visuals" / "b1.mp4"
    clip.write_bytes(b"mp4")
    (job_dir / "aligned_beats.json").write_text(
        json.dumps([
            {"beat_id": "b1", "start_sec": 0.0, "end_sec": 5.0, "duration_sec": 5.0, "audio_path": "a.wav", "visual_path": str(clip), "sfx": "impact", "words": []},
            {"beat_id": "b2", "start_sec": 5.0, "end_sec": 10.0, "duration_sec": 5.0, "audio_path": "b.wav", "visual_path": str(clip), "sfx": "pop", "words": []},
            {"beat_id": "b3", "start_sec": 10.0, "end_sec": 15.0, "duration_sec": 5.0, "audio_path": "c.wav", "visual_path": str(clip), "sfx": "whoosh", "words": []},
        ]),
        encoding="utf-8",
    )

    monkeypatch.setattr("creatoros.pipeline.TopicResearcher.research", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not re-research")))
    monkeypatch.setattr("creatoros.pipeline.KokoroVoiceEngine.synthesize_script", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not re-tts")))

    def fake_compose(self, *, out_video_path: Path, **kwargs):
        out_video_path.write_bytes(b"fake-final-mp4")
        return out_video_path

    def fake_thumb(self, *, out_path: Path, **kwargs):
        out_path.write_bytes(b"fake-thumb")
        return out_path

    def fake_eval(self, *, video_path: Path, **kwargs):
        return QAReport(
            passed=True,
            video_path=str(video_path),
            duration_sec=15.0,
            width=1080,
            height=1920,
            checks=[QACheck(name="resolution_match", passed=True, detail="ok")],
        )

    monkeypatch.setattr("creatoros.pipeline.VideoComposer.compose", fake_compose)
    monkeypatch.setattr("creatoros.pipeline.VideoComposer.render_thumbnail", fake_thumb)
    monkeypatch.setattr("creatoros.pipeline.QualityAssurance.evaluate", fake_eval)

    job, _, qa = pipeline.run("", job_id="cached-job")
    assert job.status == JobStatus.QA_PASSED
    assert qa.passed is True


def test_audience_critique_scores_hook_flow_animation_and_flags_repeats() -> None:
    from creatoros.models import ActionCue, CharacterSpec
    from creatoros.qa import evaluate_script_and_animation

    bad_script = VideoScript(
        topic="Office Detector",
        title_candidates=["Office Detector"],
        description="Desc",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="In today's video we look at a strict boss installing a lie detector in the office meeting room.", scene_type=SceneType.HOOK_CARD, camera="two_shot", action="talk"),
            StoryboardBeat(beat_id="b2", narration="A strict boss installs an AI lie detector in the meeting room.", scene_type=SceneType.TIMELINE_CARD, camera="two_shot", action="talk"),
            StoryboardBeat(beat_id="b3", narration="A strict boss installs an AI lie detector in the meeting room.", scene_type=SceneType.OUTRO_LOOP, camera="two_shot", action="talk"),
        ],
    )
    bad_rep = evaluate_script_and_animation(bad_script, use_llm=False)
    assert bad_rep.passed is False
    assert bad_rep.verdict == "NEEDS_IMPROVEMENT"
    assert any("repeated" in x.lower() for x in bad_rep.issues)

    cast = [CharacterSpec(name="Sam", shirt_style="hoodie"), CharacterSpec(name="Boss", shirt_style="suit")]
    good_script = VideoScript(
        topic="Office Detector",
        title_candidates=["Boss Lie Detector Disaster"],
        description="Comedy skit",
        hook_summary="Hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="My boss brought an AI lie detector to April Fools Day!", scene_type=SceneType.HOOK_CARD, camera="establishing_crane", action="walk", mood="excited", story_objects=["lie_detector"], prop="coffee", cast=cast, cues=[ActionCue(trigger_phrase="lie detector", actor=0, action="panic")]),
            StoryboardBeat(beat_id="b2", narration="Everyone froze the second that red needle twitched.", scene_type=SceneType.TIMELINE_CARD, camera="close_up", action="sweat", mood="worried", story_objects=["lie_detector"], cast=cast, cues=[ActionCue(trigger_phrase="froze", actor=1, action="point")]),
            StoryboardBeat(beat_id="b3", narration="So I panicked and blamed the office coffee machine!", scene_type=SceneType.STAT_CALLOUT, camera="over_shoulder", action="point", mood="shocked", speak_mode="dialogue", story_objects=["coffee_machine"], prop="coffee", cast=cast),
            StoryboardBeat(beat_id="b4", narration="Wait—why is your smartwatch beeping, asked my boss!", scene_type=SceneType.TIMELINE_CARD, camera="reaction_cut", action="recoil", mood="wide_eyed", speak_mode="dialogue", cast=cast),
            StoryboardBeat(beat_id="b5", narration="Turns out my loud prank app just snitched on me.", scene_type=SceneType.OUTRO_LOOP, camera="dramatic_zoom", action="facepalm", mood="embarrassed", cast=cast),
        ],
    )
    good_rep = evaluate_script_and_animation(good_script, use_llm=False)
    assert good_rep.passed is True
    assert good_rep.verdict in ("PASSABLE", "AUDIENCE_HIT")
    assert good_rep.overall_score >= 78
    assert good_rep.animation_score >= 80


def test_visual_keyframe_critic_detects_dark_flat_and_vision_fixes(tmp_path: Path) -> None:
    import httpx
    import respx
    from PIL import Image, ImageDraw
    from creatoros.qa import evaluate_rendered_keyframes

    visuals = tmp_path / "visuals"
    visuals.mkdir()

    # b1: crisp, high-contrast scene keyframe
    good_img = Image.new("RGB", (180, 320), (35, 95, 190))
    draw = ImageDraw.Draw(good_img)
    draw.rectangle([20, 80, 160, 260], fill=(245, 195, 65))
    draw.ellipse([55, 40, 125, 120], fill=(248, 224, 190))
    good_img.save(visuals / "b1_keyframe.jpg", format="JPEG")

    # b2: broken pitch-dark flat frame (needs flagging & camera recommendation)
    dark_img = Image.new("RGB", (180, 320), (4, 5, 7))
    dark_img.save(visuals / "b2_keyframe.jpg", format="JPEG")

    sc = _sample_script(cited=True)
    det = evaluate_rendered_keyframes(sc, visuals, use_vision=False)
    assert det["passed"] is False
    assert any(fb["beat_id"] == "b2" and fb["recommended_camera"] in ("wide_shot", "prop_zoom") for fb in det["flagged_beats"])

    # Also test multimodal Gemini Vision parsing on a good keyframe batch
    dark_img_fixed = good_img.copy()
    dark_img_fixed.save(visuals / "b2_keyframe.jpg", format="JPEG")
    settings = Settings(GEMINI_API_KEY="test-key", GEMINI_MODEL="gemini-2.5-flash")
    vision_payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps({
                                "visual_score": 86,
                                "critique": "Bright readable character and candy prop; slightly widen b2.",
                                "flagged_beats": [{"beat_id": "b2", "issue": "Widen framing to show desk", "recommended_camera": "wide_shot"}],
                            })
                        }
                    ]
                }
            }
        ]
    }
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent").mock(
            return_value=httpx.Response(200, json=vision_payload)
        )
        vis = evaluate_rendered_keyframes(sc, visuals, settings=settings, use_vision=True)
    assert vis["vision_used"] is True
    assert vis["passed"] is True
    assert vis["overall_visual_score"] >= 80
    assert any(fb["beat_id"] == "b2" and fb["recommended_camera"] == "wide_shot" for fb in vis["flagged_beats"])


def test_human_production_director_gate_and_vision_scoring(tmp_path: Path) -> None:
    import httpx
    import respx
    from PIL import Image, ImageDraw
    from creatoros.models import AlignedBeat, CharacterSpec
    from creatoros.qa import evaluate_production_readiness

    cast = [CharacterSpec(char_id="alex", name="Alex", role="protagonist")]
    bad_visuals = tmp_path / "bad_visuals"
    bad_visuals.mkdir()
    dark = Image.new("RGB", (180, 320), (4, 5, 8))
    dark.save(bad_visuals / "b1_keyframe.jpg", format="JPEG")

    bad_script = VideoScript(
        topic="Boring Desk",
        title_candidates=["A very boring video about sitting around for no reason at all today"],
        description="desc",
        hook_summary="slow",
        hashtags=["#shorts"],
        beats=[
            StoryboardBeat(beat_id="b1", narration="Welcome today we will slowly look at something very ordinary sitting on an empty desk for a long time.", scene_type=SceneType.HOOK_CARD, camera="medium", action="celebrate", mood="neutral", speak_mode="narrator", cast=cast),
            StoryboardBeat(beat_id="b2", narration="Here is another slow explanation while the character celebrates at a desk for no reason.", scene_type=SceneType.STAT_CALLOUT, camera="medium", action="shiver", mood="neutral", speak_mode="narrator", cast=cast),
            StoryboardBeat(beat_id="b3", narration="Thanks for watching please subscribe and click the bell icon.", scene_type=SceneType.OUTRO_LOOP, camera="medium", action="idle", mood="neutral", speak_mode="narrator", cast=cast),
        ],
    )
    bad_aligned = [
        AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=16.5, duration_sec=16.5, subtitle_text="...", audio_path="b1.wav"),
        AlignedBeat(beat_id="b2", start_sec=16.5, end_sec=34.0, duration_sec=17.5, subtitle_text="...", audio_path="b2.wav"),
        AlignedBeat(beat_id="b3", start_sec=34.0, end_sec=49.0, duration_sec=15.0, subtitle_text="...", audio_path="b3.wav"),
    ]
    bad_rep = evaluate_production_readiness(
        bad_script,
        bad_aligned,
        bad_visuals,
        min_publish_score=76,
        use_vision=False,
    )
    assert bad_rep.approved_for_publish is False
    assert bad_rep.verdict in ("NEEDS_UPGRADE", "REJECTED")
    assert len(bad_rep.blockers) >= 1
    assert bad_rep.character_acting_score < 85
    assert bad_rep.visual_production_score < 70

    # Good punchy 22s Short with grounded acting, narrator/dialogue switch, varied cameras & Vision AI
    good_visuals = tmp_path / "good_visuals"
    good_visuals.mkdir()
    good_img = Image.new("RGB", (180, 320), (35, 105, 195))
    draw = ImageDraw.Draw(good_img)
    draw.rectangle([20, 80, 160, 260], fill=(245, 195, 65))
    draw.ellipse([55, 40, 125, 120], fill=(248, 224, 190))
    for idx in range(1, 6):
        good_img.save(good_visuals / f"b{idx}_keyframe.jpg", format="JPEG")

    good_script = VideoScript(
        topic="Locked Door Twist",
        title_candidates=["Why Did This 12-Foot Door Have 3 Locks Inside?"],
        description="Twist Short",
        hook_summary="3 locks inside",
        hashtags=["#shorts"],
        beats=[
            StoryboardBeat(beat_id="b1", narration="Why did my new apartment have three heavy steel locks on the closet?", setting="apartment_room", scene_type=SceneType.HOOK_CARD, camera="hook_zoom", action="think", mood="curious", speak_mode="narrator", story_objects=["steel_door"], prop="key", cast=cast),
            StoryboardBeat(beat_id="b2", narration="Alex whispered, 'Do not open that door at midnight!'", setting="apartment_room", scene_type=SceneType.STAT_CALLOUT, camera="wide_shot", action="point", mood="worried", speak_mode="dialogue", story_objects=["lock"], prop="flashlight", cast=cast),
            StoryboardBeat(beat_id="b3", narration="The hinges groaned as cold air rushed across the hallway.", setting="hallway_catwalk", scene_type=SceneType.TIMELINE_CARD, camera="over_shoulder", action="recoil", mood="shocked", speak_mode="narrator", story_objects=["hallway"], cast=cast),
            StoryboardBeat(beat_id="b4", narration="'Wait—it's just my landlord's secret snack vault?!' laughed Alex.", setting="vault_bank", scene_type=SceneType.STAT_CALLOUT, camera="reaction_cut", action="nod", mood="surprised", speak_mode="dialogue", story_objects=["snack_vault"], prop="cookie_jar", cast=cast),
            StoryboardBeat(beat_id="b5", narration="Until he noticed the fourth lock clicking shut from behind...", setting="apartment_room", scene_type=SceneType.OUTRO_LOOP, camera="dramatic_zoom", action="recoil", mood="wide_eyed", speak_mode="narrator", cast=cast),
        ],
    )
    good_aligned = [
        AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=3.6, duration_sec=3.6, subtitle_text="...", audio_path="b1.wav"),
        AlignedBeat(beat_id="b2", start_sec=3.6, end_sec=8.0, duration_sec=4.4, subtitle_text="...", audio_path="b2.wav"),
        AlignedBeat(beat_id="b3", start_sec=8.0, end_sec=12.6, duration_sec=4.6, subtitle_text="...", audio_path="b3.wav"),
        AlignedBeat(beat_id="b4", start_sec=12.6, end_sec=17.4, duration_sec=4.8, subtitle_text="...", audio_path="b4.wav"),
        AlignedBeat(beat_id="b5", start_sec=17.4, end_sec=22.0, duration_sec=4.6, subtitle_text="...", audio_path="b5.wav"),
    ]
    settings = Settings(GEMINI_API_KEY="test-key", GEMINI_MODEL="gemini-2.5-flash")
    vis_resp = {"candidates": [{"content": {"parts": [{"text": json.dumps({"visual_score": 88, "critique": "Crisp lighting and varied framing.", "flagged_beats": []})}]}}]}
    dir_resp = {"candidates": [{"content": {"parts": [{"text": json.dumps({"hook_score": 91, "story_score": 89, "acting_score": 90, "visual_score": 88, "director_summary": "High-retention mystery loop ready to publish.", "audience_reaction": "Viewers stop scrolling immediately and rewatch the ending twist.", "blockers": []})}]}}]}

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent").mock(
            side_effect=[
                httpx.Response(200, json=vis_resp),
                httpx.Response(200, json=dir_resp),
            ]
        )
        good_rep = evaluate_production_readiness(
            good_script,
            good_aligned,
            good_visuals,
            settings=settings,
            niche="Mystery Twist Shorts",
            language="en",
            min_publish_score=76,
            use_vision=True,
        )
    assert good_rep.vision_used is True
    assert good_rep.approved_for_publish is True
    assert good_rep.verdict == "PUBLISH_APPROVED"
    assert good_rep.overall_score >= 80
    assert good_rep.blockers == []


def test_hinglish_english_title_captions_with_hindi_audio_and_pre_render_critic(tmp_path: Path) -> None:
    import re
    import numpy as np
    import soundfile as sf
    from creatoros.aligner import AudioAligner
    from creatoros.llm import _build_creative_fallback_script, suggest_original_topics
    from creatoros.models import ResearchDossier
    from creatoros.qa import evaluate_production_readiness

    cfg = Settings(
        db_path=tmp_path / "hl.db",
        cache_dir=tmp_path / ".c",
        output_dir=tmp_path / "out",
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
        OLLAMA_BASE_URL="http://127.0.0.1:9",
    )
    assert cfg.default_language == "hinglish"

    # 1. Hinglish topic suggestions must be English (zero Devanagari!)
    topics = suggest_original_topics(cfg, count=3, language="hinglish")
    assert len(topics) == 3
    assert all(not re.search(r"[\u0900-\u097f]", t) for t in topics)

    # 2. Hinglish creative storyboard has English titles/description/captions + spoken Hindi narration
    sc = _build_creative_fallback_script(
        ResearchDossier(topic="My Boss Put an AI Lie Detector in Office", canonical_title="My Boss Put an AI Lie Detector in Office", summary="Office twist"),
        language="hinglish",
    )
    assert not re.search(r"[\u0900-\u097f]", sc.title_candidates[0])
    assert not re.search(r"[\u0900-\u097f]", sc.description)
    assert all((b.caption or "").strip() and not re.search(r"[\u0900-\u097f]", b.caption) for b in sc.beats)
    assert any(re.search(r"[\u0900-\u097f]", b.narration) for b in sc.beats)

    # 3. AudioAligner keeps English captions synced to spoken Hindi WAV timing
    wav = tmp_path / "hi.wav"
    sf.write(str(wav), np.zeros(24000 * 12, dtype=np.float32), 24000, subtype="PCM_16")
    aligned = AudioAligner().align_continuous_narration(sc.beats, wav, use_whisper=False, language="hinglish")
    assert len(aligned) == len(sc.beats)
    assert aligned[0].words
    joined_words = " ".join(w.word for w in aligned[0].words).replace(" — ", "—")
    assert joined_words == sc.beats[0].caption
    assert all(not re.search(r"[\u0900-\u097f]", w.word) for ab in aligned for w in ab.words)

    # 4. Critic blocks Devanagari title in Hinglish and catches quoted dialogue in narrator mode
    bad_hinglish = VideoScript(
        topic="Test",
        title_candidates=["बॉस ने सच बोला"],
        description="desc",
        hashtags=["#shorts"],
        hook_summary="hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="बॉस ने कहा, 'अभी बाहर निकल जाओ!'", caption="Boss yelled get out!", scene_type=SceneType.HOOK_CARD, camera="hook_zoom", speak_mode="narrator"),
            StoryboardBeat(beat_id="b2", narration="सब डर गए।", caption="Everyone froze.", scene_type=SceneType.STAT_CALLOUT, camera="wide_shot"),
            StoryboardBeat(beat_id="b3", narration="यही सच था।", caption="That was the twist.", scene_type=SceneType.OUTRO_LOOP, camera="dramatic_zoom"),
        ],
    )
    bad_dir = tmp_path / "v"
    bad_dir.mkdir()
    rep = evaluate_production_readiness(bad_hinglish, None, bad_dir, language="hinglish", use_vision=False)
    assert rep.approved_for_publish is False
    assert any("Hinglish format" in b for b in rep.blockers)
    assert any("dialogue" in b.lower() for b in rep.blockers)


def test_weak_hook_and_stiff_dialogue_trigger_script_doctor_and_qa_penalty(monkeypatch, tmp_path: Path) -> None:
    from creatoros.llm import generate_grounded_script
    from creatoros.qa import evaluate_script_and_animation

    weak_draft = {
        "title_candidates": ["Boss Coffee Cup Lie Detector"],
        "description": "Boss mug detects lies.",
        "hashtags": ["#shorts"],
        "hook_summary": "Mug glows red.",
        "loop_bridge": "Loop.",
        "beats": [
            {"beat_id": "beat_1", "narration": "बॉस का मग झूठ पकड़ता है", "caption": "Your boss's coffee cup acts as a live lie detector", "scene_type": "hook_card", "camera": "desk_closeup", "action": "talk", "speak_mode": "narrator"},
            {"beat_id": "beat_2", "narration": "राहुल अंदर गया।", "caption": "Rahul walked in.", "scene_type": "timeline_card", "camera": "tracking_shot", "action": "walk", "speak_mode": "narrator"},
            {"beat_id": "beat_3", "narration": "आप लेट क्यों हो गए भाई?", "caption": "Why are you late?", "scene_type": "timeline_card", "camera": "over_shoulder", "action": "point", "speak_mode": "dialogue"},
            {"beat_id": "beat_4", "narration": "ट्रैफिक बहुत था।", "caption": "Lots of traffic.", "scene_type": "stat_callout", "camera": "close_up", "action": "sweat", "speak_mode": "narrator"},
            {"beat_id": "beat_5", "narration": "मग लाल हो गया।", "caption": "The mug turned red.", "scene_type": "timeline_card", "camera": "dramatic_zoom", "action": "recoil", "speak_mode": "narrator"},
            {"beat_id": "beat_6", "narration": "सब हँस पड़े।", "caption": "Everyone laughed.", "scene_type": "outro_loop", "camera": "wide_shot", "action": "facepalm", "speak_mode": "narrator"},
        ],
    }
    upgraded_draft = {
        "title_candidates": ["The Boss Mug That Backfired On Him!"],
        "description": "An office mug catches every single excuse red-handed—until the boss makes one fatal lie of his own.",
        "hashtags": ["#officecomedy", "#plottwist", "#shorts"],
        "hook_summary": "Late by 2 hours, Rahul's lie makes his boss's mug glow neon red.",
        "loop_bridge": "And that's why nobody in the office lies near coffee.",
        "fact_check_notes": ["Script Doctor upgraded Beat 1 hook, dialogue naturalness, and payoff twist."],
        "beats": [
            {"beat_id": "beat_1", "narration": "दो घंटे लेट आने पर मैंने बॉस से झूठ बोला—पर उनका कॉफ़ी मग लाल जल उठा!", "caption": "Late to work, I lied—and my boss's mug glowed neon red!", "scene_type": "hook_card", "camera": "dramatic_zoom", "action": "recoil", "speak_mode": "narrator"},
            {"beat_id": "beat_2", "narration": "तभी बॉस ने घूरकर पूछा, \"राहुल, सुबह दस बजे कौन-सा जाम था ज़रा बताना?\"", "caption": "\"Rahul, which 10 AM traffic jam was that?!\"", "scene_type": "timeline_card", "camera": "over_shoulder", "action": "lean_in", "speak_mode": "dialogue"},
            {"beat_id": "beat_3", "narration": "मैं हकलाया, \"सर टायर पंक्चर था!\" और मग से सीधा सायरन बजने लगा!", "caption": "I blamed a flat tire—and the mug set off a siren!", "scene_type": "stat_callout", "camera": "close_up", "action": "sweat", "speak_mode": "dialogue"},
            {"beat_id": "beat_4", "narration": "पूरे फ्लोर के सामने मेरी बेइज़्ज़ती हो गई, लेकिन तभी मैनेजर अंदर आया।", "caption": "Everyone laughed, until the manager walked up.", "scene_type": "timeline_card", "camera": "two_shot", "action": "point", "speak_mode": "narrator"},
            {"beat_id": "beat_5", "narration": "बॉस ने मुस्कुराकर कहा, \"अरे कल इनका बोनस पक्का है!\" और तुरंत...", "caption": "Boss smiled, \"Everyone gets a bonus tomorrow!\" Wait...", "scene_type": "timeline_card", "camera": "reaction_cut", "action": "nod", "speak_mode": "dialogue"},
            {"beat_id": "beat_6", "narration": "बॉस का खुद का मग इतना तेज़ लाल जला कि टेबल पर ही फट गया!", "caption": "His own mug blushed so bright red it shattered on his desk!", "scene_type": "outro_loop", "camera": "impact_shake", "action": "facepalm", "speak_mode": "narrator"},
        ],
    }

    calls = {"n": 0}

    def fake_complete_json(self, sys_msg: str, usr_msg: str):
        calls["n"] += 1
        return (weak_draft if calls["n"] == 1 else upgraded_draft), "gemini"

    monkeypatch.setattr("creatoros.llm.LLMRouter.complete_json", fake_complete_json)
    cfg = Settings(db_path=tmp_path / "doc.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="k", GROQ_API_KEY="", OPENROUTER_API_KEY="")
    dossier = ResearchDossier(
        topic="What if your boss's coffee cup acts as a live lie detector for your excuses?",
        canonical_title="What if your boss's coffee cup acts as a live lie detector for your excuses?",
        summary="Office comedy",
    )
    script = generate_grounded_script(dossier, cfg, aspect_ratio=AspectRatio.SHORTS, visual_style="cartoon", story_mode="whatif", language="hinglish")
    assert calls["n"] == 2
    assert "लाल जल उठा" in script.beats[0].narration

    # Verify QA scorer flags weak premise-repeating Hinglish draft vs strong upgraded draft
    weak_script_obj = VideoScript(
        topic=dossier.topic,
        title_candidates=weak_draft["title_candidates"],
        description="desc",
        hook_summary="hook",
        beats=[StoryboardBeat(**b) for b in weak_draft["beats"]],
    )
    weak_report = evaluate_script_and_animation(weak_script_obj)
    strong_report = evaluate_script_and_animation(script)
    assert any("repeats the topic premise" in i or "too short/flat" in i for i in weak_report.issues)
    assert strong_report.hook_score > weak_report.hook_score


def test_phase1_first_frame_qa_and_beat0_rules(tmp_path: Path) -> None:
    import subprocess
    from creatoros.llm import _sanitize_storyboard_payload
    from creatoros.qa import QualityAssurance

    # 1. Beat 0 forced transition='cut', no wide_shot, and non-deadpan mood
    payload = {
        "topic": "Secret Door",
        "beats": [
            {
                "beat_id": "beat_1",
                "narration": "A hidden door opened in my room at midnight!",
                "scene_type": "hook_card",
                "setting": "apartment_room",
                "shot_type": "cutaway_tag",
                "camera": "wide_shot",
                "transition": "iris_pop",
                "mood": "deadpan",
                "action": "recoil",
                "cast": [{"name": "Alex"}],
            }
        ],
    }
    _sanitize_storyboard_payload(payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    b0 = payload["beats"][0]
    assert b0["transition"] == "cut"
    assert b0["camera"] == "dramatic_zoom"
    assert b0["shot_type"] == "character_scene"
    assert b0["mood"] != "deadpan"

    # 2. check_first_frame fails on black video and passes on patterned bright subject
    ffmpeg_bin = Settings().resolve_ffmpeg()
    qa = QualityAssurance(Settings())

    black_mp4 = tmp_path / "black.mp4"
    subprocess.run(
        [str(ffmpeg_bin), "-y", "-f", "lavfi", "-i", "color=c=black:s=270x480:d=0.5", str(black_mp4)],
        capture_output=True,
        check=True,
    )
    res_black = qa.check_first_frame(black_mp4)
    assert not res_black.passed

    good_mp4 = tmp_path / "good.mp4"
    subprocess.run(
        [str(ffmpeg_bin), "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:d=0.5", str(good_mp4)],
        capture_output=True,
        check=True,
    )
    res_good = qa.check_first_frame(good_mp4)
    assert res_good.passed


def test_phase5_config_sidechain_48khz_and_qa_gates(monkeypatch, tmp_path: Path) -> None:
    from creatoros.composer import VideoComposer
    from creatoros.models import AlignedBeat, ResolvedCue

    s_default = Settings()
    assert s_default.whisper_model_size == "small"
    assert s_default.kokoro_speed == 1.12
    assert s_default.animate_on_twos is True

    # Verify composer adds sidechaincompress, aresample=48000, and fontsdir
    ffmpeg = tmp_path / "ffmpeg.exe"
    ffprobe = tmp_path / "ffprobe.exe"
    ffmpeg.write_bytes(b"")
    ffprobe.write_bytes(b"")
    cfg = Settings(
        cache_dir=tmp_path / ".c",
        CREATOROS_FFMPEG_BIN=str(ffmpeg),
        CREATOROS_FFPROBE_BIN=str(ffprobe),
    )
    v1 = tmp_path / "b1.mp4"
    v1.write_bytes(b"v1")
    wav = tmp_path / "narr.wav"
    wav.write_bytes(b"w")
    amb = tmp_path / "amb.wav"
    amb.write_bytes(b"a")
    ass = tmp_path / "sub.ass"
    ass.write_text(
        "[V4+ Styles]\nStyle: Default,Montserrat,96,&H00FFFFFF,&H0000D4FF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,10,4,2,60,60,300,1\n"
        "[Events]\nDialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Hi\n",
        encoding="utf-8",
    )

    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append([str(c) for c in cmd])
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    VideoComposer(cfg).compose(
        script=_sample_script(),
        aligned_beats=[AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=3.5, duration_sec=3.5, audio_path=str(wav), visual_path=str(v1))],
        narration_wav=wav,
        ass_path=ass,
        out_video_path=tmp_path / "final.mp4",
        work_dir=tmp_path,
    )
    mix_cmd_str = " ".join(seen_cmds[-1])
    assert "sidechaincompress=" in mix_cmd_str
    assert "aresample=48000" in mix_cmd_str
    assert "fontsdir=" in mix_cmd_str

    # Verify Phase 5 QA gates flag >40s duration, wide Beat 0, >2.5s held shot, and low MarginV
    out_mp4 = tmp_path / "final.mp4"
    out_mp4.write_bytes(b"mp4")

    def fake_qa_run(cmd, **kwargs):
        cs = " ".join(str(x) for x in cmd)
        if str(ffprobe) in str(cmd[0]):
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=json.dumps({"streams": [{"codec_type": "video", "width": 1080, "height": 1920}, {"codec_type": "audio"}], "format": {"duration": "44.0"}}),
                stderr="",
            )
        if "loudnorm=" in cs:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr='{"input_i": "-14.0", "input_tp": "-1.2"}')
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_qa_run)
    bad_script = _sample_script()
    bad_script.beats[0].camera = "wide_shot"
    rep = QualityAssurance(cfg).evaluate(
        video_path=out_mp4,
        ass_path=ass,
        script=bad_script,
        dossier=_sample_dossier(),
        aspect_ratio=AspectRatio.SHORTS,
        aligned_beats=[AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=3.5, duration_sec=3.5, audio_path=str(wav), cues=[ResolvedCue(t_offset_sec=0.0)])],
    )
    checks = {c.name: c.passed for c in rep.checks}
    assert checks["duration_bounds"] is False
    assert checks["caption_safe_zone"] is False
    assert checks["beat0_closeup_framing"] is False
    assert checks["max_held_shot_cadence"] is False


def test_script_engagement_pinned_comment_and_genre_guard() -> None:
    from creatoros.llm import _sanitize_storyboard_payload
    from creatoros.qa import evaluate_script_and_animation
    from creatoros.youtube_publisher import build_rich_youtube_description

    payload = {
        "topic": "3 AM Smartwatch Horror",
        "title_candidates": ["Raat 3 Baje Smartwatch Ka Alert!"],
        "description": "Horror short",
        "hook_summary": "3 AM warning",
        "beats": [
            {"beat_id": "b1", "narration": "इस शहर में लोग चैन से सोते थे!", "camera": "dramatic_zoom", "action": "recoil", "mood": "shocked"},
            {"beat_id": "b2", "narration": "तभी घड़ी बजी, कमरे में दो लोग सांस ले रहे हैं!", "camera": "close_up", "action": "peek", "mood": "worried"},
            {"beat_id": "b3", "narration": "बेड के नीचे देखा—वह मेरी ही परछाई थी! आप क्या करते?", "camera": "reaction_cut", "action": "panic", "mood": "shocked"},
        ],
    }
    _sanitize_storyboard_payload(payload, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
    assert payload["pinned_comment"]
    sc = VideoScript.model_validate(payload)
    rep = evaluate_script_and_animation(sc, story_mode="horror", language="hinglish", use_llm=False)
    assert any("alt-world" in iss.lower() for iss in rep.issues)
    assert any("comment" in s.lower() for s in rep.strengths)

    desc = build_rich_youtube_description(sc, type("J", (), {"topic": sc.topic})())
    assert payload["pinned_comment"] in desc


def test_phase_s0_audit_helpers(tmp_path: Path) -> None:
    import importlib.util
    import sys
    from PIL import Image, ImageDraw

    spec = importlib.util.spec_from_file_location(
        "audit_videos", Path(__file__).resolve().parents[1] / "scripts" / "audit_videos.py"
    )
    assert spec and spec.loader
    av = importlib.util.module_from_spec(spec)
    sys.modules["audit_videos"] = av
    spec.loader.exec_module(av)

    # Top-edge head crop detector: plain sky -> False; dark outline + upper skin -> True
    sky = Image.new("RGB", (270, 480), (45, 110, 210))
    assert av._is_top_edge_head_crop(sky)[0] is False

    cropped = Image.new("RGB", (270, 480), (45, 110, 210))
    d = ImageDraw.Draw(cropped)
    d.rectangle([80, 0, 190, 22], fill=(35, 38, 48))
    d.rectangle([82, 16, 188, 95], fill=(240, 200, 165))
    assert av._is_top_edge_head_crop(cropped)[0] is True

    ass_file = tmp_path / "subs.ass"
    ass_file.write_text(
        "[Script Info]\nPlayResY: 1920\n[V4+ Styles]\n"
        "Style: Default,Montserrat,96,&H00FFFFFF,&H003CE6FF,&H000B0F19,&H96000000,-1,0,0,0,100,100,0,0,1,10,4,2,60,60,500,1\n",
        encoding="utf-8",
    )
    mv, y_pct = av._parse_caption_position(ass_file)
    assert mv == 500
    assert y_pct == 74.0

    sc = _sample_script()
    sc.beats[0].prop = "document"
    sc.beats[0].prop_text = ""
    sc.beats[0].headline = "IGNORED"
    sc.beats[1].prop = "document"
    sc.beats[1].prop_text = "CONTRACT"
    assert av._count_blank_held_props(sc) == 1

    rows = [
        {"genre": "horror", "duration_sec": 24.0, "camera_changes": 10, "longest_held_shot_sec": 2.4, "first_frame_luma": 100.0, "head_crop_frames": 0, "blank_held_props": 1, "caption_bottom_pct": 74.0},
    ]
    summ = av.summarize_by_genre(rows)
    assert summ[0]["genre"] == "horror"
    assert summ[0]["total_blank_held_props"] == 1


def test_phase_s3_vector_white_head_crop_vs_cloud_safety() -> None:
    import numpy as np
    from PIL import Image, ImageDraw
    from creatoros.qa import detect_top_edge_head_crop

    # Plain fluffy white cloud at top border over blue sky (no sharp dark ink outline -> NOT a cropped head)
    cloud = Image.new("RGB", (270, 480), (55, 130, 225))
    dc = ImageDraw.Draw(cloud)
    dc.rectangle([70, 0, 200, 65], fill=(246, 250, 255))
    assert detect_top_edge_head_crop(np.asarray(cloud.convert("RGB"), dtype=np.float32))[0] is False

    # Pure flat-white vector stickman head with bold dark outline sliced at top edge -> True
    white_crop = Image.new("RGB", (270, 480), (55, 130, 225))
    dw = ImageDraw.Draw(white_crop)
    dw.rectangle([80, 0, 190, 22], fill=(24, 24, 34))
    dw.rectangle([84, 15, 186, 95], fill=(255, 255, 255))
    assert detect_top_edge_head_crop(np.asarray(white_crop.convert("RGB"), dtype=np.float32))[0] is True


def test_phase_s5_pacing_2200ms_cap_and_payoff_qa(monkeypatch, tmp_path: Path) -> None:
    from creatoros.aligner import measure_max_held_shot_sec, resolve_beat_cues
    from creatoros.models import ActionCue, AlignedBeat, ResolvedCue, StoryboardBeat

    b1 = StoryboardBeat(beat_id="b1", narration="One two three four five.", scene_type=SceneType.HOOK_CARD, camera="dramatic_zoom")
    b2 = StoryboardBeat(
        beat_id="b2",
        narration="Six seven eight nine ten eleven twelve.",
        scene_type=SceneType.TIMELINE_CARD,
        camera="close_up",
        cues=[ActionCue(trigger_phrase="eleven", actor=0, camera="close_up")],
    )
    cues1 = resolve_beat_cues(b1, [], 0.0, 4.2, insert_camera_cues=True)
    end1 = [c.camera for c in cues1 if c.camera][-1] if any(c.camera for c in cues1) else b1.camera
    cues2 = resolve_beat_cues(b2, [], 4.2, 4.8, insert_camera_cues=True, prev_end_cam=end1)
    ab1 = AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=4.2, duration_sec=4.2, audio_path="a.wav", cues=cues1)
    ab2 = AlignedBeat(beat_id="b2", start_sec=4.2, end_sec=9.0, duration_sec=4.8, audio_path="a.wav", cues=cues2)
    sc = _sample_script()
    sc.beats = [b1, b2]
    max_hold = measure_max_held_shot_sec(sc, [ab1, ab2])
    assert max_hold <= 2.25

    ffmpeg = tmp_path / "ffmpeg.exe"
    ffprobe = tmp_path / "ffprobe.exe"
    ffmpeg.write_bytes(b"")
    ffprobe.write_bytes(b"")
    cfg = Settings(CREATOROS_FFMPEG_BIN=str(ffmpeg), CREATOROS_FFPROBE_BIN=str(ffprobe))
    out_mp4 = tmp_path / "s5.mp4"
    out_mp4.write_bytes(b"123")
    ass = tmp_path / "subs.ass"
    ass.write_text("Style: Default,Montserrat,96,&H00FFFFFF,&H003CE6FF,&H000B0F19,&H96000000,-1,0,0,0,100,100,0,0,1,10,4,2,60,60,500,1\nDialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Hi\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        s = " ".join(cmd)
        if str(ffprobe) in cmd[0]:
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"streams": [{"codec_type": "video", "width": 1080, "height": 1920}, {"codec_type": "audio"}], "format": {"duration": "24.0"}}), stderr="")
        if "loudnorm=" in s:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr='{"input_i": "-14.0", "input_tp": "-1.2"}')
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    sc_full = _sample_script()
    sc_full.beats = [
        StoryboardBeat(beat_id="b1", narration="Shocking thing happened right away!", scene_type=SceneType.HOOK_CARD, camera="dramatic_zoom", source_fact_ids=["f1"]),
        StoryboardBeat(beat_id="b2", narration="Next step escalated quickly.", scene_type=SceneType.TIMELINE_CARD, camera="close_up", source_fact_ids=["f1"]),
        StoryboardBeat(beat_id="b3", narration="Third step deepened the mystery.", scene_type=SceneType.TIMELINE_CARD, camera="over_shoulder", source_fact_ids=["f1"]),
        StoryboardBeat(beat_id="b4", narration="Fourth step showed the clue.", scene_type=SceneType.TIMELINE_CARD, camera="reaction_cut", source_fact_ids=["f1"]),
        StoryboardBeat(beat_id="b5", narration="Wait—what would you do next?", scene_type=SceneType.OUTRO_LOOP, camera="dramatic_zoom", source_fact_ids=["f1"]),
    ]
    sc_full.loop_bridge = "Back to square one!"
    rep = QualityAssurance(cfg).evaluate(
        video_path=out_mp4,
        ass_path=ass,
        script=sc_full,
        dossier=_sample_dossier(),
        aspect_ratio=AspectRatio.SHORTS,
        aligned_beats=[AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=2.45, duration_sec=2.45, audio_path="a.wav", cues=[ResolvedCue(t_offset_sec=0.0)])],
    )
    chk = {c.name: c.passed for c in rep.checks}
    assert chk["max_held_shot_cadence"] is False
    assert chk["payoff_and_loop_ready"] is True


def test_step1_semantic_vision_qa_propagates_recommendations(monkeypatch, tmp_path: Path) -> None:
    from PIL import Image
    import httpx
    from creatoros.qa import evaluate_rendered_keyframes

    kf_dir = tmp_path / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)
    kf_path = kf_dir / "beat_1_keyframe.jpg"
    img = Image.new("RGB", (64, 64), color=(120, 140, 160))
    for x in range(16, 48):
        for y in range(16, 48):
            img.putpixel((x, y), (220, 200, 60))
    img.save(kf_path, format="JPEG")

    b1 = StoryboardBeat(
        beat_id="beat_1",
        narration="Ek helicopter pahadon ke upar ud raha tha",
        scene_type=SceneType.HOOK_CARD,
        camera="close_up",
        setting="city_avenue",
        staging="talk_center",
        story_objects=[],
        source_fact_ids=["f1"],
    )
    sc = _sample_script()
    sc.beats = [b1]

    class FakeResp:
        status_code = 200
        def json(self) -> dict:
            payload = {
                "visual_score": 48,
                "critique": "Narration mentions a helicopter over mountains, but scene shows city avenue.",
                "flagged_beats": [{
                    "beat_id": "beat_1",
                    "issue": "Setting and staging do not match helicopter flyover narration",
                    "recommended_camera": "low_angle",
                    "recommended_setting": "mountain_pass",
                    "recommended_staging": "sky_flyover",
                    "recommended_objects": ["helicopter"],
                }],
            }
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}

    monkeypatch.setattr(httpx.Client, "post", lambda self, *a, **kw: FakeResp())
    cfg = Settings(GEMINI_API_KEY="fake-key")
    res = evaluate_rendered_keyframes(sc, kf_dir, settings=cfg, use_vision=True)
    assert res["vision_used"] is True
    assert res["overall_visual_score"] < 76
    assert len(res["flagged_beats"]) == 1
    fb = res["flagged_beats"][0]
    assert fb["recommended_setting"] == "mountain_pass"
    assert fb["recommended_staging"] == "sky_flyover"
    assert fb["recommended_objects"] == ["helicopter"]
    assert fb["recommended_camera"] == "low_angle"


def test_prerender_contact_sheet_vision_applies_custom_props_before_mp4(monkeypatch, tmp_path: Path) -> None:
    from PIL import Image
    import httpx
    from creatoros.models import AlignedBeat
    from creatoros.pipeline import _apply_visual_critique_fixes
    from creatoros.qa import evaluate_rendered_keyframes

    kf_dir = tmp_path / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)
    for bid in ("beat_1",):
        img = Image.new("RGB", (64, 64), color=(110, 125, 145))
        for x in range(18, 46):
            for y in range(18, 46):
                img.putpixel((x, y), (220, 140, 60))
        img.save(kf_dir / f"{bid}_keyframe.jpg", format="JPEG")
        img.save(kf_dir / f"{bid}_kf_early.jpg", format="JPEG")

    sc = _sample_script()
    sc.beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="They cut open the earth crust and glowing magma poured out!",
            scene_type=SceneType.HOOK_CARD,
            camera="close_up",
            setting="office_desk",
            staging="talk_center",
            story_objects=[],
            source_fact_ids=["f1"],
        )
    ]

    class FakeVisionResp:
        status_code = 200

        def json(self) -> dict:
            payload = {
                "visual_score": 42,
                "critique": "Scene is an office desk instead of an underground earth crust cutaway.",
                "flagged_beats": [
                    {
                        "beat_id": "beat_1",
                        "issue": "Missing earth crust layers and magma core cutaway",
                        "recommended_camera": "low_angle",
                        "recommended_setting": "moon_surface",
                        "recommended_staging": "center_object",
                        "recommended_objects": ["geothermal_drill"],
                        "recommended_custom_props": [
                            {
                                "name": "earth_crust_cutaway",
                                "parts": [
                                    {"shape": "box", "size": [2.2, 0.35, 1.0], "pos": [0, 0.2, -1.4], "color": "#78350f", "label": "Torso"},
                                    {"shape": "glow_halo", "size": [1.0, 1.0, 1.0], "pos": [0, -0.2, -1.3], "color": "#f97316", "motion": "pulse", "label": "Magma Glow"},
                                ],
                            }
                        ],
                    }
                ],
            }
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}

    monkeypatch.setattr(httpx.Client, "post", lambda self, *a, **kw: FakeVisionResp())
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "qa.db", cache_dir=tmp_path / ".cache", GEMINI_API_KEY="fake-key")
    vis_res = evaluate_rendered_keyframes(sc, kf_dir, settings=cfg, use_vision=True)
    assert vis_res["vision_used"] is True
    assert len(vis_res["flagged_beats"][0]["recommended_custom_props"]) >= 2
    # Sanitizer strips placeholder "Torso" label while preserving clean "Magma Glow" label
    assert vis_res["flagged_beats"][0]["recommended_custom_props"][0].get("label", "") == ""
    assert vis_res["flagged_beats"][0]["recommended_custom_props"][1].get("label", "") == "Magma Glow"

    aligned = [AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=2.5, duration_sec=2.5, audio_path="a.wav")]
    repaired = _apply_visual_critique_fixes(sc, aligned, vis_res, settings=cfg, score_threshold=80, max_beats=2)
    assert len(repaired) == 1
    assert sc.beats[0].setting == "moon_surface"
    assert sc.beats[0].camera == "low_angle"
    assert "geothermal_drill" in sc.beats[0].story_objects
    assert any(cp.label == "Magma Glow" for cp in sc.beats[0].custom_props)


def test_remotion_kit_prepare_project_multi_zone_and_word_sync(tmp_path: Path) -> None:
    from creatoros.models import AlignedBeat, CharacterSpec, StoryboardBeat, WordTimestamp
    from creatoros.remotion_renderer import RemotionKitRenderer

    sc = _sample_script()
    sc.topic = "Kola Superdeep Borehole Earth Crust"
    sc.beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="Scientists drilled deep into Earth's crust!",
            caption="Drilled into earth crust!",
            scene_type=SceneType.HOOK_CARD,
            setting="earth_crust",
            action="shock",
            mood="shocked",
            cast=[CharacterSpec(name="Dr Rao", role="scientist"), CharacterSpec(name="Amit", role="worker")],
            story_objects=["drilling rig"],
            source_fact_ids=["f1"],
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration="Meanwhile at the office desk, the boss laughed at them.",
            caption="Boss laughed at office desk.",
            scene_type=SceneType.TIMELINE_CARD,
            setting="office_desk",
            action="talk",
            mood="smug",
            cast=[CharacterSpec(name="Boss", role="boss"), CharacterSpec(name="Amit", role="worker")],
            story_objects=["desk computer"],
            source_fact_ids=["f1"],
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration="Outside the cafe everyone froze.",
            caption="Outside cafe everyone froze.",
            scene_type=SceneType.OUTRO_LOOP,
            setting="cafe_street",
            action="walk",
            mood="worried",
            cast=[CharacterSpec(name="Narrator", role="student")],
            story_objects=["coffee cup"],
            source_fact_ids=["f1"],
        ),
    ]
    aligned = [
        AlignedBeat(
            beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="a.wav",
            words=[WordTimestamp(word="Scientists", start=0.0, end=0.45), WordTimestamp(word="drilled", start=0.45, end=1.0)],
        ),
        AlignedBeat(
            beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path="b.wav",
            words=[WordTimestamp(word="Meanwhile", start=3.0, end=3.5), WordTimestamp(word="office", start=3.5, end=4.0)],
        ),
        AlignedBeat(
            beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path="c.wav",
            words=[WordTimestamp(word="Outside", start=6.0, end=6.5), WordTimestamp(word="cafe", start=6.5, end=7.0)],
        ),
    ]

    # Mirror _template minimal stub inside tmp_path so test never pollutes live workspace
    kit = tmp_path / "kit"
    (kit / "src" / "videos" / "_template").mkdir(parents=True)
    (kit / "src" / "videos" / "_template" / "tsconfig.json").write_text("{}", encoding="utf-8")

    vid_dir_hi = RemotionKitRenderer(kit_dir=kit).prepare_project(sc, aligned, language="hinglish", job_name="unit_job")
    tl_hi = (vid_dir_hi / "timeline.ts").read_text(encoding="utf-8")
    st = (vid_dir_hi / "stage.ts").read_text(encoding="utf-8")
    tk = (vid_dir_hi / "takes.ts").read_text(encoding="utf-8")

    assert "export const VOICE_END = 9.0;" in tl_hi
    assert "export const WARP:" in tl_hi
    assert "export const warp = (t: number) => t;" in tl_hi
    assert "Drilled" in tl_hi and "1.0" in tl_hi

    vid_dir_en = RemotionKitRenderer(kit_dir=kit).prepare_project(sc, aligned, language="en", job_name="unit_job")
    tl_en = (vid_dir_en / "timeline.ts").read_text(encoding="utf-8")
    assert "Scientists" in tl_en and "0.45" in tl_en
    # Per-beat zones must remain distinct rather than overwritten by script.topic!
    assert '"outdoorKind": "earth_crust"' in st
    assert '"roomKind": "office"' in st
    assert '"zone": "downtown"' in st
    # Grounded cafe table synthesized cleanly + continuous multi-key takes generated
    assert '31.4' in tk
    assert 'move: "arc"' in tk or 'move: "dolly"' in tk
    assert "registerCustomLooks(CUSTOM_LOOKS)" in st
    assert "...seq(s.lf," in st
    assert (vid_dir_en / "StorySet.tsx").exists()
    tsx_txt = (vid_dir_en / "StorySet.tsx").read_text(encoding="utf-8")
    assert "export const StorySet" in tsx_txt


def test_library_zone_and_hinglish_caption_romanizer() -> None:
    from creatoros.llm import _ensure_roman_hinglish_captions, LLMRouter
    from creatoros.remotion_renderer import _resolve_zone

    sb_lib = StoryboardBeat(
        beat_id="b1",
        narration="The librarian opened the ancient glowing book on the oak table.",
        scene_type=SceneType.HOOK_CARD,
        setting="library_hall",
        story_objects=["ancient_book"],
        source_fact_ids=[],
    )
    assert _resolve_zone(sb_lib, "Mystery Library")["roomKind"] == "library"

    payload = {
        "title_candidates": ["12km तक ड्रिल की"],
        "beats": [{"beat_id": "b1", "caption": "5km पर 180°C, drill fail हो गया", "headline": "गहराई"}],
    }
    router = LLMRouter(Settings(GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY=""))
    _ensure_roman_hinglish_captions(payload, router)
    assert not any("\u0900" <= ch <= "\u097f" for ch in payload["title_candidates"][0])
    assert not any("\u0900" <= ch <= "\u097f" for ch in payload["beats"][0]["caption"])


def test_composer_stitched_video_override_skips_burn_subtitles(monkeypatch, tmp_path: Path) -> None:
    import subprocess
    from creatoros.composer import VideoComposer
    from creatoros.models import AlignedBeat

    ffmpeg_bin = tmp_path / "ffmpeg.exe"
    ffmpeg_bin.write_text("stub", encoding="utf-8")
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".cache", ffmpeg_bin=str(ffmpeg_bin))

    wav = tmp_path / "narration.wav"
    wav.write_bytes(b"RIFF")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    raw_mp4 = tmp_path / "remotion_raw.mp4"
    raw_mp4.write_bytes(b"MP4")
    out_mp4 = tmp_path / "final.mp4"

    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if "-o" not in cmd and str(out_mp4) in cmd:
            out_mp4.write_bytes(b"FINAL")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr='{"input_i": "-16.0", "input_tp": "-2.0", "input_lra": "5.0", "input_thresh": "-26.0"}')

    monkeypatch.setattr(subprocess, "run", fake_run)
    VideoComposer(cfg).compose(
        script=_sample_script(),
        aligned_beats=[AlignedBeat(beat_id="b1", start_sec=0.0, end_sec=2.0, duration_sec=2.0, audio_path=str(wav))],
        narration_wav=wav,
        ass_path=ass,
        out_video_path=out_mp4,
        work_dir=tmp_path,
        stitched_video_override=raw_mp4,
        burn_subtitles=False,
    )
    assert out_mp4.exists()
    final_cmd = " ".join(calls[-1])
    assert str(raw_mp4) in final_cmd
    assert "ass=" not in final_cmd


def test_story_formula_topics_exclude_surreal_fridge_slop() -> None:
    from creatoros.llm import suggest_original_topics

    empty_cfg = Settings(GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="")
    for mode in ("auto", "comedy_skit", "mystery", "twist_story", "whatif"):
        for lang in ("en", "hinglish"):
            ideas = suggest_original_topics(
                empty_cfg,
                niche="Curiosity Shorts",
                story_mode=mode,
                language=lang,
                count=4,
            )
            assert len(ideas) >= 3
            joined = " ".join(ideas).lower()
            assert "alien credit" not in joined
            assert "talking toaster" not in joined


def test_forest_zone_actor_waypoints_and_hand_prop_codegen(tmp_path: Path) -> None:
    from creatoros.models import AlignedBeat, CharacterSpec, SceneType, StoryboardBeat, VideoScript
    from creatoros.remotion_renderer import RemotionKitRenderer, _resolve_zone
    from creatoros.scene_architect import build_deterministic_actor_plans

    sb1 = StoryboardBeat(
        beat_id="beat_1",
        narration="He picked up his axe and cut down the tallest forest tree!",
        caption="Usne kulhadi uthayi aur forest ka sabse bada pedh kaat diya!",
        scene_type=SceneType.HOOK_CARD,
        setting="forest_woods",
        action="chop",
        mood="angry",
        story_objects=["tall_tree", "axe", "sawdust"],
        cast=[CharacterSpec(name="Lumberjack", hat="cap", shirt_style="overalls")],
    )
    sb2 = StoryboardBeat(
        beat_id="beat_2",
        narration="Then he grabbed a shovel and planted a green sapling right there!",
        caption="Phir usne shovel se ek naya sapling laga diya!",
        scene_type=SceneType.TIMELINE_CARD,
        setting="forest_woods",
        action="dig",
        mood="happy",
        story_objects=["sapling", "shovel"],
        cast=[CharacterSpec(name="Lumberjack", hat="cap", shirt_style="overalls")],
    )
    sb3 = StoryboardBeat(
        beat_id="beat_3",
        narration="Three years later the tiny green sapling saved the entire village!",
        caption="Teen saal baad wohi sapling poore village ka hero bana!",
        scene_type=SceneType.OUTRO_LOOP,
        setting="forest_woods",
        action="celebrate",
        mood="happy",
        story_objects=["sapling", "forest"],
        cast=[CharacterSpec(name="Lumberjack", hat="cap", shirt_style="overalls")],
    )
    script = VideoScript(
        topic="He cut one tree and planted two saplings",
        title_candidates=["Cut Tree Planted Sapling"],
        description="desc",
        hook_summary="Cut tree then plant",
        beats=[sb1, sb2, sb3],
    )
    z1 = _resolve_zone(sb1, script.topic)
    assert z1["zone"] == "outdoor" and z1["outdoorKind"] == "forest"

    zones = {"beat_1": z1, "beat_2": _resolve_zone(sb2, script.topic), "beat_3": _resolve_zone(sb3, script.topic)}
    plans = build_deterministic_actor_plans(script, zones)
    assert plans["beat_1"][0]["hand_prop"] == "axe"
    assert plans["beat_1"][0]["seq"][0][1] == "walk"
    assert plans["beat_1"][0]["seq"][1][1] == "chop"
    assert plans["beat_2"][0]["hand_prop"] == "shovel"
    assert plans["beat_2"][0]["seq"][1][1] == "dig"

    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="")
    renderer = RemotionKitRenderer(kit_dir=Path("animated-shorts-kit/code"), settings=cfg)
    vid_dir = renderer.prepare_project(
        script,
        [
            AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=2.5, duration_sec=2.5, audio_path="a.wav"),
            AlignedBeat(beat_id="beat_2", start_sec=2.5, end_sec=5.0, duration_sec=2.5, audio_path="b.wav"),
            AlignedBeat(beat_id="beat_3", start_sec=5.0, end_sec=7.5, duration_sec=2.5, audio_path="c.wav"),
        ],
        language="hinglish",
        job_name="auto_job_test",
    )
    try:
        stage_ts = (vid_dir / "stage.ts").read_text(encoding="utf-8")
        set_tsx = (vid_dir / "set.tsx").read_text(encoding="utf-8")
        story_set_tsx = (vid_dir / "StorySet.tsx").read_text(encoding="utf-8")
        assert "pathAt" in stage_ts and 'handProp: "axe"' in stage_ts and 'handProp: "shovel"' in stage_ts
        assert "bg: true" in stage_ts
        assert "lf={s.lf}" in set_tsx
        assert "AnimTreeProp" in story_set_tsx and "BurstParticles" in story_set_tsx
    finally:
        import shutil
        shutil.rmtree(vid_dir, ignore_errors=True)
        shutil.rmtree(Path("animated-shorts-kit/code/public/auto_job_test"), ignore_errors=True)


def test_shorts_fast_tts_cadence() -> None:
    from creatoros.models import SceneType, StoryboardBeat, VideoScript
    from creatoros.tts import resolve_story_voice

    script = VideoScript(
        topic="Why airplanes have tiny window holes",
        title_candidates=["Window Hole Secret"],
        description="desc",
        hook_summary="hook",
        beats=[
            StoryboardBeat(beat_id="b1", narration="Every airplane window has a tiny hole!", scene_type=SceneType.HOOK_CARD),
            StoryboardBeat(beat_id="b2", narration="Cabin pressure climbs fast at 35,000 feet!", scene_type=SceneType.STAT_CALLOUT),
            StoryboardBeat(beat_id="b3", narration="That pinhole balances pressure so glass never shatters!", scene_type=SceneType.OUTRO_LOOP),
        ],
    )
    prof_hi = resolve_story_voice(script, story_mode="true_story", language="hi")
    hi_rate = int(str(prof_hi["edge_rate"]).replace("%", "").replace("+", ""))
    assert 4 <= hi_rate <= 10
    prof_en = resolve_story_voice(script, story_mode="true_story", language="en")
    en_rate = int(str(prof_en["edge_rate"]).replace("%", "").replace("+", ""))
    assert en_rate >= 14


def test_hindi_tts_natural_pace_and_no_hud_overlap() -> None:
    from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript
    from creatoros.ricks_v11_architect import _build_story_hud_events, classify_v11_place
    from creatoros.tts import _beat_edge_prosody, resolve_story_voice

    script = VideoScript(
        topic="Gaming time illusion",
        title_candidates=["Gaming Mein Time"],
        description="desc",
        hook_summary="hook",
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narration="3 घंटे गेमिंग में गायब? टाइम मशीन नहीं, ये दिमाग का ग्लिच है!",
                caption="3 Ghante Gayab?",
                mood="excited",
                action="sit",
                scene_type=SceneType.HOOK_CARD,
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narration="गेमिंग में मज़ा एक तरफ... और लाइन में वेट करना दूसरी तरफ!",
                caption="Fun vs Wait",
                mood="bored",
                action="wait",
                scene_type=SceneType.TIMELINE_CARD,
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narration="तो टाइम नहीं बदलता, बस तुम्हारा फोकस बदलता है!",
                caption="Focus Shift",
                mood="smug",
                action="point",
                scene_type=SceneType.OUTRO_LOOP,
            ),
        ],
    )
    prof_hi = resolve_story_voice(script, story_mode="comedy_skit", language="hi")
    r_val = int(str(prof_hi["edge_rate"]).replace("%", "").replace("+", ""))
    p_val = int(str(prof_hi["edge_pitch"]).replace("Hz", "").replace("+", ""))
    assert 3 <= r_val <= 8
    assert -4 <= p_val <= 2

    br0, bp0, pause0 = _beat_edge_prosody(script.beats[0], 0, 2, "+6%", "+0Hz", language="hi")
    assert int(br0.rstrip("%")) <= 11
    assert pause0 >= 0.14

    place = classify_v11_place(script.beats[0], script.topic)
    assert place["biome"] == "gaming_bedroom"

    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=4.5, duration_sec=4.5, audio_path="a.wav"),
        AlignedBeat(beat_id="beat_2", start_sec=4.5, end_sec=9.0, duration_sec=4.5, audio_path="a.wav"),
    ]
    huds = _build_story_hud_events(script, aligned)
    for i in range(len(huds)):
        for j in range(i + 1, len(huds)):
            assert not (huds[i]["s"] < huds[j]["until"] - 0.05 and huds[i]["until"] > huds[j]["s"] + 0.05)












