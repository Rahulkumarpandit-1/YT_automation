"""Phase 2: Curiosity-Driven StoryArchitect, Structured StoryboardEngine & Gates 1-2 QA."""
from __future__ import annotations

import json
import re
from typing import Any

from creatoros.analytics import find_weakest_beat
from creatoros.config import Settings
from creatoros.db import IntelStore
from creatoros.fallbacks import MINOR, record_fallback
from creatoros.llm import LLMRouter
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    HookCandidate,
    PatternRule,
    ResearchDossier,
    RetentionPoint,
    SceneType,
    SFXType,
    StoryboardBeat,
    VideoScript,
)

NARRATIVE_STAGES = (
    "hook",
    "question",
    "mystery",
    "investigation",
    "explanation",
    "revelation",
    "payoff",
)

HOOK_STYLES = (
    "unexpected_question",
    "counterintuitive_statement",
    "hypothetical_situation",
    "mysterious_observation",
    "relatable_everyday_experience",
    "surprising_scientific_revelation",
)

VISUAL_MEDIA = (
    "ai_25d",
    "motion_gfx",
    "blender_3d",
    "real_footage",
    "hybrid",
)

MOTION_TEMPLATES = (
    "orbital_mechanics",
    "physics_diagram",
    "scientific_comparison",
    "timeline_map",
    "anatomy_process",
    "scale_zoom",
    "process_chain",
)

_ROBOTIC_PHRASES = (
    "you see,",
    "turns out,",
    "in conclusion",
    "welcome back",
    "don't forget to subscribe",
    "like and subscribe",
    "बट सड्डनली",
    "टर्न्स आउट",
    "सो पहला",
    "तो बेसिकली",
)

_VALID_CAMERAS = (
    "dolly_push",
    "dolly_pull",
    "truck_right",
    "crane_dive",
    "orbital_arc",
    "macro_focus",
    "split_reveal",
)

_VALID_TRANSITIONS = (
    "match_cut",
    "whip_pan",
    "zoom_through",
    "cross_dissolve",
    "wipe_reveal",
    "hard_cut",
)


def generate_curiosity_topics(
    settings: Settings,
    *,
    category: str = "any",
    count: int = 5,
    language: str = "hinglish",
) -> list[dict[str, str]]:
    """Generate curiosity-driven, visually explainable documentary topics grounded in past analytics."""
    if not (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key):
        record_fallback("story_architect", "no_llm_key_topics", severity=MINOR)
        return [
            {"topic": "What would happen if the Sun suddenly disappeared?", "category": "space", "visual_hook": "Sun extinguishing while Earth flies off its orbit"},
            {"topic": "Why can't airplanes fly straight over the Pacific Ocean?", "category": "science", "visual_hook": "3D globe curved great-circle route"},
            {"topic": "What happens inside your brain during déjà vu?", "category": "psychology", "visual_hook": "Neural pathway misfire scan"},
        ][:count]

    perf_context = ""
    try:
        intel = IntelStore(settings.db_path)
        rules = intel.list_patterns(limit=5)
        if rules:
            perf_context = "OBSERVED CHANNEL LESSONS:\n" + "\n".join(f"- {r.title}: {r.guidance}" for r in rules)
    except Exception:
        pass

    router = LLMRouter(settings)
    try:
        sys_p = (
            "You are a Senior Documentary Development Producer (Fern, Vox, Kurzgesagt, Lemmino caliber). "
            "Propose curiosity-driven topics that ask a vivid, concrete question, have credible scientific or "
            "historical grounding, and can be explained VISUALLY using animated diagrams, 2.5D worlds, and motion."
        )
        usr_p = (
            f"Generate {count} distinct topic ideas for category='{category}' (language='{language}').\n"
            f"{perf_context}\n"
            "Reject generic listicles or unvisualizable philosophy.\n"
            "Return STRICT JSON: {\"topics\": [{\"topic\": \"...\", \"category\": \"space|science|psychology|history|whatif|mystery\", \"why_curious\": \"...\", \"visual_hook\": \"...\"}]}"
        )
        raw, _ = router.complete_json(sys_p, usr_p)
        items = raw.get("topics", []) if isinstance(raw, dict) else []
        return [t for t in items if isinstance(t, dict) and t.get("topic")][:count]
    finally:
        router.close()


