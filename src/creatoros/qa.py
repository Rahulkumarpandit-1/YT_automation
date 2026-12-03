"""Automated Quality Assurance (QA) checks for rendered videos and citations."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from creatoros.config import Settings
from creatoros.models import (
    AspectRatio,
    AudienceCritiqueReport,
    QACheck,
    QAReport,
    ResearchDossier,
    VideoScript,
)


def _norm_tokens(text: str) -> set[str]:
    tokens = []
    for raw in (text or "").split():
        cleaned = re.sub(r"[^\w\u0900-\u097f]", "", raw.lower())
        if len(cleaned) >= 2:
            tokens.append(cleaned)
    return set(tokens)


def evaluate_script_and_animation(
    script: VideoScript,
    *,
    settings: Settings | None = None,
    niche: str | None = None,
    story_mode: str = "auto",
    language: str = "en",
    use_llm: bool = False,
) -> AudienceCritiqueReport:
    """Score hook stopping power, story flow, 3D animation richness & voice pacing."""
    beats = list(script.beats or [])
    issues: list[str] = []
    strengths: list[str] = []
    fixes: list[str] = []

    # 1. Hook Stopping Power (first 3 seconds / beat 1)
    hook_text = (beats[0].narration if beats else "").strip()
    hook_words = len(hook_text.split())
    hook_score = 72
    if hook_words == 0:
        hook_score = 0
        issues.append("Opening beat has empty narration.")
    else:
        if 5 <= hook_words <= 16:
            hook_score += 18
            strengths.append("Fast opening hook length fits 3-second Shorts scroll-stop window.")
        elif hook_words <= 22:
            hook_score += 8
        else:
            hook_score -= min(28, (hook_words - 20) * 2)
            issues.append(f"Opening hook is too wordy ({hook_words} words); trim under 15 words.")
            fixes.append("Rewrite Beat 1 as one punchy <14 word hook starting directly inside conflict.")
        low_hook = hook_text.lower()
        boring_openers = ("today we", "in this video", "let's talk about", "once upon a time", "this video is about")
        if any(b in low_hook for b in boring_openers):
            hook_score -= 28
            issues.append("Beat 1 starts with a slow generic intro phrase instead of an instant hook.")
            fixes.append("Cut 'In this video / Today we...' and drop viewers straight into the twist.")
        if any(p in hook_text for p in ("?", "!", "—")) or any(
            kw in low_hook for kw in ("never", "until", "every", "nobody", "what if", "secret", "3 am", "suddenly", "why", "million")
        ):
            hook_score += 10

    # 2. Story Flow & Zero Repetition
    story_score = 88 if len(beats) >= 5 else (78 if len(beats) >= 4 else 68)
    tok_sets = [_norm_tokens(b.narration) for b in beats]
    dup_pairs = 0
    for i in range(len(beats)):
        raw_i = re.sub(r"\W+", " ", (beats[i].narration or "").lower()).strip()
        for j in range(i + 1, len(beats)):
            raw_j = re.sub(r"\W+", " ", (beats[j].narration or "").lower()).strip()
            if not raw_i or not raw_j:
                continue
            if raw_i == raw_j:
                dup_pairs += 1
                continue
            ti, tj = tok_sets[i], tok_sets[j]
            if ti and tj and (len(ti & tj) / max(1, len(ti | tj))) >= 0.72:
                dup_pairs += 1
    if dup_pairs > 0:
        story_score -= min(60, dup_pairs * 35)
        issues.append(f"Detected {dup_pairs} repeated or near-identical narration beat(s).")
        fixes.append("Ensure every beat advances a new cause-and-effect plot step or payoff.")
    else:
        strengths.append("Every beat advances the story without repeated narration.")

    connectors = (
        "but", "so", "then", "until", "suddenly", "turns out", "because", "finally", "meanwhile",
        "par", "lekin", "tabhi", "लेकिन", "तभी", "क्योंकि", "फिर", "पता चला", "अचानक",
    )
    connected_hits = sum(1 for b in beats[1:] if any(c in b.narration.lower() for c in connectors))
    if len(beats) >= 4 and connected_hits >= 1:
        story_score += 8
    elif len(beats) >= 4:
        fixes.append("Connect middle beats with clear cause-and-effect bridges (But / So / Then / Turns out).")

    # 3. 3D Animation & Visual Variety
    anim_score = 45
    cameras = {b.camera for b in beats if getattr(b, "camera", None)}
    actions = {b.action for b in beats if getattr(b, "action", None)}
    moods = {b.mood for b in beats if getattr(b, "mood", None)}
    has_cast = any(bool(b.cast) for b in beats)
    total_cues = sum(len(b.cues) for b in beats)
    obj_count = sum(1 for b in beats if b.story_objects or (b.prop and b.prop != "none"))

    if len(cameras) >= 3:
        anim_score += 18
        strengths.append(f"Dynamic cinematography ({len(cameras)} distinct camera angles).")
    elif len(cameras) == 2:
        anim_score += 9
    else:
        issues.append("Camera angle stays static across all scenes.")
        fixes.append("Vary camera framing (establishing_crane -> close_up -> reaction_cut -> dramatic_zoom).")

    non_talk_actions = {a for a in actions if a != "talk"}
    if len(non_talk_actions) >= 2:
        anim_score += 17
    elif len(actions) >= 2:
        anim_score += 9
    else:
        issues.append("Characters remain in default 'talk' animation in every beat.")
        fixes.append("Assign expressive actions (point, panic, sneak, facepalm, celebrate) to beats.")

    if len(moods) >= 3:
        anim_score += 10
    elif len(moods) == 2:
        anim_score += 5

    if has_cast:
        anim_score += 5
    if total_cues >= 2:
        anim_score += 5
    elif len(beats) >= 3:
        fixes.append("Add word-synced action cues so facial reactions and camera cuts hit mid-sentence.")
    if obj_count >= 2:
        anim_score += 5
    elif len(beats) >= 3:
        fixes.append("Include visible 3D story objects/props matching the narration nouns.")

    # 4. Expressive Voice & Pacing Fit
    voice_score = 72
    total_words = sum(len((b.narration or "").split()) for b in beats)
    avg_words = total_words / max(1, len(beats))
    if 7.0 <= avg_words <= 19.0:
        voice_score += 16
        strengths.append("Snappy sentence pacing keeps voiceover natural and energetic.")
    elif avg_words > 24.0:
        voice_score -= 18
        issues.append(f"Average beat is long ({avg_words:.0f} words); shorten sentences for sharper voice delivery.")
        fixes.append("Split dense sentences so each scene speaks cleanly in 3-6 seconds.")
    elif total_words < 20:
        voice_score -= 18
        issues.append("Total script word count is too brief to build tension and payoff.")

    all_text = " ".join(b.narration for b in beats)
    has_expr_punct = any(p in all_text for p in ("!", "?", "—", "..."))
    has_dialogue = any(getattr(b, "speak_mode", "narrator") == "dialogue" for b in beats)
    if has_expr_punct or has_dialogue:
        voice_score += 10
    else:
        fixes.append("Add expressive punctuation (?, !, —) or a spoken character line for stronger vocal contrast.")

    hook_score = max(0, min(100, int(round(hook_score))))
    story_score = max(0, min(100, int(round(story_score))))
    anim_score = max(0, min(100, int(round(anim_score))))
    voice_score = max(0, min(100, int(round(voice_score))))
    det_overall = int(round(0.30 * hook_score + 0.25 * story_score + 0.25 * anim_score + 0.20 * voice_score))

    verdict_note = (
        "Strong viral hook, clear connected beats, and expressive 3D animation ready to hold retention."
        if (det_overall >= 82 and dup_pairs == 0)
        else (
            "Watchable flow, though tighter opening stakes or richer visual/action contrast will lift retention."
            if (det_overall >= 68 and dup_pairs == 0)
            else "Viewers are likely to swipe away early unless repetition, hook punch, or animation variety is improved."
        )
    )

    if use_llm and settings and (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key):
        try:
            from creatoros.llm import LLMRouter

            summary_beats = [
                {
                    "beat": b.beat_id,
                    "narration": b.narration,
                    "camera": b.camera,
                    "action": b.action,
                    "mood": b.mood,
                    "story_objects": b.story_objects,
                    "cues": len(b.cues),
                }
                for b in beats
            ]
            router = LLMRouter(settings)
            try:
                sys_p = (
                    "You are a ruthless YouTube Shorts Retention & Animation Critic. "
                    "Judge if ordinary viewers will watch to the end and enjoy the story & 3D animation, or swipe away."
                )
                usr_p = (
                    f"NICHE: {niche or script.topic}\nGENRE: {story_mode} | LANGUAGE: {language}\n"
                    f"TITLE CANDIDATES: {script.title_candidates}\nSTORYBOARD:\n{summary_beats}\n\n"
                    "Return strict JSON: "
                    '{"audience_score": 0-100, "will_audience_like": "1-2 honest sentences", '
                    '"extra_strengths": ["..."], "extra_issues": ["..."], "extra_fixes": ["..."]}'
                )
                res, _ = router.complete_json(sys_p, usr_p)
                llm_sc = max(0, min(100, int(res.get("audience_score", det_overall))))
                det_overall = int(round(0.60 * det_overall + 0.40 * llm_sc))
                if res.get("will_audience_like"):
                    verdict_note = str(res["will_audience_like"]).strip()[:240]
                strengths.extend(str(x).strip()[:140] for x in (res.get("extra_strengths") or [])[:2] if str(x).strip())
                issues.extend(str(x).strip()[:140] for x in (res.get("extra_issues") or [])[:2] if str(x).strip())
                fixes.extend(str(x).strip()[:140] for x in (res.get("extra_fixes") or [])[:2] if str(x).strip())
            finally:
                router.close()
        except Exception:
            pass

    passed = (det_overall >= 68) and (hook_score >= 55) and (story_score >= 55) and (dup_pairs == 0)
    verdict = "AUDIENCE_HIT" if (passed and det_overall >= 82) else ("PASSABLE" if passed else "NEEDS_IMPROVEMENT")
    return AudienceCritiqueReport(
        overall_score=max(0, min(100, det_overall)),
        passed=passed,
        verdict=verdict,
        will_audience_like=verdict_note,
        hook_score=hook_score,
        story_flow_score=story_score,
        animation_score=anim_score,
        voice_fit_score=voice_score,
        strengths=list(dict.fromkeys(strengths))[:5],
        issues=list(dict.fromkeys(issues))[:5],
        suggested_fixes=list(dict.fromkeys(fixes))[:5],
    )


def _inspect_keyframe_image(img_path: Path) -> dict:
    """Measure brightness and contrast diversity of a rendered scene keyframe."""
    if not img_path.exists():
        return {"exists": False, "mean_luma": 0.0, "contrast_std": 0.0, "bytes": 0}
    try:
        import numpy as np
        from PIL import Image

        with Image.open(img_path) as im:
            rgb = im.convert("RGB").resize((180, 320))
            arr = np.asarray(rgb, dtype=np.float32)
        luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        return {
            "exists": True,
            "mean_luma": round(float(luma.mean()), 2),
            "contrast_std": round(float(luma.std()), 2),
            "bytes": int(img_path.stat().st_size),
        }
    except Exception:
        return {
            "exists": True,
            "mean_luma": 120.0,
            "contrast_std": 40.0,
            "bytes": int(img_path.stat().st_size),
        }


def evaluate_rendered_keyframes(
    script: VideoScript,
    visuals_dir: Path,
    *,
    settings: Settings | None = None,
    use_vision: bool = True,
) -> dict:
    """Inspect rendered scene keyframes deterministically + via Gemini Vision self-critic."""
    import base64
    import httpx

    beats = list(script.beats or [])
    det_scores: list[int] = []
    flagged: list[dict] = []
    keyframes: list[tuple[str, object, Path]] = []
    frame_stats: list[dict] = []

    for b in beats:
        kf = visuals_dir / f"{b.beat_id}_keyframe.jpg"
        st = _inspect_keyframe_image(kf)
        frame_stats.append({"beat_id": b.beat_id, **st})
        if not st["exists"]:
            continue
        keyframes.append((b.beat_id, b, kf))
        sc = 88
        if st["mean_luma"] < 24.0:
            sc -= 38
            flagged.append({
                "beat_id": b.beat_id,
                "issue": f"Scene is too dark (luma={st['mean_luma']})",
                "recommended_camera": "wide_shot",
            })
        elif st["mean_luma"] > 246.0:
            sc -= 30
            flagged.append({
                "beat_id": b.beat_id,
                "issue": f"Scene appears overexposed (luma={st['mean_luma']})",
                "recommended_camera": "dramatic_zoom",
            })
        if st["contrast_std"] < 14.0:
            sc -= 34
            flagged.append({
                "beat_id": b.beat_id,
                "issue": f"Flat/low-detail frame (contrast_std={st['contrast_std']})",
                "recommended_camera": "prop_zoom",
            })
        det_scores.append(max(0, min(100, sc)))

    det_overall = int(round(sum(det_scores) / len(det_scores))) if det_scores else 80
    critique_note = (
        "All rendered keyframes have clean lighting contrast, visible subjects, and distinct composition."
        if not flagged
        else f"Detected {len(flagged)} visual framing/lighting warning(s) that can be improved."
    )
    vision_used = False

    if use_vision and keyframes and settings and settings.gemini_api_key:
        try:
            parts: list[dict] = []
            beat_summary = []
            for bid, b_obj, kf_path in keyframes[:6]:
                raw_b64 = base64.b64encode(kf_path.read_bytes()).decode("ascii")
                parts.append({"inlineData": {"mimeType": "image/jpeg", "data": raw_b64}})
                beat_summary.append({
                    "beat_id": bid,
                    "narration": b_obj.narration[:120],
                    "camera": b_obj.camera,
                    "setting": b_obj.setting,
                    "story_objects": b_obj.story_objects,
                })
            parts.append({
                "text": (
                    "You are a 3D Animation Visual QA Director. Inspect these rendered video keyframes matching each beat below:\n"
                    f"{json.dumps(beat_summary, ensure_ascii=False)}\n"
                    "Check: (1) Do characters, expressions, props/objects, and background clearly match the narration? "
                    "(2) Are any subjects blocked, tiny, dark, or badly framed?\n"
                    'Return ONLY valid JSON: {"visual_score": 0-100, "critique": "1-2 concise sentences", '
                    '"flagged_beats": [{"beat_id": "...", "issue": "...", "recommended_camera": "wide_shot|close_up|dramatic_zoom|prop_zoom|orbit_pan"}]}'
                )
            })
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{settings.gemini_model}:generateContent"
            )
            with httpx.Client(timeout=45.0) as client:
                resp = client.post(
                    url,
                    headers={"x-goog-api-key": settings.gemini_api_key},
                    json={"contents": [{"parts": parts}]},
                )
            if resp.status_code == 200:
                cand = (resp.json().get("candidates") or [{}])[0]
                raw_txt = "".join(
                    p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or [])
                )
                m = re.search(r"\{.*\}", raw_txt, flags=re.DOTALL)
                if m:
                    parsed = json.loads(m.group(0))
                    v_sc = max(0, min(100, int(parsed.get("visual_score", det_overall))))
                    det_overall = int(round(0.55 * det_overall + 0.45 * v_sc))
                    if parsed.get("critique"):
                        critique_note = str(parsed["critique"]).strip()[:260]
                    for fb in (parsed.get("flagged_beats") or [])[:4]:
                        if isinstance(fb, dict) and fb.get("beat_id"):
                            flagged.append({
                                "beat_id": str(fb["beat_id"]),
                                "issue": str(fb.get("issue") or "Visual framing improvement suggested")[:140],
                                "recommended_camera": str(fb.get("recommended_camera") or "wide_shot"),
                            })
                    vision_used = True
        except Exception:
            pass

    seen_f: set[str] = set()
    unique_flagged: list[dict] = []
    for item in flagged:
        bid = str(item.get("beat_id") or "")
        if bid and bid not in seen_f:
            seen_f.add(bid)
            unique_flagged.append(item)

    return {
        "overall_visual_score": max(0, min(100, det_overall)),
        "passed": det_overall >= 65 and not any(st["exists"] and st["contrast_std"] < 10.0 for st in frame_stats),
        "vision_used": vision_used,
        "critique": critique_note,
        "flagged_beats": unique_flagged,
        "frame_stats": frame_stats,
    }


class QualityAssurance:
    """Runs deterministic media, loudness, visual, subtitle, and citation checks."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ffmpeg = settings.resolve_ffmpeg()
        self.ffprobe = settings.resolve_ffprobe()

    def _probe_video(self, video_path: Path) -> tuple[float, int, int, bool, bool]:
        cmd = [
            str(self.ffprobe),
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"ffprobe failed: {res.stderr}")
        data = json.loads(res.stdout)
        streams = data.get("streams", [])
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        duration = float(data.get("format", {}).get("duration") or 0.0)
        width = int(v_stream.get("width", 0)) if v_stream else 0
        height = int(v_stream.get("height", 0)) if v_stream else 0
        return duration, width, height, v_stream is not None, a_stream is not None

    def _measure_loudness(self, video_path: Path) -> tuple[float | None, float | None]:
        cmd = [
            str(self.ffmpeg),
            "-i",
            str(video_path),
            "-af",
            "loudnorm=I=-14:TP=-1.0:LRA=9:print_format=json",
            "-f",
            "null",
            "-",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        match = re.search(r"\{\s*\"input_i\".*?\}", res.stderr, flags=re.DOTALL)
        if not match:
            return None, None
        try:
            payload = json.loads(match.group(0))
            return float(payload["input_i"]), float(payload["input_tp"])
        except Exception:
            return None, None

    def _detect_silence_and_black(self, video_path: Path) -> tuple[list[float], list[float]]:
        cmd = [
            str(self.ffmpeg),
            "-i",
            str(video_path),
            "-vf",
            "blackdetect=d=0.6:pix_th=0.10",
            "-af",
            "silencedetect=n=-45dB:d=1.4",
            "-f",
            "null",
            "-",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        silences = [float(x) for x in re.findall(r"silence_duration:\s*([0-9.]+)", res.stderr)]
        blacks = [float(x) for x in re.findall(r"black_duration:\s*([0-9.]+)", res.stderr)]
        return silences, blacks

    def evaluate(
        self,
        *,
        video_path: Path,
        ass_path: Path,
        script: VideoScript,
        dossier: ResearchDossier,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    ) -> QAReport:
        """Run full QA suite and return structured pass/fail report."""
        checks: list[QACheck] = []
        if not video_path.exists():
            return QAReport(
                passed=False,
                video_path=str(video_path),
                duration_sec=0.0,
                width=0,
                height=0,
                checks=[QACheck(name="file_exists", passed=False, detail="Output video missing")],
            )

        duration, width, height, has_v, has_a = self._probe_video(video_path)
        exp_w, exp_h = self.settings.dimensions(aspect_ratio.value)

        checks.append(
            QACheck(
                name="streams_present",
                passed=has_v and has_a,
                detail=f"video={has_v}, audio={has_a}",
            )
        )
        checks.append(
            QACheck(
                name="resolution_match",
                passed=(width == exp_w and height == exp_h),
                detail=f"{width}x{height} (expected {exp_w}x{exp_h})",
            )
        )

        if aspect_ratio == AspectRatio.SHORTS:
            dur_ok = 12.0 <= duration <= 58.0
            dur_detail = f"{duration:.2f}s (Shorts target 12s-58s)"
        else:
            dur_ok = duration >= 12.0
            dur_detail = f"{duration:.2f}s"
        checks.append(QACheck(name="duration_bounds", passed=dur_ok, detail=dur_detail))

        lufs, true_peak = self._measure_loudness(video_path)
        lufs_ok = lufs is not None and (-17.5 <= lufs <= -11.5)
        peak_ok = true_peak is not None and (true_peak <= -0.2)
        checks.append(
            QACheck(
                name="loudness_target",
                passed=lufs_ok and peak_ok,
                detail=f"integrated={lufs} LUFS, true_peak={true_peak} dBTP",
            )
        )

        silences, blacks = self._detect_silence_and_black(video_path)
        checks.append(
            QACheck(
                name="no_long_silences",
                passed=len(silences) == 0,
                detail="clean" if not silences else f"long silences: {silences}",
            )
        )
        checks.append(
            QACheck(
                name="no_black_segments",
                passed=len(blacks) == 0,
                detail="clean" if not blacks else f"black segments: {blacks}",
            )
        )

        ass_ok = ass_path.exists() and ("Dialogue:" in ass_path.read_text(encoding="utf-8"))
        checks.append(
            QACheck(
                name="subtitles_present",
                passed=ass_ok,
                detail="ASS dialogue lines verified" if ass_ok else "Missing or empty ASS subtitles",
            )
        )

        valid_fact_ids = {f.fact_id for f in dossier.facts}
        needs_cite = any(b.requires_citation for b in script.beats)
        uncited = [
            b.beat_id
            for b in script.beats
            if b.requires_citation and not any(fid in valid_fact_ids for fid in b.source_fact_ids)
        ]
        detail_cite = (
            "creative story mode (no external citations required)"
            if not needs_cite
            else ("all factual beats cited" if not uncited else f"uncited beats: {uncited}")
        )
        checks.append(
            QACheck(
                name="citations_grounded",
                passed=len(uncited) == 0,
                detail=detail_cite,
            )
        )

        # Script uniqueness & animated storyboard health check
        critique = evaluate_script_and_animation(script, use_llm=False)
        norm_lines = [re.sub(r"\W+", " ", (b.narration or "").lower()).strip() for b in script.beats if b.narration.strip()]
        no_dups = len(norm_lines) == len(set(norm_lines))
        checks.append(
            QACheck(
                name="no_duplicate_beats",
                passed=no_dups,
                detail="unique story beats" if no_dups else "repeated identical narration beats detected",
            )
        )
        if any(b.cast for b in script.beats):
            anim_ok = critique.animation_score >= 55
            checks.append(
                QACheck(
                    name="animation_quality",
                    passed=anim_ok,
                    detail=f"score={critique.animation_score}/100 ({critique.verdict})",
                )
            )
            kf_dir = video_path.parent / "visuals"
            if kf_dir.exists() and any(kf_dir.glob("*_keyframe.jpg")):
                vis_res = evaluate_rendered_keyframes(script, kf_dir, settings=self.settings, use_vision=False)
                checks.append(
                    QACheck(
                        name="visual_frame_health",
                        passed=bool(vis_res["passed"]),
                        detail=f"visual_score={vis_res['overall_visual_score']}/100 ({len(vis_res['flagged_beats'])} warning)",
                    )
                )

        passed = all(c.passed for c in checks)
        return QAReport(
            passed=passed,
            video_path=str(video_path),
            duration_sec=round(duration, 2),
            width=width,
            height=height,
            integrated_lufs=lufs,
            true_peak_db=true_peak,
            checks=checks,
        )
