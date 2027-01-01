"""FFmpeg video/audio composer, subtitle burner, and 9:16 thumbnail generator."""

from __future__ import annotations

import random
import subprocess
from pathlib import Path

from creatoros.config import Settings
from creatoros.ffmpeg_utils import escape_ffmpeg_filter_path, h264_encoder_args, probe_media_duration
from creatoros.models import AlignedBeat, AspectRatio, MediaCandidate, SFXType, VideoScript
from creatoros.sfx import ensure_sfx_pack


class VideoComposer:
    """Assembles beat visuals, narration, SFX, ambient bed, and kinetic ASS subtitles."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ffmpeg = settings.resolve_ffmpeg()

    def _video_encoder_args(self) -> list[str]:
        return h264_encoder_args(self.ffmpeg, cq=15, target_bitrate="15M", maxrate="22M", bt709=True)

    def compose(
        self,
        *,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        ass_path: Path,
        out_video_path: Path,
        work_dir: Path,
        stitched_video_override: Path | None = None,
        burn_subtitles: bool = True,
        fit_video_to_audio: bool = False,
        extra_sfx_events: list[tuple[float, SFXType]] | None = None,
    ) -> Path:
        """Assemble final MP4 with loudness-normalized narration + SFX + optional burned ASS subtitles."""
        out_video_path.parent.mkdir(parents=True, exist_ok=True)
        sfx_map = ensure_sfx_pack(self.settings.sfx_dir)
        ambient_path = self.settings.sfx_dir / "ambient_pad.wav"

        if stitched_video_override is not None and stitched_video_override.exists():
            stitched_video = stitched_video_override
        else:
            # 1. Concatenate beat clips via FFmpeg concat demuxer
            concat_file = work_dir / "concat_beats.txt"
            concat_lines: list[str] = []
            for ab in aligned_beats:
                if not ab.visual_path or not Path(ab.visual_path).exists():
                    raise FileNotFoundError(f"Missing visual clip for beat {ab.beat_id}: {ab.visual_path}")
                escaped = Path(ab.visual_path).resolve().as_posix().replace("'", "'\\''")
                concat_lines.append(f"file '{escaped}'\n")
            concat_file.write_text("".join(concat_lines), encoding="utf-8")

            stitched_video = work_dir / "stitched_silent.mp4"
            concat_cmd = [
                str(self.ffmpeg),
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_file),
                "-c",
                "copy",
                str(stitched_video),
            ]
            res = subprocess.run(concat_cmd, capture_output=True, text=True, check=False)
            if res.returncode != 0:
                raise RuntimeError(f"FFmpeg concat failed: {res.stderr[-800:]}")

        # 2. Mix narration + music bed + timestamped SFX + burn ASS subtitles
        music_dir = self.settings.cache_dir / "music"
        custom_tracks = (
            sorted(list(music_dir.glob("*.mp3")) + list(music_dir.glob("*.wav")))
            if music_dir.exists()
            else []
        )
        music_mood = (getattr(script, "music_mood", "") or "").strip().lower()
        mood_tracks = [p for p in custom_tracks if music_mood and music_mood in p.stem.lower()]
        music_path = random.choice(mood_tracks or custom_tracks) if custom_tracks else ambient_path

        inputs: list[str] = ["-i", str(stitched_video), "-i", str(narration_wav)]
        has_music = music_path.exists()
        filter_parts: list[str] = (
            ["[1:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[voice][v_sc]"]
            if has_music
            else ["[1:a]aresample=48000,aformat=channel_layouts=stereo[voice]"]
        )
        mix_labels: list[str] = ["[voice]"]
        input_idx = 2

        if has_music:
            inputs.extend(["-stream_loop", "-1", "-i", str(music_path)])
            drop_filter = ""
            if len(aligned_beats) >= 4 and aligned_beats[-1].start_sec >= 5.0:
                drop_end = round(max(0.25, aligned_beats[-1].start_sec - 0.02), 3)
                drop_start = round(max(0.0, drop_end - 0.40), 3)
                drop_filter = f",volume='if(between(t,{drop_start:.3f},{drop_end:.3f}),0,1)':eval=frame"
            filter_parts.append(
                f"[{input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"volume={self.settings.ambient_volume_db}dB{drop_filter}[amb_raw]"
            )
            filter_parts.append(
                "[amb_raw][v_sc]sidechaincompress=threshold=0.04:ratio=6:attack=25:release=250[amb]"
            )
            mix_labels.append("[amb]")
            input_idx += 1

        # Add SFX cues at beat boundaries and word-anchored sub-beat cue timings
        sfx_events: list[tuple[float, SFXType]] = []
        for ab in aligned_beats:
            if ab.sfx != SFXType.NONE:
                sfx_events.append((ab.start_sec, ab.sfx))
            for rc in getattr(ab, "cues", []) or []:
                if rc.sfx != SFXType.NONE:
                    sfx_events.append((ab.start_sec + rc.t_offset_sec, rc.sfx))
        for t_ex, k_ex in (extra_sfx_events or []):
            if k_ex != SFXType.NONE and not any(abs(float(t0) - float(t_ex)) < 0.22 for t0, _ in sfx_events):
                sfx_events.append((max(0.0, float(t_ex)), k_ex))
        sfx_events.sort(key=lambda item: float(item[0]))

        for t_sec, sfx_kind in sfx_events[:32]:
            wav = sfx_map.get(sfx_kind)
            if not wav or not wav.exists():
                continue
            delay_ms = max(0, int(round(t_sec * 1000)))
            inputs.extend(["-i", str(wav)])
            filter_parts.append(
                f"[{input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"adelay={delay_ms}|{delay_ms},volume=-10dB[sfx_{input_idx}]"
            )
            mix_labels.append(f"[sfx_{input_idx}]")
            input_idx += 1

        amix_inputs = "".join(mix_labels)
        filter_parts.append(
            f"{amix_inputs}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
            f"acompressor=threshold=-20dB:ratio=3.5:attack=5:release=60:makeup=1.5dB,"
            f"loudnorm=I={self.settings.target_lufs}:TP=-1.0:LRA=5,aresample=48000[aout]"
        )

        pts_filter = ""
        pts_scale = 1.0
        if fit_video_to_audio:
            try:
                ffprobe_bin = self.settings.resolve_ffprobe()
            except FileNotFoundError:
                ffprobe_bin = self.ffmpeg.with_name("ffprobe")
            v_dur = probe_media_duration(ffprobe_bin, stitched_video)
            a_dur = probe_media_duration(ffprobe_bin, narration_wav)
            if v_dur and a_dur and v_dur > 0.2 and a_dur > 0.2 and abs(a_dur - v_dur) > 0.12:
                pts_scale = max(0.60, min(2.0, a_dur / v_dur))
                pts_filter = f"setpts={pts_scale:.6f}*PTS"

        if burn_subtitles:
            ass_escaped = escape_ffmpeg_filter_path(ass_path)
            fonts_dir = self.settings.resolve_fonts_dir()
            ass_opts = f":fontsdir='{escape_ffmpeg_filter_path(fonts_dir)}'" if fonts_dir else ""
            # Light gradient deband prevents YouTube dark-blue macro-blocking + subtle crispness on 3D edges/HUD
            prep = "deband=1thr=0.015:2thr=0.015:3thr=0.015:blur=1,unsharp=3:3:0.35:3:3:0.0"
            v_chain = (
                f"{pts_filter},{prep},ass='{ass_escaped}'{ass_opts}"
                if pts_filter
                else f"{prep},ass='{ass_escaped}'{ass_opts}"
            )
            filter_parts.append(f"[0:v]{v_chain}[vout]")
            v_map = "[vout]"
            v_codec_args = self._video_encoder_args()
        elif pts_filter and abs(pts_scale - 1.0) > 0.02:
            filter_parts.append(f"[0:v]{pts_filter}[vout]")
            v_map = "[vout]"
            v_codec_args = self._video_encoder_args()
        else:
            v_map = "0:v"
            v_codec_args = ["-c:v", "copy"]

        cmd = [
            str(self.ffmpeg),
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            v_map,
            "-map",
            "[aout]",
            *v_codec_args,
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-ar",
            "48000",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_video_path),
        ]
        mix_res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if mix_res.returncode != 0:
            raise RuntimeError(f"FFmpeg final compose failed: {mix_res.stderr[-1000:]}")
        return out_video_path

    def render_thumbnail(
        self,
        *,
        script: VideoScript,
        media_candidates: list[MediaCandidate],
        out_path: Path,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    ) -> Path:
        """Render a bold, high-contrast thumbnail PNG via Playwright."""
        import base64
        import html as html_lib
        from playwright.sync_api import sync_playwright

        out_path.parent.mkdir(parents=True, exist_ok=True)
        width, height = self.settings.dimensions(aspect_ratio.value)
        headline = html_lib.escape(script.title_candidates[0][:56])
        has_devanagari = any("\u0900" <= ch <= "\u097f" for b in script.beats for ch in b.narration)
        badge_label = "हिंदी स्टोरी" if has_devanagari else "3D ANIMATED SHORT"
        local_img = next(
            (m.local_path for m in media_candidates if m.local_path and m.media_type == "image" and Path(m.local_path).exists()),
            None,
        )
        bg_style = "background: radial-gradient(circle at 30% 25%, #1e3a5f 0%, #090d16 70%);"
        if local_img:
            b64 = base64.b64encode(Path(local_img).read_bytes()).decode("ascii")
            bg_style = (
                f"background-image: linear-gradient(180deg, rgba(5,7,12,0.35) 0%, rgba(5,7,12,0.92) 78%), "
                f"url('data:image/jpeg;base64,{b64}'); background-size: cover; background-position: center;"
            )
        html_doc = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: {width}px; height: {height}px; {bg_style}
    font-family: 'Nirmala UI', 'Segoe UI', Arial, sans-serif; color: #fff;
    display: flex; flex-direction: column; justify-content: flex-end;
    padding: 96px 76px 140px 76px;
  }}
  .tag {{
    width: fit-content; padding: 12px 24px; border-radius: 10px;
    background: #f59e0b; color: #090d16; font-weight: 900;
    font-size: 28px; letter-spacing: 2px; margin-bottom: 28px;
  }}
  h1 {{
    font-size: 86px; line-height: 1.05; font-weight: 900;
    text-shadow: 0 8px 32px rgba(0,0,0,0.9);
  }}
</style></head>
<body>
  <div class="tag">{badge_label}</div>
  <h1>{headline}</h1>
</body></html>"""

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_content(html_doc, wait_until="load")
            page.screenshot(path=str(out_path))
            browser.close()
        return out_path