def generate_and_rank_hooks(
    topic: str,
    dossier: ResearchDossier,
    settings: Settings,
    *,
    language: str = "hinglish",
) -> list[HookCandidate]:
    """Generate 6 distinct hook variations across 6 psychological styles and rank them cleanly."""
    lang_note = (
        "Write spoken `opener` (MAX 8 WORDS / <1.8s aloud) in punchy everyday Devanagari Hinglish that drops the viewer MID-CRISIS or SHOCKING IMPOSSIBILITY on word 1 (NEVER a calm setup like 'Drone ne glow dekha', AND NEVER start words 1-3 with slow multi-digit measurements like '12,500' or '3,80,000' — lead with immediate danger/mystery first!). Write `caption` as the EXACT word-for-word Roman Hinglish spelling of `opener` (same word count)."
        if language in ("hi", "hinglish")
        else "Write crisp spoken `opener` (MAX 8 WORDS / <1.8s) that drops the viewer mid-crisis or shock on word 1 (never begin words 1-3 with long slow numbers), and matching `caption`."
    )
    if not (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key):
        return [
            HookCandidate(
                opener=f"Kya hoga agar {topic[:45]}?",
                caption=f"Kya hoga agar {topic[:45]}?",
                visual_element="Dramatic opening phenomenon",
                rank=1,
                rank_reason="Offline fallback question hook",
                curiosity=7,
                specificity=7,
                clarity=8,
                emotional_pull=7,
                total_score=7.25,
            )
        ]

    facts_txt = "\n".join(f"[{f.fact_id}] {f.claim}" for f in (dossier.facts or [])[:8])
    router = LLMRouter(settings)
    try:
        sys_p = (
            "You are a Hook Strategist for educational documentaries. Generate 6 honest, non-clickbait opening lines "
            "(strictly 6-9 spoken words each, <2.2 seconds aloud) representing the 6 required styles: unexpected_question, "
            "counterintuitive_statement, hypothetical_situation, mysterious_observation, relatable_everyday_experience, "
            "surprising_scientific_revelation."
        )
        usr_p = (
            f"TOPIC: {topic}\nVERIFIED FACTS:\n{facts_txt}\n\n{lang_note}\n"
            "Score each candidate 1-10 on clarity, curiosity, relevance, surprise, visual_potential, spoken_naturalness.\n"
            "Return STRICT JSON:\n"
            "{\"hooks\": [{\"style\": \"unexpected_question\", \"opener\": \"...\", \"caption\": \"...\", "
            "\"visual_element\": \"concrete 3-second visual frame\", \"curiosity\": 9, \"specificity\": 8, "
            "\"clarity\": 9, \"emotional_pull\": 8, \"rank_reason\": \"...\"}]}"
        )
        raw, _ = router.complete_json(sys_p, usr_p)
        items = raw.get("hooks", []) if isinstance(raw, dict) else []
        candidates: list[HookCandidate] = []
        for item in items:
            if not isinstance(item, dict) or not item.get("opener"):
                continue
            c = max(1, min(10, int(item.get("curiosity", 7))))
            sp = max(1, min(10, int(item.get("specificity", 7))))
            cl = max(1, min(10, int(item.get("clarity", 7))))
            ep = max(1, min(10, int(item.get("emotional_pull", 7))))
            opener_str = str(item["opener"]).strip()
            tot = round((c + sp + cl + ep) / 4.0, 2)
            # Penalize hooks opening with slow 4+ digit numbers (e.g. '12,500...') that stall 0-1.5s retention
            if re.match(r"^\s*[\d\u0966-\u096f][\d,.\u0966-\u096f]{3,}", opener_str):
                tot = round(max(1.0, tot - 2.0), 2)
            candidates.append(
                HookCandidate(
                    opener=opener_str,
                    caption=str(item.get("caption") or item["opener"]).strip(),
                    visual_element=str(item.get("visual_element") or "").strip(),
                    rank_reason=f"[{item.get('style', 'hook')}] {item.get('rank_reason', '')}".strip(),
                    curiosity=c,
                    specificity=sp,
                    clarity=cl,
                    emotional_pull=ep,
                    total_score=tot,
                )
            )
        candidates.sort(key=lambda h: h.total_score, reverse=True)
        for idx, h in enumerate(candidates, start=1):
            h.rank = idx
        return candidates
    finally:
        router.close()


