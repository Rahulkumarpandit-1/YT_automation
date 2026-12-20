"""Tests for Phase 2 StoryArchitect (topics, 6-style hooks, storyboard, Gates 1-2 QA, retention feedback)."""
from __future__ import annotations

from pathlib import Path

from creatoros.config import Settings
from creatoros.db import IntelStore
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    ResearchDossier,
    RetentionPoint,
    SceneType,
    SourceFact,
    StoryboardBeat,
    VideoScript,
)
from creatoros.story_architect import (
    HOOK_STYLES,
    MOTION_TEMPLATES,
    NARRATIVE_STAGES,
    analyze_retention_feedback,
    build_documentary_script_and_storyboard,
    evaluate_documentary_script_qa,
    generate_and_rank_hooks,
    generate_curiosity_topics,
)


def _sample_dossier() -> ResearchDossier:
    return ResearchDossier(
        topic="What would happen if the Sun suddenly disappeared?",
        canonical_title="What If The Sun Disappeared?",
        summary="If the Sun vanished, sunlight and gravitational effects travel at c (~8 min 20 sec).",
        facts=[
            SourceFact(
                fact_id="f1",
                claim="Sunlight takes about 8 minutes and 20 seconds to reach Earth at the speed of light.",
                source_name="NASA",
                source_url="https://science.nasa.gov/sun/facts/",
                confidence=0.98,
            ),
            SourceFact(
                fact_id="f2",
                claim="Without the Sun's gravity, Earth would fly off tangent to its orbit at ~30 km/s.",
                source_name="Cornell Ask an Astronomer",
                source_url="https://curious.astro.cornell.edu/",
                confidence=0.95,
            ),
            SourceFact(
                fact_id="f3",
                claim="Photosynthesis would stop within days and average surface temperatures would plunge below 0°C within weeks.",
                source_name="Popular Science / NASA",
                source_url="https://www.nasa.gov/",
                confidence=0.90,
            ),
        ],
    )


def _offline_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        db_path=tmp_path / "test_creatoros.db",
        output_dir=tmp_path / "output",
        cache_dir=tmp_path / "cache",
        gemini_api_key="",
        groq_api_key="",
        openrouter_api_key="",
    )


def test_offline_curiosity_topics_and_hooks(tmp_path: Path) -> None:
    cfg = _offline_settings(tmp_path)
    dossier = _sample_dossier()

    topics = generate_curiosity_topics(cfg, category="space", count=3, language="hinglish")
    assert len(topics) == 3
    assert all("topic" in t and t["topic"] for t in topics)

    hooks = generate_and_rank_hooks(dossier.topic, dossier, cfg, language="hinglish")
    assert len(hooks) >= 1
    assert hooks[0].rank == 1
    assert hooks[0].opener
    assert len(HOOK_STYLES) == 6
    assert len(NARRATIVE_STAGES) == 7
    assert len(MOTION_TEMPLATES) == 7


def test_offline_documentary_storyboard_structure(tmp_path: Path) -> None:
    cfg = _offline_settings(tmp_path)
    dossier = _sample_dossier()
    script = build_documentary_script_and_storyboard(
        dossier,
        cfg,
        aspect_ratio=AspectRatio.SHORTS,
        language="hinglish",
        target_duration_sec=60,
    )
    assert script.style_profile == "documentary_pro"
    assert len(script.beats) >= 3
    assert script.beats[0].narrative_stage == "hook"
    assert any(b.visual_medium == "motion_gfx" and b.motion_template == "orbital_mechanics" for b in script.beats)
    assert any(b.source_fact_ids for b in script.beats[1:])


def test_documentary_script_qa_catches_uncited_repeats_and_cliches() -> None:
    dossier = _sample_dossier()
    bad_script = VideoScript(
        topic=dossier.topic,
        title_candidates=["What if the Sun disappeared?"],
        description="A test documentary script",
        hook_summary="बट सड्डनली Sun गायब हो गया!",
        style_profile="documentary_pro",
        beats=[
            StoryboardBeat(
                beat_id="beat_1",
                narrative_stage="hook",
                narration="बट सड्डनली Sun गायब हो गया!",
                visual_objective="Show Sun disappearing",
                visual_medium="ai_25d",
                scene_type=SceneType.HOOK_CARD,
                image_prompt="",  # missing prompt!
                requires_citation=False,
            ),
            StoryboardBeat(
                beat_id="beat_2",
                narrative_stage="explanation",
                narration="बट सड्डनली Sun गायब हो गया!",  # duplicate!
                visual_objective="Orbit mechanism",
                visual_medium="ai_25d",
                scene_type=SceneType.STAT_CALLOUT,
                image_prompt="Sun in dark space",
                requires_citation=True,
                source_fact_ids=[],  # missing citation!
            ),
            StoryboardBeat(
                beat_id="beat_3",
                narrative_stage="payoff",
                narration="ठंड बढ़ जाएगी और सब जम जाएगा।",
                visual_objective="Frozen earth",
                visual_medium="ai_25d",
                scene_type=SceneType.OUTRO_LOOP,
                image_prompt="Frozen earth drifting",
                requires_citation=True,
                source_fact_ids=["f3"],
            ),
        ],
    )
    rep = evaluate_documentary_script_qa(bad_script, dossier, target_duration_sec=60)
    assert rep["passed"] is False
    joined = "\n".join(rep["issues"])
    assert "robotic cliché" in joined
    assert "source_fact_id" in joined
    assert "repeats content" in joined
    assert "without image_prompt" in joined


