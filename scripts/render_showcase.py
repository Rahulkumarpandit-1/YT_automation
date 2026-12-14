"""Hand-crafted Ricks-Clips-style showcase Short rendered directly via CreatorOS 3D engine."""
from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from creatoros.config import Settings
from creatoros.models import (
    ActionCue,
    AlignedBeat,
    AspectRatio,
    CharacterSpec,
    SceneType,
    SFXType,
    StoryboardBeat,
    VideoScript,
)
from creatoros.cartoon_visuals import CartoonRenderer


def _build_showcase_script() -> VideoScript:
    rick = CharacterSpec(
        name="Rick",
        character_style="pill_stickman",
        hair_style="spiky",
        outfit_color="#7c3aed",
        shirt_style="hoodie",
        skin_tone="cartoon_white",
    )
    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration="Everyone uses teleportation to skip traffic, until I noticed the counter.",
            caption="Everyone uses teleportation, until I noticed the counter.",
            scene_type=SceneType.HOOK_CARD,
            headline="TELEPORTS TODAY",
            setting="workshop_lab",
            scene_palette="noir_night",
            weather="clear",
            shot_type="character_scene",
            staging="center_object",
            camera="dramatic_zoom",
            action="hold_coffee",
            mood="worried",
            prop="coffee_cup",
            prop_text="TELEPORTS TODAY",
            story_objects=["glass_pod", "led_counter"],
            sfx=SFXType.IMPACT,
            cast=[rick],
            cues=[],
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration="Every morning I stepped into the pod with my coffee.",
            caption="Every morning I stepped into the pod...",
            scene_type=SceneType.TIMELINE_CARD,
            setting="city_avenue",
            scene_palette="warm_day",
            weather="clear",
            shot_type="character_scene",
            staging="center_object",
            camera="tracking_shot",
            action="walk",
            mood="happy",
            prop="coffee_cup",
            story_objects=["glass_pod"],
            sfx=SFXType.WHOOSH,
            cast=[rick],
            cues=[],
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration="A bright cyan flash hit, and I appeared in Tokyo in one second.",
            caption="A cyan flash hit—and I was in Tokyo!",
            scene_type=SceneType.TIMELINE_CARD,
            setting="city_avenue",
            scene_palette="noir_night",
            weather="rain",
            shot_type="character_scene",
            staging="dramatic_reveal",
            camera="impact_shake",
            action="recoil",
            mood="shocked",
            story_objects=["glass_pod"],
            sfx=SFXType.IMPACT,
            cast=[rick],
            cues=[ActionCue(trigger_phrase="flash", actor=0, action="recoil", mood="shocked", camera="impact_shake", prop_fx="flash")],
        ),
        StoryboardBeat(
            beat_id="beat_4",
            narration="Then my head started throbbing. Wait, why did the machine need bio-ink?",
            caption="Why did the machine need BIO-INK?!",
            scene_type=SceneType.TIMELINE_CARD,
            setting="apartment_room",
            scene_palette="tension_red",
            weather="clear",
            shot_type="character_scene",
            staging="center_object",
            camera="close_up",
            action="headache_grip",
            mood="pain",
            sfx=SFXType.IMPACT,
            cast=[rick],
            cues=[],
        ),
        StoryboardBeat(
            beat_id="beat_5",
            narration="I checked the classified blueprint. It does not move your body at all.",
            caption="CLASSIFIED: It doesn't move your body!",
            scene_type=SceneType.TIMELINE_CARD,
            headline="TELEPORT MK II",
            subtext="SCAN -> DELETE -> REPRINT",
            prop_text="CLASSIFIED",
            setting="workshop_lab",
            scene_palette="noir_night",
            weather="clear",
            shot_type="cutaway_blueprint",
            staging="center_object",
            camera="prop_zoom",
            action="point",
            mood="shocked",
            sfx=SFXType.POP,
            cast=[rick],
            cues=[],
        ),
        StoryboardBeat(
            beat_id="beat_6",
            narration="It scans your atoms, prints a clone in Tokyo, and deletes the original!",
            caption="It prints a clone... and DELETES you!",
            scene_type=SceneType.TIMELINE_CARD,
            setting="workshop_lab",
            scene_palette="tension_red",
            weather="clear",
            shot_type="character_scene",
            staging="dramatic_reveal",
            camera="dutch_tilt",
            action="panic",
            mood="shocked",
            story_objects=["glass_pod", "led_counter"],
            sfx=SFXType.IMPACT,
            cast=[rick],
            cues=[],
        ),
        StoryboardBeat(
            beat_id="beat_7",
            narration="And the worst part? My app just asked me to rate the trip!",
            caption="My app asked me to rate the trip!",
            scene_type=SceneType.OUTRO_LOOP,
            setting="field_greenery",
            scene_palette="warm_day",
            weather="clear",
            shot_type="character_scene",
            staging="center_object",
            camera="two_shot",
            action="facepalm",
            mood="embarrassed",
            prop_text="HOW WAS YOUR TRIP?",
            story_objects=["rating_card"],
            sfx=SFXType.DING,
            cast=[rick],
            cues=[],
        ),
    ]
    return VideoScript(
        topic="What If Teleportation Deleted Your Original?",
        title_candidates=["What If Teleportation Deleted Your Original?"],
        description="Hand-crafted Ricks-Clips-style 3D Shorts showcase.",
        hashtags=["#shorts", "#animation"],
        hook_summary="Teleportation counter mystery",
        loop_bridge="Until I noticed the counter...",
        pinned_comment="Would you still step into the pod?",
        style_profile="alt_world",
        beats=beats,
    )


