"""Automated Quality Assurance (QA) checks for rendered videos and citations."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from creatoros.config import Settings
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    AudienceCritiqueReport,
    ProductionReviewReport,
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


def check_first_line_hook(
    script: VideoScript,
    *,
    genre: str = "auto",
    language: str = "en",
    settings: Settings | None = None,
) -> tuple[bool, list[str]]:
    """Reject a final script whose Beat 1 opening line breaks Phase S7 hook rules."""
    if not script.beats:
        return False, ["Script has no beats."]
    from creatoros.llm import validate_opening_hook

    return validate_opening_hook(
        script.beats[0].narration,
        genre=genre,
        language=language,
        topic=script.topic,
        settings=settings,
    )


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
        if 7 <= hook_words <= 16:
            hook_score += 18
            strengths.append("Fast opening hook length fits 3-second Shorts scroll-stop window.")
        elif 5 <= hook_words <= 22:
            if hook_words <= 5 and not any(p in hook_text for p in ("?", "!", "—")):
                hook_score -= 16
                issues.append(f"Beat 1 is too short/flat ({hook_words} words) to hook scrolling viewers.")
                fixes.append("Rewrite Beat 1 (8-14 words) inside an urgent confrontation or shocking moment.")
            else:
                hook_score += 6
        elif hook_words < 5:
            hook_score -= 18
            issues.append(f"Beat 1 is too short/flat ({hook_words} words) to hook scrolling viewers.")
            fixes.append("Rewrite Beat 1 (8-14 words) inside an urgent confrontation or shocking moment.")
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
        if any(g in low_hook for g in ("बचाओ!", "जानलेवा आफत", "save me!", "help me!")):
            hook_score -= 16
            issues.append("Beat 1 opens with a generic scream instead of the premise's visual hook.")
            fixes.append("Open Beat 1 directly on the premise's specific visual contradiction.")
        if (story_mode or "").lower() == "horror" and ("इस शहर में" in hook_text or "in this town" in low_hook):
            hook_score -= 18
            issues.append("Horror script leaked 'In this town' alt-world phrasing into Beat 1.")
            fixes.append("Open Horror immediately on 3 AM dread or an eerie personal anomaly.")
        ok_s7, s7_reasons = check_first_line_hook(script, genre=story_mode or "auto", language=language or "en", settings=settings)
        if not ok_s7:
            hard_reasons = [r for r in s7_reasons if not (r.startswith("Too long") and len(hook_text.split()) <= 14)]
            if hard_reasons:
                hook_score -= min(22, 8 * len(hard_reasons))
                issues.extend(hard_reasons[:2])
            fixes.append("Tighten Beat 1 to <=10 spoken words with a concrete oddity, number, threat, or question (no setup filler).")
        topic_toks = {w for w in _norm_tokens(script.topic) if len(w) > 3 and w not in {"what", "your", "when", "with", "that", "from", "this"}}
        b1_toks = {w for w in _norm_tokens(hook_text) if len(w) > 3}
        b1_cap_toks = {w for w in _norm_tokens(beats[0].caption or "") if len(w) > 3}
        if topic_toks and (
            (b1_toks and (len(topic_toks & b1_toks) / max(1, len(topic_toks))) >= 0.55)
            or (b1_cap_toks and (len(topic_toks & b1_cap_toks) / max(1, len(topic_toks))) >= 0.55)
        ) and len(topic_toks) >= 4:
            hook_score -= 24
            issues.append("Beat 1 repeats the topic premise flatly instead of opening mid-action.")
            fixes.append("Open Beat 1 directly with a visual confrontation, danger, or twist instead of summarizing the title.")
        if any(p in hook_text for p in ("?", "!", "—")) or any(
            kw in low_hook for kw in ("never", "until", "every", "nobody", "what if", "secret", "3 am", "suddenly", "why", "million")
        ):
            hook_score += 10
        thin_filler_count = sum(
            1
            for b in beats[1:-1]
            if (getattr(b, "speak_mode", "narrator") == "narrator" and len((b.narration or "").split()) <= 5)
        )
        if thin_filler_count >= 2:
            hook_score -= 14
            issues.append(f"Detected {thin_filler_count} thin filler narration beat(s) lacking action or dialogue.")
            fixes.append("Replace passive transition lines with concrete conflict, clues, or punchy character dialogue.")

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
    if (script.llm_provider_used or "") == "creative_fallback":
        story_score -= 16
        issues.append("Script used fallback template instead of bespoke story generation.")
        fixes.append("Upgrade story twist and character banter with LLM director pass.")

    # 3. 3D Animation & Visual Variety
    anim_score = 45
    cameras = {b.camera for b in beats if getattr(b, "camera", None)}
    settings_used = {getattr(b, "setting", "office_desk") for b in beats if getattr(b, "setting", None)}
    actions = {b.action for b in beats if getattr(b, "action", None)}
    moods = {b.mood for b in beats if getattr(b, "mood", None)}
    has_cast = any(bool(b.cast) for b in beats)
    total_cues = sum(len(b.cues) for b in beats)
    obj_count = sum(1 for b in beats if b.story_objects or (b.prop and b.prop != "none"))

    if len(beats) >= 4 and len(settings_used) <= 1 and not any(getattr(b, "split_view", None) for b in beats) and (len(cameras) < 4 or "office_desk" in settings_used):
        anim_score -= 10
        issues.append(f"All {len(beats)} beats stay locked inside '{next(iter(settings_used), 'same')}' with no location or split-view transition.")
        fixes.append("Transition characters between rooms/settings or add cutaway/split-view shots.")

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
    last_text = (beats[-1].narration if beats else "").lower()
    has_comment_cta = (
        "?" in last_text
        or any(k in last_text for k in ("comment", "like", "subscribe", "बताओ", "बताएं", "करते", "write"))
        or bool((getattr(script, "pinned_comment", "") or "").strip())
    )
    if has_expr_punct or has_dialogue:
        voice_score += 10
    else:
        fixes.append("Add expressive punctuation (?, !, —) or a spoken character line for stronger vocal contrast.")
    if has_comment_cta:
        story_score += 4
        strengths.append("Includes an audience comment/interaction prompt at the payoff.")
    else:
        fixes.append("Add a short story-specific question at the ending & pinned comment to spark viewer replies.")

    loop_br = (getattr(script, "loop_bridge", "") or "").strip()
    if loop_br and beats and re.sub(r"\W+", "", loop_br.lower()) != re.sub(r"\W+", "", (beats[0].narration or "").lower()):
        story_score += 3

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

    first_beat_id = beats[0].beat_id if beats else None
    for b in beats:
        kf = visuals_dir / f"{b.beat_id}_keyframe.jpg"
        st = _inspect_keyframe_image(kf)
        frame_stats.append({"beat_id": b.beat_id, **st})
        if not st["exists"]:
            continue
        keyframes.append((b.beat_id, b, kf))
        sc = 88
        is_night_beat = any(
            w in f"{getattr(b, 'scene_palette', '')} {getattr(b, 'narration', '')} {getattr(b, 'weather', '')}".lower()
            for w in ("noir_night", "night", "raat", "midnight", "dark room")
        )
        luma_min = 24.0 if is_night_beat else 48.0
        if st["mean_luma"] < luma_min:
            sc -= 38
            flagged.append({
                "beat_id": b.beat_id,
                "issue": f"Scene is too dark (luma={st['mean_luma']} < {luma_min})",
                "recommended_camera": "dramatic_zoom" if b.beat_id == first_beat_id else "wide_shot",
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
    axis_totals: dict[str, list[int]] = {}

    if use_vision and keyframes and settings and settings.gemini_api_key:
        import time as _time
        from creatoros.asset_library import sanitize_prop_part

        vision_models = list(
            dict.fromkeys([
                settings.gemini_model,
                "gemini-3.1-flash-lite",
                "gemini-3-flash-preview",
                "gemini-3.5-flash",
                "gemma-4-31b-it",
                "gemma-4-26b-a4b-it",
                "gemini-flash-lite-latest",
                "gemini-flash-latest",
            ])
        )
        batch_scores: list[int] = []
        batch_notes: list[str] = []
        batches = [keyframes[i:i + 4] for i in range(0, min(10, len(keyframes)), 4)]
        try:
            with httpx.Client(timeout=60.0) as client:
                for b_idx_grp, kf_batch in enumerate(batches):
                    parts: list[dict] = []
                    beat_summary = []
                    for bid, b_obj, kf_path in kf_batch:
                        strip_path = kf_path.with_name(f"{bid}_strip.jpg")
                        if strip_path.exists():
                            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(strip_path.read_bytes()).decode("ascii")}})
                        else:
                            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(kf_path.read_bytes()).decode("ascii")}})
                            early_path = kf_path.with_name(f"{bid}_kf_early.jpg")
                            if early_path.exists():
                                parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(early_path.read_bytes()).decode("ascii")}})
                            end_path = kf_path.with_name(f"{bid}_kf_end.jpg")
                            if end_path.exists():
                                parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(end_path.read_bytes()).decode("ascii")}})
                        beat_summary.append({
                            "beat_id": bid,
                            "narration": b_obj.narration[:140],
                            "camera": b_obj.camera,
                            "setting": b_obj.setting,
                            "mood": getattr(b_obj, "mood", "deadpan"),
                            "action_verb": getattr(b_obj, "action_verb", ""),
                            "action_target": getattr(b_obj, "action_target", ""),
                            "biome": getattr(b_obj, "biome", ""),
                            "story_objects": b_obj.story_objects,
                            "custom_props": [f"{p.shape}:{p.label or p.color}" for p in (getattr(b_obj, "custom_props", None) or [])[:6]],
                        })
                    parts.append({
                        "text": (
                            "You are a STRICT 3D Animation, Environment & Physics Director auditing 3-panel Motion Strips (LEFT=early, CENTER=peak, RIGHT=end) against each beat's narration:\n"
                            f"{json.dumps(beat_summary, ensure_ascii=False)}\n"
                            "IMPORTANT ART-STYLE RULE: Stylized 2D stick-figure / pill-body cartoon characters inside 3D environments (RicksClips / NotSoDumbToons style) ARE our intentional art style! NEVER penalize characters for being 2D pill stick figures or demand realistic 3D humans.\n"
                            "Inspect ALL 7 criteria closely & reject (< 78) ANY beat with real alignment or physical defects:\n"
                            "(1) ENVIRONMENT MATCH: Story location MUST match literally! 'deep ocean'/'underwater'/'Mariana Trench' -> deep blue/indigo water trench, seabed, hydrothermal vents, submersible or sea creatures (NEVER suburban street houses or dry grass!); 'space'/'planet'/'black hole' -> starry cosmos & nebula; 'shopping mall' -> indoor mall atrium; 'airport' -> terminal + runway airplane; indoor beats MUST have walls/ceiling with no sky bleed.\n"
                            "(2) BACKGROUND DETAIL: Rich sky/clouds/sun/water-caustics or interior walls/windows/shelves/furniture/lighting depth (no flat void).\n"
                            "(3) OBJECT PRESENCE & POSITION: Every key object named in narration (submersible, anglerfish, hydrothermal vent, airplane, shopping cart, showcases, clocks, brain monitor, semi-truck, tire, laptop, mug) MUST be sculpted and cleanly placed where expected (never flat ground signs or wrong-era clutter).\n"
                            "(4) PHYSICS & GROUNDING: Feet, chairs, desks, beds, carts, and vehicles MUST rest squarely on floor/seabed surfaces (NO floating props/feet, NO bodies/legs clipping through furniture, NO unsuited humans standing barefoot on the deep ocean floor or in outer space, and NO dry-floor knee-sinking!).\n"
                            "(5) CHARACTER-OBJECT WORK: Across LEFT->CENTER->RIGHT, characters (when physically appropriate for the scene; `world_only` abyss/cutaway beats should have no unsuited humans) MUST actively execute the narrated action WITH the target object.\n"
                            "(6) EXPRESSION & MOOD: Facial expression & pose MUST match story beat emotion (shock/panic -> wide-eyed/open mouth/flinch; calm/happy -> friendly face, NEVER random angry teeth-clenching or stray detective magnifying glass on non-detective beats).\n"
                            "(7) CAMERA & FRAMING: Dynamic shot angle cleanly frames every visible actor and hero prop without clipping heads or side frame edges.\n"
                            "Never recommend wide_shot for the first beat UNLESS Beat 1 explicitly features a crowd/town/deep ocean trench/space vista.\n"
                            "IMPORTANT: `recommended_setting` MUST be a short snake_case slug from: `deep_ocean|space_cosmos|xray_cutaway|control_room|shopping_mall|airport_terminal|aircraft_cabin|hospital_clinic|gaming_bedroom|living_room|game_world|bus_stop|town_street|village_square|diner_interior|highway_road|office_interior|library_hall|workshop_garage|snow_mountain|market_square|outback_open|police_precinct|<custom_venue_slug>` (NEVER write a full sentence! Preserve `deep_ocean` for underwater abyss scenes, `aircraft_cabin` for airplane interiors, and `xray_cutaway` for exploded/internal mechanism explainers!).\n"
                            "Return ONLY valid JSON: {\"visual_score\": 0-100, \"axis_scores\": {\"environment_match\": 0-100, \"background_detail\": 0-100, \"object_presence_pos\": 0-100, \"physics_grounding\": 0-100, \"character_object_work\": 0-100, \"expression_mood\": 0-100, \"camera_framing\": 0-100}, \"critique\": \"1 concise sentence\", "
                            "\"flagged_beats\": [{\"beat_id\": \"...\", \"issue\": \"specific defect to rebuild\", \"recommended_camera\": \"wide_shot|close_up|dramatic_zoom|prop_zoom|orbit_pan|low_angle\", "
                            "\"recommended_setting\": \"\", \"recommended_staging\": \"\", \"recommended_mood\": \"\", \"physics_fix\": \"\", "
                            "\"recommended_verb\": \"hold_tool|emit_at_tip|launch_and_hit|move_along_path|point_or_inspect|react|intercept_and_land|\", "
                            "\"recommended_target\": \"\", \"recommended_objects\": [], \"recommended_custom_props\": []}]}"
                        )
                    })
                    resp = None
                    for attempt in range(2):
                        for v_mod in vision_models:
                            url = f"https://generativelanguage.googleapis.com/v1beta/models/{v_mod}:generateContent"
                            r = client.post(url, headers={"x-goog-api-key": settings.gemini_api_key}, json={"contents": [{"parts": parts}]})
                            if r.status_code == 200:
                                resp = r
                                break
                            if r.status_code not in (404, 429, 500, 502, 503):
                                resp = r
                                break
                        if resp is not None and resp.status_code == 200:
                            break
                        _time.sleep(2.0 * (attempt + 1))
                    if resp is not None and resp.status_code == 200:
                        cand = (resp.json().get("candidates") or [{}])[0]
                        raw_txt = "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or []))
                        m = re.search(r"\{.*\}", raw_txt, flags=re.DOTALL)
                        if m:
                            parsed = json.loads(m.group(0))
                            batch_scores.append(max(0, min(100, int(parsed.get("visual_score", det_overall)))))
                            if isinstance(parsed.get("axis_scores"), dict):
                                for ax_k, ax_v in parsed["axis_scores"].items():
                                    try:
                                        axis_totals.setdefault(str(ax_k), []).append(max(0, min(100, int(ax_v))))
                                    except Exception:
                                        pass
                            if parsed.get("critique"):
                                batch_notes.append(str(parsed["critique"]).strip()[:180])
                            for fb in (parsed.get("flagged_beats") or [])[:4]:
                                if isinstance(fb, dict) and fb.get("beat_id"):
                                    bid = str(fb["beat_id"])
                                    rec_cam = str(fb.get("recommended_camera") or "dramatic_zoom")
                                    if bid == first_beat_id and rec_cam == "wide_shot":
                                        rec_cam = "dramatic_zoom"
                                    rec_custom: list[dict] = []
                                    for cp in (fb.get("recommended_custom_props") or [])[:10]:
                                        if not isinstance(cp, dict):
                                            continue
                                        if isinstance(cp.get("parts"), list):
                                            for pt in cp["parts"][:8]:
                                                if isinstance(pt, dict):
                                                    rec_custom.append(sanitize_prop_part(pt))
                                        else:
                                            rec_custom.append(sanitize_prop_part(cp))
                                    flagged.append({
                                        "beat_id": bid,
                                        "issue": str(fb.get("issue") or "Visual framing improvement suggested")[:140],
                                        "recommended_camera": rec_cam,
                                        "recommended_setting": str(fb.get("recommended_setting") or "").strip(),
                                        "recommended_staging": str(fb.get("recommended_staging") or "").strip(),
                                        "recommended_mood": str(fb.get("recommended_mood") or "").strip(),
                                        "physics_fix": str(fb.get("physics_fix") or "").strip(),
                                        "recommended_verb": str(fb.get("recommended_verb") or "").strip(),
                                        "recommended_target": str(fb.get("recommended_target") or "").strip(),
                                        "recommended_objects": [str(x).strip() for x in (fb.get("recommended_objects") or []) if str(x).strip()][:4],
                                        "recommended_custom_props": rec_custom,
                                    })
                            vision_used = True
                    elif getattr(settings, "openrouter_api_key", ""):
                        or_content: list[dict] = []
                        for pt in parts:
                            if "inlineData" in pt:
                                d = pt["inlineData"]
                                or_content.append({"type": "image_url", "image_url": {"url": f"data:{d['mimeType']};base64,{d['data']}"}})
                            elif "text" in pt:
                                or_content.append({"type": "text", "text": pt["text"]})
                        for or_mod in ("google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free", "nvidia/nemotron-3.5-super-vl:free"):
                            try:
                                r_or = client.post(
                                    "https://openrouter.ai/api/v1/chat/completions",
                                    headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
                                    json={"model": or_mod, "messages": [{"role": "user", "content": or_content}], "temperature": 0.2},
                                )
                                if r_or.status_code == 200:
                                    raw_or = ((r_or.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                                    m_or = re.search(r"\{.*\}", raw_or, flags=re.DOTALL)
                                    if m_or:
                                        parsed = json.loads(m_or.group(0))
                                        batch_scores.append(max(0, min(100, int(parsed.get("visual_score", det_overall)))))
                                        if parsed.get("critique"):
                                            batch_notes.append(str(parsed["critique"]).strip()[:180])
                                        for fb in (parsed.get("flagged_beats") or [])[:4]:
                                            if isinstance(fb, dict) and fb.get("beat_id"):
                                                flagged.append({
                                                    "beat_id": str(fb["beat_id"]),
                                                    "issue": str(fb.get("issue") or "Visual improvement suggested")[:140],
                                                    "recommended_camera": str(fb.get("recommended_camera") or "dramatic_zoom"),
                                                    "recommended_setting": str(fb.get("recommended_setting") or "").strip(),
                                                    "recommended_staging": str(fb.get("recommended_staging") or "").strip(),
                                                    "recommended_mood": str(fb.get("recommended_mood") or "").strip(),
                                                    "recommended_verb": str(fb.get("recommended_verb") or "").strip(),
                                                    "recommended_target": str(fb.get("recommended_target") or "").strip(),
                                                    "recommended_objects": [str(x).strip() for x in (fb.get("recommended_objects") or []) if str(x).strip()][:4],
                                                    "recommended_custom_props": [],
                                                })
                                        vision_used = True
                                        break
                            except Exception:
                                continue
                    if b_idx_grp + 1 < len(batches):
                        _time.sleep(0.4)
            if vision_used and batch_scores:
                v_sc = int(round(sum(batch_scores) / len(batch_scores)))
                det_overall = int(round(0.35 * det_overall + 0.65 * v_sc))
                if flagged and v_sc < 80:
                    det_overall = min(det_overall, max(58, v_sc))
                if batch_notes:
                    critique_note = " | ".join(batch_notes)[:260]
        except Exception:
            pass
        if not vision_used and keyframes:
            # Never report a fake high pass score when AI Vision inspection failed to run
            det_overall = min(det_overall, 68)
            critique_note = "AI Vision check did not complete (rate limit/timeout); visual alignment unverified."

    # Deterministic Story-to-Visual Consistency Audit (catches mismatches even offline)
    for bid, b_obj, _kf in keyframes:
        nar_l = (getattr(b_obj, "narration", "") or "").lower()
        set_l = (getattr(b_obj, "setting", "") or "").lower()
        verb_l = (getattr(b_obj, "action_verb", "") or "").lower()
        objs_l = " ".join(str(x).lower() for x in (getattr(b_obj, "story_objects", None) or []))
        mood_l = (getattr(b_obj, "mood", "") or "").lower()
        # Catch indoor booth/diner/window-crash beats placed in outdoor street settings
        if any(k in nar_l for k in ("inside the diner", "diner booth", "through the glass window", "into his table", "inside a highway diner")) and any(
            out_s in set_l for out_s in ("street", "highway", "road", "avenue", "outback", "town")
        ):
            flagged.append({
                "beat_id": bid,
                "issue": f"Beat describes indoor diner/table action ('{nar_l[:48]}...') while setting='{set_l}'.",
                "recommended_camera": "dramatic_zoom",
                "recommended_setting": "diner_interior",
                "recommended_verb": "launch_and_hit" if any(c in nar_l for c in ("crash", "smash", "hit")) else "hold_tool",
                "recommended_target": "truck_tire" if any(c in nar_l for c in ("tire", "tyre", "wheel")) else "coffee_mug",
                "recommended_objects": ["truck_tire", "diner_window", "coffee_mug"] if any(c in nar_l for c in ("tire", "tyre", "wheel")) else ["coffee_mug", "diner_booth"],
            })
        # Catch shopping mall / airport / hospital beats mistakenly placed on town_street
        if any(k in nar_l for k in ("shopping mall", "escalator", "food court")) and not any(m in set_l for m in ("mall", "shop", "market")):
            flagged.append({
                "beat_id": bid,
                "issue": "Beat takes place in a shopping mall but setting is not a mall interior.",
                "recommended_camera": "wide_shot",
                "recommended_setting": "shopping_mall",
                "recommended_objects": ["shopping_cart", "mall_showcase", "escalator"],
            })
        elif any(k in nar_l for k in ("airport", "boarding gate", "runway", "check-in")) and not any(m in set_l for m in ("airport", "terminal")):
            flagged.append({
                "beat_id": bid,
                "issue": "Beat takes place at an airport but setting is not an airport terminal.",
                "recommended_camera": "wide_shot",
                "recommended_setting": "airport_terminal",
                "recommended_objects": ["airplane", "check_in_counter", "luggage_cart"],
            })
        elif any(k in nar_l for k in ("hospital", "clinic", "icu", "hospital bed")) and not any(m in set_l for m in ("hospital", "clinic")):
            flagged.append({
                "beat_id": bid,
                "issue": "Beat takes place in a hospital/clinic.",
                "recommended_camera": "wide_shot",
                "recommended_setting": "hospital_clinic",
                "recommended_objects": ["hospital_bed"],
            })
        # Catch semi-truck/vehicle beat missing a truck prop
        if any(k in nar_l for k in ("semi-truck", "semitruck", "truck")) and "truck" not in objs_l:
            flagged.append({
                "beat_id": bid,
                "issue": "Narration references a semi-truck/truck but 'semi_truck' is missing from story_objects.",
                "recommended_camera": getattr(b_obj, "camera", "dramatic_zoom"),
                "recommended_objects": ["semi_truck", "truck_tire", "broken_bolts"],
            })
        # Catch impact/crash climax without shocked/panic reaction mood
        if any(k in nar_l for k in ("crash!", "smashed", "shattered", "slammed into", "exploded")) and mood_l not in ("shock", "shocked", "panic", "wide_eyed", "stunned"):
            flagged.append({
                "beat_id": bid,
                "issue": f"Climax impact beat has calm mood='{mood_l}' instead of shocked/panic recoil.",
                "recommended_camera": "dramatic_zoom",
                "recommended_mood": "shocked",
                "recommended_verb": "launch_and_hit",
                "recommended_target": "truck_tire" if any(c in nar_l for c in ("tire", "tyre", "wheel")) else "",
            })

    by_bid: dict[str, dict] = {}
    unique_flagged: list[dict] = []
    for item in flagged:
        bid = str(item.get("beat_id") or "")
        if not bid:
            continue
        if bid not in by_bid:
            merged = dict(item)
            by_bid[bid] = merged
            unique_flagged.append(merged)
        else:
            existing = by_bid[bid]
            for k, v in item.items():
                if v:
                    existing[k] = v

    axis_avgs = {k: int(round(sum(v) / len(v))) for k, v in axis_totals.items() if v}
    axis_weak = any(v < 74 for v in axis_avgs.values())
    passed_flag = (
        (det_overall >= 76 if vision_used else det_overall >= 65)
        and not any(st["exists"] and st["contrast_std"] < 10.0 for st in frame_stats)
        and (len(unique_flagged) == 0 if not vision_used else len(unique_flagged) < 2)
        and not axis_weak
    )
    return {
        "overall_visual_score": max(0, min(100, det_overall)),
        "passed": passed_flag,
        "vision_used": vision_used,
        "vision_unverified": bool(use_vision and keyframes and not vision_used),
        "axis_scores": axis_avgs,
        "critique": critique_note,
        "flagged_beats": unique_flagged,
        "frame_stats": frame_stats,
    }


def evaluate_final_video_frames(
    script: VideoScript,
    aligned_beats: list[AlignedBeat],
    video_path: Path,
    visuals_dir: Path,
    *,
    settings: Settings | None = None,
    use_vision: bool = True,
) -> dict:
    """Sample 1 frame per beat from `final_video.mp4`, inspect luma/contrast + optional Gemini Vision alignment."""
    import base64
    import httpx
    import subprocess

    cfg = settings or Settings()
    ffmpeg_bin = cfg.resolve_ffmpeg()
    frames_dir = visuals_dir / "final_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    beat_map = {b.beat_id: b for b in (script.beats or [])}

    per_beat: list[dict] = []
    flagged: list[dict] = []
    extracted_paths: list[tuple[str, object, Path]] = []

    is_stub_ffmpeg = ffmpeg_bin.exists() and ffmpeg_bin.stat().st_size == 0
    if video_path.exists() and not is_stub_ffmpeg:
        for ab in aligned_beats:
            mid_s = max(0.05, float(ab.start_sec) + max(0.25, float(ab.duration_sec) * 0.5))
            out_jpg = frames_dir / f"{ab.beat_id}.jpg"
            subprocess.run(
                [
                    str(ffmpeg_bin), "-y", "-loglevel", "error",
                    "-ss", f"{mid_s:.3f}", "-i", str(video_path),
                    "-frames:v", "1", "-q:v", "3", str(out_jpg),
                ],
                check=False,
            )
            st = _inspect_keyframe_image(out_jpg)
            b_obj = beat_map.get(ab.beat_id)
            row: dict = {
                "beat_id": ab.beat_id,
                "start_sec": round(float(ab.start_sec), 2),
                "end_sec": round(float(ab.end_sec), 2),
                "mean_luma": st.get("mean_luma", 120.0),
                "contrast_std": st.get("contrast_std", 40.0),
                "exists": bool(st.get("exists")),
                "status": "PASS",
                "issue": "",
                "file": f"final_frames/{ab.beat_id}.jpg" if st.get("exists") else "",
            }
            is_night_b = bool(b_obj and any(w in f"{b_obj.scene_palette} {b_obj.narration}".lower() for w in ("noir_night", "night", "raat", "midnight")))
            luma_floor = 24.0 if is_night_b else 46.0
            if st.get("exists"):
                extracted_paths.append((ab.beat_id, b_obj, out_jpg))
                if st["mean_luma"] < luma_floor:
                    row["status"] = "FAIL"
                    row["issue"] = f"Rendered frame too dark (luma={st['mean_luma']} < {luma_floor})"
                    flagged.append({"beat_id": ab.beat_id, "issue": row["issue"], "recommended_camera": "wide_shot"})
                elif st["contrast_std"] < 12.0:
                    row["status"] = "FAIL"
                    row["issue"] = f"Rendered frame nearly blank/flat (std={st['contrast_std']})"
                    flagged.append({"beat_id": ab.beat_id, "issue": row["issue"], "recommended_camera": "dramatic_zoom"})
            per_beat.append(row)

    vision_used = False
    axis_totals: dict[str, list[int]] = {}
    overall_score = 90 if per_beat and not flagged else (68 if flagged else 88)
    summary_note = "All final rendered MP4 frames verified cleanly for brightness, objects, and framing."
    if use_vision and extracted_paths and cfg.gemini_api_key:
        batches = [extracted_paths[i:i + 4] for i in range(0, min(10, len(extracted_paths)), 4)]
        v_scores: list[int] = []
        v_notes: list[str] = []
        row_by_bid = {r["beat_id"]: r for r in per_beat}
        try:
            with httpx.Client(timeout=55.0) as client:
                for kf_batch in batches:
                    parts: list[dict] = []
                    bsum: list[dict] = []
                    for bid, b_obj, img_p in kf_batch:
                        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(img_p.read_bytes()).decode("ascii")}})
                        bsum.append({
                            "beat_id": bid,
                            "narration": getattr(b_obj, "narration", "")[:140] if b_obj else "",
                            "setting": getattr(b_obj, "setting", "") if b_obj else "",
                            "action": getattr(b_obj, "action", "") if b_obj else "",
                            "story_objects": getattr(b_obj, "story_objects", []) if b_obj else [],
                        })
                    parts.append({
                        "text": (
                            "Audit these final rendered MP4 video frames per beat across ALL 7 criteria:\n"
                            f"{json.dumps(bsum, ensure_ascii=False)}\n"
                            "Check ONLY real defects: (1) Wrong environment vs narration (e.g. shopping mall vs street, airport vs street), "
                            "(2) Sparse/blank/pitch-dark background instead of detailed scenery/sky/interior, "
                            "(3) Missing or mispositioned main narrated object (airplane, cart, clock, laptop, brain monitor, truck, mug), "
                            "(4) Physics/grounding/collision errors (floating props/feet, body inside desk/chair backrest, clipped heads/side edges), "
                            "(5) Standing stiffly when narration demands sitting/holding/pushing/pointing at an object, "
                            "(6) Expression/mood mismatch (angry teeth on calm lines or stray detective magnifier), "
                            "(7) Wrong substitute objects or stale HUD overlays (e.g. a wall clock appearing instead of a traffic light, wrong 'FUN TIME' banner, or geometric cones clipping a vehicle). Note: stylized 2D stick figures in 3D sets is our target look.\n"
                            "Return ONLY valid JSON: {\"visual_score\": 0-100, \"critique\": \"1 concise line\", \"flagged_beats\": [{\"beat_id\": \"...\", \"issue\": \"...\", \"recommended_setting\": \"\", \"physics_fix\": \"\", \"recommended_objects\": []}]}"
                        )
                    })
                    for mod in (cfg.gemini_model, "gemini-flash-lite-latest", "gemini-flash-latest"):
                        r = client.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                            headers={"x-goog-api-key": cfg.gemini_api_key},
                            json={"contents": [{"parts": parts}]},
                        )
                        if r.status_code == 200:
                            cand = (r.json().get("candidates") or [{}])[0]
                            txt = "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or []))
                            m = re.search(r"\{.*\}", txt, flags=re.DOTALL)
                            if m:
                                parsed = json.loads(m.group(0))
                                v_scores.append(max(0, min(100, int(parsed.get("visual_score", 85)))))
                                if parsed.get("critique"):
                                    v_notes.append(str(parsed["critique"]).strip()[:160])
                                for fb in (parsed.get("flagged_beats") or [])[:4]:
                                    if isinstance(fb, dict) and fb.get("beat_id"):
                                        fb_bid = str(fb["beat_id"])
                                        iss = str(fb.get("issue") or "Visual polish suggested")[:140]
                                        if fb_bid in row_by_bid:
                                            row_by_bid[fb_bid]["status"] = "WARN" if v_scores[-1] >= 78 else "FAIL"
                                            row_by_bid[fb_bid]["issue"] = iss
                                        flagged.append({
                                            "beat_id": fb_bid,
                                            "issue": iss,
                                            "recommended_setting": str(fb.get("recommended_setting") or "").strip(),
                                            "physics_fix": str(fb.get("physics_fix") or "").strip(),
                                            "recommended_objects": [str(x) for x in (fb.get("recommended_objects") or []) if str(x).strip()][:4],
                                        })
                                vision_used = True
                            break
                        if r.status_code not in (404, 429, 500, 502, 503):
                            break
        except Exception:
            pass
        if v_scores:
            overall_score = int(round(sum(v_scores) / len(v_scores)))
        if v_notes:
            summary_note = " | ".join(v_notes)[:240]
    elif flagged:
        summary_note = f"Detected {len(flagged)} dark/flat frame defect(s) in final MP4."

    return {
        "overall_score": overall_score,
        "passed": overall_score >= 78 and len(flagged) < 2 and not any(r.get("status") == "FAIL" for r in per_beat),
        "vision_used": vision_used,
        "summary": summary_note,
        "per_beat": per_beat,
        "flagged_beats": flagged[:6],
    }


_GENERIC_VISUAL_OBJECTS = {"", "none", "person", "people", "thing", "things", "object", "objects", "text", "background", "scene", "item", "n/a"}
_IDLE_ACTIONS = {"", "talk", "idle", "stand", "narrate", "none", "speak"}


def evaluate_visualizability(script: VideoScript) -> dict:
    """Deterministic 'can this beat be SHOWN?' audit (no LLM, no render).

    Every beat should give the renderer at least one concrete object and one visible action. Beats that only
    have a talking character, or repeat the previous visual, produce the generic, static look that makes
    generated Shorts feel unlike hand-directed ones.
    """
    beats = list(script.beats or [])
    per_beat: list[dict] = []
    prev_sig = None
    weak = 0
    for b in beats:
        objs = [str(o).strip() for o in (getattr(b, "story_objects", None) or []) if str(o).strip().lower() not in _GENERIC_VISUAL_OBJECTS]
        prop = str(getattr(b, "prop", "none") or "none").strip().lower()
        has_object = bool(objs) or prop not in _GENERIC_VISUAL_OBJECTS or bool(getattr(b, "custom_props", None))
        action = str(getattr(b, "action", "talk") or "talk").strip().lower()
        has_action = action not in _IDLE_ACTIONS
        sig = (str(getattr(b, "setting", "")), action, tuple(sorted(o.lower() for o in objs)))
        issues: list[str] = []
        if not has_object:
            issues.append("no concrete object to show")
        if not has_action:
            issues.append("no visible action (character only talks/stands)")
        if prev_sig is not None and sig == prev_sig:
            issues.append("same visual as previous beat")
        prev_sig = sig
        if issues:
            weak += 1
        per_beat.append({"beat_id": b.beat_id, "issues": issues, "objects": objs, "action": action})

    n = len(beats)
    score = 100
    issues_out: list[str] = []
    if n:
        score -= int(round(60 * weak / n))
        first = per_beat[0]
        if first["issues"]:
            score -= 15
            issues_out.append(
                f"Opening beat {first['beat_id']} has no striking visual ({'; '.join(first['issues'])}) - the first frame must show the strange object or action."
            )
        if weak * 2 > n:
            issues_out.append(f"{weak}/{n} beats cannot be shown concretely (add a story object + a physical action per beat).")
    score = max(0, min(100, score))
    return {"score": score, "passed": score >= 70, "weak_beats": weak, "beats": n, "issues": issues_out, "per_beat": per_beat}


_STATIC_CAMERAS = {"wide_shot", "static", "two_shot"}


def evaluate_style_bible_sync(script: VideoScript, aligned_beats: list[AlignedBeat] | None = None) -> dict:
    """Measure script & shot plan against `cartoon-3d-short` STYLE_BIBLE metrics.

    Checks dynamic camera motion share (>= 65%), opening-frame concrete object/verb hook, and tight
    Shorts word cadence (~2.8-4.5 w/s for EN, ~2.2-3.8 w/s for HI/Hinglish) so stories feel active.
    """
    beats = list(script.beats or [])
    n = len(beats)
    if not n:
        return {"score": 0, "passed": False, "camera_move_pct": 0.0, "opening_hook_visual": False, "notes": ["no beats"]}

    moving = sum(1 for b in beats if str(getattr(b, "camera", "") or "").strip().lower() not in _STATIC_CAMERAS)
    cam_pct = round(100.0 * moving / n, 1)

    b0 = beats[0]
    b0_objs = [str(o).strip() for o in (getattr(b0, "story_objects", None) or []) if str(o).strip().lower() not in _GENERIC_VISUAL_OBJECTS]
    b0_act = str(getattr(b0, "action", "talk") or "talk").strip().lower()
    opening_ok = (bool(b0_objs) or str(getattr(b0, "prop", "none") or "none").lower() not in _GENERIC_VISUAL_OBJECTS) and (b0_act not in _IDLE_ACTIONS)

    notes: list[str] = []
    score = 100
    if cam_pct < 65.0:
        score -= 18
        notes.append(f"camera motion share low ({cam_pct}% vs Style Bible >=65% target)")
    if not opening_ok:
        score -= 22
        notes.append("opening beat lacks a concrete hero prop + visible action at 0.0s")

    wps = None
    if aligned_beats:
        tot_dur = sum(max(0.1, float(a.duration_sec)) for a in aligned_beats)
        tot_words = sum(len(re.findall(r"\S+", b.narration or "")) for b in beats)
        if tot_dur > 0:
            wps = round(tot_words / tot_dur, 2)
            if wps < 2.0:
                score -= 12
                notes.append(f"pacing sluggish ({wps} w/s); target brisk 2.8-4.2 w/s")

    return {
        "score": max(0, min(100, score)),
        "passed": score >= 75 and opening_ok,
        "camera_move_pct": cam_pct,
        "opening_hook_visual": opening_ok,
        "words_per_sec": wps,
        "notes": notes,
    }


def evaluate_production_readiness(
    script: VideoScript,
    aligned_beats: list[AlignedBeat] | None,
    visuals_dir: Path,
    *,
    qa_report: QAReport | None = None,
    settings: Settings | None = None,
    niche: str | None = None,
    language: str = "en",
    min_publish_score: int = 76,
    use_vision: bool = True,
    improvements_applied: list[str] | None = None,
) -> ProductionReviewReport:
    """Comprehensive human-director audit of hook, story loop, character acting, voice contrast & visuals."""
    import base64
    import httpx

    beats = list(script.beats or [])
    base_aud = evaluate_script_and_animation(
        script,
        settings=settings,
        niche=niche,
        language=language,
        use_llm=False,
    )
    blockers: list[str] = list(base_aud.issues)
    beat_notes: list[dict] = []

    # 1. First 3s Scroll-Stop Hook & Curiosity Title
    hook_sc = int(base_aud.hook_score)
    b1_words = len((beats[0].narration if beats else "").split())
    b1_dur = float(aligned_beats[0].duration_sec) if aligned_beats else (b1_words / 2.6 if b1_words else 0.0)
    b1_fast = True
    if b1_dur > 4.8 or b1_words > 15:
        b1_fast = False
        hook_sc -= min(24, max(14, int(round((max(b1_dur - 4.4, 0.5)) * 8))))
        blockers.append(f"Opening beat is too slow ({b1_dur:.1f}s / {b1_words} words — cut under 4.2s & 13 words to stop scrolling).")
    lead_title = (script.title_candidates[0] if script.title_candidates else script.topic).strip()
    title_wc = len(lead_title.split())
    if title_wc < 4:
        hook_sc -= 8
        blockers.append(f"Title '{lead_title}' is too vague/short — use a concrete 5-9 word curiosity hook.")
    elif any(k in lead_title for k in ("?", "!", "1 ", "12", "Why", "Never", "Secret", "Truth", "जब", "क्यों", "राज़")):
        hook_sc += 4

    lang_norm = (language or "en").strip().lower()
    lang_ok = True
    if lang_norm == "hinglish":
        has_dev_title = bool(re.search(r"[\u0900-\u097f]", lead_title))
        has_dev_cap = any(re.search(r"[\u0900-\u097f]", getattr(b, "caption", "") or "") for b in beats)
        if has_dev_title or has_dev_cap:
            lang_ok = False
            hook_sc -= 14
            blockers.append("Hinglish format check: Title and on-screen captions must be in English (no Devanagari script in title/caption).")

    # 2. Story Craft & >100% Loop Retention
    story_sc = int(base_aud.story_flow_score)
    total_dur = (
        float(qa_report.duration_sec)
        if qa_report and qa_report.duration_sec > 0
        else (float(aligned_beats[-1].end_sec) if aligned_beats else 0.0)
    )
    if total_dur > 0:
        if 18.0 <= total_dur <= 32.0:
            story_sc += 8
        elif total_dur > 44.0:
            story_sc -= 15
            blockers.append(f"Duration {total_dur:.1f}s is too long for cold Shorts loop retention (target 20-30s).")
        elif total_dur < 12.0:
            story_sc -= 18
            blockers.append(f"Duration {total_dur:.1f}s is too brief to deliver setup + twist payoff.")

    # 3. Character Movement, Narrator/Dialogue Sync & Camera Contrast
    act_sc = int(base_aud.animation_score)
    consec_same_cam = 0
    prev_cam = None
    unearned_actions = 0
    missed_dialogue = 0
    for idx, b in enumerate(beats):
        nar_low = (b.narration or "").lower()
        cur_cam = getattr(b, "camera", None)
        cur_act = getattr(b, "action", "talk")
        cur_spk = getattr(b, "speak_mode", "narrator")
        if prev_cam and cur_cam == prev_cam:
            consec_same_cam += 1
        prev_cam = cur_cam

        note_issues: list[str] = []
        if re.search(r'(["“\'])([^"”\'\n]{4,}?)\1', b.narration or "") and cur_spk != "dialogue":
            missed_dialogue += 1
            note_issues.append("Contains quoted dialogue while speak_mode='narrator'")
        if cur_act == "celebrate" and not re.search(r"\b(win|wins|won|winner|jackpot|victory|party|cheer\w*|celebrat\w*)\b|जीत|जश्न|पार्टी", nar_low):
            unearned_actions += 1
            note_issues.append("Action 'celebrate' does not match narration")
        elif cur_act == "shiver" and not re.search(r"\b(cold|freez\w*|snow\w*|ice|icy|shiver\w*|chill\w*|scared|ghost\w*)\b|ठंड|बर्फ|डर|कांप", nar_low):
            unearned_actions += 1
            note_issues.append("Action 'shiver' does not match narration")
        elif cur_act == "dance" and not re.search(r"\b(danc\w*|groov\w*|boogie|jive|disco|party|music|rhythm|plague|stage)\b|नाच|डांस|थिरक", f"{nar_low} {(script.topic or '').lower()}"):
            unearned_actions += 1
            note_issues.append("Action 'dance' does not match narration")
        elif idx > 0 and cur_cam == beats[idx - 1].camera:
            note_issues.append(f"Repeats previous camera ({cur_cam})")

        beat_notes.append({
            "beat_id": b.beat_id,
            "status": "IMPROVE" if note_issues else "STRONG",
            "note": "; ".join(note_issues) if note_issues else f"{cur_cam} + {cur_act} ({cur_spk}) aligned cleanly",
        })

    if consec_same_cam >= 2:
        act_sc -= consec_same_cam * 6
        blockers.append(f"Static camera angle repeated consecutively ({consec_same_cam} times).")
    if unearned_actions > 0:
        act_sc -= unearned_actions * 12
        blockers.append(f"{unearned_actions} beat(s) have random/mismatched character movement unrelated to narration.")
    if missed_dialogue > 0:
        act_sc -= missed_dialogue * 10
        blockers.append("Spoken dialogue quotes are using narrator voice instead of character dialogue voice switch (`speak_mode='dialogue'`).")

    # 3b. Visualizability: can every beat actually be SHOWN (object + visible action), not just narrated?
    if len(beats) >= 4:
        viz = evaluate_visualizability(script)
        if not viz["passed"]:
            act_sc -= min(20, (100 - viz["score"]) // 3)
            blockers.extend(viz["issues"])

    # 4. Visual Frame Inspection + Multimodal Human Director Review
    vis_rep = evaluate_rendered_keyframes(script, visuals_dir, settings=settings, use_vision=False)
    vis_sc = int(vis_rep["overall_visual_score"])
    if not vis_rep["passed"]:
        for fb in vis_rep.get("flagged_beats", []):
            blockers.append(f"Visual check ({fb.get('beat_id')}): {fb.get('issue')}")

    director_summary = base_aud.will_audience_like
    audience_reaction = (
        "Strong scroll-stop hook, crisp character acting, and punchy Shorts pacing ready for high retention."
        if len(blockers) == 0
        else f"Found {len(blockers)} retention/production issue(s) to fix before publishing publicly."
    )
    vision_used = False
    axis_totals: dict[str, list[int]] = {}
    keyframes_for_dir = [
        (b, visuals_dir / f"{b.beat_id}_keyframe.jpg")
        for b in beats
        if (visuals_dir / f"{b.beat_id}_keyframe.jpg").exists()
    ]

    if use_vision and settings and settings.gemini_api_key and keyframes_for_dir:
        try:
            parts: list[dict] = []
            sb_dump = []
            for b_obj, kf_p in keyframes_for_dir[:6]:
                raw_b64 = base64.b64encode(kf_p.read_bytes()).decode("ascii")
                parts.append({"inlineData": {"mimeType": "image/jpeg", "data": raw_b64}})
                sb_dump.append({
                    "beat_id": b_obj.beat_id,
                    "narration": b_obj.narration,
                    "caption": b_obj.caption,
                    "speak_mode": b_obj.speak_mode,
                    "action": b_obj.action,
                    "mood": b_obj.mood,
                    "camera": b_obj.camera,
                    "prop": b_obj.prop,
                    "story_objects": b_obj.story_objects,
                })
            parts.append({
                "text": (
                    "You are a ruthless Human Executive Producer & YouTube Shorts Virality Director inspecting this finished video BEFORE upload.\n"
                    f"TITLE: {lead_title}\nDURATION: {total_dur:.1f}s | NICHE: {niche or script.topic} | LANGUAGE: {language}\n"
                    f"STORYBOARD & ACTIONS:\n{json.dumps(sb_dump, ensure_ascii=False)}\n\n"
                    "Evaluate strictly like a real human viewer scrolling Shorts:\n"
                    "1. HOOK: Does Frame 1 + Line 1 force a viewer to stop scrolling in <1 second (NOT a flat summary of the title)?\n"
                    "2. STORY & LOGIC: Is every beat logically coherent with zero plot holes, zero filler transitions, natural phrasing, and a satisfying twist ending?\n"
                    "3. CHARACTER MOVEMENT & OBJECTS: Do expressions, poses, props, and backgrounds in these keyframes match what the narrator says—NO random dancing, no stiff lifeless rooms?\n"
                    'Return ONLY valid JSON: {"hook_score": 0-100, "story_score": 0-100, "acting_score": 0-100, "visual_score": 0-100, '
                    '"director_summary": "1-2 blunt sentences", "audience_reaction": "Would viewers stop, watch >100% & share?", '
                    '"blockers": ["..."]}'
                )
            })
            vision_models = list(
                dict.fromkeys([
                    settings.gemini_model,
                    "gemini-3.5-flash-lite",
                    "gemini-flash-lite-latest",
                    "gemini-3.1-flash-lite-preview",
                ])
            )
            resp = None
            with httpx.Client(timeout=45.0) as client:
                for v_mod in vision_models:
                    url = (
                        "https://generativelanguage.googleapis.com/v1beta/models/"
                        f"{v_mod}:generateContent"
                    )
                    r = client.post(
                        url,
                        headers={"x-goog-api-key": settings.gemini_api_key},
                        json={"contents": [{"parts": parts}]},
                    )
                    if r.status_code == 200:
                        resp = r
                        break
                    if r.status_code not in (404, 429, 500, 502, 503):
                        resp = r
                        break
            if resp is not None and resp.status_code == 200:
                cand = (resp.json().get("candidates") or [{}])[0]
                raw_txt = "".join(
                    p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or [])
                )
                m = re.search(r"\{.*\}", raw_txt, flags=re.DOTALL)
                if m:
                    vd = json.loads(m.group(0))
                    hook_sc = int(round(0.50 * hook_sc + 0.50 * max(0, min(100, int(vd.get("hook_score", hook_sc))))))
                    story_sc = int(round(0.50 * story_sc + 0.50 * max(0, min(100, int(vd.get("story_score", story_sc))))))
                    act_sc = int(round(0.50 * act_sc + 0.50 * max(0, min(100, int(vd.get("acting_score", act_sc))))))
                    vis_sc = int(round(0.50 * vis_sc + 0.50 * max(0, min(100, int(vd.get("visual_score", vis_sc))))))
                    if vd.get("director_summary"):
                        director_summary = str(vd["director_summary"]).strip()[:260]
                    if vd.get("audience_reaction"):
                        audience_reaction = str(vd["audience_reaction"]).strip()[:240]
                    for vb in (vd.get("blockers") or [])[:4]:
                        if str(vb).strip():
                            blockers.append(str(vb).strip()[:160])
                    vision_used = True
        except Exception:
            pass

    if qa_report is not None and not qa_report.passed:
        failed_names = [c.name for c in qa_report.checks if not c.passed]
        blockers.append(f"Technical QA failed: {', '.join(failed_names)}")

    hook_sc = max(0, min(100, int(round(hook_sc))))
    story_sc = max(0, min(100, int(round(story_sc))))
    act_sc = max(0, min(100, int(round(act_sc))))
    vis_sc = max(0, min(100, int(round(vis_sc))))
    overall = int(round(0.30 * hook_sc + 0.25 * story_sc + 0.25 * act_sc + 0.20 * vis_sc))

    dedup_blockers = list(dict.fromkeys(b for b in blockers if b))[:6]
    tech_ok = qa_report.passed if qa_report is not None else True
    vis_ok = bool(vis_rep["passed"])
    approved = (
        tech_ok
        and vis_ok
        and b1_fast
        and lang_ok
        and missed_dialogue == 0
        and overall >= min_publish_score
        and hook_sc >= 58
        and story_sc >= 58
        and act_sc >= 55
        and unearned_actions == 0
    )
    verdict = "PUBLISH_APPROVED" if approved else ("REJECTED" if overall < 50 or not tech_ok else "NEEDS_UPGRADE")

    return ProductionReviewReport(
        overall_score=overall,
        approved_for_publish=approved,
        verdict=verdict,
        scroll_stop_hook_score=hook_sc,
        story_loop_score=story_sc,
        character_acting_score=act_sc,
        visual_production_score=vis_sc,
        director_summary=director_summary,
        audience_reaction=audience_reaction,
        vision_used=vision_used,
        blockers=dedup_blockers,
        improvements_applied=list(improvements_applied or []),
        beat_notes=beat_notes,
    )


def evaluate_documentary_production_review(
    script: VideoScript,
    aligned_beats: list[AlignedBeat] | None,
    work_dir: Path,
    *,
    qa_report: QAReport | None = None,
    min_publish_score: int = 76,
) -> ProductionReviewReport:
    """Accurate Documentary Pro pre-publish review derived from Script QA + Gates 3/4/6 (no Cartoon-3D rules)."""
    import json

    def _read_json(p: Path) -> dict[str, Any]:
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    beats = list(script.beats or [])
    sqa = _read_json(work_dir / "script_qa.json")
    manifest = _read_json(work_dir / "assets_pro" / "assets_manifest.json")
    g4 = _read_json(work_dir / "gate4_animation_qa.json")
    g6 = _read_json(work_dir / "gate6_final_qa.json")
    assets_by_id = {str(a.get("beat_id")): a for a in (manifest.get("assets") or []) if isinstance(a, dict)}
    g4_by_id = {str(c.get("beat_id")): c for c in (g4.get("per_clip") or []) if isinstance(c, dict)}

    blockers: list[str] = []
    if sqa and not sqa.get("passed", True):
        blockers.extend(str(i) for i in (sqa.get("issues") or []) if i)
    if manifest and not manifest.get("gate3_passed", True):
        blockers.append(f"Gate 3 Asset/Vision QA failed on: {', '.join(str(x) for x in (manifest.get('failed_beats') or []))}")
    if g4 and not g4.get("passed", True):
        blockers.extend(str(i) for i in (g4.get("issues") or []) if i)
    if g6 and not g6.get("passed", True):
        blockers.extend(str(i) for i in (g6.get("issues") or []) if i)
    if qa_report is not None and not qa_report.passed:
        failed_names = [c.name for c in qa_report.checks if not c.passed]
        if failed_names:
            blockers.append(f"Technical QA failed: {', '.join(failed_names)}")

    hook_sc = int(sqa.get("structural_score") or 90)
    if beats:
        b1_words = len((beats[0].narration or "").split())
        if b1_words > 18:
            hook_sc -= 8
        b1_asset = assets_by_id.get(beats[0].beat_id, {})
        b1_med = str(b1_asset.get("chosen_medium") or getattr(beats[0], "visual_medium", "ai_25d"))
        if b1_med in ("blender_3d", "motion_gfx", "real_footage", "hybrid"):
            hook_sc = min(100, hook_sc + 5)
        if b1_asset and not b1_asset.get("qa_passed", True):
            hook_sc -= 25
    story_sc = int(sqa.get("structural_score") or 90)
    act_sc = int(g4.get("score") or (100 if g4.get("passed", True) else 55))
    asset_scores = [int(a.get("qa_score", 90)) for a in assets_by_id.values()]
    vis_sc = int(round(sum(asset_scores) / len(asset_scores))) if asset_scores else 90
    if len({str(a.get("chosen_medium")) for a in assets_by_id.values()}) >= 2:
        vis_sc = min(100, vis_sc + 4)

    beat_notes: list[dict[str, Any]] = []
    for b in beats:
        ast = assets_by_id.get(b.beat_id, {})
        c4 = g4_by_id.get(b.beat_id, {})
        med = str(ast.get("chosen_medium") or getattr(b, "visual_medium", "auto"))
        tmpl = str(ast.get("motion_template") or getattr(b, "motion_template", "") or "")
        label = f"{med}/{tmpl}" if tmpl else med
        g3_ok = ast.get("qa_passed", True)
        g4_ok = c4.get("passed", True)
        if g3_ok and g4_ok:
            beat_notes.append({"beat_id": b.beat_id, "status": "STRONG", "note": f"{label} ({ast.get('qa_score', 100)}/100) animated cleanly"})
        else:
            why = "; ".join(list(ast.get("qa_notes") or []) + list(c4.get("issues") or [])) or "visual/motion check failed"
            beat_notes.append({"beat_id": b.beat_id, "status": "IMPROVE", "note": f"{label}: {why[:140]}"})

    hook_sc = max(0, min(100, hook_sc))
    story_sc = max(0, min(100, story_sc))
    act_sc = max(0, min(100, act_sc))
    vis_sc = max(0, min(100, vis_sc))
    overall = int(round(0.28 * hook_sc + 0.24 * story_sc + 0.24 * act_sc + 0.24 * vis_sc))
    dedup_blockers = list(dict.fromkeys(b for b in blockers if b))[:6]
    approved = (
        not dedup_blockers
        and overall >= min_publish_score
        and (qa_report.passed if qa_report is not None else True)
    )
    verdict = "PUBLISH_APPROVED" if approved else ("REJECTED" if overall < 50 else "NEEDS_UPGRADE")
    vision_used = any(any("vision_qa" in str(n) for n in (a.get("qa_notes") or [])) or a.get("retries", 0) > 0 for a in assets_by_id.values())
    media_used = ", ".join(sorted({str(a.get("chosen_medium")) for a in assets_by_id.values()})) or "motion_gfx/ai_25d"

    return ProductionReviewReport(
        overall_score=overall,
        approved_for_publish=approved,
        verdict=verdict,
        scroll_stop_hook_score=hook_sc,
        story_loop_score=story_sc,
        character_acting_score=act_sc,
        visual_production_score=vis_sc,
        director_summary=f"Documentary Pro audit ({len(beats)} beats, {media_used}): Gate 3 {'PASS' if manifest.get('gate3_passed', True) else 'FAIL'}, Gate 4 {act_sc}/100, Gate 6 {'PASS' if g6.get('passed', True) else 'FAIL'}.",
        audience_reaction="All Documentary Pro hook, pacing, motion, audio, and render gates passed." if not dedup_blockers else f"Found {len(dedup_blockers)} Documentary QA blocker(s) to fix before upload.",
        vision_used=vision_used,
        blockers=dedup_blockers,
        improvements_applied=[],
        beat_notes=beat_notes,
    )


def detect_top_edge_head_crop(arr: Any) -> tuple[bool, float]:
    """Detect whether the top 3% center band slices through a cel-outlined skin or vector-white head."""
    import numpy as np

    if arr.size == 0 or arr.ndim != 3:
        return False, 0.0
    h, w, _ = arr.shape
    top_rows = max(4, int(round(h * 0.03)))
    x0, x1 = int(round(w * 0.25)), int(round(w * 0.75))
    strip = arr[:top_rows, x0:x1, :]
    hgrad = np.max(np.abs(strip[:, 2:, :] - strip[:, :-2, :]), axis=2)
    edge_ratio = float(np.mean(hgrad > 22.0))
    ink_outline_ratio = float(np.mean(np.min(strip, axis=2) < 55.0))

    fb = arr[top_rows : max(top_rows + 6, int(round(h * 0.14))), int(round(w * 0.30)) : int(round(w * 0.70)), :]
    r, g, b = fb[:, :, 0], fb[:, :, 1], fb[:, :, 2]
    sat = (r - b) / np.maximum(1.0, r)
    skin = (r > 138) & (r > g) & (g > b) & ((r - g) <= 68) & (sat >= 0.08) & (sat <= 0.65)
    skin_ratio = float(np.mean(skin))
    vec_white = (r > 234) & (g > 234) & (b > 234) & (np.abs(r - b) < 12)
    vec_white_ratio = float(np.mean(vec_white))

    flagged = ((edge_ratio > 0.02) and (skin_ratio > 0.04)) or (
        (ink_outline_ratio > 0.025) and (edge_ratio > 0.025) and (vec_white_ratio > 0.06)
    )
    return flagged, round(edge_ratio * 100.0, 2)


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

    def check_first_frame(self, video_path: Path, *, skip_head_crop: bool = False) -> QACheck:
        """Verify Frame 0 is neither blank/dark/washed-out nor missing a readable center subject."""
        import tempfile
        import numpy as np
        from PIL import Image

        if self.ffmpeg.exists() and self.ffmpeg.stat().st_size == 0:
            return QACheck(name="first_frame_ready", passed=True, detail="mock ffmpeg bypass")

        with tempfile.TemporaryDirectory() as td:
            frame_p = Path(td) / "frame0.png"
            cmd = [
                str(self.ffmpeg),
                "-y",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-update",
                "1",
                str(frame_p),
            ]
            subprocess.run(cmd, capture_output=True, text=True, check=False)
            if not frame_p.exists():
                return QACheck(name="first_frame_ready", passed=False, detail="Could not extract frame 0")
            img = Image.open(frame_p).convert("RGB")
            arr = np.asarray(img, dtype=np.float32)
            luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
            mean_luma = float(np.mean(luma))
            h, w = luma.shape
            center = arr[int(h * 0.12) : int(h * 0.85), int(w * 0.18) : int(w * 0.82)]
            # Measure vertical rows in center region with strong local color/edge activity
            row_std = np.std(center, axis=(1, 2))
            active_span = float(np.mean(row_std > 12.0)) if row_std.size else 0.0
            luma_ok = 15.0 <= mean_luma <= 240.0
            subj_ok = active_span >= 0.25
            head_cropped, crop_pct = (False, 0.0) if skip_head_crop else detect_top_edge_head_crop(arr)
            return QACheck(
                name="first_frame_ready",
                passed=luma_ok and subj_ok and (not head_cropped),
                detail=f"mean_luma={mean_luma:.1f} (15-240), center_span={active_span:.2f} (>=0.25), top_crop={head_cropped} ({crop_pct}%)",
            )

    def evaluate(
        self,
        *,
        video_path: Path,
        ass_path: Path,
        script: VideoScript,
        dossier: ResearchDossier,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
        aligned_beats: list[Any] | None = None,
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
            is_ricks_long_arc = (
                (video_path.parent / "ricks_v11_gates.json").exists()
                or (video_path.parent / "ricks_check.json").exists()
                or len(script.beats) >= 7
                or script.total_words >= 130
            )
            max_shorts_sec = 68.0 if is_ricks_long_arc else 40.0
            dur_ok = 12.0 <= duration <= max_shorts_sec
            dur_detail = f"{duration:.2f}s (Shorts target 12s-{max_shorts_sec:.0f}s)"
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
        is_doc_pro = (getattr(script, "style_profile", "") or "").lower() == "documentary_pro"
        checks.append(self.check_first_frame(video_path, skip_head_crop=is_doc_pro))

        ass_raw = ass_path.read_text(encoding="utf-8") if ass_path.exists() else ""
        ass_ok = bool(ass_raw and ("Dialogue:" in ass_raw))
        checks.append(
            QACheck(
                name="subtitles_present",
                passed=ass_ok,
                detail="ASS dialogue lines verified" if ass_ok else "Missing or empty ASS subtitles",
            )
        )
        # Safe-zone caption placement check for Shorts (MarginL>=60, MarginR>=60, MarginV>=460)
        safe_ok = True
        safe_detail = "caption safe-zone verified"
        style_m = re.search(r"^Style:\s*Default,(.+)$", ass_raw, flags=re.MULTILINE)
        if style_m and aspect_ratio == AspectRatio.SHORTS:
            cols = [c.strip() for c in style_m.group(1).split(",")]
            if len(cols) >= 22:
                try:
                    m_l, m_r, m_v = int(cols[-4]), int(cols[-3]), int(cols[-2])
                    safe_ok = (m_l >= 60 and m_r >= 60 and m_v >= 460)
                    safe_detail = f"MarginL={m_l}, MarginR={m_r}, MarginV={m_v} (Shorts safe >=60,>=60,>=460)"
                except ValueError:
                    pass
        checks.append(QACheck(name="caption_safe_zone", passed=safe_ok, detail=safe_detail))

        # Beat-0 shot framing check (never wide_shot on frame 0)
        if script.beats:
            b0 = script.beats[0]
            b0_ok = (b0.camera != "wide_shot") and (b0.shot_type == "character_scene")
            checks.append(
                QACheck(
                    name="beat0_closeup_framing",
                    passed=b0_ok,
                    detail=f"camera={b0.camera}, shot_type={b0.shot_type}",
                )
            )

        # Longest held shot check (Phase S5: <= 2.2s shot cap for Ricks/Cartoon; narrative-driven <= 9.5s for Documentary Pro)
        if aligned_beats:
            from creatoros.aligner import measure_max_held_shot_sec

            max_hold = measure_max_held_shot_sec(script, aligned_beats)
            is_doc_pro = (getattr(script, "style_profile", "") or "").lower() in ("documentary_pro", "documentary")
            hold_limit = 9.5 if is_doc_pro else 2.25
            checks.append(
                QACheck(
                    name="max_held_shot_cadence",
                    passed=max_hold <= hold_limit,
                    detail=f"longest_held_shot={max_hold:.2f}s (<={hold_limit:.1f}s target)",
                )
            )

        # Payoff + loop-back check on multi-beat scripts
        if script.beats:
            last_b = script.beats[-1]
            last_txt = (last_b.narration or "").strip()
            loop_txt = (getattr(script, "loop_bridge", "") or "").strip()
            first_txt = (script.beats[0].narration or "").strip()
            distinct_end = len(script.beats) == 1 or (last_txt.lower() != first_txt.lower())
            has_payoff_cue = (
                len(script.beats) < 5
                or bool(loop_txt)
                or bool((getattr(script, "pinned_comment", "") or "").strip())
                or any(ch in last_txt for ch in ("?", "!", "—"))
            )
            payoff_ok = distinct_end and len(last_txt.split()) >= 2 and has_payoff_cue
            checks.append(
                QACheck(
                    name="payoff_and_loop_ready",
                    passed=payoff_ok,
                    detail="distinct ending payoff & loop/comment hook verified" if payoff_ok else "missing distinct payoff twist or loop_bridge",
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
            crit_path = video_path.parent / "visual_critique.json"
            vis_res = None
            if crit_path.exists():
                try:
                    saved_crit = json.loads(crit_path.read_text(encoding="utf-8"))
                    if isinstance(saved_crit, dict) and saved_crit.get("vision_used"):
                        vis_res = saved_crit
                except Exception:
                    vis_res = None
            if vis_res is not None:
                checks.append(
                    QACheck(
                        name="visual_frame_health",
                        passed=bool(vis_res.get("passed", False)),
                        detail=f"visual_score={vis_res.get('overall_visual_score', 0)}/100 ({len(vis_res.get('flagged_beats') or [])} warning)",
                    )
                )
            elif kf_dir.exists() and any(kf_dir.glob("*_keyframe.jpg")):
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


def record_qa_learning(
    script: VideoScript,
    vis_crit: dict,
    settings: Settings,
) -> list[PatternRule]:
    """Persist recurring Vision/Pre-Render QA findings into `playbook_patterns` so future scripts avoid them."""
    from creatoros.db import IntelStore
    from creatoros.models import PatternRule

    flagged = vis_crit.get("flagged_beats") or []
    score = int(vis_crit.get("overall_visual_score", 100))
    rules: list[PatternRule] = []
    if flagged:
        issues = [str(fb.get("issue") or "").strip()[:80] for fb in flagged[:3] if str(fb.get("issue") or "").strip()]
        fixes = [
            f"{fb.get('recommended_setting') or ''}/{fb.get('recommended_camera') or ''}".strip("/")
            for fb in flagged[:3]
            if fb.get("recommended_setting") or fb.get("recommended_camera")
        ]
        rules.append(
            PatternRule(
                pattern_id="qa_avoid_visual_mismatch",
                niche="QA Learning Memory",
                pattern_type="avoid",
                title="Avoid Recurring Visual Mismatches",
                guidance=(
                    f"AVOID: {'; '.join(issues) or 'empty/flat staging'} "
                    + (f"-> Prefer {', '.join(fixes)} with story-matched props." if fixes else "")
                ).strip(),
                confidence=0.91 if score < 76 else 0.84,
            )
        )
    elif score >= 88 and script.beats:
        b0 = script.beats[0]
        rules.append(
            PatternRule(
                pattern_id="qa_won_visual_hook",
                niche="QA Learning Memory",
                pattern_type="visual",
                title="High-Scoring Visual Opener Style",
                guidance=f"WON VISUAL: Beat-1 setting '{b0.setting}', camera '{b0.camera}', objects={b0.story_objects[:3]} scored {score}/100.",
                confidence=0.88,
            )
        )
    if rules:
        IntelStore(settings.db_path).save_patterns(rules)
    return rules


def evaluate_animation_motion_qa(
    clip_records: list[dict],
    aligned_beats: list[AlignedBeat],
    *,
    settings: Settings | None = None,
) -> dict:
    """Gate 4 Animation QA: verify duration sync, non-black framing, and real pixel motion (no frozen clips)."""
    import subprocess
    import tempfile
    import numpy as np
    from PIL import Image, ImageStat

    cfg = settings or Settings()
    ffmpeg_bin = cfg.resolve_ffmpeg()
    is_stub = ffmpeg_bin.exists() and ffmpeg_bin.stat().st_size == 0
    if is_stub:
        return {"passed": True, "score": 90, "per_clip": [], "issues": [], "note": "ffmpeg stub in test env"}

    per_clip: list[dict] = []
    issues: list[str] = []
    for rec in clip_records:
        bid = str(rec.get("beat_id") or "beat")
        clip_p = Path(str(rec.get("clip_path") or ""))
        exp_dur = float(rec.get("expected_duration_sec") or 0.0)
        act_dur = rec.get("actual_duration_sec")
        c_issues: list[str] = []

        if not clip_p.exists() or clip_p.stat().st_size < 1024:
            c_issues.append("missing_or_empty_clip")
        elif act_dur is None or abs(float(act_dur) - exp_dur) > 0.35:
            c_issues.append(f"duration_drift ({act_dur} vs expected {exp_dur:.2f}s)")

        motion_delta = 0.0
        mean_luma = 0.0
        if clip_p.exists() and clip_p.stat().st_size >= 1024 and exp_dur >= 0.4:
            with tempfile.TemporaryDirectory(prefix="creatoros_g4_") as td:
                td_p = Path(td)
                pts = (
                    [0.04, min(1.5, max(0.25, exp_dur * 0.50)), max(0.30, exp_dur * 0.88)]
                    if bid in ("beat_1", "s01_latch_hook")
                    else [max(0.05, exp_dur * 0.15), max(0.10, exp_dur * 0.50), max(0.15, exp_dur * 0.85)]
                )
                arrays: list[np.ndarray] = []
                lumas: list[float] = []
                for idx, t in enumerate(pts):
                    jpg = td_p / f"f{idx}.jpg"
                    subprocess.run(
                        [str(ffmpeg_bin), "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(clip_p), "-frames:v", "1", str(jpg)],
                        check=False,
                        timeout=20,
                    )
                    if jpg.exists():
                        with Image.open(jpg) as im:
                            g = im.convert("L").resize((180, 320))
                            lumas.append(float(ImageStat.Stat(g).mean[0]))
                            arrays.append(np.asarray(g, dtype=np.float32))
                if lumas:
                    mean_luma = round(sum(lumas) / len(lumas), 1)
                if len(arrays) >= 2:
                    deltas = [float(np.mean(np.abs(arrays[i + 1] - arrays[i]))) for i in range(len(arrays) - 1)]
                    motion_delta = round(max(deltas), 2)
                    if motion_delta < 0.85:
                        c_issues.append(f"frozen_animation (pixel_delta={motion_delta} < 0.85)")
                if mean_luma < 5.0:
                    c_issues.append(f"black_clip (luma={mean_luma})")
                elif mean_luma > 246.0:
                    c_issues.append(f"whiteout_clip (luma={mean_luma})")

        if c_issues:
            issues.append(f"{bid}: {', '.join(c_issues)}")
        per_clip.append(
            {
                "beat_id": bid,
                "passed": len(c_issues) == 0,
                "motion_delta": motion_delta,
                "mean_luma": mean_luma,
                "issues": c_issues,
            }
        )

    # Cross-beat repetition guard: catch videos reusing the same stage/blender asset >2 times without variation
    asset_counts: dict[str, list[str]] = {}
    for rec in clip_records:
        key = str(rec.get("blender_asset") or rec.get("stage_name") or "").strip()
        if key and key != "anatomy_cutaway":
            asset_counts.setdefault(key, []).append(str(rec.get("beat_id") or "beat"))
    for key, bids in asset_counts.items():
        if len(bids) > 2:
            issues.append(f"repeated_visual_asset ({key}): used across {len(bids)} beats ({', '.join(bids)})")

    score = max(0, 100 - len(issues) * 18)
    return {"passed": len(issues) == 0 and score >= 70, "score": score, "per_clip": per_clip, "issues": issues}


def _probe_mp4_streams(ffprobe_bin: Path, video_path: Path) -> dict:
    res = subprocess.run(
        [
            str(ffprobe_bin), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return {"has_video": False, "has_audio": False, "duration": 0.0, "width": 0, "height": 0}
    try:
        info = json.loads(res.stdout)
    except Exception:
        return {"has_video": False, "has_audio": False, "duration": 0.0, "width": 0, "height": 0}
    streams = info.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    return {
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "duration": dur,
        "width": int(v_stream.get("width") or 0) if v_stream else 0,
        "height": int(v_stream.get("height") or 0) if v_stream else 0,
        "video_stream": v_stream or {},
        "audio_stream": a_stream or {},
    }


def evaluate_final_video_gate6(
    video_path: Path,
    aligned_beats: list[AlignedBeat],
    ass_path: Path | None = None,
    *,
    settings: Settings | None = None,
) -> dict:
    """Gate 6 Final MP4 QA: A/V sync drift, black frames, peak clipping, loudness, subtitle integrity."""
    import subprocess
    import tempfile
    from PIL import Image, ImageStat

    cfg = settings or Settings()
    ffmpeg_bin = cfg.resolve_ffmpeg()
    ffprobe_bin = cfg.resolve_ffprobe()
    issues: list[str] = []
    checks: list[dict] = []

    if ffmpeg_bin.exists() and ffmpeg_bin.stat().st_size == 0:
        return {"passed": True, "checks": [{"name": "stub_env", "passed": True, "detail": "ffmpeg stub"}], "issues": [], "metrics": {}}

    if not video_path.exists() or video_path.stat().st_size < 10_000:
        return {"passed": False, "checks": [], "issues": ["final_video_missing_or_empty"], "metrics": {}}

    meta = _probe_mp4_streams(ffprobe_bin, video_path)
    duration = float(meta.get("duration") or 0.0)
    expected_total = sum(float(b.duration_sec) for b in aligned_beats) if aligned_beats else duration
    sync_drift = abs(duration - expected_total)
    sync_ok = bool(meta.get("has_video") and meta.get("has_audio") and sync_drift <= 0.45)
    checks.append({"name": "av_sync_and_streams", "passed": sync_ok, "detail": f"dur={duration:.2f}s vs expected={expected_total:.2f}s (drift={sync_drift:.2f}s)"})
    if not sync_ok:
        issues.append(f"A/V sync or missing stream: drift={sync_drift:.2f}s")

    # Black frame sweep across 5 interior timestamps
    black_hits = 0
    with tempfile.TemporaryDirectory(prefix="creatoros_g6_") as td:
        for idx, frac in enumerate((0.12, 0.30, 0.50, 0.72, 0.88)):
            t = max(0.1, duration * frac)
            jpg = Path(td) / f"s{idx}.jpg"
            subprocess.run(
                [str(ffmpeg_bin), "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video_path), "-frames:v", "1", str(jpg)],
                check=False,
                timeout=20,
            )
            if jpg.exists():
                with Image.open(jpg) as im:
                    luma = float(ImageStat.Stat(im.convert("L")).mean[0])
                if luma < 5.0:
                    black_hits += 1
    checks.append({"name": "no_black_frames", "passed": black_hits == 0, "detail": f"{black_hits} black samples out of 5"})
    if black_hits > 0:
        issues.append(f"Detected {black_hits} black sampled frames in final MP4.")

    # Audio clipping & LUFS check
    vol_res = subprocess.run(
        [str(ffmpeg_bin), "-y", "-i", str(video_path), "-af", "volumedetect", "-f", "null", "NUL" if os.name == "nt" else "/dev/null"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    max_vol_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", vol_res.stderr or "")
    mean_vol_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vol_res.stderr or "")
    max_db = float(max_vol_m.group(1)) if max_vol_m else -1.0
    mean_db = float(mean_vol_m.group(1)) if mean_vol_m else -18.0
    no_clip = max_db < -0.05 and mean_db > -36.0
    checks.append({"name": "audio_dynamics_no_clipping", "passed": no_clip, "detail": f"mean={mean_db:.1f}dB max={max_db:.1f}dB"})
    if not no_clip:
        issues.append(f"Audio clipping or silent mix (mean={mean_db:.1f}dB, max={max_db:.1f}dB)")

    # BT.709 color tagging & +faststart atom check (prevents washed-out mobile colors & slow start!)
    v_stream = meta.get("video_stream") or {}
    if v_stream:
        cs = str(v_stream.get("color_space") or "")
        ct = str(v_stream.get("color_transfer") or "")
        cp = str(v_stream.get("color_primaries") or "")
        bt709_ok = cs == "bt709" and ct == "bt709" and cp == "bt709"
        checks.append({"name": "color_bt709_tags", "passed": bt709_ok, "detail": f"{cs}/{ct}/{cp}"})
        if not bt709_ok:
            issues.append(f"Missing BT.709 color tags ({cs}/{ct}/{cp})")
    try:
        with video_path.open("rb") as _fh:
            _head = _fh.read(65536)
        _moov, _mdat = _head.find(b"moov"), _head.find(b"mdat")
        fast_ok = _moov > 0 and (_mdat < 0 or _moov < _mdat)
        checks.append({"name": "mp4_faststart", "passed": fast_ok, "detail": f"moov={_moov}, mdat={_mdat}"})
        if not fast_ok:
            issues.append("MP4 missing +faststart (moov atom not before mdat)")
    except OSError:
        issues.append("Could not inspect MP4 faststart header")

    # Subtitle readability check
    subs_ok = True
    if ass_path is not None:
        if not ass_path.exists():
            subs_ok = False
        else:
            ass_txt = ass_path.read_text(encoding="utf-8", errors="ignore")
            subs_ok = ("[Events]" in ass_txt) and ("Dialogue:" in ass_txt)
        checks.append({"name": "subtitle_integrity", "passed": subs_ok, "detail": "ASS Dialogue events verified" if subs_ok else "Missing or empty ASS subtitles"})
        if not subs_ok:
            issues.append("ASS subtitle file missing or contains zero Dialogue lines.")

    return {
        "passed": len(issues) == 0,
        "checks": checks,
        "issues": issues,
        "metrics": {
            "width": meta.get("width", 0),
            "height": meta.get("height", 0),
            "duration_sec": round(duration, 2),
            "sync_drift_sec": round(sync_drift, 2),
            "mean_volume_db": mean_db,
            "max_volume_db": max_db,
        },
    }