def _format_facts_with_urls(dossier: ResearchDossier) -> str:
    lines = []
    for f in dossier.facts or []:
        lines.append(f"- [{f.fact_id}] ({f.source_name}: {f.source_url}) {f.claim}")
    return "\n".join(lines) or "- [f1] (General established physics/science principles)"


def build_documentary_script_and_storyboard(
    dossier: ResearchDossier,
    settings: Settings,
    *,
    aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    language: str = "hinglish",
    target_duration_sec: int = 60,
    custom_hook: str | None = None,
) -> VideoScript:
    """Build a complete StoryArchitect narrative + structured Storyboard grounded in facts."""
    hooks = generate_and_rank_hooks(dossier.topic, dossier, settings, language=language)
    chosen_hook = (custom_hook or (hooks[0].opener if hooks else dossier.topic)).strip()

    target_words_min = int(round(target_duration_sec * 3.10))
    target_words_max = int(round(target_duration_sec * 3.55))
    if target_duration_sec <= 38:
        beat_min, beat_max = 8, 10
    elif target_duration_sec >= 50:
        beat_min, beat_max = 10, 12
    else:
        beat_min, beat_max = 8, 11

    lang_rules = (
        "LANGUAGE: Spoken `narration` MUST use punchy, fast-paced conversational Hindi in Devanagari script with familiar English nouns (e.g. '20 millisecond में ये submarine पिचक के भाप बन गई!'). Write short beats (`1.8s–3.2s` / 6–12 words each) so cuts snap fast! Keep `caption` as the EXACT WORD-FOR-WORD Roman Hinglish transliteration of `narration` (same spoken words in Latin script—NEVER an unrelated English headline summary!). ZERO robotic filler or CTA."
        if language in ("hi", "hinglish")
        else "LANGUAGE: Crisp, rapid-cut documentary English (`6–12` words / `1.8s–3.2s` per beat)—zero textbook stiffness, zero subscribe/comment CTA filler."
    )

    if not (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key):
        record_fallback("story_architect", "no_llm_key_storyboard", severity=MINOR)
        return _deterministic_documentary_fallback(dossier, chosen_hook, hooks, language=language)

    facts_block = _format_facts_with_urls(dossier)
    media_titles = [
        f"{m.media_type}: {m.title}"
        for m in (dossier.media_candidates or [])[:5]
        if getattr(m, "title", "")
    ]
    media_note = ("AVAILABLE VERIFIED FOOTAGE/STILLS:\n" + "\n".join(f"- {t}" for t in media_titles)) if media_titles else ""
    perf_note = ""
    try:
        rules = IntelStore(settings.db_path).list_patterns(limit=4)
        if rules:
            perf_note = "PAST CHANNEL INSIGHTS:\n" + "\n".join(f"- {r.title}: {r.guidance}" for r in rules)
    except Exception:
        pass

    router = LLMRouter(settings)
    try:
        sys_p = (
            "You are a Senior Documentary Writer & Storyboard Director inspired by Fern, Vox, Kurzgesagt, and Lemmino. "
            "Every video MUST follow: HOOK -> QUESTION -> MYSTERY -> INVESTIGATION -> EXPLANATION -> REVELATION -> PAYOFF. "
            "CRITICAL RULES:\n"
            "1. Stay 100% scientifically accurate. Never invent fake studies or fabricated stats; cite valid `source_fact_ids` for factual claims and established textbook physics principles (e.g., under Einstein's General Relativity, BOTH light AND gravitational changes travel at light speed c — ~8 min 20 sec from Sun to Earth, NEVER instantaneous; and Earth's Moon orbits Earth via Earth's gravity, so if the Sun vanishes, Earth and Moon fly off TOGETHER into deep space rather than the Moon leaving Earth).\n"
            "2. Hit the requested beat count & word target across distinct causal milestones—do not wander into unrelated encyclopedia trivia when answering a hypothetical What-If question.\n"
            "3. Every single beat is a visual demonstration: assign exact `visual_medium` (`ai_25d|motion_gfx|blender_3d|real_footage|hybrid`), "
            "`foreground_elements`, `background_elements`, `camera`, `object_motion`, `lighting`, `transition`, `sfx`, and either "
            "`motion_template` + `motion_params` (for diagrams/orbits/charts/timelines/anatomy/scales) OR a vivid filmable `image_prompt` (for `ai_25d` or `hybrid`). Never put text/words inside `image_prompt`. Keep `stat_label` concise (1-3 words max, e.g. 'EARTH COOLING', 'LIGHT SPEED DELAY' — NEVER an imperative instruction like 'Show that...').\n"
            "4. Mix at least 3 mediums dynamically, NEVER repeat the same `motion_template` on two consecutive beats, and ALWAYS populate accurate `motion_params` matching the template (`scientific_comparison` must supply left_label, left_value, right_label, right_value, unit matching that exact beat; `timeline_map` must supply nodes:[{time,label}]; `process_chain` must supply steps:[...]).\n"
            "5. NEVER include speech bubbles, text, typography, or words inside `image_prompt` (image models mangle text). "
            "6. BEAT 1 & VISUAL MEDIUM RULE: Prefer `blender_3d`, `motion_gfx`, or `real_footage` (or a high-tension `ai_25d` hero action moment—NEVER a calm still skyline) on Beat 1 so movement happens in seconds 0.0-1.5. NEVER ask `ai_25d` (`image_prompt`) to draw multi-planet solar systems, orbital diagrams, Earth+Moon gravity paths, or 'missing Sun void with orbits' (diffusion models fail multi-body orbital physics). Use `ai_25d` strictly for single atmospheric scenes (cutaway/interior macro, dark storm, frozen frosted Earth, deep-sea hydrothermal vent, or human lifestyle context); route ALL orbital, gravity-wave, cutaway-pressure, internal human-organ (heart/brain/lungs/liver/kidneys/intestine), and physics beats to `blender_3d` or `motion_gfx` (mix `blender_3d` + `ai_25d` + `motion_gfx` so scenes never look repetitive). Make the final payoff beat a distinct, memorable conclusion that connects back to Beat 1's question conceptually WITHOUT repeating Beat 1's sentence verbatim!"
            "End cleanly on a memorable scientific `payoff` beat—NO 'comment karo' or 'like/subscribe' beat!"
        )
        usr_p = (
            f"TOPIC: {dossier.topic}\n"
            f"CHOSEN HOOK (MUST be Beat 1's exact spoken opener): {chosen_hook}\n"
            f"TARGET DURATION: ~{target_duration_sec}s (STRICT WORD BUDGET: {target_words_min}-{target_words_max} spoken words total across {beat_min}-{beat_max} concise punchy beats — do NOT exceed {target_words_max} words so audio fits cleanly under 60s!).\n"
            f"ASPECT RATIO: {aspect_ratio.value}\n\n"
            f"{lang_rules}\n\n"
            f"AVAILABLE SOURCES:\n{facts_block}\n\n"
            f"{media_note}\n"
            f"{perf_note}\n"
            f"AVAILABLE MOTION TEMPLATES: {', '.join(MOTION_TEMPLATES)}\n"
            f"CAMERAS (vary across beats!): {', '.join(_VALID_CAMERAS)}\n"
            f"TRANSITIONS: {', '.join(_VALID_TRANSITIONS)}\n\n"
            "Return STRICT JSON matching:\n"
            "{\n"
            '  "title_candidates": ["...", "...", "..."],\n'
            '  "description": "Curiosity-driven documentary summary (40-70 words)",\n'
            '  "hashtags": ["#science", "#documentary", "#space"],\n'
            '  "music_mood": "space_ambient|tension_pulse|wonder_orchestral|dark_mystery",\n'
            '  "pinned_comment": "Thought-provoking question for viewers",\n'
            '  "beats": [\n'
            "    {\n"
            '      "beat_id": "beat_1",\n'
            '      "narrative_stage": "hook|question|mystery|investigation|explanation|revelation|payoff",\n'
            '      "narration": "Spoken line(s) for this scene",\n'
            '      "caption": "Short punchy subtitle text",\n'
            '      "visual_objective": "Exact physical concept the viewer understands from watching this scene",\n'
            '      "visual_medium": "ai_25d|motion_gfx|blender_3d|real_footage|hybrid",\n'
            '      "foreground_elements": ["subject 1", "subject 2"],\n'
            '      "background_elements": ["environment"],\n'
            '      "camera": "dolly_push|dolly_pull|truck_right|crane_dive|orbital_arc|macro_focus|split_reveal",\n'
            '      "object_motion": "What visibly moves/animates inside the frame",\n'
            '      "lighting": "e.g. cold moonlight rim + deep slate shadow",\n'
            '      "transition": "match_cut|whip_pan|zoom_through|cross_dissolve|wipe_reveal|hard_cut",\n'
            '      "sfx": "whoosh|pop|riser|impact|tick|ding",\n'
            '      "stat_value": "Optional concise metric e.g. 8 MIN 20 SEC",\n'
            '      "stat_label": "Optional label e.g. LIGHT TRAVEL TIME",\n'
            '      "visual_query": "Optional search query for NASA/Wikimedia footage",\n'
            '      "motion_template": "orbital_mechanics|physics_diagram|scientific_comparison|timeline_map|anatomy_process|scale_zoom|process_chain or empty",\n'
            '      "motion_params": {},\n'
            '      "image_prompt": "Rich cinematic visual prompt (required for ai_25d/hybrid, zero text inside image)",\n'
            '      "source_fact_ids": ["f1"]\n'
            "    }\n"
            "  ]\n"
            "}"
        )
        raw, provider = router.complete_json(sys_p, usr_p)
        # If first pass came in under minimum word budget for target_duration_sec, do one targeted expansion pass
        raw_words = sum(len(str(it.get("narration", "")).split()) for it in (raw.get("beats") or []) if isinstance(it, dict))
        if raw_words < int(target_words_min * 0.88):
            try:
                exp_p = (
                    f"{usr_p}\n\nIMPORTANT ADJUSTMENT: Your previous draft only had {raw_words} words across {len(raw.get('beats') or [])} beats (~{int(raw_words / 3.0)}s aloud). "
                    f"Output {max(9, beat_min)}-{beat_max} beats totaling {target_words_min}-{target_words_max} spoken words so the finished documentary genuinely fills ~{target_duration_sec}s with rich causal science (light delay, gravity speed, orbital tangent inertia, photosynthesis, cooling timeline, deep-ocean vents)."
                )
                raw2, provider2 = router.complete_json(sys_p, exp_p)
                w2 = sum(len(str(it.get("narration", "")).split()) for it in (raw2.get("beats") or []) if isinstance(it, dict))
                if w2 > raw_words:
                    raw, provider = raw2, provider2
            except Exception:
                pass
        beats: list[StoryboardBeat] = []
        valid_fids = {f.fact_id for f in (dossier.facts or [])}
        prev_tmpl = ""
        for i, item in enumerate(raw.get("beats", []), start=1):
            if not isinstance(item, dict) or not str(item.get("narration", "")).strip():
                continue
            med = str(item.get("visual_medium") or "ai_25d")
            if med not in VISUAL_MEDIA:
                med = "motion_gfx" if item.get("motion_template") in MOTION_TEMPLATES else "ai_25d"
            tmpl = str(item.get("motion_template") or "")
            if tmpl and tmpl not in MOTION_TEMPLATES:
                tmpl = ""
            if tmpl and tmpl == prev_tmpl:
                tmpl = MOTION_TEMPLATES[(MOTION_TEMPLATES.index(tmpl) + 1) % len(MOTION_TEMPLATES)]
            prev_tmpl = tmpl or prev_tmpl
            sfx_raw = str(item.get("sfx") or "whoosh").lower()
            try:
                sfx_val = SFXType(sfx_raw)
            except Exception:
                sfx_val = SFXType.WHOOSH
            fids = [fid for fid in (item.get("source_fact_ids") or []) if fid in valid_fids]
            if not fids and valid_fids:
                fids = [next(iter(valid_fids))]

            stage = str(item.get("narrative_stage") or NARRATIVE_STAGES[min(i - 1, len(NARRATIVE_STAGES) - 1)]).lower()
            if stage not in NARRATIVE_STAGES:
                stage = "explanation"

            beats.append(
                StoryboardBeat(
                    beat_id=str(item.get("beat_id") or f"beat_{i}"),
                    narration=str(item["narration"]).strip(),
                    caption=str(item.get("caption") or item["narration"]).strip()[:120],
                    scene_type=SceneType.STAT_CALLOUT if tmpl else SceneType.TIMELINE_CARD,
                    headline=str(item.get("stat_label") or item.get("visual_objective") or "")[:68],
                    subtext=str(item.get("visual_objective") or "")[:138],
                    stat_value=str(item.get("stat_value") or "")[:30],
                    stat_label=str(item.get("stat_label") or "")[:45],
                    visual_query=str(item.get("visual_query") or item.get("image_prompt") or "")[:200],
                    sfx=sfx_val,
                    source_fact_ids=fids,
                    requires_citation=bool(valid_fids),
                    camera=str(item.get("camera") or _VALID_CAMERAS[i % len(_VALID_CAMERAS)]),
                    transition=str(item.get("transition") or "match_cut"),
                    visual_focus=str(item.get("visual_objective") or ""),
                    narrative_stage=stage,
                    visual_objective=str(item.get("visual_objective") or ""),
                    visual_medium=med,
                    foreground_elements=[str(x) for x in (item.get("foreground_elements") or [])][:4],
                    background_elements=[str(x) for x in (item.get("background_elements") or [])][:4],
                    object_motion=str(item.get("object_motion") or ""),
                    lighting=str(item.get("lighting") or "cinematic slate key with glowing accent rim"),
                    subtitle_hint=str(item.get("stat_value") or ""),
                    motion_template=tmpl,
                    motion_params=item.get("motion_params") if isinstance(item.get("motion_params"), dict) else {},
                    image_prompt=(
                        str(item.get("image_prompt") or item.get("visual_objective") or dossier.topic)
                        if med in ("ai_25d", "hybrid")
                        else str(item.get("image_prompt") or "")
                    ),
                )
            )

        if len(beats) < 3:
            raise ValueError("LLM produced fewer than 3 documentary beats")

        titles = [str(t).strip() for t in (raw.get("title_candidates") or []) if str(t).strip()][:3] or [dossier.topic[:60]]
        raw_mood = str(raw.get("music_mood") or "space_ambient").lower().strip()
        valid_moods = ("space_ambient", "tension_pulse", "wonder_orchestral", "dark_mystery")
        chosen_mood = next((m for m in valid_moods if m in raw_mood), "space_ambient")
        return VideoScript(
            topic=dossier.topic,
            title_candidates=titles,
            description=str(raw.get("description") or dossier.summary or dossier.topic)[:300],
            hashtags=[str(h) for h in (raw.get("hashtags") or ["#science", "#documentary"])][:6],
            hook_summary=chosen_hook,
            pinned_comment=str(raw.get("pinned_comment") or ""),
            chosen_opener=chosen_hook,
            hook_candidates=hooks,
            style_profile="documentary_pro",
            music_mood=chosen_mood,
            llm_provider_used=provider,
            fact_check_notes=[f"[{f.fact_id}] {f.source_name}: {f.source_url}" for f in (dossier.facts or [])[:8]],
            beats=beats,
        )
    finally:
        router.close()


