"""Tests for loud fallbacks, neutral blueprint prompt, language-aware style checker and visualizability audit."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from creatoros import fallbacks as fb
from creatoros.config import Settings
from creatoros.models import ProductionReviewReport, SceneType, StoryboardBeat, VideoScript
from creatoros.qa import evaluate_visualizability
from creatoros.ricks_checker import evaluate_ricks_style
from creatoros.ricks_v11_architect import _author_v11_episode_blueprint, build_deterministic_set_js, generate_v11_set_js

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ricks_v11 import _sample_v11_script  # type: ignore[import-not-found]


def _beat(i: int, **kw) -> StoryboardBeat:
    base = dict(beat_id=f"beat_{i}", narration=f"Line number {i} of the story.", scene_type=SceneType.TIMELINE_CARD)
    base.update(kw)
    return StoryboardBeat(**base)


def _review() -> ProductionReviewReport:
    return ProductionReviewReport(
        overall_score=90,
        approved_for_publish=True,
        verdict="PUBLISH_APPROVED",
        scroll_stop_hook_score=90,
        story_loop_score=90,
        character_acting_score=90,
        visual_production_score=90,
        director_summary="ok",
        audience_reaction="ok",
    )


def test_record_and_report_roundtrip(tmp_path: Path) -> None:
    fb.begin_collection()
    fb.record_fallback("set_js", "no_llm_key")
    fb.record_fallback("render", "gpu_unavailable", severity=fb.MINOR)
    rep = fb.write_report(tmp_path / "fallbacks.json")
    assert rep["count"] == 2 and rep["major"] == 1
    loaded = fb.load_report(tmp_path / "fallbacks.json")
    assert [e.stage for e in loaded] == ["set_js", "render"]


def test_record_without_collection_does_not_crash() -> None:
    import contextvars

    ctx = contextvars.Context()
    ctx.run(fb.record_fallback, "x", "y")


def test_major_fallback_withdraws_publish_approval() -> None:
    fb.begin_collection()
    fb.record_fallback("blueprint", "llm_blueprint_failed")
    review = _review()
    assert fb.apply_to_review(review, fb.current_events()) is True
    assert review.approved_for_publish is False
    assert review.verdict == "NEEDS_UPGRADE"
    assert any("blueprint" in b for b in review.blockers)


def test_minor_fallback_does_not_block() -> None:
    fb.begin_collection()
    fb.record_fallback("render", "gpu_unavailable", severity=fb.MINOR)
    review = _review()
    assert fb.apply_to_review(review, fb.current_events()) is False
    assert review.approved_for_publish is True


def test_set_js_without_llm_key_is_recorded(tmp_path: Path) -> None:
    script, _ = _sample_v11_script()
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="")
    fb.begin_collection()
    js = generate_v11_set_js("forest_day", {"kind": "forest", "light": "day", "sky_kind": "clear-day"}, script, script.beats, settings=cfg)
    assert "export function build" in js
    ev = fb.current_events()
    assert ev and ev[0].stage == "set_js" and "no_llm_key" in ev[0].reason and ev[0].severity == fb.MAJOR


def test_deterministic_builder_itself_is_not_double_counted() -> None:
    script, _ = _sample_v11_script()
    fb.begin_collection()
    build_deterministic_set_js("forest_day", {"kind": "forest", "light": "day", "sky_kind": "clear-day"}, script, script.beats)
    assert fb.current_events() == []


def test_blueprint_prompt_has_no_parking_ticket_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import creatoros.ricks_v11_architect as arch

    script, aligned = _sample_v11_script()
    seen: dict[str, str] = {}

    class _FakeRouter:
        def __init__(self, settings) -> None:  # noqa: ANN001
            pass

        def complete_json(self, system: str, prompt: str):  # noqa: ANN201
            seen["prompt"] = prompt
            raise RuntimeError("stop here")

        def close(self) -> None:
            pass

    monkeypatch.setattr(arch, "LLMRouter", _FakeRouter)
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="k")
    fb.begin_collection()
    out = _author_v11_episode_blueprint(script, aligned, [], 20.0, cfg)
    assert out is None
    prompt = seen["prompt"]
    for banned in ("blue_sedan", "front_tire", "wipe_chalk", "2 HOUR PARKING", "street_day"):
        assert banned not in prompt, banned
    assert "<hand_prop>" in prompt and "EXAMPLE NOTE" in prompt
    assert any(e.reason == "llm_blueprint_failed" for e in fb.current_events())


@pytest.fixture()
def tiny_video(tmp_path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")
    out = tmp_path / "t.mp4"
    subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=270x480:rate=12", "-t", "3", "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )
    return out


def test_checker_missing_video_never_passes(tmp_path: Path) -> None:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    rep = evaluate_ricks_style(tmp_path / "nope.mp4")
    assert rep["passed"] is False and rep["score"] == 0 and not rep.get("mocked")


def test_checker_wpm_is_informational_for_hinglish(tiny_video: Path) -> None:
    words = [{"w": f"w{i}", "s": i * 0.01, "e": i * 0.01 + 0.005} for i in range(60)]
    en = evaluate_ricks_style(tiny_video, words_list=words, language="en")
    hi = evaluate_ricks_style(tiny_video, words_list=words, language="hinglish")
    assert any("speech_wpm" in w for w in en["warnings"])
    assert not any("speech_wpm" in w for w in hi["warnings"])
    wpm_check = next(c for c in hi["checks"] if c["metric"] == "speech_wpm")
    assert wpm_check["informational"] is True
    assert hi["measured_total"] < en["measured_total"]


def test_visualizability_flags_talking_heads() -> None:
    script = VideoScript(
        topic="t",
        title_candidates=["A concrete five word title"],
        description="d",
        hook_summary="h",
        beats=[_beat(i) for i in range(1, 6)],
    )
    rep = evaluate_visualizability(script)
    assert rep["passed"] is False and rep["weak_beats"] == 5
    assert any("Opening beat" in i for i in rep["issues"])


def test_visualizability_passes_concrete_visual_beats() -> None:
    beats = [
        _beat(1, action="chop", story_objects=["giant oak tree", "axe"], setting="forest_woods"),
        _beat(2, action="dig", story_objects=["silver sapling", "shovel"], setting="forest_woods"),
        _beat(3, action="point", story_objects=["storm cloud"], setting="hill_top"),
        _beat(4, action="celebrate", story_objects=["silver roots"], setting="hill_top"),
    ]
    script = VideoScript(topic="t", title_candidates=["A concrete five word title"], description="d", hook_summary="h", beats=beats)
    rep = evaluate_visualizability(script)
    assert rep["passed"] is True and rep["score"] == 100 and rep["issues"] == []


def test_visualizability_detects_repeated_visual() -> None:
    same = dict(action="chop", story_objects=["oak"], setting="forest_woods")
    script = VideoScript(
        topic="t",
        title_candidates=["A concrete five word title"],
        description="d",
        hook_summary="h",
        beats=[_beat(1, **same), _beat(2, **same), _beat(3, **same)],
    )
    rep = evaluate_visualizability(script)
    assert "same visual as previous beat" in rep["per_beat"][1]["issues"]


def test_gpu_setting_defaults_off_and_reads_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert Settings(workspace_dir=tmp_path, _env_file=None).gpu_render is False
    monkeypatch.setenv("CREATOROS_GPU_RENDER", "1")
    assert Settings(workspace_dir=tmp_path, _env_file=None).gpu_render is True


def test_renderer_picks_gpu_script_only_when_enabled(tmp_path: Path) -> None:
    from creatoros.ricks_v11_renderer import RicksV11Renderer

    off = RicksV11Renderer(settings=Settings(workspace_dir=tmp_path, _env_file=None, CREATOROS_GPU_RENDER=False))
    assert off._render_script().name == "render.mjs"
    on = RicksV11Renderer(settings=Settings(workspace_dir=tmp_path, _env_file=None, CREATOROS_GPU_RENDER=True))
    assert on._render_script().name == "render_gpu.mjs"
    assert on._render_script(software=True).name == "render.mjs"


# ------------------------------------------------------------------ human voice, HUD, skater & critique repair gates
def test_puck_preserves_gemini_voice_for_hinglish_while_auto_stays_edge() -> None:
    from creatoros.tts import resolve_story_voice

    script, _ = _sample_v11_script()
    puck_spec = resolve_story_voice(script, requested_voice="Puck", language="hinglish")
    auto_spec = resolve_story_voice(script, requested_voice="auto", language="hinglish")
    assert puck_spec["gemini_voice"] == "Puck"
    assert str(auto_spec["gemini_voice"]).startswith("edge:hi-IN-")


def test_no_false_brain_hud_or_stray_skateboard_puppet() -> None:
    from creatoros.models import AlignedBeat
    from creatoros.ricks_v11_architect import _build_story_hud_events, _sanitize_v11_puppet

    beats = [
        _beat(1, caption="Control room mein grid alert", story_objects=["control_panel"]),
        _beat(2, caption="Traffic light green ho gayi", story_objects=["traffic_light"]),
        _beat(3, caption="Backup battery active hui", story_objects=["backup_battery"]),
    ]
    sc = VideoScript(topic="Traffic Signal Grid", title_candidates=["Traffic Signal Secret Test"], description="d", hook_summary="h", beats=beats)
    ab = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Control room mein"),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Traffic light"),
        AlignedBeat(beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Backup battery"),
    ]
    huds = _build_story_hud_events(sc, ab)
    assert not any(h.get("label") == "BRAIN FOCUS & CONTROL" for h in huds)
    assert _sanitize_v11_puppet("skater", "Rohit", "City power grid traffic signal") == "form:standard"
    assert _sanitize_v11_puppet("gamer", "Engineer", "City power grid traffic signal") == "form:standard"
    assert _sanitize_v11_puppet("gamer", "Boy", "Playing video game") == "cast:gamer"


def test_flagged_critique_always_triggers_fix_and_preserves_aircraft_cabin(tmp_path: Path) -> None:
    from creatoros.models import AlignedBeat
    from creatoros.pipeline import _apply_visual_critique_fixes

    sc = VideoScript(
        topic="Airplane Window Pinhole",
        title_candidates=["Why Airplane Windows Have Pinholes"],
        description="d",
        hook_summary="h",
        beats=[
            _beat(1, narration="Passenger looks outside airplane cabin window.", setting="aircraft_cabin", biome="aircraft_cabin", camera="close_up", story_objects=["airplane_window"]),
            _beat(2, narration="Cabin pressure builds inside aircraft.", setting="aircraft_cabin", biome="aircraft_cabin", camera="wide_shot", story_objects=["airplane_window"]),
            _beat(3, narration="Bleed hole balances the pressure safely.", setting="xray_cutaway", biome="xray_cutaway", camera="prop_zoom", story_objects=["bleed_hole"]),
        ],
    )
    ab = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Passenger looks outside."),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Cabin pressure builds."),
        AlignedBeat(beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Bleed hole balances."),
    ]
    vis_crit = {
        "overall_visual_score": 83,
        "passed": False,
        "flagged_beats": [
            {
                "beat_id": "beat_1",
                "issue": "Character framing clipped",
                "recommended_camera": "dramatic_zoom",
                "recommended_setting": "airport_terminal",
                "recommended_objects": ["airplane_window"],
            }
        ],
    }
    cfg = Settings(workspace_dir=tmp_path, _env_file=None)
    repaired = _apply_visual_critique_fixes(sc, ab, vis_crit, settings=cfg)
    assert len(repaired) == 1
    assert sc.beats[0].camera == "dramatic_zoom"
    assert sc.beats[0].biome == "aircraft_cabin"