async def _synth_tts(text: str, out_mp3: Path) -> None:
    import edge_tts
    comm = edge_tts.Communicate(text, voice="en-US-GuyNeural", rate="+8%")
    await comm.save(str(out_mp3))


def main() -> None:
    cfg = Settings()
    out_dir = Path("output/ricks_clips_showcase")
    vis_dir = out_dir / "visuals"
    aud_dir = out_dir / "audio"
    vis_dir.mkdir(parents=True, exist_ok=True)
    aud_dir.mkdir(parents=True, exist_ok=True)

    script = _build_showcase_script()
    aligned: list[AlignedBeat] = []
    t = 0.0
    for b in script.beats:
        mp3 = aud_dir / f"{b.beat_id}.mp3"
        asyncio.run(_synth_tts(b.narration, mp3))
        ffprobe = "ffprobe"
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(mp3)],
            capture_output=True, text=True, check=True,
        )
        dur = max(1.8, float(probe.stdout.strip()))
        aligned.append(AlignedBeat(
            beat_id=b.beat_id,
            start_sec=t,
            end_sec=t + dur,
            duration_sec=dur,
            audio_path=str(mp3),
            cues=[],
        ))
        t += dur

    renderer = CartoonRenderer(cfg)
    ff = str(renderer.ffmpeg)
    aud_txt = out_dir / "aud_concat.txt"
    aud_txt.write_text("\n".join(f"file '{Path(ab.audio_path).resolve().as_posix()}'" for ab in aligned), encoding="utf-8")
    aud_only = out_dir / "audio_only.wav"
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(aud_txt), "-ar", "44100", "-ac", "1", str(aud_only)], check=True)

    aligned_out = renderer.render_beats(script=script, aligned_beats=aligned, narration_wav=aud_only, visuals_dir=vis_dir, aspect_ratio=AspectRatio.SHORTS)

    concat_txt = out_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{Path(ab.video_path).resolve().as_posix()}'" for ab in aligned_out), encoding="utf-8")
    vid_only = out_dir / "video_only.mp4"
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(vid_only)], check=True)

    final_mp4 = Path("output/ricks_clips_showcase.mp4")
    subprocess.run([
        ff, "-y", "-loglevel", "error",
        "-i", str(vid_only), "-i", str(aud_only),
        "-c:v", "copy", "-c:a", "aac", "-shortest",
        str(final_mp4),
    ], check=True)
    print("DONE:", final_mp4.resolve())


if __name__ == "__main__":
    main()