def _deterministic_documentary_fallback(
    dossier: ResearchDossier,
    chosen_hook: str,
    hooks: list[HookCandidate],
    *,
    language: str,
) -> VideoScript:
    claims = [f.claim for f in (dossier.facts or [])] or [
        "Sunlight takes roughly 8 minutes and 20 seconds to reach Earth.",
        "Without solar gravity, Earth would travel in a straight tangent line into deep space.",
        "Within a year, Earth's average surface temperature would plunge below minus 70 degrees Celsius.",
    ]
    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narrative_stage="hook",
            narration=chosen_hook,
            caption=chosen_hook[:90],
            scene_type=SceneType.HOOK_CARD,
            visual_objective="Establish the immediate phenomenon visually",
            visual_medium="ai_25d",
            foreground_elements=["primary subject"],
            background_elements=["deep atmospheric space"],
            camera="dolly_push",
            object_motion="dramatic light dimming",
            lighting="high contrast amber rim light",
            image_prompt=f"cinematic documentary scene depicting: {dossier.topic}",
            source_fact_ids=[dossier.facts[0].fact_id] if dossier.facts else [],
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narrative_stage="explanation",
            narration=claims[0],
            caption=claims[0][:90],
            scene_type=SceneType.STAT_CALLOUT,
            visual_objective="Visualize core physical mechanism and orbit/forces",
            visual_medium="motion_gfx",
            motion_template="orbital_mechanics",
            motion_params={"speed_label": "8 MIN 20 SEC LIGHT DELAY"},
            camera="orbital_arc",
            object_motion="orbital trajectory release vector",
            lighting="dark slate diagram",
            source_fact_ids=[dossier.facts[0].fact_id] if dossier.facts else [],
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narrative_stage="payoff",
            narration=claims[min(1, len(claims) - 1)],
            caption=claims[min(1, len(claims) - 1)][:90],
            scene_type=SceneType.OUTRO_LOOP,
            visual_objective="Show long-term consequence clearly",
            visual_medium="ai_25d",
            camera="dolly_pull",
            object_motion="drifting particles in frozen dark",
            lighting="cold cyan rim light",
            image_prompt=f"cinematic aftermath documentary scene: {claims[min(1, len(claims) - 1)]}",
            source_fact_ids=[dossier.facts[-1].fact_id] if dossier.facts else [],
        ),
    ]
    return VideoScript(
        topic=dossier.topic,
        title_candidates=[dossier.topic[:60]],
        description=dossier.summary or dossier.topic,
        hook_summary=chosen_hook,
        chosen_opener=chosen_hook,
        hook_candidates=hooks,
        style_profile="documentary_pro",
        music_mood="space_ambient",
        beats=beats,
    )


