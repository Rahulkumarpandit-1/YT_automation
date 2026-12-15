"""End-to-end verification tests for Phase 1 (Black NLE UI + LLM surgical edit), Phase 2 (InkPass/Grade/Shade/Seated clearance), and Phase 3 (Hinglish voice routing, Remotion multi-pass, Style Bible sync)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from creatoros.config import Settings
from creatoros.models import AlignedBeat, AspectRatio, SceneType, StoryboardBeat, VideoScript
from creatoros.pipeline import VideoFactoryPipeline
from creatoros.qa import evaluate_style_bible_sync
from creatoros.ricks_v11_renderer import RicksV11Renderer
from creatoros.tts import ExpressiveVoiceEngine, resolve_story_voice
from creatoros.web import create_app


def test_phase1_black_nle_ui_served_with_timeline_and_engines(tmp_path: Path) -> None:
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "c.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    client = TestClient(create_app(cfg))
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert "--bg: #050507;" in html
    assert "nle-stage" in html
    assert "nle-timeline-dock" in html
    assert "nle-safe-hud" in html
    assert "nleStep(" in html
    assert 'value="remotion_kit"' in html


def test_phase1_llm_surgical_scene_patch_avoids_full_rebuild_when_unneeded(tmp_path: Path, monkeypatch) -> None:
    import creatoros.llm as llm_mod
    import creatoros.ricks_v11_renderer as rr

    cfg = Settings(
        workspace_dir=tmp_path,
        db_path=tmp_path / "c.db",
        cache_dir=tmp_path / ".c",
        output_dir=tmp_path / "out",
        GEMINI_API_KEY="test-key",
    )
    ep_dir = tmp_path / "kit" / "episodes" / "ep1"
    (ep_dir / "sets").mkdir(parents=True, exist_ok=True)
    orig_set_js = "export function build(){return {anchors:{center:[0,0,0]}, update:()=>{}};}"
    (ep_dir / "sets" / "gaming_bedroom.js").write_text(orig_set_js, encoding="utf-8")
    (ep_dir / "film.json").write_text(
        json.dumps({
            "fps": 30,
            "places": {"gaming_bedroom": {"set": "gaming_bedroom", "light": "interior", "sky_kind": "clear-day"}},
            "takes": [{"id": "t1", "place": "gaming_bedroom", "stations": [{"at": {"s": 0.5}, "pos": [0.0, -2.5, 1.2], "aim": [0.0, 0.8, 0.9], "lens": 28}]}],
            "acts": [{"who": "actor_0", "at": {"s": 0.2}, "pos": [0.0, 1.1, 0.0], "pose": "stand", "face": "k:neutral", "visible": True}],
        }),
        encoding="utf-8",
    )
    script = VideoScript(
        topic="Gaming Night",
        title_candidates=["Gaming Night Trap"],
        description="d",
        hook_summary="h",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Boy plays video game all night.", scene_type=SceneType.HOOK_CARD, action="talk", story_objects=["chair"], setting="gaming_bedroom"),
            StoryboardBeat(beat_id="beat_2", narration="Hours vanish around the wall clock.", scene_type=SceneType.TIMELINE_CARD, action="walk", story_objects=["clock"], setting="gaming_bedroom"),
            StoryboardBeat(beat_id="beat_3", narration="He stares at sunrise outside.", scene_type=SceneType.OUTRO_LOOP, action="panic", story_objects=["window"], setting="gaming_bedroom"),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Boy plays"),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path="b.wav", subtitle_text="Hours vanish"),
        AlignedBeat(beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path="c.wav", subtitle_text="Sunrise shock"),
    ]

    class _FakeRouter:
        def __init__(self, settings) -> None:  # noqa: ANN001
            pass

        def complete_json(self, system: str, prompt: str) -> dict:
            return {
                "action": "game",
                "mood": "shocked",
                "add_objects": ["glowing_clock"],
                "actor_updates": [{"who": "actor_0", "pos": [0.08, 0.62, 0.0], "pose": "sit_chair", "face": "k:shock", "visible": True}],
                "camera_adjust": {"pos_delta": [0.0, -0.25, 0.1], "aim_delta": [0.0, 0.0, 0.0], "lens": 24},
                "needs_set_rebuild": False,
            }

        def close(self) -> None:
            pass

    monkeypatch.setattr(llm_mod, "LLMRouter", _FakeRouter)
    monkeypatch.setattr(RicksV11Renderer, "run_plan_gates", lambda self, ep_dir: {"passed": True, "fails": 0})
    monkeypatch.setattr(RicksV11Renderer, "run_frame_checks", lambda self, ep_dir: {"summary": {"fail": 0, "warn": 0, "pass": 3}, "rows": []})
    called_rebuild = {"cnt": 0}
    monkeypatch.setattr(rr, "generate_v11_set_js", lambda *a, **k: called_rebuild.__setitem__("cnt", called_rebuild["cnt"] + 1) or orig_set_js)

    rend = RicksV11Renderer(kit_dir=tmp_path / "kit", settings=cfg)
    info = rend.apply_scene_prompt_edit(ep_dir, script, aligned, "beat_1", "Make him look shocked and pull camera slightly back")
    assert script.beats[0].action == "game"
    assert "glowing_clock" in script.beats[0].story_objects
    assert called_rebuild["cnt"] == 0
    assert any("AI surgical" in c for c in info["changes"])
    updated = json.loads((ep_dir / "film.json").read_text(encoding="utf-8"))
    assert updated["acts"][0]["pose"] == "sit_chair"
    assert updated["acts"][0]["pos"][1] <= 0.65
    assert updated["takes"][0]["stations"][0]["lens"] == 24


def test_phase2_film_js_inkpass_grade_and_architect_card_shade(tmp_path: Path) -> None:
    import creatoros.ricks_v11_architect as arch

    film_js = Path(__file__).resolve().parents[1] / "ricksclips-v11-kit" / "templates" / "threejs_film" / "film.js"
    src = film_js.read_text(encoding="utf-8")
    assert "isSitPose" in src
    assert "ink: 0.78" in src
    assert "Storyboard InkPass" in src
    assert "GradeEffect" in src

    chk = subprocess.run(["node", "--check", str(film_js)], capture_output=True, text=True, check=False)
    assert chk.returncode == 0, chk.stderr

    script = VideoScript(
        topic="Gaming Clock Paradox",
        title_candidates=["Gaming Clock Paradox"],
        description="d",
        hook_summary="h",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="Sitting down with controller for 5 minutes.", scene_type=SceneType.HOOK_CARD, setting="gaming_bedroom", biome="gaming_bedroom", action="sit", camera="dramatic_zoom", story_objects=["gaming_rig"]),
            StoryboardBeat(beat_id="beat_2", narration="The clock hand spins past midnight.", scene_type=SceneType.TIMELINE_CARD, setting="gaming_bedroom", biome="gaming_bedroom", action="point", camera="orbit_pan", story_objects=["wall_clock"]),
            StoryboardBeat(beat_id="beat_3", narration="Three hours vanish cleanly away.", scene_type=SceneType.OUTRO_LOOP, setting="gaming_bedroom", biome="gaming_bedroom", action="panic", camera="close_up", story_objects=["monitor"]),
        ],
    )
    aligned = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path="a.wav", subtitle_text="Sitting"),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path="b.wav", subtitle_text="Clock spins"),
        AlignedBeat(beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path="c.wav", subtitle_text="Shock"),
    ]
    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "d.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="")
    film_dict, _, _ = arch.build_v11_film_package(script, aligned, settings=cfg)
    assert film_dict["post"]["ink"] >= 0.7
    assert film_dict["post"]["grade"] >= 1.0
    pl = next(iter(film_dict["places"].values()))
    assert "card_shade" in (pl.get("light_over") or {})
    seated_act = next(a for a in film_dict["acts"] if a.get("pose") == "sit_chair")
    # Forward front-lip position (~0.64m for chair_seat y=0.92m) clears 0.54m chair cushion cleanly
    assert seated_act["pos"][1] <= 0.68


def test_phase3_hinglish_voice_avoids_us_gemini_and_style_bible_sync(tmp_path: Path, monkeypatch) -> None:
    import numpy as np

    sc = VideoScript(
        topic="Brain Trick",
        title_candidates=["Brain Time Trick"],
        description="d",
        hook_summary="h",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="पाँच मिनट गेम खेलो और तीन घंटे गायब!", scene_type=SceneType.HOOK_CARD, action="sit", camera="dramatic_zoom", story_objects=["clock"]),
            StoryboardBeat(beat_id="beat_2", narration="लेकिन बस स्टॉप पर वेट करना पाँच साल जैसा लगता है।", scene_type=SceneType.TIMELINE_CARD, action="walk", camera="orbit_pan", story_objects=["bus_stop"]),
            StoryboardBeat(beat_id="beat_3", narration="क्योंकि दिमाग ध्यान से समय मापता है!", scene_type=SceneType.OUTRO_LOOP, action="point", camera="close_up", story_objects=["brain"]),
        ],
    )
    hi_spec = resolve_story_voice(sc, requested_voice="auto", language="hinglish")
    assert str(hi_spec["gemini_voice"]).startswith("edge:hi-IN-")
    en_spec = resolve_story_voice(sc, requested_voice="auto", language="en")
    assert en_spec["gemini_voice"] == "Puck"

    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "d.db", cache_dir=tmp_path / ".c", GEMINI_API_KEY="k")
    eng = ExpressiveVoiceEngine(cfg)
    called = {"gem": 0, "edge": 0}
    monkeypatch.setattr(eng, "_call_gemini_tts", lambda *a, **k: (called.__setitem__("gem", called["gem"] + 1) or np.zeros(12000, dtype=np.float32), 24000))
    monkeypatch.setattr(eng, "_call_edge_tts", lambda *a, **k: (called.__setitem__("edge", called["edge"] + 1) or np.ones(12000, dtype=np.float32) * 0.1, 24000, "hi-IN-MadhurNeural"))
    monkeypatch.setattr(eng, "_call_edge_story_per_beat", lambda *a, **k: (called.__setitem__("edge", called["edge"] + 1) or np.ones(12000, dtype=np.float32) * 0.1, 24000, "hi-IN-MadhurNeural"))
    _, prov = eng.synthesize_continuous(sc, tmp_path / "aud", voice="auto", language="hinglish")
    assert called["gem"] == 0 and called["edge"] >= 1
    assert prov.startswith("edge-tts:hi-IN-")

    ab = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=2.5, duration_sec=2.5, audio_path="a.wav", subtitle_text=sc.beats[0].narration),
        AlignedBeat(beat_id="beat_2", start_sec=2.5, end_sec=5.5, duration_sec=3.0, audio_path="b.wav", subtitle_text=sc.beats[1].narration),
        AlignedBeat(beat_id="beat_3", start_sec=5.5, end_sec=8.0, duration_sec=2.5, audio_path="c.wav", subtitle_text=sc.beats[2].narration),
    ]
    sync_rep = evaluate_style_bible_sync(sc, ab)
    assert sync_rep["passed"] is True
    assert sync_rep["opening_hook_visual"] is True
    assert sync_rep["camera_move_pct"] == 100.0


def test_phase3_remotion_kit_rollback_and_ricks_check_no_nameerror(tmp_path: Path, monkeypatch) -> None:
    import creatoros.pipeline as pipe_mod
    import creatoros.remotion_renderer as rem_mod
    import creatoros.ricks_checker as rc_mod

    cfg = Settings(workspace_dir=tmp_path, db_path=tmp_path / "d.db", cache_dir=tmp_path / ".c", output_dir=tmp_path / "out")
    work_dir = tmp_path / "work" / "job_rem"
    work_dir.mkdir(parents=True, exist_ok=True)
    narration_wav = work_dir / "narration.wav"
    narration_wav.write_bytes(b"RIFF")
    final_mp4 = work_dir / "final_video.mp4"
    script_path = work_dir / "script.json"
    aligned_path = work_dir / "aligned_beats.json"
    ass_path = work_dir / "subtitles.ass"
    ass_path.write_text("", encoding="utf-8")

    sc = VideoScript(
        topic="Remotion Test",
        title_candidates=["Remotion Test Short"],
        description="d",
        hook_summary="h",
        beats=[
            StoryboardBeat(beat_id="beat_1", narration="One strange clock ticks fast.", scene_type=SceneType.HOOK_CARD, action="sit", camera="dramatic_zoom", story_objects=["clock"]),
            StoryboardBeat(beat_id="beat_2", narration="Two worlds split in half.", scene_type=SceneType.TIMELINE_CARD, action="walk", camera="orbit_pan", story_objects=["portal"]),
            StoryboardBeat(beat_id="beat_3", narration="Three hours vanish instantly.", scene_type=SceneType.OUTRO_LOOP, action="panic", camera="close_up", story_objects=["watch"]),
        ],
    )
    ab = [
        AlignedBeat(beat_id="beat_1", start_sec=0.0, end_sec=3.0, duration_sec=3.0, audio_path=str(narration_wav), subtitle_text=sc.beats[0].narration),
        AlignedBeat(beat_id="beat_2", start_sec=3.0, end_sec=6.0, duration_sec=3.0, audio_path=str(narration_wav), subtitle_text=sc.beats[1].narration),
        AlignedBeat(beat_id="beat_3", start_sec=6.0, end_sec=9.0, duration_sec=3.0, audio_path=str(narration_wav), subtitle_text=sc.beats[2].narration),
    ]

    kit_root = tmp_path / "anim_kit"
    story_set = kit_root / "src" / "videos" / "job_rem" / "StorySet.tsx"
    story_set.parent.mkdir(parents=True, exist_ok=True)
    story_set.write_text("// BEST_TSX", encoding="utf-8")

    class _FakeRemRenderer:
        def __init__(self, settings=None) -> None:  # noqa: ANN001
            self.kit_dir = kit_root

        def render_keyframes_preview(self, *a, **k) -> dict:  # noqa: ANN001
            return {"gates": {"passed": True}}

        def prepare_project(self, *a, **k) -> Path:  # noqa: ANN001
            ov = k.get("story_set_tsx_override")
            if ov is not None:
                story_set.write_text(ov, encoding="utf-8")
            return kit_root

        def repair_story_set_from_critique(self, *a, **k) -> Path:  # noqa: ANN001
            story_set.write_text("// WORSE_TSX", encoding="utf-8")
            return kit_root

        def render_video(self, *a, **k) -> Path:  # noqa: ANN001
            out_p = a[3]
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(b"mp4-raw")
            return out_p

    scores = iter([
        {"overall_visual_score": 86, "passed": True, "flagged_beats": [{"beat_id": "beat_2", "recommended_camera": "prop_zoom"}]},
        {"overall_visual_score": 61, "passed": False, "flagged_beats": []},
        {"overall_visual_score": 61, "passed": False, "flagged_beats": []},
        {"overall_visual_score": 61, "passed": False, "flagged_beats": []},
    ])
    monkeypatch.setattr(rem_mod, "RemotionKitRenderer", _FakeRemRenderer)
    monkeypatch.setattr(pipe_mod, "evaluate_rendered_keyframes", lambda *a, **k: next(scores, {"overall_visual_score": 86, "passed": True, "flagged_beats": []}))
    monkeypatch.setattr(pipe_mod.VideoComposer, "compose", lambda self, **kw: Path(kw["out_video_path"]).write_bytes(b"final-mp4"))
    rc_called = {"ok": False}
    monkeypatch.setattr(rc_mod, "evaluate_ricks_style", lambda *a, **k: rc_called.__setitem__("ok", True) or {"score": 92, "metrics": {"camera_moving_share_pct": 80, "speech_wpm": 180}})

    pipe = VideoFactoryPipeline(cfg)
    _, _, out_crit = pipe._render_remotion_kit(
        script=sc,
        aligned_beats=ab,
        narration_wav=narration_wav,
        final_mp4=final_mp4,
        work_dir=work_dir,
        script_path=script_path,
        aligned_path=aligned_path,
        ass_path=ass_path,
        aspect_ratio=AspectRatio.SHORTS,
        effective_lang="en",
        emit=lambda *_: None,
        use_vision=True,
    )
    assert out_crit["overall_visual_score"] == 86
    assert story_set.read_text(encoding="utf-8") == "// BEST_TSX"
    assert rc_called["ok"] is True
