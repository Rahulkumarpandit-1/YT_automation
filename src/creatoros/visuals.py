"""Playwright 2.5D HTML/SVG motion-card renderer and media scene builder."""

from __future__ import annotations

import base64
import html
import subprocess
from pathlib import Path

from creatoros.config import Settings
from creatoros.ffmpeg_utils import h264_encoder_args
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    MediaCandidate,
    SceneType,
    StoryboardBeat,
    VideoScript,
)


def _render_card_html(
    beat: StoryboardBeat,
    *,
    width: int,
    height: int,
    beat_index: int,
    total_beats: int,
    transparent_overlay: bool = False,
    bg_image_b64: str | None = None,
) -> str:
    headline = html.escape(beat.headline or beat.scene_type.value.replace("_", " ").upper())
    subtext = html.escape(beat.subtext or "")
    stat_value = html.escape(beat.stat_value or "")
    stat_label = html.escape(beat.stat_label or "")
    progress_pct = int(((beat_index + 1) / max(1, total_beats)) * 100)
    is_shorts = height > width

    if transparent_overlay:
        bg_css = "background: transparent;"
    elif bg_image_b64:
        bg_css = (
            f"background-image: linear-gradient(180deg, rgba(9,13,22,0.72) 0%, rgba(5,7,12,0.88) 100%), "
            f"url('data:image/jpeg;base64,{bg_image_b64}'); background-size: cover; background-position: center;"
        )
    else:
        bg_css = """
        background: radial-gradient(circle at 20% 20%, #15253d 0%, #090d16 55%, #05070c 100%);
        """

    grid_html = (
        ""
        if transparent_overlay
        else """
        <div class="grid-bg"></div>
        <div class="glow-orb"></div>
        """
    )

    if transparent_overlay:
        # HUD overlay for archival media / stock clips
        center_html = f"""
        <div class="hud-top">
            <div class="pill"><span class="dot"></span>CASE FILE // 0{beat_index + 1}</div>
            <div class="progress-track"><div class="progress-fill" style="width:{progress_pct}%"></div></div>
        </div>
        <div class="hud-banner anim-up">
            <div class="hud-kicker">{headline}</div>
            <div class="hud-sub">{subtext}</div>
        </div>
        """
    elif beat.scene_type == SceneType.STAT_CALLOUT:
        center_html = f"""
        <div class="hud-top">
            <div class="pill"><span class="dot"></span>TELEMETRY // 0{beat_index + 1}</div>
            <div class="progress-track"><div class="progress-fill" style="width:{progress_pct}%"></div></div>
        </div>
        <div class="card stat-card anim-pop">
            <div class="kicker">{headline}</div>
            <div class="stat-number">{stat_value or "CRITICAL"}</div>
            <div class="stat-label">{stat_label}</div>
            <div class="divider"></div>
            <div class="subtext">{subtext}</div>
        </div>
        """
    elif beat.scene_type == SceneType.TIMELINE_CARD:
        center_html = f"""
        <div class="hud-top">
            <div class="pill"><span class="dot"></span>TIMELINE // 0{beat_index + 1}</div>
            <div class="progress-track"><div class="progress-fill" style="width:{progress_pct}%"></div></div>
        </div>
        <div class="card anim-up">
            <div class="timeline-line">
                <div class="node active"></div>
                <div class="stem"></div>
                <div class="node"></div>
            </div>
            <div class="kicker">{headline}</div>
            <div class="headline-lg">{subtext or headline}</div>
        </div>
        """
    elif beat.scene_type == SceneType.DIAGRAM_SPLIT:
        center_html = f"""
        <div class="hud-top">
            <div class="pill"><span class="dot"></span>MECHANISM // 0{beat_index + 1}</div>
            <div class="progress-track"><div class="progress-fill" style="width:{progress_pct}%"></div></div>
        </div>
        <div class="card split-card anim-up">
            <div class="kicker">{headline}</div>
            <div class="split-row">
                <div class="split-box warn"><span>CAUSE</span><p>Small Margin / Flaw</p></div>
                <div class="arrow">→</div>
                <div class="split-box accent"><span>EFFECT</span><p>System Redesign</p></div>
            </div>
            <div class="subtext">{subtext}</div>
        </div>
        """
    else:
        # hook_card or outro_loop
        badge = "OPENING BRIEF" if beat.scene_type == SceneType.HOOK_CARD else "FULL LOOP"
        center_html = f"""
        <div class="hud-top">
            <div class="pill"><span class="dot"></span>{badge} // 0{beat_index + 1}</div>
            <div class="progress-track"><div class="progress-fill" style="width:{progress_pct}%"></div></div>
        </div>
        <div class="hero anim-pop">
            <div class="accent-bar"></div>
            <h1 class="hero-title">{headline}</h1>
            <p class="hero-sub">{subtext}</p>
        </div>
        """

    pad_side = "72px" if is_shorts else "140px"
    pad_bottom = "530px" if (is_shorts and transparent_overlay) else ("440px" if is_shorts else "120px")
    title_sz = "74px" if is_shorts else "64px"
    stat_sz = "116px" if is_shorts else "104px"

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {width}px;
    height: {height}px;
    overflow: hidden;
    font-family: 'Segoe UI', 'Inter', Arial, sans-serif;
    color: #f8fafc;
    {bg_css}
  }}
  .stage {{
    position: relative;
    width: 100%;
    height: 100%;
    padding: 96px {pad_side} {pad_bottom} {pad_side};
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .grid-bg {{
    position: absolute; inset: 0;
    background-image:
      linear-gradient(to right, rgba(56, 189, 248, 0.07) 1px, transparent 1px),
      linear-gradient(to bottom, rgba(56, 189, 248, 0.07) 1px, transparent 1px);
    background-size: 64px 64px;
    animation: gridDrift 8s linear infinite;
  }}
  .glow-orb {{
    position: absolute;
    width: 680px; height: 680px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(245, 158, 11, 0.16), transparent 70%);
    top: 22%; left: 50%;
    transform: translateX(-50%);
    filter: blur(20px);
    animation: pulseGlow 4s ease-in-out infinite alternate;
  }}
  .hud-top {{
    position: relative; z-index: 2;
    display: flex; flex-direction: column; gap: 18px;
  }}
  .pill {{
    display: inline-flex; align-items: center; gap: 12px;
    width: fit-content;
    padding: 12px 22px;
    border-radius: 999px;
    background: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(56, 189, 248, 0.45);
    font-size: 24px; font-weight: 700; letter-spacing: 2px;
    color: #7dd3fc;
  }}
  .dot {{
    width: 12px; height: 12px; border-radius: 50%;
    background: #f59e0b; box-shadow: 0 0 12px #f59e0b;
  }}
  .progress-track {{
    width: 100%; height: 6px; border-radius: 99px;
    background: rgba(148, 163, 184, 0.22);
    overflow: hidden;
  }}
  .progress-fill {{
    height: 100%;
    background: linear-gradient(90deg, #38bdf8, #f59e0b);
    border-radius: 99px;
  }}
  .hero, .card {{
    position: relative; z-index: 2;
    margin: auto 0;
    padding: 48px 44px;
    border-radius: 28px;
    background: rgba(15, 23, 42, 0.82);
    border: 1px solid rgba(148, 163, 184, 0.26);
    box-shadow: 0 30px 80px rgba(0, 0, 0, 0.55);
  }}
  .accent-bar {{
    width: 96px; height: 8px; border-radius: 99px;
    background: linear-gradient(90deg, #f59e0b, #38bdf8);
    margin-bottom: 28px;
  }}
  .hero-title {{
    font-size: {title_sz};
    line-height: 1.08;
    font-weight: 800;
    letter-spacing: -1px;
    margin-bottom: 24px;
  }}
  .hero-sub, .subtext {{
    font-size: 34px;
    line-height: 1.38;
    color: #cbd5e1;
    font-weight: 500;
  }}
  .kicker {{
    font-size: 26px; font-weight: 700; letter-spacing: 2.5px;
    color: #38bdf8; text-transform: uppercase; margin-bottom: 18px;
  }}
  .stat-number {{
    font-size: {stat_sz}; font-weight: 900; line-height: 1.0;
    background: linear-gradient(90deg, #fbbf24, #f97316);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    margin-bottom: 14px;
  }}
  .stat-label {{
    font-size: 30px; font-weight: 700; color: #f8fafc; margin-bottom: 22px;
  }}
  .divider {{
    height: 2px; background: rgba(148, 163, 184, 0.22); margin-bottom: 22px;
  }}
  .headline-lg {{
    font-size: 46px; line-height: 1.25; font-weight: 700; color: #f8fafc;
  }}
  .timeline-line {{
    display: flex; align-items: center; gap: 14px; margin-bottom: 26px;
  }}
  .node {{ width: 22px; height: 22px; border-radius: 50%; border: 3px solid #38bdf8; }}
  .node.active {{ background: #f59e0b; border-color: #f59e0b; box-shadow: 0 0 18px #f59e0b; }}
  .stem {{ flex: 1; height: 4px; background: linear-gradient(90deg, #f59e0b, #38bdf8); }}
  .split-row {{
    display: flex; align-items: center; gap: 18px; margin: 18px 0 26px 0;
  }}
  .split-box {{
    flex: 1; padding: 24px; border-radius: 18px;
    background: rgba(30, 41, 59, 0.9); border: 1px solid rgba(148, 163, 184, 0.25);
  }}
  .split-box span {{ font-size: 20px; font-weight: 800; letter-spacing: 1.5px; color: #f59e0b; }}
  .split-box.accent span {{ color: #38bdf8; }}
  .split-box p {{ font-size: 28px; font-weight: 700; margin-top: 8px; color: #f8fafc; }}
  .arrow {{ font-size: 44px; font-weight: 900; color: #f59e0b; }}
  .hud-banner {{
    margin-top: auto;
    padding: 28px 34px;
    border-radius: 22px;
    background: rgba(9, 13, 22, 0.78);
    border-left: 8px solid #f59e0b;
    backdrop-filter: blur(8px);
  }}
  .hud-kicker {{ font-size: 28px; font-weight: 800; color: #fbbf24; margin-bottom: 8px; }}
  .hud-sub {{ font-size: 30px; line-height: 1.3; color: #f1f5f9; }}

  .anim-pop {{ animation: popIn 0.7s cubic-bezier(0.22, 1, 0.36, 1) forwards; }}
  .anim-up {{ animation: slideUp 0.65s cubic-bezier(0.22, 1, 0.36, 1) forwards; }}

  @keyframes popIn {{
    0% {{ opacity: 0; transform: translateY(36px) scale(0.94); }}
    100% {{ opacity: 1; transform: translateY(0) scale(1); }}
  }}
  @keyframes slideUp {{
    0% {{ opacity: 0; transform: translateY(48px); }}
    100% {{ opacity: 1; transform: translateY(0); }}
  }}
  @keyframes gridDrift {{
    0% {{ transform: translateY(0px); }}
    100% {{ transform: translateY(64px); }}
  }}
  @keyframes pulseGlow {{
    0% {{ opacity: 0.55; transform: translateX(-50%) scale(0.95); }}
    100% {{ opacity: 0.95; transform: translateX(-50%) scale(1.08); }}
  }}
</style>
</head>
<body>
  <div class="stage">
    {grid_html}
    {center_html}
  </div>
</body>
</html>
"""


class VisualRenderer:
    """Renders 2.5D animated cards via Playwright and prepares archival/stock clips."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ffmpeg = settings.resolve_ffmpeg()

    def _encoder_args(self) -> list[str]:
        return h264_encoder_args(self.ffmpeg, cq=21)

    def render_beats(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        media_candidates: list[MediaCandidate],
        visuals_dir: Path,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    ) -> list[AlignedBeat]:
        """Render one visual MP4 per beat matched to `duration_sec`."""
        from playwright.sync_api import sync_playwright

        visuals_dir.mkdir(parents=True, exist_ok=True)
        width, height = self.settings.dimensions(aspect_ratio.value)
        fps = self.settings.default_fps
        media_map = {m.asset_id: m for m in media_candidates if m.local_path}
        beat_map = {b.beat_id: b for b in script.beats}
        enc_args = self._encoder_args()

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
            page = context.new_page()

            try:
                total = len(aligned_beats)
                for idx, ab in enumerate(aligned_beats):
                    sb = beat_map[ab.beat_id]
                    cand = media_map.get(sb.media_asset_id) if sb.media_asset_id else None
                    out_mp4 = visuals_dir / f"{ab.beat_id}.mp4"

                    if (
                        cand
                        and cand.local_path
                        and Path(cand.local_path).exists()
                        and sb.scene_type in (SceneType.ARCHIVAL_MEDIA, SceneType.STOCK_CLIP)
                    ):
                        overlay_png = visuals_dir / f"{ab.beat_id}_overlay.png"
                        html_str = _render_card_html(
                            sb,
                            width=width,
                            height=height,
                            beat_index=idx,
                            total_beats=total,
                            transparent_overlay=True,
                        )
                        page.set_content(html_str, wait_until="load")
                        page.evaluate("document.getAnimations().forEach(a => { a.pause(); a.currentTime = 1200; })")
                        page.screenshot(path=str(overlay_png), omit_background=True)
                        self._compose_media_beat(
                            media_path=Path(cand.local_path),
                            media_type=cand.media_type,
                            overlay_png=overlay_png,
                            out_mp4=out_mp4,
                            duration_sec=ab.duration_sec,
                            width=width,
                            height=height,
                            fps=fps,
                            enc_args=enc_args,
                        )
                    else:
                        frames_dir = visuals_dir / f"{ab.beat_id}_frames"
                        frames_dir.mkdir(parents=True, exist_ok=True)
                        bg_b64 = None
                        if cand and cand.local_path and cand.media_type == "image" and Path(cand.local_path).exists():
                            bg_b64 = base64.b64encode(Path(cand.local_path).read_bytes()).decode("ascii")
                        html_str = _render_card_html(
                            sb,
                            width=width,
                            height=height,
                            beat_index=idx,
                            total_beats=total,
                            transparent_overlay=False,
                            bg_image_b64=bg_b64,
                        )
                        page.set_content(html_str, wait_until="load")
                        # Capture crisp 2.0s intro animation, then apply subtle drift/fade across remaining duration
                        anim_sec = min(2.0, ab.duration_sec)
                        anim_frames = max(1, int(round(anim_sec * fps)))
                        for f_idx in range(anim_frames):
                            t_ms = (f_idx / float(fps)) * 1000.0
                            page.evaluate(
                                f"document.getAnimations().forEach(a => {{ a.pause(); a.currentTime = {t_ms}; }})"
                            )
                            page.screenshot(path=str(frames_dir / f"f_{f_idx:04d}.png"))

                        self._encode_card_frames(
                            frames_dir=frames_dir,
                            anim_frames=anim_frames,
                            out_mp4=out_mp4,
                            duration_sec=ab.duration_sec,
                            width=width,
                            height=height,
                            fps=fps,
                            enc_args=enc_args,
                        )
                    ab.visual_path = str(out_mp4)
            finally:
                browser.close()
        return aligned_beats

    def _encode_card_frames(
        self,
        *,
        frames_dir: Path,
        anim_frames: int,
        out_mp4: Path,
        duration_sec: float,
        width: int,
        height: int,
        fps: int,
        enc_args: list[str],
    ) -> None:
        anim_dur = anim_frames / float(fps)
        hold_sec = max(0.0, duration_sec - anim_dur)
        # Apply subtle 1->1.025 breathing zoom + snappy 0.10s fade-in so cards never feel frozen
        vf = (
            f"tpad=stop_mode=clone:stop_duration={hold_sec + 0.1:.3f},"
            f"trim=duration={duration_sec:.3f},setpts=PTS-STARTPTS,"
            f"scale=w='trunc(iw*(1+0.025*min(t/{duration_sec:.3f},1))/2)*2':"
            f"h='trunc(ih*(1+0.025*min(t/{duration_sec:.3f},1))/2)*2':eval=frame,"
            f"crop={width}:{height}:(iw-{width})/2:(ih-{height})/2,"
            f"fade=t=in:st=0:d=0.10"
        )
        cmd = [
            str(self.ffmpeg),
            "-y",
            "-framerate",
            str(fps),
            "-i",
            str(frames_dir / "f_%04d.png"),
            "-vf",
            vf,
            "-r",
            str(fps),
            *enc_args,
            str(out_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg card encode failed: {res.stderr[-800:]}")

    def _compose_media_beat(
        self,
        *,
        media_path: Path,
        media_type: str,
        overlay_png: Path,
        out_mp4: Path,
        duration_sec: float,
        width: int,
        height: int,
        fps: int,
        enc_args: list[str],
    ) -> None:
        total_frames = max(1, int(round(duration_sec * fps)))
        if media_type == "image":
            # Smooth Ken Burns zoom on dark blurred ambient frame + crisp HUD overlay
            filter_complex = (
                f"[0:v]split=2[bg_src][fg_src];"
                f"[bg_src]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=24:4,eq=brightness=-0.22,"
                f"loop=loop=-1:size=1:start=0,trim=duration={duration_sec:.3f},setpts=PTS-STARTPTS[bg];"
                f"[fg_src]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black@0,format=rgba,"
                f"zoompan=z='min(zoom+0.0008,1.10)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={total_frames}:s={width}x{height}:fps={fps}[fg];"
                f"[bg][fg]overlay=0:0:shortest=1[base];"
                f"[base][1:v]overlay=0:0:shortest=1[out]"
            )
            cmd = [
                str(self.ffmpeg),
                "-y",
                "-i",
                str(media_path),
                "-loop",
                "1",
                "-t",
                f"{duration_sec:.3f}",
                "-i",
                str(overlay_png),
                "-filter_complex",
                filter_complex,
                "-map",
                "[out]",
                "-t",
                f"{duration_sec:.3f}",
                "-r",
                str(fps),
                *enc_args,
                str(out_mp4),
            ]
        else:
            filter_complex = (
                f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},fps={fps}[base];"
                f"[base][1:v]overlay=0:0:shortest=1[out]"
            )
            cmd = [
                str(self.ffmpeg),
                "-y",
                "-stream_loop",
                "-1",
                "-t",
                f"{duration_sec:.3f}",
                "-i",
                str(media_path),
                "-loop",
                "1",
                "-t",
                f"{duration_sec:.3f}",
                "-i",
                str(overlay_png),
                "-filter_complex",
                filter_complex,
                "-map",
                "[out]",
                "-an",
                "-t",
                f"{duration_sec:.3f}",
                "-r",
                str(fps),
                *enc_args,
                str(out_mp4),
            ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg media beat failed: {res.stderr[-800:]}")