def evaluate_documentary_script_qa(
    script: VideoScript,
    dossier: ResearchDossier,
    *,
    target_duration_sec: int = 60,
) -> dict[str, Any]:
    """Gate 1 (Script QA) + Gate 2 (Storyboard QA). Structural check only — never guarantees virality."""
    issues: list[str] = []
    warnings: list[str] = []
    beats = list(script.beats or [])
    valid_fids = {f.fact_id for f in (dossier.facts or [])}

    # Gate 1 checks
    total_words = script.total_words
    lo_words = int(target_duration_sec * 1.8)
    hi_words = int(target_duration_sec * 3.6)
    if total_words < lo_words:
        issues.append(f"Script too short ({total_words} words < {lo_words} min for {target_duration_sec}s video).")
    elif total_words > hi_words:
        warnings.append(f"Script runs long ({total_words} words > {hi_words} max for {target_duration_sec}s).")

    for b in beats:
        low = (b.narration or "").lower()
        for banned in _ROBOTIC_PHRASES:
            if banned in low:
                issues.append(f"{b.beat_id} contains robotic cliché '{banned}'.")
        if b.requires_citation and valid_fids and not any(fid in valid_fids for fid in (b.source_fact_ids or [])):
            issues.append(f"{b.beat_id} lacks traceable source_fact_id from ResearchDossier.")

    # Duplicate narration check
    seen_norms: list[set[str]] = []
    for b in beats:
        toks = set(re.findall(r"[a-zA-Z0-9\u0900-\u097F]{3,}", (b.narration or "").lower()))
        for prev in seen_norms:
            if toks and prev and len(toks & prev) / max(1, len(toks | prev)) > 0.72:
                issues.append(f"{b.beat_id} repeats content from an earlier beat.")
                break
        seen_norms.append(toks)

    # Gate 2 checks (Storyboard visual coverage & variety)
    if beats and (beats[0].narrative_stage or "hook") != "hook":
        warnings.append("Beat 1 narrative_stage should be 'hook'.")
    if beats and len((beats[0].narration or "").split()) > 13:
        issues.append(f"Beat 1 hook is too slow ({len((beats[0].narration or '').split())} words > 13 max for <3s scroll-stop).")
    elif beats and target_duration_sec <= 45 and len((beats[0].narration or "").split()) > 10:
        warnings.append(f"Beat 1 hook ({len((beats[0].narration or '').split())} words) could be punchier (target 6-10 words).")
    if beats and target_duration_sec <= 45:
        avg_w = total_words / max(1, len(beats))
        if avg_w > 14.5:
            warnings.append(f"Average beat length ({avg_w:.1f} words) is slow for Shorts pacing; target 7-12 words per beat.")
    mediums = set()
    prev_cam_med = None
    for b in beats:
        med = getattr(b, "visual_medium", "auto")
        mediums.add(med)
        if not (getattr(b, "visual_objective", "") or b.visual_focus or b.subtext):
            issues.append(f"{b.beat_id} missing visual_objective explaining what viewer sees.")
        if med in ("ai_25d", "hybrid") and not (getattr(b, "image_prompt", "") or b.visual_query):
            issues.append(f"{b.beat_id} uses {med} without image_prompt.")
        if med == "motion_gfx" and not getattr(b, "motion_template", ""):
            warnings.append(f"{b.beat_id} uses motion_gfx without explicit motion_template.")
        sig = (med, b.camera)
        if prev_cam_med == sig:
            warnings.append(f"{b.beat_id} repeats identical ({med}, {b.camera}) composition as previous beat.")
        prev_cam_med = sig

    if len(beats) >= 6 and len(mediums) < 2:
        warnings.append("Storyboard uses only 1 visual medium across all beats; mix motion_gfx + ai_25d/footage.")

    score = max(0, 100 - len(issues) * 18 - len(warnings) * 5)
    return {
        "passed": len(issues) == 0 and score >= 70,
        "structural_score": score,
        "note": "Structural Script/Storyboard QA only; does not predict or guarantee live YouTube retention.",
        "total_words": total_words,
        "beat_count": len(beats),
        "media_mix": sorted(mediums),
        "issues": issues,
        "warnings": warnings,
    }


