"""Phase 1: Curiosity-Journey Script Intelligence & Pre-Render Quality Gate.

Evaluates a `VideoScript` (without forcing rigid viral trigger templates or bloating
a crisp 22s story to 34s) across 7 measurable dimensions:
  1. opening_hook_strength  — concise, surprising first line, zero clichés
  2. hook_visual_match      — Beat 0 visual metadata matches real hook concepts (not default office_desk/talk)
  3. curiosity_gap          — poses an unanswered question/twist without spoiling the full mechanism in Beat 0
  4. progressive_escalation — every beat adds genuinely new information (catches repetition/stalls)
  5. payoff_quality         — delivers a concrete mechanism/reveal with causal verbs or real units
  6. scientific_honesty     — requires fact_check_notes & flags unproven absolutes
  7. conciseness_and_bloat  — catches filler, duplicated lines, or excessive pacing bloat

Returns explicit plain-English `failed_reasons` and beat-targeted `suggested_improvements`.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from creatoros.models import VideoScript

_TOKEN_RE = re.compile(r"[a-zA-Z0-9\u0900-\u097f]+", re.UNICODE)

_BANNED_CLICHES: tuple[str, ...] = (
    "in this video", "today we", "today i", "welcome back", "hey guys",
    "hello everyone", "did you know that", "have you ever wondered",
    "once upon a time", "let's talk about", "lets talk about",
    "aaj ki is video", "aaj hum baat", "is video mein", "dosto aaj",
    "namaskar dosto", "toh chaliye", "as you can see",
)

_STOPWORDS: frozenset[str] = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "your", "you", "are",
    "was", "were", "have", "has", "had", "not", "but", "what", "when", "who",
    "hai", "hain", "tha", "thi", "aur", "par", "bhi", "sirf", "nahi", "kya",
    "woh", "yeh", "ye", "mein", "kar", "karo", "karta", "karti", "hoti", "hota",
    "ki", "ka", "ke", "ko", "se", "ek", "hi", "toh", "tarah", "ab", "phir",
    "ja", "ho", "ne", "pe", "in", "is", "it", "of", "to", "a", "an", "on",
})

_CURIOSITY_MARKERS: tuple[str, ...] = (
    "?", "nahi", "never", "not", "actually", "secret", "truth", "wrong", "myth",
    "why", "how", "kyun", "kaise", "kahan", "kahaan", "raaz", "jhooth", "galat",
    "ruko", "wait", "stop", "impossible", "shayad", "asli", "real", "glitch",
    "freeze", "jerk", "twitch", "wrinkle", "tickle", "snap", "pop", "hic",
    "नहीं", "क्यों", "कैसे", "कहाँ", "राज़", "सच", "झूठ",
)

_CAUSAL_PAYOFF_MARKERS: tuple[str, ...] = (
    "kyunki", "because", "isliye", "turns out", "actually", "asli", "trigger",
    "triggers", "causes", "locks", "snaps", "slaps", "blocks", "collapses",
    "shrink", "blood", "nerve", "brain", "muscle", "tendon", "friction",
    "millisecond", "ms", "microsecond", "km", "meter", "percent", "%",
    "vagus", "phrenic", "spasm", "pressure", "gas", "bubble", "light", "wave",
    "detector", "particle", "signal", "reflex", "eardrum", "bone", "skull",
    "blood vessels", "sinus", "dopamine", "cerebellum",
)

_OVERCLAIM_RE = re.compile(
    r"\b(100%\s*proven|definitely\s+proves|guaranteed\s+proof|scientifically\s+proven\s+fact\s+that\s+we\s+live\s+in\s+a\s+simulation|doctors\s+hate|always\s+cures)\b",
    re.IGNORECASE,
)

_OUTRO_FILLER_RE = re.compile(
    r"\b(thanks?\s+for\s+watching|like\s+and\s+subscribe|subscribe\s+to\s+my\s+channel|follow\s+for\s+more)\b",
    re.IGNORECASE,
)

_BAD_FRAME0_RE = re.compile(
    r"\b(phone_screen|app_screen|ui_card|waveform|text_card|blank_tube|title_card|podcast_player|graph_only|chart_only|logo_intro|black_screen|dark_void)\b",
    re.IGNORECASE,
)

_PLAIN_FAQ_RE = re.compile(
    r"\b(kyun\s+hota\s+hai|kyun\s+lagta\s+hai|kyun\s+aati\s+hai|kyun\s+jaati\s+hai|kaise\s+kaam\s+karta|why\s+do\s+we|what\s+is\s+the\s+reason)\b",
    re.IGNORECASE,
)

_TWIST_MARKERS: tuple[str, ...] = (
    "nahi", "never", "not", "galat", "wrong", "myth", "jhooth", "actually",
    "secret", "raaz", "asli", "chhee", "stop", "ruko", "wait", "danger", "khatra",
    "feet", "meter", "ms", "second", "crore", "saal", "guna", "kill", "die", "trap",
    "नहीं", "गलत", "झूठ", "राज़", "खतरा",
)

_HIGH_STAKES_WORDS: tuple[str, ...] = (
    "rescue", "army", "bachaya", "nikala", "phansa", "trapped", "feet upar", "meter upar",
    "helicopter", "mine", "mazdoor", "plane", "crash", "died", "death", "survive",
    "alive", "zinda", "robbery", "hijack", "navy", "murder", "escape", "million", "crore",
)

_RELATABLE_TEST_WORDS: tuple[str, ...] = (
    "try", "abhi", "comment", "haan", "na", "feel", "check", "band karke", "hata ke",
    "phoonko", "sun", "dekho", "cringe", "awaaz", "roongte", "jhatka", "chutki",
)

WEIGHTS: dict[str, float] = {
    "opening_hook_strength": 0.20,
    "hook_visual_match": 0.14,
    "curiosity_gap": 0.16,
    "progressive_escalation": 0.18,
    "payoff_quality": 0.14,
    "scientific_honesty": 0.10,
    "conciseness_and_bloat": 0.08,
}


def _content_tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "") if len(t) >= 2 and t.lower() not in _STOPWORDS}


def evaluate_script(
    script: VideoScript | dict[str, Any],
    *,
    format_mode: str = "shorts",
    timings_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the 7-dimension Curiosity Journey + 5 Pre-Render Audience Gates on a `VideoScript`."""
    sc = script if isinstance(script, VideoScript) else VideoScript.model_validate(script)
    beats = sc.beats or []
    failed_reasons: list[str] = []
    suggestions: list[dict[str, str]] = []

    if not beats:
        return {
            "passed": False,
            "overall_score": 0.0,
            "format_mode": format_mode,
            "dimension_scores": {k: 0.0 for k in WEIGHTS},
            "failed_reasons": ["empty_script: no beats provided"],
            "suggested_improvements": [{"beat_id": "script", "suggestion": "Add 4-6 escalating beats covering hook -> question -> escalation -> payoff -> ending."}],
            "verified_mode": "heuristic_measured",
        }

    hook_text = (beats[0].narration or sc.hook_summary or "").strip()
    hook_words = len(_TOKEN_RE.findall(hook_text))
    hook_lower = hook_text.lower()
    full_text = " ".join((b.narration or "") for b in beats)
    full_lower = full_text.lower()
    total_words = len(_TOKEN_RE.findall(full_text))

    # 1. Opening Hook Strength
    s_hook = 100.0
    cliches = [c for c in _BANNED_CLICHES if c in hook_lower or (len(full_lower) > 0 and c in full_lower[:80])]
    if cliches:
        s_hook -= min(55.0, 35.0 + 10.0 * (len(cliches) - 1))
        failed_reasons.append(f"opening_cliche_found: {', '.join(cliches)}")
        suggestions.append({"beat_id": beats[0].beat_id, "suggestion": "Remove generic greeting/intro and open directly on the surprising claim or visible action."})
    if hook_words == 0:
        s_hook = 0.0
        failed_reasons.append("empty_hook_narration")
    elif hook_words > 14:
        s_hook -= min(40.0, (hook_words - 14) * 6.0)
        failed_reasons.append(f"opening_hook_too_long: {hook_words} words (aim <= 12 words for instant 0-2s stop)")
        suggestions.append({"beat_id": beats[0].beat_id, "suggestion": f"Trim opening sentence from {hook_words} words to 6-11 punchy words."})
    elif hook_words > 12:
        s_hook -= 12.0
        suggestions.append({"beat_id": beats[0].beat_id, "suggestion": "Tighten opening line to <= 12 words so the hook lands inside 2 seconds."})
    if not any(m in hook_lower for m in _CURIOSITY_MARKERS):
        s_hook -= 20.0
        failed_reasons.append("opening_lacks_surprise_or_question")
        suggestions.append({"beat_id": beats[0].beat_id, "suggestion": "Add a clear contradiction, surprise, or question word (e.g., 'nahi', 'kyun', 'kaise', 'actually', '?')."})
    s_hook = max(0.0, s_hook)

    # 2. Hook <-> Visual Match + Hard Frame-0 Anti-Ad Gate
    b0 = beats[0]
    visual_blob = " ".join([
        str(getattr(b0, "setting", "") or ""),
        str(getattr(b0, "camera", "") or ""),
        str(getattr(b0, "action", "") or ""),
        str(getattr(b0, "prop", "") or ""),
        str(getattr(b0, "visual_focus", "") or ""),
        " ".join(getattr(b0, "story_objects", None) or []),
    ]).lower()
    s_vis = 100.0
    is_default_office = (getattr(b0, "setting", "office_desk") == "office_desk" and getattr(b0, "action", "talk") == "talk" and getattr(b0, "prop", "none") in ("", "none"))
    if is_default_office:
        s_vis -= 40.0
        failed_reasons.append("hook_visual_unconfigured: beat 0 uses default office_desk/talk/none")
        suggestions.append({"beat_id": b0.beat_id, "suggestion": "Specify real opening visual metadata (setting, camera, action, prop/visual_focus) matching the spoken hook."})
    if not visual_blob.strip() or (len(_content_tokens(visual_blob)) < 2):
        s_vis -= 25.0
        suggestions.append({"beat_id": b0.beat_id, "suggestion": "Name the exact hero object/action shown on Frame 0 so renderer matches the spoken hook."})

    # Pre-Render Audience Gate A: No flat UI/phone/waveform/app-ad openers at 0.0s!
    bad_f0_hits = _BAD_FRAME0_RE.findall(visual_blob)
    if (not bad_f0_hits) and re.search(r"\b(phone|waveform|app|ui|chart|graph)\b", visual_blob):
        # Allow a phone ONLY if a human reaction face is explicitly the primary action
        if not re.search(r"\b(face|cringe|shock|eye|hand|human|person|scream|cry|laugh)\b", str(getattr(b0, "camera", "") or "") + " " + str(getattr(b0, "action", "") or "")):
            bad_f0_hits = ["flat_phone_or_graphic_opener"]
    frame0_ad_risk = bool(bad_f0_hits)
    if frame0_ad_risk and format_mode == "shorts":
        s_vis = max(0.0, s_vis - 45.0)
        failed_reasons.append(f"frame0_ad_risk_swipe_trap: beat 0 opens on flat UI/phone/graphic ({', '.join(bad_f0_hits)}) instead of human face/emotion or live 3D action")
        suggestions.append({"beat_id": b0.beat_id, "suggestion": "Open Frame 0 directly on the human face/reaction or high-contrast 3D action; move the phone/waveform/chart to Beat 2 (1.4s+)."})
    s_vis = max(0.0, s_vis)

    # Pre-Render Audience Gate B: Primary Hindi/Hinglish voice MUST start at <= 0.15s!
    hook_voice_delay_sec = 0.0
    if isinstance(timings_data, dict):
        t_beats = timings_data.get("beats") or []
        if t_beats and isinstance(t_beats[0], dict):
            if t_beats[0].get("intro_audio_end") is not None:
                hook_voice_delay_sec = float(t_beats[0]["intro_audio_end"])
            elif timings_data.get("intro_end") is not None:
                hook_voice_delay_sec = float(timings_data["intro_end"])
            elif t_beats[0].get("start") is not None:
                hook_voice_delay_sec = max(0.0, float(t_beats[0]["start"]))
        t_words = timings_data.get("words") or []
        if t_words and isinstance(t_words[0], dict) and t_words[0].get("start") is not None:
            hook_voice_delay_sec = max(hook_voice_delay_sec, float(t_words[0]["start"]))
    if hook_voice_delay_sec > 0.15 and format_mode == "shorts":
        s_hook = max(0.0, s_hook - 45.0)
        failed_reasons.append(f"delayed_hook_voice: primary narration starts at {hook_voice_delay_sec:.2f}s (must be <= 0.15s — viewers swipe before hearing the hook!)")
        suggestions.append({"beat_id": b0.beat_id, "suggestion": f"Move Beat 0 narration to 0.00s and push any intro sound gag/effect ({hook_voice_delay_sec:.2f}s) AFTER the hook line."})

    # Pre-Render Audience Gate C: Plain FAQ hook warning (encourage twist/myth-bust/stakes!)
    has_twist = any(m in hook_lower for m in _TWIST_MARKERS) or bool(re.search(r"\d", hook_text))
    plain_faq_hook = bool(_PLAIN_FAQ_RE.search(hook_lower)) and not has_twist
    if plain_faq_hook and format_mode == "shorts":
        s_hook = max(0.0, s_hook - 10.0)
        suggestions.append({"beat_id": b0.beat_id, "suggestion": "Plain FAQ hook ('X kyun hota hai?') has weaker scroll-stop than a twist/contradiction (e.g., 'Tum gir nahi rahe!' or 'Ungli se nahi aati!')."})

    # Pre-Render Audience Gate D: Mid-section dead-zone check (> 3.2s single beat or > 16 words)
    long_dead_beats: list[str] = []
    if format_mode == "shorts":
        if isinstance(timings_data, dict):
            for tb in (timings_data.get("beats") or []):
                if not isinstance(tb, dict):
                    continue
                dur_b = float(tb.get("end", 0.0)) - float(tb.get("start", 0.0))
                if dur_b > 3.4:
                    long_dead_beats.append(f"{tb.get('id')}={dur_b:.1f}s")
        for b in beats:
            bw = len(_TOKEN_RE.findall(b.narration or ""))
            if bw > 17:
                long_dead_beats.append(f"{b.beat_id}={bw}w")
        if long_dead_beats:
            suggestions.append({"beat_id": "pacing", "suggestion": f"Mid-section dead-zone risk (>3.4s or >17w in one beat): {', '.join(long_dead_beats[:4])}. Add a visual cut/location shift every 2-3s."})

    # Pre-Render Audience Gate E: Honest Viral Potential Tier (separate from Craft QA!)
    if any(w in full_lower for w in _HIGH_STAKES_WORDS) and (bool(re.search(r"\d", full_text)) or len(beats) >= 5):
        viral_tier = "high_stakes_story"
        expected_ceiling = "100K-10M+ (strong emotional/share stakes)"
    elif any(w in full_lower for w in _RELATABLE_TEST_WORDS):
        viral_tier = "relatable_test_shock"
        expected_ceiling = "10K-150K (relatable body test/comment trigger; higher if 70%+ stayed)"
    else:
        viral_tier = "utility_fact"
        expected_ceiling = "1K-30K (pure curiosity/fact; typically low shares/likes)"

    # 3. Curiosity Gap (not spoiling the whole answer in Beat 0!)
    s_gap = 100.0
    if not any(m in hook_lower for m in _CURIOSITY_MARKERS):
        s_gap -= 35.0
    spoils_in_hook = ("kyunki" in hook_lower or "because" in hook_lower) and hook_words >= 10
    if spoils_in_hook:
        s_gap -= 30.0
        failed_reasons.append("curiosity_gap_spoiled_in_hook: opening already gives away the 'because/kyunki' answer")
        suggestions.append({"beat_id": b0.beat_id, "suggestion": "Move the explanation ('kyunki / because') to a later beat; keep Beat 0 as a mystery or contradiction."})
    if len(beats) < 3:
        s_gap -= 30.0
        failed_reasons.append("too_few_beats_for_curiosity_arc")
        suggestions.append({"beat_id": "script", "suggestion": "Use at least 4 beats: pattern interrupt -> question -> escalation -> payoff."})
    s_gap = max(0.0, s_gap)

    # 4. Progressive Escalation (catches repetition / myth-restating stalls!)
    s_esc = 100.0
    prev_tokens: set[str] | None = None
    seen_all_prev: list[set[str]] = []
    for i, b in enumerate(beats):
        toks = _content_tokens(b.narration or "")
        if not toks:
            s_esc -= 20.0
            failed_reasons.append(f"empty_beat:{b.beat_id}")
            continue
        if i > 0 and prev_tokens:
            overlap = len(toks & prev_tokens) / max(1, min(len(toks), len(prev_tokens)))
            if overlap >= 0.65 and len(toks) >= 4:
                s_esc -= 24.0
                failed_reasons.append(f"repetitive_beat:{b.beat_id}_overlaps_{int(overlap*100)}pct_with_prev")
                suggestions.append({"beat_id": b.beat_id, "suggestion": "This beat repeats the previous beat's wording/concept. Replace with new escalation or cut it tighter."})
            elif overlap >= 0.48 and len(toks) >= 5:
                s_esc -= 10.0
                suggestions.append({"beat_id": b.beat_id, "suggestion": f"Moderate overlap ({int(overlap*100)}%) with previous beat — sharpen new information."})
        seen_all_prev.append(toks)
        prev_tokens = toks
    s_esc = max(0.0, s_esc)

    # 5. Payoff Quality
    s_pay = 100.0
    causal_hits = sum(1 for m in _CAUSAL_PAYOFF_MARKERS if m in full_lower)
    if causal_hits == 0:
        s_pay -= 45.0
        failed_reasons.append("weak_payoff: no concrete cause-effect mechanism or measured unit found")
        suggestions.append({"beat_id": beats[-1].beat_id, "suggestion": "Include a concrete physical/biological mechanism (e.g., nerve reflex, pressure, blood flow, exact ms/km value) as the payoff."})
    elif causal_hits < 2:
        s_pay -= 15.0
        suggestions.append({"beat_id": beats[-2].beat_id if len(beats) >= 2 else beats[-1].beat_id, "suggestion": "Deepen the explanation with one extra concrete visual mechanism or verified number."})
    has_digits = bool(re.search(r"\d", full_text))
    if not has_digits and format_mode == "shorts":
        s_pay -= 8.0
    s_pay = max(0.0, s_pay)

    # 6. Scientific Honesty
    s_sci = 100.0
    fact_notes = getattr(sc, "fact_check_notes", None) or []
    overclaims = _OVERCLAIM_RE.findall(full_text)
    if overclaims:
        s_sci -= 40.0
        failed_reasons.append(f"scientific_overclaim: {overclaims}")
        suggestions.append({"beat_id": "script", "suggestion": "Soften unproven absolutes ('100% proven', 'guaranteed') to accurate scientific framing."})
    if not fact_notes:
        s_sci -= 18.0
        suggestions.append({"beat_id": "fact_check_notes", "suggestion": "Add 1-3 short verified fact_check_notes documenting sources/limits before rendering."})
    s_sci = max(0.0, s_sci)

    # 7. Conciseness & Bloat (never forces a tight 22s script to stretch!)
    s_con = 100.0
    if _OUTRO_FILLER_RE.search(full_text):
        s_con -= 25.0
        failed_reasons.append("generic_outro_filler: remove 'thanks for watching / like and subscribe'")
        suggestions.append({"beat_id": beats[-1].beat_id, "suggestion": "Cut generic outro begging — end directly on the payoff or natural connection to the opening."})
    if format_mode == "shorts":
        # ~2.6-3.0 words/sec -> 20s ≈ 52w, 38s ≈ 114w
        if total_words > 125:
            s_con -= min(40.0, (total_words - 125) * 1.2)
            failed_reasons.append(f"shorts_script_bloated: {total_words} words (aim ~55-110 words for 20-38s)")
            suggestions.append({"beat_id": "script", "suggestion": "Tighten wording so the story lands cleanly inside 22-36s without dead setup."})
        elif total_words < 32:
            s_con -= 20.0
            failed_reasons.append(f"shorts_script_too_thin: {total_words} words")
    else:
        if total_words < 120:
            s_con -= 15.0
            suggestions.append({"beat_id": "script", "suggestion": "Long-form script looks short (<120 words) — verify pacing matches target runtime."})
    s_con = max(0.0, s_con)

    dims = {
        "opening_hook_strength": round(s_hook, 1),
        "hook_visual_match": round(s_vis, 1),
        "curiosity_gap": round(s_gap, 1),
        "progressive_escalation": round(s_esc, 1),
        "payoff_quality": round(s_pay, 1),
        "scientific_honesty": round(s_sci, 1),
        "conciseness_and_bloat": round(s_con, 1),
    }
    overall = round(sum(dims[k] * WEIGHTS[k] for k in WEIGHTS), 1)
    critical_fail = any(
        r.startswith(("empty_", "opening_cliche_found", "scientific_overclaim", "repetitive_beat", "delayed_hook_voice", "frame0_ad_risk_swipe_trap"))
        for r in failed_reasons
    )
    passed = (not critical_fail) and overall >= 72.0 and s_hook >= 60.0

    return {
        "passed": passed,
        "overall_score": overall,
        "format_mode": format_mode,
        "total_words": total_words,
        "beat_count": len(beats),
        "estimated_duration_sec": round(total_words / 2.85, 1),
        "viral_potential_tier": viral_tier,
        "expected_ceiling_note": expected_ceiling,
        "audience_gates": {
            "hook_voice_delay_sec": round(hook_voice_delay_sec, 3),
            "hook_voice_instant_ok": hook_voice_delay_sec <= 0.15,
            "frame0_ad_risk": frame0_ad_risk,
            "plain_faq_hook": plain_faq_hook,
            "long_dead_beats": long_dead_beats,
        },
        "dimension_scores": dims,
        "failed_reasons": failed_reasons,
        "suggested_improvements": suggestions,
        "verified_mode": "heuristic_measured",
    }


def gate_script_or_raise(
    script: VideoScript | dict[str, Any],
    *,
    format_mode: str = "shorts",
    timings_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Hard pre-render quality gate raising ValueError with exact fix reasons on fail."""
    res = evaluate_script(script, format_mode=format_mode, timings_data=timings_data)
    if not res["passed"]:
        reasons = "; ".join(res["failed_reasons"]) or f"score {res['overall_score']} < 72"
        raise ValueError(f"Script Intelligence Gate FAILED ({res['overall_score']}/100): {reasons}")
    return res


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("Usage: python -m creatoros.script_intelligence <script.json> [shorts|longform]")
        return 2
    p = Path(args[0])
    mode = args[1] if len(args) > 1 else "shorts"
    res = evaluate_script(json.loads(p.read_text(encoding="utf-8")), format_mode=mode)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