def test_documentary_script_qa_passes_clean_mixed_storyboard() -> None:
    dossier = _sample_dossier()
    chunks = [
        "क्या होगा अगर सूरज अभी इसी सेकंड हमेशा के लिए गायब हो जाए?",
        "हैरानी की बात है कि हमें पूरे आठ मिनट बीस सेकंड तक अंधेरा महसूस भी नहीं होगा।",
        "क्योंकि सूरज की रोशनी और गुरुत्वाकर्षण के असर को धरती तक पहुंचने में इतना ही समय लगता है।",
        "जैसे ही आखिरी फोटॉन धरती पर पहुंचेगा, सूरज की ग्रैविटी का खिंचाव भी उसी पल खत्म हो जाएगा।",
        "पृथ्वी अपनी गोलाकार ऑर्बिट छोड़कर तीस किलोमीटर प्रति सेकंड की रफ्तार से सीधी अंतरिक्ष में निकल जाएगी और महासागर ठंडे होने लगेंगे।",
        "कुछ ही दिनों में पेड़ों का फोटोसिंथेसिस रुक जाएगा और पूरी पृथ्वी बर्फ के गोले में बदलकर अनंत काले अंतरिक्ष में तैरती रहेगी।",
    ]
    stages = ["hook", "question", "explanation", "investigation", "revelation", "payoff"]
    mediums = ["ai_25d", "motion_gfx", "ai_25d", "motion_gfx", "blender_3d", "ai_25d"]
    cameras = ["dolly_push", "orbital_arc", "macro_focus", "truck_right", "crane_dive", "dolly_pull"]
    beats = []
    for i, text in enumerate(chunks):
        beats.append(
            StoryboardBeat(
                beat_id=f"beat_{i+1}",
                narrative_stage=stages[i],
                narration=text,
                caption=text[:60],
                visual_objective=f"Demonstrate stage {stages[i]} clearly",
                visual_medium=mediums[i],
                motion_template="orbital_mechanics" if mediums[i] == "motion_gfx" else "",
                image_prompt=f"cinematic space frame for {stages[i]}" if mediums[i] == "ai_25d" else "",
                camera=cameras[i],
                scene_type=SceneType.HOOK_CARD if i == 0 else SceneType.STAT_CALLOUT,
                source_fact_ids=["f1"] if i % 2 == 0 else ["f2", "f3"],
            )
        )

    script = VideoScript(
        topic=dossier.topic,
        title_candidates=["What if the Sun disappeared?"],
        description="Clean documentary storyboard test",
        hook_summary=chunks[0],
        style_profile="documentary_pro",
        beats=beats,
    )
    rep = evaluate_documentary_script_qa(script, dossier, target_duration_sec=60)
    assert rep["passed"] is True, f"Expected pass, got issues={rep['issues']}, warnings={rep['warnings']}"
    assert len(rep["media_mix"]) >= 3


def test_retention_feedback_writes_intel_patterns(tmp_path: Path) -> None:
    cfg = _offline_settings(tmp_path)
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=5.0, duration_sec=5.0, audio_path=str(tmp_path / "b1.wav")),
        AlignedBeat(beat_id="beat_2", start_sec=5.0, end_sec=18.0, duration_sec=13.0, audio_path=str(tmp_path / "b2.wav")),
    ]
    curve = [
        RetentionPoint(elapsed_ratio=0.0, audience_watch_ratio=1.0),
        RetentionPoint(elapsed_ratio=0.10, audience_watch_ratio=0.92),
        RetentionPoint(elapsed_ratio=0.50, audience_watch_ratio=0.52),
        RetentionPoint(elapsed_ratio=0.95, audience_watch_ratio=0.45),
    ]
    rep = analyze_retention_feedback(
        cfg,
        job_id="sun_test_01",
        topic="If the Sun vanished",
        aligned_beats=aligned,
        avg_view_duration_sec=10.5,
        video_duration_sec=18.0,
        viewed_vs_swiped_away_pct=54.0,
        completion_rate_pct=45.0,
        likes=12,
        comments=3,
        retention_curve=curve,
    )
    assert rep["avg_percentage_viewed"] == 58.3
    assert rep["weakest_beat_id"] == "beat_2"
    assert len(rep["findings"]) >= 3

    store = IntelStore(cfg.db_path)
    patterns = store.list_patterns(limit=10)
    assert any("Hook weak" in p.title or "Hook weak" in p.guidance for p in patterns)
    assert any("beat_2" in p.title or "beat_2" in p.guidance for p in patterns)