def analyze_retention_feedback(
    settings: Settings,
    *,
    job_id: str,
    topic: str,
    aligned_beats: list[AlignedBeat],
    avg_view_duration_sec: float,
    video_duration_sec: float,
    viewed_vs_swiped_away_pct: float | None = None,
    completion_rate_pct: float | None = None,
    likes: int = 0,
    comments: int = 0,
    retention_curve: list[RetentionPoint] | None = None,
) -> dict[str, Any]:
    """Ingest real post-publish performance data and extract actionable storytelling lessons."""
    findings: list[str] = []
    if viewed_vs_swiped_away_pct is not None and viewed_vs_swiped_away_pct < 65.0:
        findings.append(
            f"Hook weak ({viewed_vs_swiped_away_pct:.1f}% stayed to watch < 65%): tighten Beat 1 visual shock & spoken opener."
        )
    apv = (avg_view_duration_sec / max(1.0, video_duration_sec)) * 100.0
    if apv < 70.0:
        findings.append(
            f"Mid-video retention dropped (AVD {avg_view_duration_sec:.1f}s / {apv:.1f}%): simplify explanations or increase visual contrast."
        )
    weak_beat = find_weakest_beat(retention_curve or [], aligned_beats) if retention_curve else None
    if weak_beat:
        findings.append(f"Sharpest drop detected at {weak_beat}: review pacing/visual clarity in that segment.")
    if completion_rate_pct is not None and completion_rate_pct >= 80.0:
        findings.append(f"Strong payoff retention ({completion_rate_pct:.1f}% completion) on topic '{topic[:50]}'.")

    if findings:
        try:
            intel = IntelStore(settings.db_path)
            rules = []
            for idx, txt in enumerate(findings):
                ptype = "hook" if "Hook weak" in txt else ("visual" if "Beat" in txt or "beat_" in txt else "pacing")
                rules.append(
                    PatternRule(
                        pattern_id=f"real_fb_{job_id}_{idx}",
                        niche="documentary",
                        pattern_type=ptype,
                        title=f"Feedback {job_id} #{idx+1}",
                        guidance=txt,
                        confidence=0.95,
                    )
                )
            intel.save_patterns(rules)
        except Exception:
            pass

    return {
        "job_id": job_id,
        "topic": topic,
        "avg_view_duration_sec": round(avg_view_duration_sec, 2),
        "avg_percentage_viewed": round(apv, 1),
        "viewed_vs_swiped_away_pct": viewed_vs_swiped_away_pct,
        "completion_rate_pct": completion_rate_pct,
        "likes": likes,
        "comments": comments,
        "weakest_beat_id": weak_beat,
        "findings": findings,
    }
