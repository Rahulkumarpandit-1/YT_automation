"""Provider-agnostic LLM client with fallback chain and grounded fact-check scripting."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from creatoros.config import Settings
from creatoros.models import (
    ActionCue,
    AspectRatio,
    CharacterSpec,
    ResearchDossier,
    SceneType,
    SFXType,
    StoryboardBeat,
    VideoScript,
)


def _extract_json_block(raw: str) -> dict[str, Any]:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


class LLMRouter:
    """Calls Gemini -> Groq -> OpenRouter -> Ollama in fallback order."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._owns_client = client is None
        self.client = client or httpx.Client(timeout=45.0)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def available_providers(self) -> list[str]:
        providers: list[str] = []
        if self.settings.gemini_api_key:
            providers.append("gemini")
        if self.settings.groq_api_key:
            providers.append("groq")
        if self.settings.openrouter_api_key:
            providers.append("openrouter")
        return providers

    def _call_gemini(self, system: str, prompt: str, *, json_mode: bool = True) -> str:
        candidates = list(
            dict.fromkeys(
                [
                    self.settings.gemini_model,
                    "gemini-flash-lite-latest",
                    "gemini-flash-latest",
                    "gemini-2.5-flash",
                    "gemini-2.5-flash-lite",
                    "gemini-3-flash-preview",
                ]
            )
        )
        last_exc: Exception | None = None
        for model_name in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            for attempt in range(2):
                try:
                    resp = self.client.post(
                        url,
                        headers={"x-goog-api-key": self.settings.gemini_api_key},
                        json={
                            "system_instruction": {"parts": [{"text": system}]},
                            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                            "generationConfig": (
                                {"temperature": 0.65, "maxOutputTokens": 8192, "responseMimeType": "application/json"}
                                if json_mode
                                else {"temperature": 0.4, "maxOutputTokens": 8192}
                            ),
                        },
                        timeout=75.0,
                    )
                    if resp.status_code in (400, 404, 429):
                        last_exc = httpx.HTTPStatusError(
                            f"Gemini {model_name} returned HTTP {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                        break
                    if resp.status_code in (500, 502, 503, 504):
                        last_exc = httpx.HTTPStatusError(
                            f"Gemini {model_name} returned HTTP {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                        if attempt < 1:
                            time.sleep(0.8)
                            continue
                        break
                    resp.raise_for_status()
                    data = resp.json()
                    cand = (data.get("candidates") or [{}])[0]
                    parts = (cand.get("content") or {}).get("parts") or []
                    text_out = next((p.get("text") for p in parts if p.get("text")), "")
                    if not text_out:
                        last_exc = RuntimeError(f"Gemini {model_name} returned empty content ({cand.get('finishReason', 'unknown')})")
                        if attempt < 2:
                            time.sleep(1.0)
                            continue
                        break
                    return text_out
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt < 2:
                        time.sleep(1.2 * (attempt + 1))
                        continue
                    break
        assert last_exc is not None
        raise last_exc

    def _call_openai_compat(self, url: str, api_key: str, model: str, system: str, prompt: str, *, json_mode: bool = True) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.4,
            "max_tokens": 8192,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        resp = self.client.post(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    def _call_ollama(self, system: str, prompt: str, *, json_mode: bool = True) -> str:
        payload: dict[str, Any] = {
            "model": self.settings.ollama_model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        if json_mode:
            payload["format"] = "json"
        resp = self.client.post(
            f"{self.settings.ollama_base_url.rstrip('/')}/api/chat",
            json=payload,
            timeout=60.0,
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"]

    def _call_groq(self, system: str, prompt: str, *, json_mode: bool = True) -> str:
        """Try active Groq JSON models in priority order until one succeeds."""
        groq_models = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "llama-3.3-70b-versatile")
        last_exc: Exception | None = None
        for model_id in groq_models:
            try:
                return self._call_openai_compat(
                    "https://api.groq.com/openai/v1/chat/completions",
                    self.settings.groq_api_key,
                    model_id,
                    system,
                    prompt,
                    json_mode=json_mode,
                )
            except Exception as exc:
                last_exc = exc
                continue
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("No Groq models succeeded.")

    def complete_json(self, system: str, prompt: str) -> tuple[dict[str, Any], str]:
        """Try configured cloud providers then local Ollama, returning (parsed_json, provider_name)."""
        errors: list[str] = []
        # Prefer Gemini first when GEMINI_API_KEY is configured (much cleaner Hinglish & JSON adherence), then Groq/OpenRouter.
        order = ["gemini", "groq"] if (self.settings.gemini_api_key and len(self.settings.gemini_api_key) >= 25) else ["groq", "gemini"]

        for prov in order:
            if prov == "groq" and self.settings.groq_api_key:
                try:
                    raw = self._call_groq(system, prompt)
                    return _extract_json_block(raw), "groq"
                except Exception as exc:
                    errors.append(f"groq: {exc}")
            elif prov == "gemini" and self.settings.gemini_api_key:
                try:
                    return _extract_json_block(self._call_gemini(system, prompt)), "gemini"
                except Exception as exc:
                    errors.append(f"gemini: {exc}")

        if self.settings.openrouter_api_key:
            try:
                raw = self._call_openai_compat(
                    "https://openrouter.ai/api/v1/chat/completions",
                    self.settings.openrouter_api_key,
                    self.settings.openrouter_model or "openrouter/free",
                    system,
                    prompt,
                )
                return _extract_json_block(raw), "openrouter"
            except Exception as exc:
                errors.append(f"openrouter: {exc}")

        try:
            return _extract_json_block(self._call_ollama(system, prompt)), "ollama"
        except Exception as exc:
            errors.append(f"ollama: {exc}")

        raise RuntimeError("All LLM providers failed: " + " | ".join(errors))

    def complete_text(self, system: str, prompt: str) -> tuple[str, str]:
        """Try configured cloud providers then local Ollama, returning (raw_text, provider_name)."""
        errors: list[str] = []
        prefer_groq = (
            bool(self.settings.groq_api_key)
            and self.settings.groq_api_key.startswith("gsk_")
            and (not self.settings.gemini_api_key or len(self.settings.gemini_api_key) >= 25)
        )
        order = ["groq", "gemini"] if prefer_groq else ["gemini", "groq"]

        for prov in order:
            if prov == "groq" and self.settings.groq_api_key:
                try:
                    return self._call_groq(system, prompt, json_mode=False), "groq"
                except Exception as exc:
                    errors.append(f"groq: {exc}")
            elif prov == "gemini" and self.settings.gemini_api_key:
                try:
                    return self._call_gemini(system, prompt, json_mode=False), "gemini"
                except Exception as exc:
                    errors.append(f"gemini: {exc}")

        if self.settings.openrouter_api_key:
            try:
                raw = self._call_openai_compat(
                    "https://openrouter.ai/api/v1/chat/completions",
                    self.settings.openrouter_api_key,
                    self.settings.openrouter_model or "openrouter/free",
                    system,
                    prompt,
                    json_mode=False,
                )
                return raw, "openrouter"
            except Exception as exc:
                errors.append(f"openrouter: {exc}")

        try:
            return self._call_ollama(system, prompt, json_mode=False), "ollama"
        except Exception as exc:
            errors.append(f"ollama: {exc}")

        raise RuntimeError("All LLM providers failed: " + " | ".join(errors))

    def complete_text_with_images(
        self,
        system: str,
        prompt: str,
        image_paths: list[Path] | None = None,
    ) -> tuple[str, str]:
        """Generate text while letting Gemini inspect rendered JPEG frames alongside the prompt."""
        import base64

        imgs = [Path(p) for p in (image_paths or []) if Path(p).is_file()][:3]
        if imgs and self.settings.gemini_api_key:
            parts: list[dict[str, Any]] = []
            for p in imgs:
                try:
                    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                    parts.append({"inlineData": {"mimeType": mime, "data": b64}})
                except Exception:
                    continue
            if parts:
                parts.append({"text": prompt})
                for mod in (self.settings.gemini_model, "gemini-2.5-flash", "gemini-flash-latest"):
                    try:
                        resp = self.client.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                            headers={"x-goog-api-key": self.settings.gemini_api_key},
                            json={
                                "system_instruction": {"parts": [{"text": system}]},
                                "contents": [{"role": "user", "parts": parts}],
                                "generationConfig": {"temperature": 0.35, "maxOutputTokens": 8192},
                            },
                            timeout=75.0,
                        )
                        if resp.status_code == 200:
                            cands = resp.json().get("candidates") or []
                            txt = "".join(pt.get("text", "") for pt in (((cands[0].get("content") or {}).get("parts")) or [])) if cands else ""
                            if txt.strip():
                                return txt, f"gemini-vision:{mod}"
                    except Exception:
                        continue
        return self.complete_text(system, prompt)


def _format_dossier_context(dossier: ResearchDossier) -> str:
    facts_str = "\n".join(
        f"- [{f.fact_id}] ({f.source_name}): {f.claim}" for f in dossier.facts
    )
    media_str = "\n".join(
        f"- [{m.asset_id}] ({m.provider}, {m.media_type}): {m.title}"
        for m in dossier.media_candidates
    ) or "- (none)"
    return (
        f"TOPIC: {dossier.topic}\n"
        f"CANONICAL TITLE: {dossier.canonical_title}\n"
        f"SUMMARY: {dossier.summary}\n\n"
        f"VERIFIED FACTS:\n{facts_str}\n\n"
        f"AVAILABLE MEDIA ASSETS:\n{media_str}"
    )


def _trim_words(text: str, max_words: int = 20) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    clipped = " ".join(words[:max_words]).rstrip(",;:")
    return clipped if clipped.endswith((".", "!", "?")) else clipped + "."


def _build_creative_fallback_script(
    dossier: ResearchDossier,
    aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    language: str = "en",
) -> VideoScript:
    """Minimal premise-derived storyboard used ONLY in offline unit tests with zero LLM keys."""
    topic_clean = (dossier.canonical_title or dossier.topic or "Unexpected Twist").strip()
    lang = (language or "en").strip().lower()
    cast_a = CharacterSpec(name="Hero" if lang == "en" else "हीरो", hat="none", hair_style="short", skin_tone="warm", outfit_color="#2563eb", shirt_style="casual")
    cast_b = CharacterSpec(name="Partner" if lang == "en" else "साथी", hat="none", hair_style="curly", skin_tone="tan", outfit_color="#dc2626", shirt_style="casual")
    settings_cycle = ["office_desk" if any(w in topic_clean.lower() for w in ("office", "boss", "meeting")) else "city_avenue"] * 5
    topic_l = topic_clean.lower()
    objs = [
        o_nm
        for kws, o_nm in (
            (("lie detector",), "lie_detector"),
            (("laptop", "computer"), "laptop"),
            (("coffee", "espresso", "tea", "chai"), "coffee_mug"),
            (("truck",), "truck"),
            (("tire", "tyre", "wheel"), "car_wheel"),
            (("mirror",), "mirror"),
            (("fridge",), "fridge"),
        )
        if any(k in topic_l for k in kws)
    ][:3] or ["phone"]
    en_caps = [
        _trim_words(topic_clean, 11),
        "Everyone around ignored the warning sign right in front of them.",
        "Then he pointed straight at the object and shouted, 'Wait right there!'",
        "Within seconds, the exact moment caught on screen flipped everything.",
        "And nobody expected how fast that single detail changed the outcome.",
    ]
    if lang in ("hi", "hinglish"):
        b_lines = [
            "सामने जो दिख रहा था, असल में पूरी कहानी उससे बिल्कुल उल्टी थी!",
            "आस-पास खड़े किसी ने भी उस छोटे से इशारे पर ध्यान नहीं दिया।",
            "उसने सामने देखते हुए ज़ोर से कहा, 'एक सेकंड रुको, यह अभी चेक करो!'",
            "अगले ही पल सामने आई असली वजह ने पूरे सीन को बदल दिया!",
            "आख़िर में उसी एक छोटी सी हरकत ने पूरा राज़ खोल दिया।",
        ]
    else:
        b_lines = en_caps
    is_horror = any(k in topic_clean.lower() for k in ("horror", "ghost", "haunt", "भूत", "डराव"))

    cams = ["hook_zoom", "two_shot", "close_up", "over_shoulder", "dramatic_zoom"]
    acts = ["think", "point", "talk", "recoil", "nod"]
    moods = ["curious", "shocked", "worried", "smug", "wide_eyed"]
    trans = ["iris_pop", "whip_left", "whip_right", "zoom_punch", "fade_black"]
    sfx_list = [SFXType.POP, SFXType.RISER, SFXType.IMPACT, SFXType.DING, SFXType.BOING]
    beats = []
    for idx, line in enumerate(b_lines):
        has_quote = bool(re.search(r'["“\']([^"\'\n]{4,})["\']', line))
        cap_val = en_caps[idx] if lang == "hinglish" else ""
        beats.append(
            StoryboardBeat(
                beat_id=f"beat_{idx + 1}",
                narration=line,
                caption=cap_val,
                scene_type=SceneType.HOOK_CARD if idx == 0 else (SceneType.OUTRO_LOOP if idx == len(b_lines) - 1 else SceneType.TIMELINE_CARD),
                headline=(cap_val or topic_clean)[:42] if idx == 0 else "",
                sfx=sfx_list[idx],
                requires_citation=False,
                setting=settings_cycle[idx],
                arch_theme="spooky_haunted" if is_horror else "default",
                scene_palette="noir_night" if is_horror else ("sunset_gold" if idx == 3 else "warm_day"),
                camera=cams[idx],
                mood=moods[idx],
                action=acts[idx],
                speak_mode="dialogue" if has_quote else "narrator",
                active_speaker=1 if (has_quote and idx % 2 == 1) else 0,
                story_objects=objs,
                transition=trans[idx],
                cast=[cast_a, cast_b],
                cues=[ActionCue(trigger_phrase=line.split()[-1].strip(".,!?'\"।"), actor=0, action=acts[idx], mood=moods[idx], camera=cams[idx])],
            )
        )
    en_title = _trim_words(topic_clean if lang != "hi" else "The Twist Nobody Saw Coming!", 9)
    return VideoScript(
        topic=dossier.topic,
        title_candidates=[en_title if lang == "hinglish" else topic_clean[:60]],
        description=f"{en_title} — Watch till the twist ending! #shorts #animation" if lang == "hinglish" else topic_clean,
        hashtags=["#shorts", "#storytime", "#animation", "#twist"] if lang == "hinglish" else (["#hindistories", "#animation", "#shorts"] if lang == "hi" else ["#storytime", "#animation", "#shorts"]),
        hook_summary=en_caps[0] if lang == "hinglish" else b_lines[0],
        loop_bridge=en_caps[-1] if lang == "hinglish" else b_lines[-1],
        llm_provider_used="creative_fallback",
        fact_check_notes=["Creative fallback storyboard assembled without LLM."],
        beats=beats,
    )


def build_grounded_template_script(
    dossier: ResearchDossier,
    aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    language: str = "en",
) -> VideoScript:
    """Deterministic fallback script assembled directly from retrieved ResearchDossier facts."""
    facts = dossier.facts
    if len(facts) == 1 and facts[0].fact_id == "premise":
        return _build_creative_fallback_script(dossier, aspect_ratio=aspect_ratio, language=language)
    media = [m for m in dossier.media_candidates if m.local_path]
    f1 = facts[0] if len(facts) > 0 else None
    f2 = facts[1] if len(facts) > 1 else f1
    f3 = facts[2] if len(facts) > 2 else f2
    f4 = facts[3] if len(facts) > 3 else f3

    m1 = media[0].asset_id if len(media) > 0 else None
    m2 = media[1].asset_id if len(media) > 1 else m1

    title_clean = dossier.canonical_title or dossier.topic
    c1 = _trim_words(f1.claim, 20) if f1 else f"{title_clean} pushed physics and engineering to their limit."
    c2 = _trim_words(f2.claim, 20) if f2 else "Under extreme forces, tiny tolerances quickly become catastrophic."
    c3 = _trim_words(f3.claim, 20) if f3 else "Engineers had to rethink every margin of safety from the ground up."
    c4 = _trim_words(f4.claim, 18) if f4 else ""

    beats = [
        StoryboardBeat(
            beat_id="beat_1",
            narration=f"One hidden engineering detail behind {title_clean} changed everything.",
            scene_type=SceneType.HOOK_CARD,
            headline=title_clean[:55],
            subtext="The engineering story most people miss",
            sfx=SFXType.IMPACT,
            source_fact_ids=[f1.fact_id] if f1 else [],
            requires_citation=bool(f1),
        ),
        StoryboardBeat(
            beat_id="beat_2",
            narration=c1,
            scene_type=SceneType.ARCHIVAL_MEDIA if m1 else SceneType.TIMELINE_CARD,
            headline="THE SETUP",
            subtext=(f1.source_name if f1 else "Verified Source")[:90],
            media_asset_id=m1,
            sfx=SFXType.WHOOSH,
            source_fact_ids=[f1.fact_id] if f1 else [],
            requires_citation=bool(f1),
        ),
        StoryboardBeat(
            beat_id="beat_3",
            narration=c2,
            scene_type=SceneType.STAT_CALLOUT,
            headline="CRITICAL POINT",
            stat_value="HIGH STAKES",
            stat_label=title_clean[:40],
            subtext="Verified engineering record",
            sfx=SFXType.RISER,
            source_fact_ids=[f2.fact_id] if f2 else [],
            requires_citation=bool(f2),
        ),
        StoryboardBeat(
            beat_id="beat_4",
            narration=c3,
            scene_type=SceneType.ARCHIVAL_MEDIA if m2 else SceneType.DIAGRAM_SPLIT,
            headline="THE TURNING POINT",
            subtext=(f3.source_name if f3 else "Primary Record")[:90],
            media_asset_id=m2,
            sfx=SFXType.POP,
            source_fact_ids=[f3.fact_id] if f3 else [],
            requires_citation=bool(f3),
        ),
        StoryboardBeat(
            beat_id="beat_5",
            narration=(f"{c4} " if c4 else "") + f"And that is why {title_clean} remains a defining engineering lesson.",
            scene_type=SceneType.OUTRO_LOOP,
            headline="KEY TAKEAWAY",
            subtext="Follow for the next engineering breakdown",
            sfx=SFXType.WHOOSH,
            source_fact_ids=[f4.fact_id] if f4 else [],
            requires_citation=bool(f4),
        ),
    ]

    return VideoScript(
        topic=dossier.topic,
        title_candidates=[
            f"The Hidden Engineering Behind {title_clean}",
            f"Why {title_clean} Changed Engineering Forever",
            f"How {title_clean} Actually Worked",
        ],
        description=(
            f"A quick engineering breakdown of {title_clean}.\n\n"
            + "\n".join(f"Source: {f.source_name} ({f.source_url})" for f in facts[:3] if f.source_url)
        ),
        hashtags=["#engineering", "#science", "#history", "#shorts"] if aspect_ratio == AspectRatio.SHORTS else ["#engineering", "#documentary"],
        hook_summary=beats[0].narration,
        loop_bridge=beats[-1].narration,
        llm_provider_used="grounded_template",
        fact_check_notes=["Deterministic grounded template assembled directly from retrieved facts."],
        beats=beats,
    )


def is_whatif_topic(topic: str) -> bool:
    """Detect imaginative 'What If / High-Concept Thought-Experiment' story topics."""
    t = topic.strip().lower()
    prefixes = (
        "what if ", "in a world ", "in a city ", "in a village ", "everyone ", "only i ", "imagine ",
        "क्या हो अगर", "सोचो अगर", "मान लो", "एक गाँव", "एक शहर", "agar ", "socho ",
    )
    keywords = (
        "what if", "vibecod", "money tree", "net worth", "richer you are", "simulation", "only person",
        "क्या हो अगर", "पैसों का पेड़", "paise ka ped",
    )
    return t.startswith(prefixes) or any(k in t for k in keywords)


_CREATIVE_STORY_MODES = {"whatif", "alt_world", "twist_story", "comedy_skit", "horror", "mystery", "movie_series", "custom"}

_HORROR_MODE_PAT = re.compile(r"\b(horror|ghost|haunt|scary|coffin|creepy|stalker|shadow|cursed|demon|nightmare|whisper|3\s*am|3:14\s*am)\b")
_COMEDY_MODE_PAT = re.compile(r"\b(comedy|funny|skit|intern|coffee\s+machine|awkward|prank|meme|npc|boss|fired|vendor|chai|vibecod)\b")
_MOVIE_MODE_PAT = re.compile(r"\b(snowpiercer|severance|parasite|squid\s+game|inception|interstellar|movie|series|episode|tail\s+section)\b")
# Devanagari matras/anusvara (U+0900..U+097F) count as \W under Python \b, so use explicit Unicode boundaries.
_WB_L = r"(?<![\w\u0900-\u097f])"
_WB_R = r"(?![\w\u0900-\u097f])"

_SCENE_SETUP_RE = re.compile(
    r"^\s*(?:"
    rf"{_WB_L}in\s+(?:the\s+)?\d{{3,4}}s?{_WB_R}|"
    rf"\d{{3,4}}\s*में{_WB_R}|{_WB_L}सन\s*\d{{3,4}}{_WB_R}|"
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d+|"
    rf"{_WB_L}ek\s+(?:din|baar|samay|ladka|ladki|aadmi|aurat|gaon|shehar|raat){_WB_R}|"
    rf"{_WB_L}ek{_WB_R}(?!\s*(?:inch|minute|second|baje|percent|crore|lakh|rupaya|dollar|haath|saas|लाश|खून|चीख|बम))|"
    rf"{_WB_L}एक\s+(?:दिन|बार|समय|लड़का|लड़की|आदमी|औरत|गाँव|शहर){_WB_R}|"
    rf"{_WB_L}a\s+(?:woman|man|boy|girl|guy|person|kid|king|queen|village|town){_WB_R}|"
    rf"{_WB_L}(?:there\s+(?:was|were|once)|once\s+upon|long\s+ago|बहुत\s+समय\s+पहले|today\s+we|in\s+this\s+video|let's\s+talk|this\s+story|इस\s+कहानी\s+में){_WB_R}"
    r")",
    re.IGNORECASE,
)

_HOOK_NUMBER_RE = re.compile(
    rf"(?:\d+|{_WB_L}(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"hundred|thousand|million|billion|twice|double|half|"
    rf"एक|दो|तीन|चार|पाँच|पांच|छह|सात|आठ|नौ|दस|सौ|हजार|हज़ार|लाख|करोड़|आधा){_WB_R})",
    re.IGNORECASE,
)

_HOOK_CONTRADICTION_RE = re.compile(
    rf"{_WB_L}(?:"
    r"never|but|yet|except|instead|impossible|without|until|despite|backward|backwards|"
    r"plastic|fake|lying|liar|invisible|empty|nobody|nothing|alive|dead|par|lekin|magar|sirf|bina|ulta|nakli|jhoot|"
    r"लेकिन|पर|मगर|सिवाय|नहीं|बिना|कभी\s+नहीं|उल्टा|नकली|झूठ|जिंदा|ज़िंदा|अदृश्य|प्लास्टिक|खाली"
    rf"){_WB_R}",
    re.IGNORECASE,
)

_HOOK_THREAT_ODDITY_RE = re.compile(
    rf"(?:[?!—]|{_WB_L}(?:"
    r"warning|alert|threat|kill|killed|dead|die|died|dying|broke|broken|crash|trap|trapped|"
    r"scream|screamed|blood|ghost|haunted|missing|stolen|fired|arrested|shrink|shrunk|secret|"
    r"poison|burn|burned|explode|breathe|breathing|glowing|flashed|stopped|vanished|weird|strange|"
    r"chot|khoon|maut|cheekh|gayab|khatra|dhamki|zeher|saans|chamka|toot|tod|jhoota|shink|"
    r"खून|मौत|चीख|गायब|अलर्ट|खतरा|धमकी|ज़हर|सांस|चमका|टूट|तोड़|भूतिया|अजीब|अचानक|हिला|गिर|बच|फंस|चोरी|गुप्त|दहाड़|कंपन"
    rf"){_WB_R})",
    re.IGNORECASE,
)


def _resolve_hook_word_limit(
    language: str = "en",
    text: str = "",
    *,
    max_words: int | None = None,
    settings: Settings | None = None,
) -> int:
    if max_words is not None and max_words > 0:
        return int(max_words)
    lang_norm = (language or "en").strip().lower()
    is_hi = lang_norm in ("hi", "hinglish") or bool(re.search(r"[\u0900-\u097f]", text or ""))
    if settings is not None:
        return int(settings.hook_word_limit("hi" if is_hi else "en"))
    return 12 if is_hi else 10


def _has_required_script_style(text: str, language: str = "en") -> tuple[bool, str]:
    lang_norm = (language or "en").strip().lower()
    tokens = [t for t in re.split(r"\s+", text.strip()) if re.search(r"[\w\u0900-\u097f]", t)]
    has_dev = bool(re.search(r"[\u0900-\u097f]", text))
    if lang_norm in ("hi", "hinglish"):
        dev_words = sum(1 for t in tokens if re.search(r"[\u0900-\u097f]", t))
        if dev_words < 2 and (dev_words / max(1, len(tokens))) < 0.35:
            return False, "Spoken opener must use Devanagari Hindi script matching Studio Hinglish/Hindi narration setting."
    elif lang_norm == "en" and has_dev:
        return False, "English opener must not contain Devanagari script."
    return True, ""


def _judge_opener_premise_llm(
    router: LLMRouter,
    items: list[tuple[int, str]],
    *,
    topic: str,
    genre: str,
    language: str,
) -> dict[int, tuple[bool, str]]:
    """Judge via LLM rubric whether each opener preserves the topic premise and stands cleanly on its own."""
    if not items or not (topic or "").strip():
        return {}
    sys_msg = (
        f"You are a strict Narrative Consistency Judge for [{genre.upper()}] Shorts.\n"
        "Evaluate each opening line against this 3-point PREMISE RUBRIC:\n"
        "1. STANDALONE SENSE: Does the opener make clear sense to a viewer who has NOT seen the video title?\n"
        "2. CORE PREMISE PRESERVED: Does it preserve or directly trigger the premise's central rule/situation/subject "
        "(reject disconnected side-gags, downstream consequences without the cause, or vague generic teasers)?\n"
        "3. PLAIN CLARITY: Is the listener immediately grounded in what happens, rather than guessing?"
    )
    req_items = [{"idx": idx, "opener": op} for idx, op in items]
    usr_msg = (
        f"TOPIC / PREMISE: {topic}\nGENRE: {genre} | LANGUAGE: {language}\nOPENERS:\n"
        f"{json.dumps(req_items, ensure_ascii=False)}\n"
        'Return strict JSON: {"judgements": [{"idx": 0, "keeps_premise": true|false, "reason": "1 concise line"}]}'
    )
    verdicts: dict[int, tuple[bool, str]] = {}
    try:
        res, _ = router.complete_json(sys_msg, usr_msg)
        for row in (res.get("judgements") or []) if isinstance(res, dict) else []:
            if isinstance(row, dict) and "idx" in row and "keeps_premise" in row:
                idx = int(row["idx"])
                keep = bool(row["keeps_premise"])
                reason = str(row.get("reason") or "").strip()[:140]
                verdicts[idx] = (keep, reason)
    except Exception:
        pass
    return verdicts


def validate_opening_hook(
    text: str,
    *,
    genre: str = "auto",
    language: str = "en",
    topic: str = "",
    max_words: int | None = None,
    settings: Settings | None = None,
    router: LLMRouter | None = None,
) -> tuple[bool, list[str]]:
    """Verify Beat-1 spoken opening line obeys Phase S7 rules (script, word cap, anchor, and optional LLM premise rubric)."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return False, ["Opening hook is empty."]

    tokens = [t for t in re.split(r"\s+", clean) if re.search(r"[\w\u0900-\u097f]", t)]
    word_limit = _resolve_hook_word_limit(language, clean, max_words=max_words, settings=settings)
    reasons: list[str] = []
    if len(tokens) < 3:
        reasons.append(f"Too short ({len(tokens)} spoken words; need 3-{word_limit}).")
    if len(tokens) > word_limit:
        reasons.append(f"Too long ({len(tokens)} spoken words; max {word_limit}).")

    low = clean.lower()
    if _SCENE_SETUP_RE.search(clean):
        reasons.append("Starts with forbidden setup phrase (date, 'Ek...', 'A woman...', or intro filler).")

    if (genre or "").lower() != "alt_world" and (
        low.startswith("in this town") or low.startswith("is shehar mein") or clean.startswith("इस शहर में")
    ):
        reasons.append("Leaks alt-world 'In this town' setup into non-alt_world genre.")

    if any(p in low for p in ("चैन से सोते", "peacefully slept", "lived peacefully", "calmly sat", "calmly walked")):
        reasons.append("Only sets a peaceful/passive scene with no immediate hook.")

    script_ok, script_reason = _has_required_script_style(clean, language)
    if not script_ok:
        reasons.append(script_reason)

    if router is not None and (topic or "").strip():
        verdict = _judge_opener_premise_llm(router, [(0, clean)], topic=topic, genre=genre, language=language).get(0)
        if verdict is not None and not verdict[0]:
            why = f" ({verdict[1]})" if verdict[1] else ""
            reasons.append(f"Drops the core premise; opener must make sense on its own without knowing the topic{why}.")

    has_anchor = bool(
        _HOOK_NUMBER_RE.search(clean)
        or _HOOK_CONTRADICTION_RE.search(clean)
        or _HOOK_THREAT_ODDITY_RE.search(clean)
    )
    if not has_anchor:
        reasons.append("Missing concrete oddity, contradiction, number, threat, or question.")

    return len(reasons) == 0, reasons


def _attach_beat0_visual_element(beat0: dict[str, Any], *, visual_element: str, opener: str) -> None:
    """Attach the strangest visual element of the hook onto Beat 0 so it renders immediately at t=0."""
    if not isinstance(beat0, dict):
        return
    beat0["transition"] = "cut"
    beat0["is_beat_zero"] = True
    ve = (visual_element or "").strip()
    if not ve:
        return

    beat0["visual_focus"] = ve[:48]
    if not str(beat0.get("visual_query") or "").strip():
        beat0["visual_query"] = ve[:120]

    num_m = re.search(r"(\d+(?:[.,:]\d+)?\s*(?:%|cm|mm|km|sec|s|min|hr|hrs|am|pm|₹|\$|k|m|b)?)", ve + " " + opener, re.IGNORECASE)
    if num_m and not str(beat0.get("stat_value") or "").strip():
        val = num_m.group(1).strip()
        if len(val) <= 18 and re.search(r"\d", val):
            beat0["stat_value"] = val[:32]
            if not str(beat0.get("prop_text") or "").strip():
                beat0["prop_text"] = val.upper()[:24]

    objs = list(beat0.get("story_objects") or [])
    ve_words = ve.split()
    ve_slug = re.sub(r"[^a-z0-9]+", "_", ve.lower()).strip("_")[:36]
    if (
        ve_slug
        and 1 <= len(ve_words) <= 4
        and not ve_slug.startswith(("person_", "roommate_", "character_", "developer_", "someone_", "ek_"))
        and ve_slug not in objs
        and len(objs) < 4
    ):
        objs.insert(0, ve_slug)
        beat0["story_objects"] = objs

    # Keep Beat 0 setting/action/props synchronized with the winning opener so Beat 1
    # never speaks about standing in a line while staging a seated gaming rig (or vice versa).
    op_low = (opener or "").lower()
    is_queue_opener = any(
        kw in op_low for kw in ("queue", "line mein", "line me", "standing in line", "bus stop", "waiting in", "लाइन", "खड़े", "कतार", "इंतज़ार")
    ) and not any(gk in op_low for gk in ("game", "gaming", "controller", "गेम", "लैपटॉप"))
    is_gaming_opener = any(gk in op_low for gk in ("game", "gaming", "गेम", "कंप्यूटर", "controller"))
    if is_queue_opener:
        if any(k in op_low for k in ("bank", "बैंक")):
            beat0["setting"] = "office_interior"
            vq_default = "Person standing in a slow bank queue glancing impatiently at wristwatch and wall clock"
        else:
            beat0["setting"] = "bus_stop"
            vq_default = "Person standing outdoors waiting in line glancing impatiently at wristwatch and clock"
        beat0["action"] = "stand"
        beat0["action_target"] = "wristwatch"
        beat0["prop"] = "watch"
        beat0["visual_query"] = vq_default
        cleaned_objs = [o for o in objs if not any(bad in str(o).lower() for bad in ("game_controller", "glowing_tv", "gaming_"))]
        for need in ("wristwatch", "wall_clock"):
            if need not in cleaned_objs and len(cleaned_objs) < 4:
                cleaned_objs.append(need)
        beat0["story_objects"] = cleaned_objs
    elif is_gaming_opener and str(beat0.get("setting") or "").lower() in ("gaming_bedroom", "bedroom", ""):
        beat0["setting"] = "gaming_bedroom"
        beat0["action"] = "sit"
        if not str(beat0.get("action_target") or "").strip():
            beat0["action_target"] = "game_controller"


def _tighten_overlong_hooks(
    router: LLMRouter,
    overlong_items: list[tuple[int, dict[str, Any]]],
    *,
    word_limit: int,
    topic: str,
    genre: str,
    language: str,
    lang_block: str,
) -> dict[int, dict[str, Any]]:
    """Send candidates rejected ONLY for length back once to tighten inside word_limit preserving meaning & anchor."""
    if not overlong_items:
        return {}
    sys_msg = (
        f"You are a precision Shorts Hook Editor for [{genre.upper()}]. "
        f"Tighten each overlong opening line to AT MOST {word_limit} spoken words while keeping the EXACT same premise, meaning, concrete oddity/number/anchor, and script style!\n"
        f"{lang_block}"
    )
    req_list = [{"idx": idx, "opener": c["opener"], "caption": c.get("caption", "")} for idx, c in overlong_items]
    usr_msg = (
        f"PREMISE: {topic}\nTARGET MAX WORDS: {word_limit}\nCANDIDATES TO TIGHTEN:\n"
        f"{json.dumps(req_list, ensure_ascii=False)}\n"
        'Return strict JSON: {"tightened": [{"idx": 0, "opener": "<= limit words", "caption": "..."}]}'
    )
    out: dict[int, dict[str, Any]] = {}
    try:
        res, _ = router.complete_json(sys_msg, usr_msg)
        for item in (res.get("tightened") or []) if isinstance(res, dict) else []:
            if isinstance(item, dict) and item.get("opener"):
                out[int(item["idx"])] = item
    except Exception:
        pass
    return out


def _force_rank_valid_candidates(
    router: LLMRouter,
    valid_cands: list[dict[str, Any]],
    *,
    topic: str,
    genre: str,
    language: str,
) -> list[dict[str, Any]]:
    """Forced comparative ranking among valid candidates, prioritizing clarity and concreteness over empty drama."""
    if len(valid_cands) <= 1:
        for i, c in enumerate(valid_cands, start=1):
            c["rank"] = i
            c["total_score"] = 100.0
        return valid_cands

    indexed = [{"idx": i, "opener": c["opener"], "visual_element": c.get("visual_element", "")} for i, c in enumerate(valid_cands)]
    sys_msg = (
        f"You are a ruthless Viral Shorts Editor for [{genre.upper()}]. "
        "Judge and force-rank ALL valid opening lines strictly from 1 (best) to "
        f"{len(valid_cands)} (weakest) with NO TIES.\n"
        "CLARITY & CONCRETENESS FIRST (ANTI-MELODRAMA RULE):\n"
        "- A viewer scrolling at full speed must understand the exact concrete situation on the FIRST listen.\n"
        "- Reject theatrical buzzwords, abstract exaggeration, vague dread, or overwrought drama that blurs the premise (`clarity_ok: false`).\n"
        "- A plain, specific, visually concrete hook with clear premise stakes MUST ALWAYS outrank dramatic fluff (`clarity_ok: true` beats `clarity_ok: false`)."
    )
    usr_msg = (
        f"PREMISE: {topic}\nLANGUAGE: {language}\nVALID CANDIDATES:\n{json.dumps(indexed, ensure_ascii=False)}\n"
        'Return strict JSON: {"ranked": [{"idx": 0, "rank": 1, "clarity_ok": true, "clarity_score": 9, "reason": "Clear, concrete premise & strong curiosity gap"}]}'
    )
    try:
        res, _ = router.complete_json(sys_msg, usr_msg)
        ranked_list = list(res.get("ranked") or []) if isinstance(res, dict) else []
        by_idx = {int(r["idx"]): r for r in ranked_list if isinstance(r, dict) and "idx" in r and "rank" in r}
        if by_idx:
            order = sorted(
                range(len(valid_cands)),
                key=lambda i: (
                    0 if by_idx.get(i, {}).get("clarity_ok", True) is not False else 1,
                    int(by_idx.get(i, {}).get("rank", 99)),
                    -int(by_idx.get(i, {}).get("clarity_score", 7) or 7),
                    i,
                ),
            )
            for new_r, i in enumerate(order, start=1):
                c = valid_cands[i]
                row = by_idx.get(i, {})
                c["rank"] = new_r
                if "clarity_ok" in row:
                    c["clarity_ok"] = bool(row["clarity_ok"])
                if "clarity_score" in row:
                    c["clarity"] = max(0, min(10, int(row["clarity_score"] or 0)))
                r_txt = str(row.get("reason") or "").strip()[:140]
                if r_txt:
                    c["rank_reason"] = r_txt
                c["total_score"] = float(max(10, 100 - (new_r - 1) * 15))
            return [valid_cands[i] for i in order]
    except Exception:
        pass

    order = sorted(
        range(len(valid_cands)),
        key=lambda i: (
            int(valid_cands[i]["rank"]) if int(valid_cands[i].get("rank") or 0) > 0 else 99,
            -float(valid_cands[i].get("total_score") or 0.0),
            i,
        ),
    )
    for new_r, i in enumerate(order, start=1):
        valid_cands[i]["rank"] = new_r
        valid_cands[i]["total_score"] = float(max(10, 100 - (new_r - 1) * 15))
    return [valid_cands[i] for i in order]


def _verify_hook_claims_against_sources(
    router: LLMRouter,
    *,
    chosen_hook: dict[str, Any],
    topic: str,
    context: str,
    genre: str,
    language: str,
    word_limit: int,
    lang_block: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Verify quantitative AND descriptive/qualitative factual claims in chosen opener for true_story & mystery modes."""
    if (genre or "").lower() not in ("true_story", "mystery"):
        return chosen_hook
    opener = str(chosen_hook.get("opener") or "").strip()
    if not opener or not (context or "").strip():
        return chosen_hook
    sys_msg = (
        "You are a strict Fact-Check Editor for documentary Shorts. "
        "Inspect BOTH numbers/scale AND descriptive adjectives/modifiers in the chosen opening hook against VERIFIED SOURCES/CONTEXT.\n"
        "- QUANTITATIVE CHECK: Every number, percentage, fraction, and scope claim (e.g. 'half the internet', '20,000', '90%') must be explicitly supported.\n"
        "- DESCRIPTIVE OVERCLAIM CHECK: Catch unsupported descriptive exaggerations, sensational adjectives, or invented traits/causes "
        "(e.g. calling normal ~6-foot emus 'giant emus', saying 'mutant', 'bloodthirsty', 'deadliest ever', 'unstoppable', or 'destroyed all servers' when sources do not state that).\n"
        "- If ANY quantitative OR descriptive claim goes beyond the sources, set `supported: false` and rewrite `verified_opener` "
        f"(<= {word_limit} spoken words!) so it is strictly accurate, clear, and still curiosity-driven.\n"
        f"{lang_block}"
    )
    usr_msg = (
        f"GENRE: {genre} | TOPIC: {topic}\nOPENING HOOK: {opener}\n\nVERIFIED SOURCES:\n{context[:1800]}\n\n"
        'Return strict JSON: {"supported": true|false, "issue": "...", "verified_opener": "...", "verified_caption": "..."}'
    )
    try:
        res, _ = router.complete_json(sys_msg, usr_msg)
        if isinstance(res, dict) and res.get("supported") is False and str(res.get("verified_opener") or "").strip():
            cand = re.sub(r"\s+", " ", str(res["verified_opener"]).strip())
            ok_v, _ = validate_opening_hook(cand, genre=genre, language=language, topic=topic, max_words=word_limit, settings=settings)
            if ok_v:
                chosen_hook = dict(chosen_hook)
                chosen_hook["opener"] = cand
                if str(res.get("verified_caption") or "").strip():
                    chosen_hook["caption"] = str(res["verified_caption"]).strip()[:140]
                chosen_hook["rank_reason"] = (
                    f"{chosen_hook.get('rank_reason', '')} [Fact-checked: {str(res.get('issue') or 'toned to match sources')[:60]}]"
                ).strip()
    except Exception:
        pass
    return chosen_hook


def _score_hook_candidates_list(
    raw_candidates: list[Any],
    *,
    genre: str,
    language: str,
    topic: str = "",
    router: LLMRouter | None = None,
    lang_block: str = "",
    settings: Settings | None = None,
    allow_llm_refinements: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Validate candidates, tighten length-only rejects once, force-rank valid ones, and pick Rank 1."""
    word_limit = _resolve_hook_word_limit(language, settings=settings)
    scored: list[dict[str, Any]] = []
    for item in (raw_candidates or [])[:5]:
        if not isinstance(item, dict):
            continue
        opener = re.sub(r"\s+", " ", str(item.get("opener") or "").strip())
        if not opener:
            continue
        ok, reasons = validate_opening_hook(opener, genre=genre, language=language, topic=topic, settings=settings)
        raw_rank = int(item.get("rank") or 0)
        cur = max(0, min(10, int(item.get("curiosity", 0) or 0)))
        spec = max(0, min(10, int(item.get("specificity", 0) or 0)))
        clar = max(0, min(10, int(item.get("clarity", 0) or 0)))
        emo = max(0, min(10, int(item.get("emotional_pull", 0) or 0)))
        fallback_score = float(max(10, 100 - (raw_rank - 1) * 15)) if raw_rank > 0 else float(cur + spec + clar + emo)
        scored.append(
            {
                "opener": opener,
                "caption": str(item.get("caption") or "").strip()[:140],
                "visual_element": str(item.get("visual_element") or "").strip()[:80],
                "rank": raw_rank,
                "rank_reason": str(item.get("rank_reason") or "").strip()[:160],
                "curiosity": cur,
                "curiosity_reason": str(item.get("curiosity_reason") or "").strip()[:120],
                "specificity": spec,
                "specificity_reason": str(item.get("specificity_reason") or "").strip()[:120],
                "clarity": clar,
                "clarity_reason": str(item.get("clarity_reason") or "").strip()[:120],
                "emotional_pull": emo,
                "emotional_pull_reason": str(item.get("emotional_pull_reason") or "").strip()[:120],
                "total_score": fallback_score if ok else round(fallback_score * 0.25, 2),
                "valid": ok,
                "rejection_reasons": reasons,
            }
        )

    length_only = [
        (idx, c) for idx, c in enumerate(scored)
        if not c["valid"] and len(c["rejection_reasons"]) == 1 and c["rejection_reasons"][0].startswith("Too long")
    ]
    tightened_any = False
    if length_only and router is not None and allow_llm_refinements:
        tight_map = _tighten_overlong_hooks(
            router,
            length_only,
            word_limit=word_limit,
            topic=topic,
            genre=genre,
            language=language,
            lang_block=lang_block,
        )
        for idx, new_item in tight_map.items():
            if 0 <= idx < len(scored):
                new_op = re.sub(r"\s+", " ", str(new_item.get("opener") or "").strip())
                if new_op:
                    ok2, reasons2 = validate_opening_hook(new_op, genre=genre, language=language, topic=topic, settings=settings)
                    scored[idx]["opener"] = new_op
                    if new_item.get("caption"):
                        scored[idx]["caption"] = str(new_item["caption"]).strip()[:140]
                    scored[idx]["valid"] = ok2
                    scored[idx]["rejection_reasons"] = reasons2
                    if ok2:
                        tightened_any = True

    if router is not None and allow_llm_refinements and (topic or "").strip():
        prem_check_items = [(idx, c["opener"]) for idx, c in enumerate(scored) if c["valid"]]
        if prem_check_items:
            verdicts = _judge_opener_premise_llm(
                router,
                prem_check_items,
                topic=topic,
                genre=genre,
                language=language,
            )
            for idx, (keeps_premise, p_reason) in verdicts.items():
                if not keeps_premise and 0 <= idx < len(scored):
                    why = f" ({p_reason})" if p_reason else ""
                    scored[idx]["valid"] = False
                    scored[idx]["rejection_reasons"].append(
                        f"Drops the core premise; opener must make sense on its own without knowing the topic{why}."
                    )
                    scored[idx]["total_score"] = round(scored[idx]["total_score"] * 0.25, 2)

    valid_pool = [c for c in scored if c["valid"]]
    if len(valid_pool) >= 2 and router is not None and allow_llm_refinements:
        valid_pool = _force_rank_valid_candidates(
            router,
            valid_pool,
            topic=topic,
            genre=genre,
            language=language,
        )
    else:
        valid_pool.sort(
            key=lambda x: (
                int(x["rank"]) if int(x.get("rank") or 0) > 0 else 99,
                -float(x.get("total_score") or 0.0),
            )
        )
        for r_idx, c in enumerate(valid_pool, start=1):
            c["rank"] = r_idx
            c["total_score"] = float(max(10, 100 - (r_idx - 1) * 15))

    for inv in scored:
        if not inv["valid"]:
            inv["rank"] = 0

    best = valid_pool[0] if valid_pool else (max(scored, key=lambda x: x["total_score"]) if scored else None)
    return scored, best


def generate_and_score_hook_candidates(
    router: LLMRouter,
    *,
    topic: str,
    context: str,
    genre: str,
    language: str,
    lang_block: str,
    settings: Settings | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Ask the LLM for 5 force-ranked opening-line candidates obeying Phase S7 rules and pick Rank 1."""
    word_limit = _resolve_hook_word_limit(language, settings=settings)
    sys_msg = (
        f"You are an elite viral Shorts Hook Copywriter & Visual Director for genre [{genre.upper()}].\n"
        "Generate EXACTLY 5 wildly different candidate opening lines (spoken line 1) for the given premise.\n"
        "STRICT HOOK RULES FOR EVERY CANDIDATE:\n"
        f"1. HARD WORD LIMIT: Each `opener` MUST be AT MOST {word_limit} spoken words.\n"
        "2. STANDALONE PREMISE + ANCHOR: Must make 100% sense ON ITS OWN without reading the title, keeping the premise's core rule/fact + a concrete oddity, contradiction, number, threat, or question.\n"
        "2b. ANTI-OBVIOUS CURIOSITY GAP: NEVER open with a flat, predictable statement (e.g. 'power went out so lights turned red'). Open with a counter-intuitive paradox, hidden mechanism, surprising stake, or question that makes viewers stop to find out HOW or WHY.\n"
        "3. BANNED OPENERS: NEVER set the scene calmly, NEVER start with a year/date ('In 1932...', '1932 में...'), "
        "NEVER start with 'Ek...', 'Ek din...', 'एक लड़का...', 'A woman...', 'A man...', 'Once upon...', or repeat the title flatly.\n"
        "4. CLARITY OVER EMPTY DRAMA: Every opener must be instantly clear and concrete on first listen. Plain visual stakes beat dramatic fluff or vague hype.\n"
        "5. T=0 VISUAL PAIRING: Specify `visual_element` — the SINGLE strangest visual element (1-4 word object, creature, number, or reaction) already visible at frame 0 (t=0).\n"
        "6. FORCED COMPARATIVE RANKING: Rank all 5 strictly from `rank: 1` (strongest & clearest) to `rank: 5` (weakest) with NO TIES and a 1-line comparative `rank_reason`.\n"
        f"{lang_block}"
    )
    usr_msg = (
        f"TOPIC / PREMISE: {topic}\n"
        + (f"CONTEXT:\n{context[:1200]}\n\n" if context else "\n")
        + "Return STRICT JSON with exactly 5 entries:\n"
        "{\n"
        '  "hook_candidates": [\n'
        "    {\n"
        f'      "opener": "<= {word_limit} spoken words strictly in requested narration language/script",\n'
        '      "caption": "<Roman Hinglish / requested language caption>",\n'
        '      "visual_element": "<1-4 word concrete 3D object/creature/number visible at t=0>",\n'
        '      "rank": 1,\n'
        '      "rank_reason": "<why this ranks above the other candidates>"\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    best: dict[str, Any] | None = None
    scored: list[dict[str, Any]] = []
    try:
        res, _ = router.complete_json(sys_msg, usr_msg)
        scored, best = _score_hook_candidates_list(
            list(res.get("hook_candidates") or []) if isinstance(res, dict) else [],
            genre=genre,
            language=language,
            topic=topic,
            router=router,
            lang_block=lang_block,
            settings=settings,
        )
        if scored and not any(c["valid"] for c in scored):
            fix_usr = (
                usr_msg
                + "\n\nPREVIOUS CANDIDATES WERE REJECTED FOR:\n"
                + "\n".join(f"- '{c['opener']}' -> {', '.join(c['rejection_reasons'])}" for c in scored)
                + f"\nRewrite 5 brand new compliant candidates strictly <= {word_limit} words keeping the core premise!"
            )
            res2, _ = router.complete_json(sys_msg, fix_usr)
            scored2, best2 = _score_hook_candidates_list(
                list(res2.get("hook_candidates") or []) if isinstance(res2, dict) else [],
                genre=genre,
                language=language,
                topic=topic,
                router=router,
                lang_block=lang_block,
                settings=settings,
            )
            if scored2:
                scored, best = scored2, best2
        if best:
            best = _verify_hook_claims_against_sources(
                router,
                chosen_hook=best,
                topic=topic,
                context=context,
                genre=genre,
                language=language,
                word_limit=word_limit,
                lang_block=lang_block,
                settings=settings,
            )
    except Exception:
        pass
    return scored, best


def regenerate_opening_hook_beat0(
    script: VideoScript,
    settings: Settings,
    *,
    genre: str = "auto",
    language: str = "en",
    context: str = "",
) -> VideoScript:
    """Regenerate Beat 0 opening line + t=0 visual element once when QA rejects Beat 1 hook rules."""
    if not script.beats:
        return script
    router = LLMRouter(settings)
    lang_block = _language_directive(language)
    context_lines = context or " ".join(b.narration for b in script.beats[1:4])
    try:
        scored, best = generate_and_score_hook_candidates(
            router,
            topic=script.topic,
            context=f"Rest of story: {context_lines}",
            genre=genre,
            language=language,
            lang_block=lang_block,
            settings=settings,
        )
        if not best:
            return script

        raw = script.model_dump()
        raw["chosen_opener"] = best["opener"]
        raw["hook_candidates"] = scored
        raw["hook_summary"] = best["opener"][:140]
        b0 = raw["beats"][0]
        b0["narration"] = best["opener"]
        if best.get("caption"):
            b0["caption"] = best["caption"]
        _attach_beat0_visual_element(
            b0,
            visual_element=best.get("visual_element", ""),
            opener=best["opener"],
        )
        _sanitize_storyboard_payload(
            raw,
            valid_facts=set(),
            valid_media=[],
            visual_style="cartoon",
            is_creative=genre in _CREATIVE_STORY_MODES,
        )
        from creatoros.asset_library import resolve_and_cache_missing_assets

        resolve_and_cache_missing_assets(raw, settings, router=router)
        _ensure_min_storyboard_beats(raw)
        return VideoScript.model_validate(raw)
    finally:
        router.close()


_MYSTERY_MODE_PAT = re.compile(r"\b(mystery|detective|vanish|disappear|secret\s+door|clue|missing|locked\s+room|elevator)\b")
_ALT_WORLD_MODE_PAT = re.compile(
    r"\b(in\s+this\s+(world|town|city|village)|in\s+a\s+town|iss?\s+sh[ae]h?[ae]r\s+m[ae]i?n?|tiny\s+humans?|miniature|shrunk|giant\s+world|superpower\w*|floating\s+number|above\s+their\s+heads?|level\s+\d+|anti[- ]?gravity|bizarre\s+rule)\b"
    r"|इस\s+(शहर|गाँव|दुनिया)\s+में"
)


_EXPLAINER_CURIOSITY_PAT = re.compile(
    r"\b(?:why\s+(?:do|does|did|is|are|can|would|don't|doesn't)|"
    r"how\s+(?:do|does|did|work|react|stay|prevent|stop|actually)|"
    r"what\s+happens\s+(?:when|if\s+a)|"
    r"science\s+behind|physics\s+behind|real\s+reason|actually\s+works?|"
    r"kaise\s+(?:kaam|react|chalta|banta|hota|bachata|rokta)|"
    r"kyun\s+(?:hota|rehta|lagta|banaya|banayi|hote|hoti))\b"
    r"|कैसे\s+(?:काम|चलता|होता|बचाता|रिएक्ट)|क्यों\s+(?:होता|लगता|होते|होती)",
    re.IGNORECASE,
)


def classify_story_mode(topic: str, requested_mode: str = "auto", *, has_custom_script: bool = False) -> str:
    """Resolve effective story genre cleanly: factual how/why explainers -> `true_story`, creative premises -> fictional genres."""
    req = (requested_mode or "auto").strip().lower()
    if req != "auto" and req in (_CREATIVE_STORY_MODES | {"true_story"}):
        return req
    low = (topic or "").strip().lower()
    if _ALT_WORLD_MODE_PAT.search(low):
        return "alt_world"
    if is_whatif_topic(topic):
        return "whatif"
    if _MOVIE_MODE_PAT.search(low):
        return "movie_series"
    if _HORROR_MODE_PAT.search(low):
        return "horror"
    if _COMEDY_MODE_PAT.search(low):
        return "comedy_skit"
    if _MYSTERY_MODE_PAT.search(low):
        return "mystery"
    if (not has_custom_script) and _EXPLAINER_CURIOSITY_PAT.search(low):
        return "true_story"
    if has_custom_script or len(low.split()) >= 6:
        return "twist_story"
    return "true_story"

_STORY_STYLE_GUIDES = {
    "whatif": (
        "GENRE: Viral 'What If / High-Stakes Thought Experiment'. "
        "NEVER start with 'In this town' or 'इस शहर में लोग'. "
        "Beat 1 (7-12 words): Drop viewers straight INTO someone caught in an urgent dilemma WITH that rule ('Two hours late, I lied straight to my boss—not knowing his coffee mug flashes neon red at every lie!'). "
        "Beats 2-5: Tight cause-and-effect escalation—ZERO warning bloat or slow filler; every step grows directly from testing or breaking the rule.\n"
        "Final Beat: Sharp ironic physical payoff & visual callback to Beat 1 that stops cleanly on the final word (NO CTA / NO 'Comment!' in narration — put any debate poll ONLY in `pinned_comment`)."
    ),
    "alt_world": (
        "GENRE: 'In This Town / World' Alternate-Reality Visual Story (invent a fresh, logical rule—NEVER jump to unrelated fantasy hands or random nonsense!). "
        "OPENING HOOK RULE (MANDATORY): Beat 1 (8-14 words) MUST literally start with 'In this town, people...' (English), 'इस शहर में लोग...' (Hindi/Hinglish spoken `narration`), and 'Is shehar mein log...' (Hinglish `caption`/`headline`), fusing BOTH the bizarre rule AND a specific visual trouble right in Frame 1 (NEVER generic yelling like 'बचाओ! जानलेवा आफत आ गई!'). "
        "Make the town's physical/visual rule IMMEDIATELY obvious in frame 1 via `cast` (`scale` 0.25-2.0, `power_aura`, `float_y`, `badge_text`) and `custom_props` (contrasting scales & motions). "
        "Beats 2-6: Every escalation MUST strictly obey the town's ONE rule (if people shrink 5cm/day, show real size-related survival problems & a clever size-based twist—NEVER unrelated random monsters!). "
        "Final Beat: Sharp ironic visual payoff stopping cleanly on the final word (NO 'Comment!' CTA in spoken script — put the viewer poll ONLY in `pinned_comment`)."
    ),
    "twist_story": (
        "GENRE: Airtight Plot-Twist Micro-Story (ZERO plot holes!). "
        "NEVER start with 'In this town' or 'इस शहर में लोग'. "
        "Beat 1 (7-12 words): Drop viewers straight into an unsettling contradiction or shocking physical clue right away. "
        "Beats 2-5: Tight cause-and-effect progression—cut slow greetings/warnings. Every object/clue MUST obey real-world logic (e.g. second-hand appliances behave like real appliances unless given a real logical explanation—never claim a fridge is a portal unless explained cleanly!). "
        "Final Beat: Jaw-dropping visual reveal re-explaining Beat 1 cleanly, stopping on the final outcome image (NO CTA / NO 'Comment!' in narration — put the question in `pinned_comment`)."
    ),
    "comedy_skit": (
        "GENRE: Laugh-Out-Loud Comedy Skit / Relatable Banter. "
        "NEVER start with 'In this town' or 'इस शहर में लोग'. "
        "Start right in the middle of an awkward crisis—never waste Beat 1 on slow introductions. "
        "Write authentic natural dialogue (bosses never call juniors 'भाई') using `speak_mode: 'dialogue'` flipping `active_speaker` between 0 and 1! "
        "Final Beat: Ironic physical callback punchline ending on the last word (NO CTA / NO 'Comment!' in spoken script — put any poll in `pinned_comment`)."
    ),
    "horror": (
        "GENRE: Spine-Chilling Short Horror Story. "
        "STRICTLY FORBIDDEN: NEVER start Horror with 'इस शहर में लोग...' or 'In this town, people...'! Drop straight into 3 AM dread or an impossible terrifying anomaly (e.g. 'ठीक रात तीन बजे मेरी स्मार्टवॉच बजी—कमरे में दो लोग सांस ले रहे हैं!'). "
        "Beats 2-5: Tightly connected survival suspense (`arch_theme: 'spooky_haunted'`, `scene_palette: 'noir_night'` or `'tension_red'`, `dutch_tilt` & `handheld_shake`, `sneak` / `recoil` / `sweat`, `wide_eyed`). NEVER derail horror into goofy jokes! "
        "Final Beat: Chilling visual twist revealing who/what was really there, cutting sharply on the final word (put the viewer chill question ONLY in `pinned_comment`)."
    ),
    "mystery": (
        "GENRE: Gripping 30-Second Detective Mystery. "
        "NEVER start with 'In this town' or 'इस शहर में लोग'. "
        "Beat 1 (7-12 words): Unsettling impossible puzzle with a ticking clock or glaring contradiction. "
        "Beats 2-5: Tightly connected forensic clues (`close_up`, `dutch_tilt`, `peek`, `magnifying_glass`)—every clue MUST connect logically! "
        "Final Beat: Clever physical proof reveal explaining every clue cleanly and ending right on the outcome image (put any challenge question ONLY in `pinned_comment`)."
    ),
    "movie_series": (
        "GENRE: High-Retention Movie / Series Story Breakdown & Survival/Plot Insight. "
        "Tell the gripping central conflict, survival stakes, or hidden plot brilliance clearly so even someone who hasn't watched it understands every step. "
        "GROUND character names, rules, and lore in STORY CONTEXT if provided! "
        "Match `arch_theme` to each location (`gritty_slum` for poor tail, `luxury_gold` for dining/front, `lush_greenhouse` for garden, `industrial_engine` for engine). "
        "Whenever contrasting two sides/classes (e.g. Tail vs Luxury), set `split_view` so BOTH sides appear side by side!"
    ),
}


def _split_custom_script_lines(raw_text: str) -> list[str]:
    """Split user-supplied script text into speakable 1-2 sentence visual beats without losing words."""
    lines = [ln.strip() for ln in raw_text.replace("\r\n", "\n").split("\n") if ln.strip()]
    if len(lines) >= 4:
        chunks: list[str] = []
        for ln in lines:
            if len(ln.split()) > 26:
                parts = [p.strip() for p in re.split(r"(?<=[।.!?])\s+", ln) if p.strip()]
                chunks.extend(parts or [ln])
            else:
                chunks.append(ln)
    else:
        single = " ".join(lines)
        chunks = [p.strip() for p in re.split(r"(?<=[।.!?])\s+", single) if p.strip()]

    if not chunks:
        return []
    # Merge tiny (<4 word) fragments with neighbor so FFmpeg clips stay smooth (>=1.5s)
    merged: list[str] = []
    for seg in chunks:
        if merged and len(seg.split()) < 4 and len(merged[-1].split()) < 16:
            merged[-1] = f"{merged[-1]} {seg}"
        else:
            merged.append(seg)
    while len(merged) > 12:
        merged[-2] = f"{merged[-2]} {merged[-1]}"
        merged.pop()
    if len(merged) == 1:
        words = merged[0].split()
        third = max(1, len(words) // 3)
        merged = [
            " ".join(words[:third]),
            " ".join(words[third : 2 * third]),
            " ".join(words[2 * third :]),
        ]
        merged = [m for m in merged if m.strip()]
    while len(merged) < 3:
        merged.append("...")
    return merged


def _parse_structured_custom_script(raw_text: str) -> list[dict[str, str]] | None:
    """Parse structured markdown scene scripts (Scene / Voiceover / Animation / On-screen text)."""
    txt = (raw_text or "").replace("\r\n", "\n").strip()
    if not re.search(r"(?im)^(?:#{1,4}\s*)?scene\s+\d+", txt):
        return None
    blocks = re.split(r"(?im)^(?=#{1,4}\s*scene\s+\d+|scene\s+\d+\b)", txt)
    scenes: list[dict[str, str]] = []
    for blk in blocks:
        blk = blk.strip()
        if not blk or not re.match(r"(?i)^(?:#{1,4}\s*)?scene\s+\d+", blk):
            continue
        vo_m = re.search(
            r"(?is)\*{0,2}voiceover\s*:?\*{0,2}\s*\n?(.*?)(?=\n\s*\*{0,2}(?:animation|on-?screen\s*text)\s*:?\*{0,2}|\Z)",
            blk,
        )
        an_m = re.search(
            r"(?is)\*{0,2}animation\s*:?\*{0,2}\s*\n?(.*?)(?=\n\s*\*{0,2}(?:on-?screen\s*text|voiceover)\s*:?\*{0,2}|\Z)",
            blk,
        )
        os_m = re.search(r"(?is)\*{0,2}on-?screen\s*text\s*:?\*{0,2}\s*(.+)$", blk)
        vo = re.sub(r'^["“”\*\s]+|["“”\*\s]+$', "", (vo_m.group(1) if vo_m else "").strip())
        an = re.sub(r"\s+", " ", (an_m.group(1) if an_m else "").replace("\n", "; ").strip())
        ost = re.sub(r'^["“”\*\s]+|["“”\*\s]+$', "", (os_m.group(1).splitlines()[0] if os_m else "").strip())
        if vo:
            scenes.append({"narration": vo, "animation": an, "on_screen_text": ost})
    return scenes if len(scenes) >= 2 else None


def build_custom_script_storyboard(
    custom_script: str,
    topic: str,
    settings: Settings,
    *,
    language: str = "en",
    preserve_exact_words: bool = True,
    use_llm_director: bool = True,
) -> VideoScript:
    """Turn user's raw or structured scene script into a multi-angle 3D animated storyboard + auto-saved assets."""
    from creatoros.asset_library import resolve_and_cache_missing_assets

    structured_scenes = _parse_structured_custom_script(custom_script)
    lines = [s["narration"] for s in structured_scenes] if structured_scenes else _split_custom_script_lines(custom_script)
    clean_title = (topic.strip() if topic.strip() and topic.strip().lower() != "auto" else lines[0][:48]).strip()

    settings_cycle = ["village_square", "field_greenery", "city_avenue", "cafe_street", "apartment_room", "office_desk", "grand_hall", "vault_bank"]
    cameras_cycle = ["establishing_crane", "two_shot", "over_shoulder", "close_up", "reaction_cut", "dutch_tilt", "orbit_pan", "dramatic_zoom"]
    palettes_cycle = ["warm_day", "sunset_gold", "noir_night", "tension_red", "ocean_breeze", "royal_interior"]
    trans_cycle = ["iris_pop", "whip_left", "zoom_punch", "whip_right", "fade_black", "whip_left"]
    moods_cycle = ["excited", "deadpan", "smug", "worried", "shocked", "scheming"]
    actions_cycle = ["point", "talk", "whisper", "walk", "panic", "celebrate"]
    props_cycle = ["none", "phone", "coffee", "cash_stack", "document", "magnifying_glass"]

    default_cast = [
        CharacterSpec(name="Hero", hat="none", outfit_color="#2563eb", shirt_style="suit", accessory="glasses"),
        CharacterSpec(name="Friend", hat="bowler", outfit_color="#ea580c", shirt_style="vest", accessory="none"),
    ]

    if use_llm_director:
        router = LLMRouter(settings)
        try:
            lang_block = _language_directive(language)
            dir_sys = (
                "You are a 3D Animation Scene & Camera Director for YouTube Shorts. "
                "Given a user's exact script beats, assign rich varied 3D worlds, animated crowd counts (`bg_crowd`: 0-6), "
                "dynamic camera angles, transitions, expressive character poses, props, and occasional cutaway cards.\n"
                f"{lang_block}"
            )
            mode_rule = (
                "STRICTLY preserve each beat's exact `narration` text unchanged — do NOT rewrite the user's words!"
                if preserve_exact_words
                else "Keep the user's exact story and meaning while lightly smoothing phrasing for spoken Shorts rhythm."
            )
            scene_lines_desc = "\n".join(
                f"{i+1}. VOICEOVER: {ln}"
                + (
                    f"\n   VISUAL/ANIMATION DIRECTION: {structured_scenes[i]['animation']}"
                    if structured_scenes and structured_scenes[i].get("animation")
                    else ""
                )
                + (
                    f"\n   ON-SCREEN TEXT: {structured_scenes[i]['on_screen_text']}"
                    if structured_scenes and structured_scenes[i].get("on_screen_text")
                    else ""
                )
                for i, ln in enumerate(lines)
            )
            dir_prompt = (
                f"TITLE/PREMISE: {clean_title}\n"
                f"{mode_rule}\n"
                f"SCRIPT LINES ({len(lines)} beats):\n"
                + scene_lines_desc
                + "\n\nValid `setting`: medieval_bridge, blacksmith_shop, royal_tent, village_square, field_greenery, city_avenue, cafe_street, apartment_room, office_desk, grand_hall, courtroom, workshop_lab, outback_plains, ocean_ship, vault_bank, space_cosmos (ONLY pick settings matching the real story location!).\n"
                "Valid `staging`: dialogue_pair, hero_solo, spy_balcony, desk_work, bed_danger, money_harvest, center_object, sky_flyover, crowd_march, vehicle_move, chase, dramatic_reveal.\n"
                "For `story_objects` (0-3 items per beat): use any built-in object OR invent any needed object name (e.g. `sun`, `earth`, `moon`, `photon_particle`, `galaxy_stars`, `countdown_timer`) — missing 3D objects are automatically synthesized and saved to the asset library!\n"
                "Valid `camera`: establishing_crane, crane_pullback, desk_closeup, impact_shake, two_shot, over_shoulder, close_up, reaction_cut, dramatic_zoom, dutch_tilt, orbit_pan, low_angle, wide_shot.\n"
                "Valid `transition`: whip_left, whip_right, zoom_punch, iris_pop, fade_black, cut.\n"
                "Valid `shot_type`: use `character_scene` on action/story beats; use `cutaway_newspaper`, `cutaway_document`, `cutaway_blueprint`, or `cutaway_diagram` when showing headlines, official orders, blueprints, maps, or data comparisons (NEVER `cutaway_tag` or `cutaway_sign`).\n"
                "Valid `scene_palette`: warm_day, sunset_gold, noir_night, tension_red, royal_interior, ocean_breeze.\n"
                "Valid `action`: talk, walk, run, raise_weapon, thrust, block, sweat, lean_in, peek, drop, nod, sneak, film, water_plant, type, recoil, whisper, shush, point, celebrate, panic, facepalm, stamp.\n"
                "Valid `prop`: none, spear, shield, sword, candle, crown, phone, coffee, microphone, money_bag, cash_stack, blueprint, document, trophy, wrench, magnifying_glass, megaphone, briefcase.\n"
                "Include 1-3 `cues` per beat (`{\"trigger_phrase\": \"...\", \"actor\": 0, \"action\": \"...\", \"mood\": \"...\", \"camera\": \"...\", \"prop\": \"...\", \"prop_fx\": \"sparkle|flash|shake|web|nest|sweat|glow\", \"sfx\": \"none|whoosh|pop|riser|impact|ding|cash\"}`) anchored to exact spoken words!\n"
                "Give cast distinct `hair_style` (short|spiky|parted|curly|bun|hoodie|bald) and `skin_tone` (warm|tan|fair|deep). Vary `cast` per beat by scene role (solo in private bedrooms; add commuters/friends in bus stops, streets, cafes, offices; change `shirt_style`/outfits when moving between home/work/street).\n"
                "Never repeat the same (setting, camera) on consecutive beats!\n"
                "Return JSON matching schema: title_candidates (list of 3), description, hashtags, hook_summary, loop_bridge, beats (matching exact beat count)."
            )
            data, provider = router.complete_json(dir_sys, dir_prompt)
            raw_beats = data.get("beats", [])
            if len(raw_beats) == len(lines):
                for i, b in enumerate(raw_beats):
                    b["beat_id"] = f"beat_{i+1}"
                    if preserve_exact_words:
                        b["narration"] = lines[i]
                    b["requires_citation"] = False
                    b["source_fact_ids"] = []
                data["topic"] = clean_title
                data["llm_provider_used"] = provider
                _sanitize_storyboard_payload(data, valid_facts=set(), valid_media=[], visual_style="cartoon", is_creative=True)
                resolve_and_cache_missing_assets(data, settings, router=router)
                _ensure_min_storyboard_beats(data)
                return VideoScript.model_validate(data)
        except Exception:
            pass
        finally:
            router.close()

    # Zero-token deterministic 3D scene & camera director
    beats: list[StoryboardBeat] = []
    for i, text in enumerate(lines):
        st = SceneType.HOOK_CARD if i == 0 else (SceneType.OUTRO_LOOP if i == len(lines) - 1 else SceneType.TIMELINE_CARD)
        anim_txt = (structured_scenes[i].get("animation", "") if structured_scenes and i < len(structured_scenes) else "").lower()
        ost_txt = (structured_scenes[i].get("on_screen_text", "") if structured_scenes and i < len(structured_scenes) else "")
        combined_ctx = f"{text.lower()} {anim_txt}"
        inferred_objs: list[str] = []
        for kw, obj_k in (
            ("sun", "sun"), ("earth", "earth"), ("moon", "moon"),
            ("light", "photon_particle"), ("particle", "photon_particle"),
            ("galaxy", "galaxy_stars"), ("star", "galaxy_stars"),
            ("timer", "countdown_timer"), ("08:20", "countdown_timer"),
            ("code", "dual_monitors"), ("money", "money_tree"), ("पैस", "money_tree"),
        ):
            if kw in combined_ctx and obj_k not in inferred_objs and len(inferred_objs) < 3:
                inferred_objs.append(obj_k)
        is_space = any(w in combined_ctx for w in ("sun", "earth", "moon", "galaxy", "star", "universe", "space"))
        beats.append(
            StoryboardBeat(
                beat_id=f"beat_{i+1}",
                narration=text,
                scene_type=st,
                headline=(ost_txt[:40] if ost_txt else (clean_title[:40] if i == 0 else "")),
                subtext="",
                sfx=SFXType.POP if i == 0 else (SFXType.IMPACT if i == len(lines) - 2 else SFXType.WHOOSH),
                requires_citation=False,
                source_fact_ids=[],
                setting="space_cosmos" if is_space else settings_cycle[i % len(settings_cycle)],
                camera=cameras_cycle[i % len(cameras_cycle)],
                transition=trans_cycle[i % len(trans_cycle)] if i > 0 else "iris_pop",
                staging="center_object" if (i % 2 == 1 or is_space) else "dialogue_pair",
                story_objects=inferred_objs,
                bg_crowd=0 if is_space else (3 if settings_cycle[i % len(settings_cycle)] in ("village_square", "city_avenue", "cafe_street") else 1),
                mood=moods_cycle[i % len(moods_cycle)],
                action=actions_cycle[i % len(actions_cycle)],
                prop=props_cycle[i % len(props_cycle)],
                shot_type="character_scene",
                prop_text="",
                scene_palette="noir_night" if is_space else palettes_cycle[i % len(palettes_cycle)],
                weather="night_stars" if is_space else "auto",
                active_speaker=i % 2,
                cast=default_cast,
            )
        )
    fallback_payload = VideoScript(
        topic=clean_title,
        title_candidates=[clean_title[:60], f"{clean_title[:45]} 😱", "Wait Until The End!"],
        description=custom_script.strip()[:300],
        hashtags=["#storytime", "#animation", "#shorts"],
        hook_summary=lines[0],
        loop_bridge=lines[-1],
        llm_provider_used="custom_script_local",
        fact_check_notes=["User-provided custom script directed with local 3D multi-camera engine + procedural asset library."],
        beats=beats,
    ).model_dump()
    resolve_and_cache_missing_assets(fallback_payload, settings, router=None)
    return VideoScript.model_validate(fallback_payload)


def _language_directive(language: str) -> str:
    """Return crisp natural-speech language rules for script generation and critic passes."""
    lang = (language or "en").strip().lower()
    if lang == "hi":
        return (
            "LANGUAGE RULE (CRITICAL): Write ALL spoken narration (`narration`, `hook_summary`, `loop_bridge`, `title_candidates`, `description`) "
            "in ULTRA-NATURAL everyday spoken Indian Hindi (Devanagari script: हिंदी) — exactly how popular Indian YouTube Shorts creators talk! "
            "Use casual Hinglish loanwords written cleanly in Devanagari (like बिल्डिंग, बॉस, कोड, वाइब-कोडिंग, इंटरनेट, बिलियनेयर) instead of stiff textbook Sanskritized Hindi. "
            "Add natural spoken hooks like 'अरे सुनो!', 'सोचो अगर...', 'तभी एक दिन...', 'और पता है क्या हुआ?'. "
            "Keep JSON keys, `setting`, `camera`, `mood`, `action`, `prop`, `shot_type`, `scene_palette` in exact English enum values, "
            "and keep short visual `headline` / `prop_text` punchy (2-4 words in English or simple Hindi/numbers like '₹10 CRORE TREE' or 'सिस्टम क्रैश').\n"
        )
    if lang == "hinglish":
        return (
            "LANGUAGE RULE (CRITICAL HINGLISH FORMAT): This channel uses NATURAL HINGLISH (Hindi + English mix in Latin/Roman script) for ALL text viewers read, plus authentic spoken Hindi for voice:\n"
            "- Write ALL `title_candidates`, `description`, `hook_summary`, `loop_bridge`, `headline`, `subtext`, and EVERY beat's `caption` strictly in natural everyday ROMAN HINGLISH (Hindi + casual English words written in Latin letters, e.g. 'Is shehar mein log roz paison ki baarish mein bheegte hain!', 'Phone automatically reconnect ho gaya!'). NEVER write pure English like 'FIRED ON THE SPOT' or 'LIAR PENALTY' and NEVER put Devanagari in titles/headlines/captions!\n"
            "- Write EVERY beat's spoken `narration` in ULTRA-NATURAL everyday spoken Indian Hindi (Devanagari script + casual English nouns like ऑफिस, बॉस, ट्रैफ़िक सिग्नल, पावर ग्रिड, बैकअप बैटरी, लैपटॉप, फ़ोन). NEVER transliterate English fillers/conjunctions weirdly into Devanagari (NEVER write 'बट सड्डनली', 'फेन दूसरे सेकंड', 'सो पहला', 'टर्न्स आउट' — use smooth natural Hindi connectors like 'लेकिन अचानक', 'तो', 'फिर', 'और आखिर में')!\n"
            "- Keep JSON keys and enum fields (`setting`, `camera`, `mood`, `action`, `prop`, `shot_type`, `scene_palette`) in exact English enum values.\n"
        )
    return "LANGUAGE RULE: Write narration, titles, and captions in crisp, conversational everyday English.\n"


def _sanitize_storyboard_payload(
    payload: dict[str, Any],
    *,
    valid_facts: set[str],
    valid_media: list[str],
    visual_style: str,
    is_creative: bool,
    fallback_facts: list[str] | None = None,
) -> None:
    """Normalize LLM storyboard JSON fields against supported enum & 3D stage values."""
    valid_media_set = set(valid_media)
    used_media: set[str] = set()
    alt_scenes = [SceneType.TIMELINE_CARD.value, SceneType.STAT_CALLOUT.value, SceneType.DIAGRAM_SPLIT.value]
    alt_idx = 0

    valid_hats = {"none", "top_hat", "bowler", "beret", "hard_hat", "captain", "detective", "crown", "cap"}
    valid_hair = {"short", "spiky", "parted", "curly", "bun", "hoodie", "bald"}
    valid_skin = {"warm", "tan", "fair", "deep", "cartoon_white"}
    valid_shirts = {"suit", "vest", "stripes", "lab_coat", "overalls", "hoodie", "casual", "uniform", "tank_top", "apron"}
    valid_builds = {"slim", "average", "heavy", "muscular"}
    valid_acc = {"none", "mustache", "glasses", "monocle", "beard"}
    valid_staging = {
        "dialogue_pair", "hero_solo", "spy_balcony", "desk_work", "bed_danger",
        "money_harvest", "center_object", "sky_flyover", "crowd_march",
        "vehicle_move", "chase", "dramatic_reveal",
    }
    valid_shots = {
        "character_scene",
        "cutaway_newspaper",
        "cutaway_document",
        "cutaway_tag",
        "cutaway_sign",
        "cutaway_blueprint",
        "cutaway_diagram",
    }
    valid_palettes = {"warm_day", "sunset_gold", "noir_night", "tension_red", "royal_interior", "ocean_breeze"}
    valid_weather = {"auto", "clear", "clouds", "snow", "rain", "night_stars", "embers", "none"}
    valid_trans = {"whip_left", "whip_right", "zoom_punch", "iris_pop", "fade_black", "cut"}
    valid_prop_shapes = {
        "box", "cylinder", "sphere", "cone", "torus", "arch", "screen", "plant", "tree", "vehicle",
        "sign_board", "shelf_rack", "liquid_pour", "paint_roller_wall", "stopwatch_dial",
        "swatch_card", "floor_crack", "bucket_bowl", "table_counter", "cell_bars", "ring", "star_cluster",
    }
    valid_prop_motions = {
        "static", "spin", "bob", "pour", "drip", "glide", "sway", "pulse", "paint_stroke", "tick", "grow",
        "travel_x", "orbit", "flicker_fade", "trail", "hover", "rise", "fall", "shake_impact", "fly_across",
    }
    valid_sfx = {s.value for s in SFXType}
    valid_scenes = {s.value for s in SceneType}

    def _map_setting(raw: str) -> str:
        s = (raw or "").strip().lower()
        toks = set(re.findall(r"[a-z0-9]+", s))
        if visual_style in ("remotion_kit", "ricks_v11"):
            if s in {"library_hall", "earth_crust", "desert_pipeline", "airfield_sky", "grocery_store"}:
                return s
            if toks & {"library", "archive", "bookstore", "study", "reading"}:
                return "library_hall"
            if toks & {"crust", "borehole", "magma", "mantle", "tectonic", "drill", "underground", "volcano"}:
                return "earth_crust"
            if toks & {"pipeline", "oilfield", "refinery"} or ("desert" in toks and "pipe" in s):
                return "desert_pipeline"
            if toks & {"airfield", "runway", "cockpit", "hangar", "biplane", "triplane", "aviation"}:
                return "airfield_sky"
            if toks & {"grocery", "supermarket", "checkout", "mart"}:
                return "grocery_store"
        exact_known = {
            "blacksmith_shop", "royal_tent", "medieval_bridge", "space_cosmos", "deep_ocean",
            "submersible_cockpit", "xray_cutaway", "control_room", "gaming_bedroom", "living_room", "shopping_mall",
            "airport_terminal", "aircraft_cabin", "hospital_clinic", "snowy_rails",
            "train_car", "village_square", "cafe_street", "apartment_room", "office_desk",
            "workshop_lab", "courtroom", "vault_bank", "ocean_ship", "grand_hall", "outback_plains", "city_avenue",
        }
        if s in exact_known:
            return s
        if toks & {"deep", "underwater", "mariana", "abyss", "trench", "submersible", "submarine", "seabed", "hydrothermal"}:
            return "deep_ocean"
        if toks & {"xray", "cutaway", "cross"}:
            return "xray_cutaway"
        if toks & {"blacksmith", "forge", "anvil", "smithy"}:
            return "blacksmith_shop"
        if toks & {"tent", "pavilion", "campsite"}:
            return "royal_tent"
        if toks & {"medieval", "battlefield", "kingdom", "warfront"} or ("bridge" in toks and not (toks & {"city", "brooklyn", "golden"})):
            return "medieval_bridge"
        if toks & {"space", "cosmos", "planet", "orbit", "mars", "moon"}:
            return "space_cosmos"
        if toks & {"arctic", "snow", "snowy", "ice", "frozen", "tundra", "blizzard", "glacier", "rails", "railway"}:
            return "snowy_rails"
        if toks & {"train", "trains", "subway", "locomotive", "wagon", "carriage", "boxcar", "railcar"} or ("tail" in toks and "train" in toks):
            return "train_car"
        if toks & {"apartment", "room", "bedroom", "kitchen", "balcony", "home", "house", "basement", "library", "attic", "living"}:
            return "apartment_room"
        if toks & {"hall", "hallway", "corridor", "luxury", "palace", "hotel", "mansion", "ballroom", "lobby", "dining"}:
            return "grand_hall"
        if toks & {"office", "desk", "cubicle", "corp", "boardroom"}:
            return "office_desk"
        if toks & {"lab", "workshop", "factory", "reactor", "server"}:
            return "workshop_lab"
        if toks & {"greenhouse", "garden", "village", "forest", "farm", "park", "backyard", "yard"}:
            return "village_square"
        if toks & {"cafe", "coffee", "bistro", "diner", "restaurant"}:
            return "cafe_street"
        if toks & {"court", "courtroom", "judge", "trial"}:
            return "courtroom"
        if toks & {"vault", "bank"}:
            return "vault_bank"
        if toks & {"ocean", "sea", "ship", "boat", "deck", "yacht"}:
            return "ocean_ship"
        if toks & {"outback", "desert", "canyon", "plains", "mesa"}:
            return "outback_plains"
        return "city_avenue"

    def _map_camera(raw: str) -> str:
        c = (raw or "").strip().lower()
        if "top_down" in c or "overhead" in c:
            return "top_down"
        if "prop_zoom" in c or "card_zoom" in c or "swatch" in c:
            return "prop_zoom"
        if "pullback" in c or "aerial" in c:
            return "crane_pullback"
        if "desk" in c or "blueprint" in c:
            return "desk_closeup"
        if "impact" in c:
            return "impact_shake"
        if "crane" in c or "drone" in c or "fly" in c:
            return "establishing_crane"
        if "shoulder" in c:
            return "over_shoulder"
        if "dutch" in c or "tilt" in c:
            return "dutch_tilt"
        if "orbit" in c or "pan" in c:
            return "orbit_pan"
        if "track" in c:
            return "tracking_shot"
        if "handheld" in c or "shake" in c:
            return "handheld_shake"
        if "zoom" in c or "push" in c:
            return "dramatic_zoom"
        if "reaction" in c:
            return "reaction_cut"
        if "close" in c:
            return "close_up"
        if "low" in c:
            return "low_angle"
        if "wide" in c or "static" in c:
            return "wide_shot"
        return "two_shot"

    def _map_action(raw: str) -> str:
        a = (raw or "").strip().lower()
        valid_actions = (
            "talk", "walk", "run", "dance", "raise_weapon", "thrust", "block", "recoil", "sweat",
            "whisper", "lean_in", "peek", "point", "celebrate", "panic", "shiver", "sneak",
            "film", "water_plant", "type", "facepalm", "stamp", "drop", "nod",
            "paint_wall", "pour", "hold_card", "drag", "land_heavy",
            "sit", "drive", "open_door", "throw",
            "headache_grip", "kneel_work", "hold_coffee", "hold_phone",
        )
        for valid_a in valid_actions:
            if valid_a == a:
                return valid_a
        if any(k in a for k in ("paint", "brush", "roller")):
            return "paint_wall"
        if any(k in a for k in ("pour", "mix", "stir", "splash")):
            return "pour"
        if any(k in a for k in ("hold_card", "show_card", "swatch", "present", "stopwatch")):
            return "hold_card"
        if any(k in a for k in ("drag", "escort", "haul", "pull_in", "carry")):
            return "drag"
        if any(k in a for k in ("stomp", "slam", "land_heavy", "thud", "crack")):
            return "land_heavy"
        if any(k in a for k in ("thrust", "throw", "hurl", "pierce", "stab", "strike", "lunge")):
            return "thrust"
        if any(k in a for k in ("raise", "swing", "aim", "lift", "brandish")):
            return "raise_weapon"
        if any(k in a for k in ("block", "shield", "defend", "brace", "guard")):
            return "block"
        if any(k in a for k in ("sweat", "nervous", "trembl")):
            return "sweat"
        if any(k in a for k in ("lean", "conspir")):
            return "lean_in"
        if any(k in a for k in ("peek", "spy", "peer")):
            return "peek"
        if any(k in a for k in ("drop", "toss", "fall")):
            return "drop"
        if any(k in a for k in ("nod", "agree")):
            return "nod"
        if any(k in a for k in ("dance", "boogie", "groove", "twirl")):
            return "dance"
        if any(k in a for k in ("run", "rush", "sprint", "chase")):
            return "run"
        if any(k in a for k in ("walk", "march", "patrol")):
            return "walk"
        if any(k in a for k in ("cold", "freez", "shiver")):
            return "shiver"
        if any(k in a for k in ("fight", "collaps", "scream", "crash", "panic")):
            return "panic"
        if any(k in a for k in ("star", "observ", "shock", "recoil")):
            return "recoil"
        if any(k in a for k in ("whisper", "huddle")):
            return "whisper"
        return "talk"

    def _map_arch_theme(raw_theme: str, raw_setting: str, narration_txt: str) -> str:
        t = (raw_theme or "").strip().lower()
        combo = f"{t} {raw_setting} {narration_txt}".lower()
        valid_themes = {"default", "luxury_gold", "gritty_slum", "lush_greenhouse", "industrial_engine", "spooky_haunted", "cyber_tech", "royal_palace"}
        if t in valid_themes and t != "default":
            return t
        if any(k in combo for k in ("luxury", "rich", "gold", "champagne", "banquet", "vip", "mansion", "dining")):
            return "luxury_gold"
        if any(k in combo for k in ("tail", "slum", "starv", "dirty", "rust", "prison", "cage", "poor")):
            return "gritty_slum"
        if any(k in combo for k in ("greenhouse", "garden", "jungle", "green")):
            return "lush_greenhouse"
        if any(k in combo for k in ("engine", "turbine", "reactor", "machin", "boiler")):
            return "industrial_engine"
        if any(k in combo for k in ("haunt", "ghost", "creepy", "horror", "blood", "curse", "demon")):
            return "spooky_haunted"
        if any(k in combo for k in ("cyber", "hacker", "ai ", "code", "server", "neon")):
            return "cyber_tech"
        return "default"

    def _safe_float(val: Any, default: float, lo: float, hi: float) -> float:
        try:
            num = float(val) if val is not None else default
        except (TypeError, ValueError):
            num = default
        return float(max(lo, min(hi, num)))

    payload["description"] = str(payload.get("description") or payload.get("topic") or "Animated YouTube Short.")
    payload["hook_summary"] = str(payload.get("hook_summary") or "Hook beat")
    payload["loop_bridge"] = str(payload.get("loop_bridge") or "")
    raw_cands = payload.get("hook_candidates") if isinstance(payload.get("hook_candidates"), list) else []
    payload["hook_candidates"] = [c for c in raw_cands if isinstance(c, dict) and c.get("opener")][:5]
    if not str(payload.get("chosen_opener") or "").strip() and payload.get("beats"):
        payload["chosen_opener"] = str((payload["beats"][0] or {}).get("narration") or "").strip()
    pinned_raw = str(payload.get("pinned_comment") or "").strip()[:220]
    if not pinned_raw:
        topic_short = str(payload.get("topic") or "this twist").strip()[:70]
        if any("\u0900" <= ch <= "\u097f" for ch in f"{payload.get('hook_summary', '')} {(payload.get('beats') or [{}])[0].get('narration', '')}"):
            pinned_raw = f"Agar yeh sach mein hota, toh aap kya karte? 👇 Comment mein batao! ({topic_short})"
        else:
            pinned_raw = f"Wait—if this happened to you, what would YOU do first? 👇"
    payload["pinned_comment"] = pinned_raw
    titles = [str(t).strip() for t in (payload.get("title_candidates") or []) if str(t).strip()]
    payload["title_candidates"] = titles[:5] or [str(payload.get("topic") or "Animated Short")[:60]]
    payload["hashtags"] = [str(h).strip() for h in (payload.get("hashtags") or []) if str(h).strip()]
    payload["fact_check_notes"] = [str(n).strip() for n in (payload.get("fact_check_notes") or []) if str(n).strip()]

    for i, beat in enumerate(payload.get("beats", [])):
        beat["beat_id"] = str(beat.get("beat_id") or f"beat_{i + 1}")
        narr = str(beat.get("narration") or beat.get("headline") or "Watch closely.").strip()
        if len(narr) < 3:
            narr = (narr + "...")[:10]
        beat["narration"] = narr
        if is_creative:
            beat["requires_citation"] = False
            beat["source_fact_ids"] = []
        else:
            filtered = [fid for fid in (beat.get("source_fact_ids") or []) if fid in valid_facts]
            beat["source_fact_ids"] = filtered or (fallback_facts or [])
        beat["headline"] = str(beat.get("headline") or "")[:70]
        beat["subtext"] = str(beat.get("subtext") or "")[:140]
        beat["stat_value"] = str(beat.get("stat_value") or "")[:32]
        beat["stat_label"] = str(beat.get("stat_label") or "")[:48]
        beat["visual_query"] = str(beat.get("visual_query") or "")[:120]
        beat["visual_focus"] = str(beat.get("visual_focus") or "")[:48]
        beat["prop_text"] = str(beat.get("prop_text") or "")[:40]
        raw_prop = str(beat.get("prop") or "none")[:32]
        beat["prop"] = raw_prop
        beat["mood"] = str(beat.get("mood") or "deadpan")[:24]
        raw_set = str(beat.get("setting") or "")
        mapped_set = _map_setting(raw_set)
        story_ctx_text = f"{payload.get('topic', '')} {narr} {beat.get('caption') or ''} {beat['visual_query']} {beat['headline']} {beat['subtext']}".lower()
        beat_only_ctx = f"{narr} {beat.get('caption') or ''} {beat['visual_query']} {beat['headline']}".lower()
        # Prevent hallucinated indoor workshop/office/cafe rooms on clearly outdoor farm/village beats
        has_workshop_words = any(k in beat_only_ctx for k in ("lab", "workshop", "factory", "experiment", "machine shop", "boiler", "reactor"))
        has_office_words = any(k in beat_only_ctx for k in ("office", "desk", "cubicle", "meeting", "boss", "paperwork", "petition", "government", "minister"))
        if mapped_set in ("workshop_lab", "office_desk", "cafe_street") and not has_workshop_words and any(k in beat_only_ctx for k in ("farm", "crop", "wheat", "outback", "emu", "ostrich", "flock", "field", "plains", "खेत", "पक्षी", "ईमू")) and not (mapped_set == "office_desk" and has_office_words):
            mapped_set = "outback_plains"
        elif mapped_set in ("workshop_lab", "cafe_street") and not has_workshop_words and any(k in beat_only_ctx for k in ("village", "town square", "plaza", "streets", "cobblestone", "1518", "गांव", "चौक")):
            mapped_set = "village_square"
        beat["setting"] = mapped_set
        has_candy_ctx = any(k in story_ctx_text for k in ("candy", "sweet", "sugar", "chocolate", "lollipop", "lolli", "treat", "dessert", "मिठाई", "चॉकलेट", "टॉफी"))
        has_coffee_ctx = any(k in story_ctx_text for k in ("coffee", "espresso", "latte", "cafe", "café", "tea", "chai", "mug", "caffeine", "brew", "कॉफी", "चाय"))
        if not has_candy_ctx and "candy" in raw_prop.lower():
            beat["prop"] = "none"
        if not has_coffee_ctx and "coffee" in raw_prop.lower():
            beat["prop"] = "none"
        beat["arch_theme"] = _map_arch_theme(str(beat.get("arch_theme") or ""), raw_set, str(beat.get("narration") or ""))
        beat["camera"] = _map_camera(str(beat.get("camera") or ""))
        beat["action"] = _map_action(str(beat.get("action") or ""))
        sv = beat.get("split_view")
        if isinstance(sv, dict) and sv.get("left_setting") and sv.get("right_setting"):
            beat["split_view"] = {
                "left_setting": _map_setting(str(sv.get("left_setting") or "")),
                "left_theme": _map_arch_theme(str(sv.get("left_theme") or ""), str(sv.get("left_setting") or ""), str(sv.get("left_label") or "")),
                "left_label": str(sv.get("left_label") or "SIDE A")[:22],
                "right_setting": _map_setting(str(sv.get("right_setting") or "")),
                "right_theme": _map_arch_theme(str(sv.get("right_theme") or ""), str(sv.get("right_setting") or ""), str(sv.get("right_label") or "")),
                "right_label": str(sv.get("right_label") or "SIDE B")[:22],
            }
        else:
            beat["split_view"] = None

        ws = beat.get("world_spec")
        if isinstance(ws, dict):
            valid_rooms = {
                "enclosed_room", "hallway_catwalk", "shop_counter", "outdoor_street",
                "lab_stage", "open_landscape", "open_plaza",
            }
            valid_wpats = {"brick", "tile", "wood", "concrete", "plaster", "none"}
            valid_fpats = {"concrete", "wood", "tile", "grass", "cobble", "grid"}
            valid_fix = {"fluorescent", "chandelier", "spotlight", "none"}
            valid_gdet = {"none", "road_path", "river_stream", "runway_strip", "fence_border"}
            valid_scat = {"none", "trees", "rocks", "pillars", "crates", "crystals", "lamps"}
            valid_land = {"none", "arch_gate", "tower", "bridge", "dome", "monument", "watchtower"}
            rt = str(ws.get("room_type") or "enclosed_room").strip().lower()
            wp = str(ws.get("wall_pattern") or "brick").strip().lower()
            fp = str(ws.get("floor_pattern") or "concrete").strip().lower()
            cf = str(ws.get("ceiling_fixture") or "fluorescent").strip().lower()
            gd = str(ws.get("ground_detail") or "none").strip().lower()
            sc = str(ws.get("scatter_type") or "none").strip().lower()
            lm = str(ws.get("landmark_type") or "none").strip().lower()
            beat["world_spec"] = {
                "room_type": rt if rt in valid_rooms else "enclosed_room",
                "wall_color": str(ws.get("wall_color") or "#334155")[:16],
                "wall_pattern": wp if wp in valid_wpats else "brick",
                "floor_color": str(ws.get("floor_color") or "#475569")[:16],
                "floor_pattern": fp if fp in valid_fpats else "concrete",
                "window_bars": bool(ws.get("window_bars", False)),
                "light_shaft": bool(ws.get("light_shaft", True)),
                "ceiling_fixture": cf if cf in valid_fix else "fluorescent",
                "sign_text": str(ws.get("sign_text") or "")[:28],
                "inner_door_color": str(ws.get("inner_door_color") or "")[:16],
                "ground_detail": gd if gd in valid_gdet else "none",
                "scatter_type": sc if sc in valid_scat else "none",
                "landmark_type": lm if lm in valid_land else "none",
                "hill_color": str(ws.get("hill_color") or "#22c55e")[:16],
                "foliage_color": str(ws.get("foliage_color") or "#16a34a")[:16],
            }
        else:
            beat["world_spec"] = None
        raw_ptxt = str(beat.get("prop_text") or "").strip()[:24]
        if raw_ptxt.lower() in {"body", "torso", "head", "arm", "leg", "part", "object", "screen", "item", "mesh"}:
            raw_ptxt = ""
        beat["prop_text"] = raw_ptxt
        raw_shot = str(beat.get("shot_type") or "character_scene").strip().lower()
        if raw_shot not in valid_shots:
            raw_shot = "character_scene"
        # Upgrade flat poster/sign cutaways into live animated 3D character_scene visuals; keep newspaper/doc/blueprint ONLY when reading documents
        if raw_shot in ("cutaway_tag", "cutaway_sign"):
            raw_shot = "character_scene"
        elif raw_shot in ("cutaway_newspaper", "cutaway_document", "cutaway_blueprint", "cutaway_diagram") and not any(
            k in beat_only_ctx for k in ("news", "headline", "paper", "article", "report", "document", "letter", "order", "petition", "contract", "decree", "blueprint", "diagram", "plan", "map", "record", "chart", "compare", "route", "अखबार", "कागज", "रिपोर्ट", "नक्शा")
        ):
            raw_shot = "character_scene"
        beat["shot_type"] = raw_shot
        if beat.get("staging") not in valid_staging:
            beat["staging"] = "dialogue_pair"
        if beat.get("speak_mode") not in ("narrator", "dialogue"):
            beat["speak_mode"] = "narrator"
        raw_nar = str(beat.get("narration") or "").strip()
        # Strip screenplay stage labels like `Warden (calm): "Mark..."` or `Driver: "Stop!"` before TTS
        stage_m = re.match(
            r'^(?:[A-Za-z][A-Za-z0-9 ._-]{0,20}\s*\([^)]{1,24}\)\s*:|[A-Za-z][A-Za-z_-]{1,18}\s*:\s*(?=["“\']))\s*(.+)$',
            raw_nar,
        )
        if stage_m:
            raw_nar = stage_m.group(1).strip()
            beat["speak_mode"] = "dialogue"
        if not raw_nar:
            raw_nar = ""
        beat["narration"] = raw_nar
        # Deterministic narration-to-setting grounding so spoken location matches rendered world
        nar_ctx = f"{raw_nar} {beat.get('caption', '')}".lower()
        if any(k in nar_ctx for k in ("meeting", "office", "boss", "desk", "cubicle", "मीटिंग", "ऑफिस", "बॉस", "डेस्क")):
            if beat.get("setting") in ("city_avenue", "village_square", "outback_plains"):
                beat["setting"] = "office_desk"
        elif any(k in nar_ctx for k in ("kitchen", "bedroom", "fridge", "apartment", "living room", "कमरा", "किचन", "फ़्रिज", "फ्रिज", "बिस्तर")):
            if beat.get("setting") in ("city_avenue", "village_square"):
                beat["setting"] = "apartment_room"
        elif any(k in nar_ctx for k in ("court", "judge", "trial", "अदालत", "जज")):
            beat["setting"] = "courtroom"
        elif any(k in nar_ctx for k in ("lab", "scientist", "experiment", "लैब", "प्रयोग")):
            beat["setting"] = "workshop_lab"
        elif any(k in nar_ctx for k in ("bank", "vault", "locker", "बैंक", "तिजोरी")):
            beat["setting"] = "vault_bank"
        if beat["speak_mode"] == "narrator" and (
            re.match(r'^["“].+["”!?.,]*$', raw_nar)
            or re.search(r'\b(?:asks|replies|shouts|whispers|yells|says|asked|replied|बोला|पूछा|कहा|चिल्लाया)\s*[,:]', raw_nar, re.IGNORECASE)
        ):
            beat["speak_mode"] = "dialogue"
        if beat.get("weather") not in valid_weather:
            beat["weather"] = "auto"
        valid_verbs = {
            "", "hold_tool", "emit_at_tip", "launch_and_hit", "move_along_path",
            "point_or_inspect", "react", "intercept_and_land",
        }
        raw_verb = str(beat.get("action_verb") or "").strip().lower()
        if raw_verb not in valid_verbs:
            if any(k in raw_verb for k in ("emit", "spark", "weld", "smoke", "steam", "spray", "pour")):
                raw_verb = "emit_at_tip"
            elif any(k in raw_verb for k in ("launch", "hit", "throw", "tire", "tyre", "strike", "collide")):
                raw_verb = "launch_and_hit"
            elif any(k in raw_verb for k in ("catch", "intercept", "rescue", "land")):
                raw_verb = "intercept_and_land"
            elif any(k in raw_verb for k in ("move", "drive", "walk", "fly", "travel", "roll", "stop")):
                raw_verb = "move_along_path"
            elif any(k in raw_verb for k in ("hold", "carry", "grip", "coffee", "mug", "wrench")):
                raw_verb = "hold_tool"
            elif any(k in raw_verb for k in ("point", "inspect", "check", "read", "look")):
                raw_verb = "point_or_inspect"
            elif any(k in raw_verb for k in ("react", "shock", "flinch", "panic", "dodge")):
                raw_verb = "react"
            else:
                raw_verb = ""
        beat["action_verb"] = raw_verb
        beat["action_target"] = str(beat.get("action_target") or "")[:40]
        raw_biome = str(beat.get("biome") or "").strip().lower()
        valid_biomes = {
            "", "deep_ocean", "submersible_cockpit", "space_cosmos", "xray_cutaway", "control_room",
            "town_street", "snow_mountain", "highway_road", "workshop_garage",
            "office_interior", "police_precinct", "outback_open", "market_square",
            "gaming_bedroom", "living_room", "diner_interior", "scholar_study",
            "shopping_mall", "airport_terminal", "aircraft_cabin", "hospital_clinic",
        }
        if raw_biome not in valid_biomes:
            if any(k in raw_biome for k in ("deep_ocean", "underwater", "mariana", "abyss", "trench", "ocean", "seabed", "submersible")):
                raw_biome = "deep_ocean"
            elif any(k in raw_biome for k in ("space", "cosmos", "galaxy", "planet", "nebula", "black_hole", "asteroid")):
                raw_biome = "space_cosmos"
            elif any(k in raw_biome for k in ("xray", "cutaway")):
                raw_biome = "xray_cutaway"
            elif any(k in raw_biome for k in ("control", "telemetry", "substation", "power_grid")):
                raw_biome = "control_room"
            elif any(k in raw_biome for k in ("aircraft", "cabin")):
                raw_biome = "aircraft_cabin"
            elif any(k in raw_biome for k in ("airport", "terminal", "runway")):
                raw_biome = "airport_terminal"
            elif any(k in raw_biome for k in ("mall", "shopping")):
                raw_biome = "shopping_mall"
            elif any(k in raw_biome for k in ("hospital", "clinic")):
                raw_biome = "hospital_clinic"
            elif any(k in raw_biome for k in ("snow", "ice", "winter", "arctic", "mountain", "cold")):
                raw_biome = "snow_mountain"
            elif any(k in raw_biome for k in ("workshop", "garage", "weld", "repair", "lab")):
                raw_biome = "workshop_garage"
            elif any(k in raw_biome for k in ("highway", "road", "freeway", "expressway", "bridge")):
                raw_biome = "highway_road"
            elif any(k in raw_biome for k in ("police", "precinct", "jail", "station", "court")):
                raw_biome = "police_precinct"
            elif any(k in raw_biome for k in ("office", "desk", "corp", "vault", "room")):
                raw_biome = "office_interior"
            elif any(k in raw_biome for k in ("outback", "farm", "desert", "field", "plains")):
                raw_biome = "outback_open"
            elif any(k in raw_biome for k in ("market", "bazaar", "plaza", "grocery", "cafe")):
                raw_biome = "market_square"
            elif any(k in raw_biome for k in ("town", "city", "street", "village", "neighborhood")):
                raw_biome = "town_street"
            else:
                raw_biome = ""
        beat["biome"] = raw_biome
        raw_wfx = str(beat.get("weather_fx") or "").strip().lower()
        valid_wfx = {"", "none", "snow", "rain", "dust", "sparks", "steam", "embers"}
        beat["weather_fx"] = raw_wfx if raw_wfx in valid_wfx else ""
        clean_objs = []
        for x in (beat.get("story_objects") or []):
            obj_s = str(x).strip()[:32]
            if not obj_s:
                continue
            low_obj = obj_s.lower()
            if not has_candy_ctx and "candy" in low_obj:
                continue
            if not has_coffee_ctx and "coffee" in low_obj:
                continue
            clean_objs.append(obj_s)
        if not clean_objs:
            auto_map = (
                (("submersible", "submarine", "rov", "पनडुब्बी", "रोव"), "submersible"),
                (("pressure", "crush", "atmosphere", "atm", "megapascal", "दबाव"), "pressure_hull"),
                (("hydrothermal", "vent", "trench", "mariana", "abyss", "गहराई"), "hydrothermal_vent"),
                (("sonar", "radar", "सोनार"), "sonar_screen"),
                (("emu", "ostrich", "flock", "bird", "ईमू", "पक्षी"), "emu"),
                (("farm", "wheat", "crop", "harvest", "field", "खेत", "फसल"), "wheat_crop"),
                (("army", "soldier", "gun", "military", "truck", "jeep", "convoy", "आर्मी", "फौज"), "army_truck"),
                (("television", "tv", "broadcast"), "television"),
                (("doorbell", "intercom", "ring cam"), "doorbell_camera"),
                (("lottery", "ticket", "voucher"), "lottery_ticket"),
                (("projector", "presentation", "slides"), "projector"),
                (("delivery", "backpack", "parcel", "courier"), "delivery_bag"),
                (("phone", "smartphone", "mobile"), "smartphone"),
                (("fountain", "plaza", "danc", "नाच"), "fountain"),
                (("frog", "toad", "मेंढक", "मेढक", "mendhak"), "frog"),
                (("ghost", "spirit", "haunted", "भूत", "प्रेत"), "ghost"),
                (("fire", "flame", "burn", "blaze", "आग", "लपट"), "fire_flame"),
                (("bomb", "explos", "blast", "detonat", "बम", "धमाक"), "bomb_timer"),
                (("crown", "king", "queen", "royal", "ताज", "राजा"), "crown"),
                (("skull", "skeleton", "खोपड़ी", "कंकाल"), "skull_icon"),
                (("car", "taxi", "sedan", "gaadi", "गाड़ी", "कार"), "car_sedan"),
                (("helicopter", "chopper", "हेलीकॉप्टर"), "helicopter"),
                (("plane", "jet", "flight", "aircraft", "हवाई"), "airplane"),
                (("rocket", "space", "missile", "रॉकेट"), "rocket"),
                (("boat", "ship", "yacht", "नाव", "जहाज"), "boat"),
                (("chair", "sit", "seat", "कुर्सी"), "chair"),
                (("sofa", "couch", "सोफा"), "sofa"),
                (("desk", "office", "computer", "डेस्क"), "desk"),
                (("bed", "sleep", "bedroom", "बिस्तर"), "bed"),
                (("door", "knock", "entrance", "दरवाजा"), "door"),
                (("laptop", "macbook", "notebook", "लैपटॉप"), "laptop"),
                (("vault", "safe", "bank", "तिजोरी"), "vault_safe"),
                (("treasure chest", "treasure", "gold coin", "संदूक"), "chest"),
                (("cat", "kitten", "pet", "बिल्ली"), "cat"),
                (("robot", "drone", "bot", "रोबोट", "ड्रोन"), "robot_drone"),
                (("mic", "microphone", "podcast", "माइक"), "microphone"),
                (("camera", "film", "कैमरा"), "camera_rig"),
                (("sword", "blade", "तलवार"), "sword"),
                (("box", "crate", "parcel", "package", "डिब्बा"), "box_crate"),
                (("tree", "forest", "पेड़", "जंगल"), "tree_broadleaf"),
                (("router", "wifi", "वाई-फाई", "राउटर", "इंटरनेट"), "router"),
                (("stair", "सीढ़ि", "सीढ़ी"), "staircase"),
                (("teleport", "chamber", "pod", "capsule", "portal"), "glass_pod"),
                (("counter", "billions", "millions", "count", "score"), "led_counter"),
                (("rating", "review", "stars", "feedback"), "rating_card"),
            )
            for kws, obj_name in auto_map:
                matched = any(
                    bool(re.search(rf"(?<![\w\u0900-\u097F]){re.escape(k)}(?![\w\u0900-\u097F])", beat_only_ctx))
                    for k in kws
                )
                if matched and obj_name not in clean_objs:
                    clean_objs.append(obj_name)
        beat["story_objects"] = clean_objs[:4]
        from creatoros.asset_library import sanitize_prop_part

        clean_props = []
        for cp in (beat.get("custom_props") or [])[:8]:
            if not isinstance(cp, dict):
                continue
            clean_props.append(sanitize_prop_part(cp))
        beat["custom_props"] = clean_props
        # Ensure cast is never empty on character_scene beats
        if beat.get("shot_type") == "character_scene" and not beat.get("cast"):
            beat["cast"] = [{"name": "Hero", "character_style": "pill_stickman", "outfit_color": "#2563eb", "hat": "none", "hair_style": "short"}]
        # Upgrade passive dialogue_pair staging on narrator beats into live action choreography ("Show, Don't Tell")
        if beat.get("speak_mode") == "narrator" and beat.get("staging") == "dialogue_pair":
            act_l = str(beat.get("action") or "").lower()
            cam_l = str(beat.get("camera") or "").lower()
            objs_low = " ".join(str(x).lower() for x in beat["story_objects"])
            if act_l == "run" or any(k in beat_only_ctx for k in ("chase", "sprint", "fled", "escaped", "bhaag", "दौड़")):
                beat["staging"] = "chase"
            elif cam_l == "low_angle" or any(k in beat_only_ctx for k in ("sky", "fly", "plane", "jet", "helicopter", "bird", "rocket", "meteor", "cloud", "आसमान", "उड़")):
                beat["staging"] = "sky_flyover"
            elif any(k in objs_low for k in ("truck", "car", "ship", "train", "emu")) or any(k in beat_only_ctx for k in ("drove", "drive", "convoy", "bus", "car", "train", "ship", "गाड़ी", "ट्रक")):
                beat["staging"] = "vehicle_move"
            elif int(beat.get("bg_crowd") or 0) >= 3 and act_l in ("walk", "march"):
                beat["staging"] = "crowd_march"
            elif beat["story_objects"] or beat["custom_props"]:
                beat["staging"] = "dramatic_reveal" if cam_l in ("dramatic_zoom", "establishing_crane") else "center_object"
        if beat.get("scene_palette") not in valid_palettes:
            beat["scene_palette"] = "warm_day"
        if beat.get("transition") not in valid_trans or i == 0:
            beat["transition"] = "cut" if i == 0 else "whip_left"
        # Never repeat the exact same camera on two consecutive beats
        if i > 0:
            prev_cam = str((payload.get("beats") or [])[i - 1].get("camera") or "")
            if beat.get("camera") == prev_cam:
                cam_alts = ["close_up", "over_shoulder", "dramatic_zoom", "reaction_cut", "dutch_tilt", "two_shot"]
                beat["camera"] = next((c for c in cam_alts if c != prev_cam), "close_up")
        if i == 0:
            beat["shot_type"] = "character_scene"
            if beat.get("camera") == "wide_shot":
                beat["camera"] = "dramatic_zoom"
            if beat.get("mood") == "deadpan":
                beat["mood"] = "shocked" if beat.get("action") in ("recoil", "panic", "film", "peek") else "excited"
        private_rooms = {"apartment_room", "workshop_lab", "blacksmith_shop", "vault_bank", "royal_tent", "space_cosmos"}
        default_crowd = 0 if beat.get("setting") in private_rooms else 2
        try:
            raw_crowd = beat.get("bg_crowd")
            beat["bg_crowd"] = max(0, min(6, int(raw_crowd))) if raw_crowd is not None else default_crowd
        except (TypeError, ValueError):
            beat["bg_crowd"] = default_crowd
        try:
            raw_sp = beat.get("active_speaker")
            beat["active_speaker"] = max(0, min(5, int(raw_sp))) if raw_sp is not None else 0
        except (TypeError, ValueError):
            beat["active_speaker"] = 0
        if beat.get("scene_type") not in valid_scenes:
            beat["scene_type"] = SceneType.TIMELINE_CARD.value
        if beat.get("sfx") not in valid_sfx:
            beat["sfx"] = SFXType.POP.value

        valid_auras = {"", "fire", "electric", "psychic", "shadow", "ice", "gold", "shield"}
        story_ctx_low = f"{payload.get('topic', '')} {narr} {beat.get('caption', '')}".lower()
        allows_aura = bool(
            re.search(
                r"\b(superpower\w*|power\w*|aura|magic\w*|fire|flame\w*|electric\w*|volt\w*|lightning|psychic|telekinesis|shadow|ice|freeze|shield|glow\w*|energy)\b"
                r"|सुपरपावर|पावर|शक्ति|जादू|बिजली|आग|चमक|शील्ड|बर्फ",
                story_ctx_low,
            )
        )
        sanitized_cast = []
        for ch in beat.get("cast") or []:
            if not isinstance(ch, dict):
                continue
            hat = ch.get("hat", "none")
            hair = ch.get("hair_style", "short")
            skin = ch.get("skin_tone", "warm")
            shirt = ch.get("shirt_style", "casual")
            acc = ch.get("accessory", "none")
            build = str(ch.get("body_build") or "average").strip().lower()
            ch_name = str(ch.get("name") or "Character")[:32]
            raw_aura = str(ch.get("power_aura") or "").strip().lower()
            aura = raw_aura if (allows_aura and raw_aura in valid_auras) else ""
            raw_badge = str(ch.get("badge_text") or "").strip()[:24]
            # Never render character names as floating overhead boxes; allow genuine stat/unit/rank badges only
            is_stat_badge = bool(
                raw_badge
                and raw_badge.lower() != ch_name.strip().lower()
                and re.search(r"(\d|%|lvl|lv\.?|cm|mm|inch|ft|volt|hp|xp|kg|rank|tier|₹|\$)", raw_badge.lower())
            )
            badge = raw_badge if is_stat_badge else ""
            sanitized_cast.append(
                {
                    "name": ch_name,
                    "hat": hat if hat in valid_hats else "none",
                    "hair_style": hair if hair in valid_hair else "short",
                    "skin_tone": skin if skin in valid_skin else "warm",
                    "outfit_color": str(ch.get("outfit_color") or "#334155")[:16],
                    "shirt_style": shirt if shirt in valid_shirts else "casual",
                    "accessory": acc if acc in valid_acc else "none",
                    "body_build": build if build in valid_builds else "average",
                    "scale": _safe_float(ch.get("scale"), 1.0, 0.2, 2.2),
                    "power_aura": aura,
                    "float_y": _safe_float(ch.get("float_y"), 0.0, 0.0, 2.5),
                    "badge_text": badge,
                }
            )
        beat["cast"] = sanitized_cast
        if beat["shot_type"] == "character_scene" and not beat["cast"]:
            fallback_cast = next((b.get("cast") for b in payload.get("beats", [])[:i] if b.get("cast")), None)
            if fallback_cast:
                beat["cast"] = [dict(c) for c in fallback_cast[:2]]

        valid_prop_fx = {"", "none", "sparkle", "flash", "shake", "web", "nest", "sweat", "dust", "glow"}
        clean_cues = []
        for qc in (beat.get("cues") or [])[:4]:
            if not isinstance(qc, dict):
                continue
            q_fx = str(qc.get("prop_fx") or "").strip().lower()
            q_sfx = str(qc.get("sfx") or "none").strip().lower()
            q_spk = str(qc.get("speak_mode") or "").strip().lower()
            q_cam = str(qc.get("camera") or "").strip()
            q_act = str(qc.get("action") or "").strip()
            try:
                q_actor = max(-1, min(5, int(qc.get("actor", 0))))
            except (TypeError, ValueError):
                q_actor = 0
            clean_cues.append(
                {
                    "trigger_phrase": str(qc.get("trigger_phrase") or "")[:40],
                    "actor": q_actor,
                    "action": _map_action(q_act) if q_act else "",
                    "mood": str(qc.get("mood") or "")[:24],
                    "camera": _map_camera(q_cam) if q_cam else "",
                    "prop": str(qc.get("prop") or "")[:32],
                    "prop_fx": q_fx if q_fx in valid_prop_fx else "",
                    "sfx": q_sfx if q_sfx in valid_sfx else SFXType.NONE.value,
                    "speak_mode": q_spk if q_spk in ("narrator", "dialogue") else "",
                }
            )
        beat["cues"] = clean_cues

        # Ground action tightly to actual story text so characters never randomly dance/panic/shiver when calm
        n_low_act = narr.lower()
        cur_act = str(beat.get("action") or "talk")
        if cur_act == "celebrate" and not re.search(r"\b(win|wins|won|winner|jackpot|victory|party|cheer\w*|celebrat\w*)\b|जीत|जश्न|पार्टी", n_low_act):
            beat["action"] = "hold_card" if re.search(r"\b(candy|mint|jar|gold|show|card|gift)\b|कैंडी|टॉफ़ी", n_low_act) else ("point" if beat["speak_mode"] == "dialogue" else "talk")
        elif cur_act == "shiver" and not re.search(r"\b(cold|freez\w*|snow\w*|ice|icy|shiver\w*|chill\w*|scared|ghost\w*)\b|ठंड|बर्फ|डर|कांप", n_low_act):
            beat["action"] = "talk"
        elif cur_act == "panic" and not re.search(r"\b(scream\w*|yell\w*|panic\w*|crash\w*|fire|alarm\w*|run|running|emergency)\b|चिल्ला|चीख|हड़कंप", n_low_act):
            beat["action"] = "recoil" if re.search(r"\b(shock\w*|froze|gasp\w*|stare\w*|saw)\b|देखा|दंग|हैरान", n_low_act) else "talk"

        # Prevent stiff frozen 'talk' pose on 3D story beats; keep explicit cartoon talk fallback intact
        if beat.get("action") == "talk" and visual_style != "cartoon":
            b_mood = str(beat.get("mood") or "").lower()
            v_str = f"{n_low_act} {str(beat.get('action_verb') or '').lower()} {str(beat.get('action_target') or '').lower()}"
            if re.search(r"\b(sit|sat|chair|sofa|bench|desk)\b|बैठ|कुर्सी", v_str):
                beat["action"] = "sit"
            elif re.search(r"\b(phone|call|ring|screen|monitor|camera|photo|video|laptop|code)\b|फ़ोन|कॉल|कैमरा|लैपटॉप|स्क्रीन", v_str):
                beat["action"] = "film" if re.search(r"phone|camera|film|photo|video|फ़ोन|कैमरा", v_str) else "type"
            elif re.search(r"\b(driv\w*|car|truck|vehicle|steer)\b|गाड़ी|कार|ट्रक|चला", v_str):
                beat["action"] = "drive"
            elif re.search(r"\b(battery|wire|fix|repair|engine|weld|switch|panel|machine|meter)\b|बैटरी|मशीन|मीटर|ठीक", v_str):
                beat["action"] = "kneel_work" if "battery" in v_str or "repair" in v_str else "point"
            elif re.search(r"\b(window|curtain|door|peek|look|outside|crept|stepped|dark|shadow)\b|खिड़की|पर्द|दरवाज़|बाहर|झाँक|देखा", v_str):
                beat["action"] = "peek" if re.search(r"window|curtain|peek|look|खिड़की|झाँक", v_str) else "sneak"
            elif re.search(r"\b(trembl\w*|shiver\w*|scared|afraid|fear|cold)\b|कांप|डर|सन्न|होश", v_str) or b_mood in ("worried", "sweating"):
                beat["action"] = "shiver" if re.search(r"कांप|trembl|shiver|डर", v_str) else "recoil"
            elif re.search(r"\b(money|invest\w*|wealth|spend|spent|gold|chest)\b|पैसा|खर्च|निवेश", v_str):
                beat["action"] = "point"
            elif re.search(r"\b(walk\w*|born|travel\w*|journey|street|town)\b|जनम|जन्म|गया|चला", v_str):
                beat["action"] = "walk"
            elif b_mood in ("shocked", "panic", "wide_eyed") or i == 0:
                beat["action"] = "recoil"
            else:
                beat["action"] = ("point", "lean_in", "walk", "nod")[i % 4]
        if not beat.get("story_objects") and str(beat.get("action_target") or "").strip():
            beat["story_objects"] = [str(beat["action_target"]).strip()]

        # Dark moody horror/night rooms should never use bright default pink/cyan furniture
        if beat.get("scene_palette") in ("noir_night", "tension_red") and (beat.get("arch_theme") or "default") == "default":
            beat["arch_theme"] = "spooky_haunted"

        if not beat.get("cues"):
            n_low = narr.lower()
            cue_rules = [
                (("scream", "shout", "yell", "roar", "चिल्ला", "चीख"), "recoil", "shocked", "impact_shake", "shake"),
                (("won", "winner", "jackpot", "victory", "party", "जीत", "जश्न"), "celebrate", "excited", "two_shot", "sparkle"),
                (("point", "look", "stare", "saw", "freeze", "froze", "देखा", "इशारा", "सन्न"), "point", "wide_eyed", "reaction_cut", ""),
                (("whisper", "secret", "quiet", "sneak", "चुपके", "राज़", "फुसफुस"), "whisper", "scheming", "close_up", ""),
                (("run", "sprint", "chase", "dash", "escape", "भाग", "दौड़"), "run", "sweating", "handheld_shake", "dust"),
                (("flash", "glow", "spark", "candy", "mint", "treasure", "gold", "चमक", "टॉफ़ी", "कैंडी"), "hold_card", "excited", "dramatic_zoom", "sparkle"),
                (("fail", "crash", "broke", "oops", "delete", "wrong", "गड़बड़", "फँस", "पकड़"), "facepalm", "embarrassed", "dutch_tilt", "sweat"),
            ]
            for words_tup, c_act, c_mood, c_cam, c_fx in cue_rules:
                hit_tok = next((tok for tok in narr.split() if any(re.sub(r"[^\w\u0900-\u097f]", "", tok.lower()).startswith(w) for w in words_tup)), None)
                if hit_tok:
                    beat["cues"].append(
                        {
                            "trigger_phrase": hit_tok.strip(".,!?'\"।")[:24],
                            "actor": 0,
                            "action": c_act,
                            "mood": c_mood,
                            "camera": c_cam,
                            "prop": "",
                            "prop_fx": c_fx,
                            "sfx": "pop",
                            "speak_mode": "",
                        }
                    )
                    break

        # Auto-attach recognizable 3D story objects / hand props if narration mentions concrete items
        n_low = narr.lower()
        obj_hints = [
            (("candy", "mint", "sweet", "sugar", "कैंडी", "टॉफ़ी", "मिठाई", "जार"), "candy_jar", "candy"),
            (("lie detector", "polygraph", "सच बोलने वाली मशीन", "डिटेक्टर"), "lie_detector", "document"),
            (("coffee machine", "espresso", "coffee", "latte", "कॉफ़ी"), "coffee_machine", "coffee"),
            (("fridge", "refrigerator", "freezer", "फ्रिज"), "fridge", ""),
            (("pizza", "burger", "food", "slice", "पिज़्ज़ा", "बर्गर"), "pizza", "pizza"),
            (("mirror", "reflection", "आईना", "शीशा"), "mirror", ""),
            (("elevator", "lift", "लिफ्ट"), "skyscraper_floors", ""),
            (("phone", "text", "call", "फ़ोन", "मोबाइल"), "", "phone"),
            (("laptop", "server", "code", "database", "लैपटॉप", "सर्वर"), "coding_desk", "laptop"),
            (("money", "cash", "billion", "dollar", "पैस", "रुपये", "करोड़"), "", "cash_stack"),
        ]
        for kws, so_name, p_name in obj_hints:
            matched_hint = any(
                bool(re.search(rf"(?<![\w\u0900-\u097F]){re.escape(k)}(?![\w\u0900-\u097F])", n_low))
                for k in kws
            )
            if matched_hint:
                if so_name and so_name not in beat["story_objects"] and len(beat["story_objects"]) < 4:
                    beat["story_objects"].append(so_name)
                if p_name and beat["prop"] == "none":
                    beat["prop"] = p_name

        mid = beat.get("media_asset_id")
        if mid not in valid_media_set:
            mid = None
        if beat.get("scene_type") == SceneType.HOOK_CARD.value:
            if mid is None and valid_media and visual_style not in ("cartoon", "remotion_kit", "ricks_v11"):
                mid = valid_media[0]
        elif beat.get("scene_type") in (SceneType.ARCHIVAL_MEDIA.value, SceneType.STOCK_CLIP.value):
            if mid is None:
                mid = next((m for m in valid_media if m not in used_media), None)
            if mid is None:
                beat["scene_type"] = alt_scenes[alt_idx % len(alt_scenes)]
                alt_idx += 1
        else:
            mid = None
        if mid:
            used_media.add(mid)
        beat["media_asset_id"] = mid
        from creatoros.story_cards import enrich_beat_dict_with_visual_cards

        enrich_beat_dict_with_visual_cards(
            beat,
            topic=str(payload.get("topic") or ""),
            story_mode=str(payload.get("style_profile") or "auto"),
            beat_index=i,
        )

    # Separate narrator action lead-ins from quoted character speech (`Name sips coffee and asks, "..."`)
    if is_creative and visual_style in ("cartoon", "remotion_kit", "ricks_v11"):
        lead_quote_re = re.compile(
            r'^(?P<lead>.+?)\s+(?:and\s+)?(?:asks|asks|replies|replied|shouts|shouted|whispers|whispered|yells|yelled|says|said|बोला|पूछा|कहा|चिल्लाया)\s*[,:]\s*(?P<quote>["“][^"”]+["”!?.,]*)\s*$',
            re.IGNORECASE,
        )
        raw_lq = list(payload.get("beats") or [])
        sep_beats: list[dict[str, Any]] = []
        for bi, b in enumerate(raw_lq):
            txt_b = str(b.get("narration") or "").strip()
            m_lq = lead_quote_re.match(txt_b)
            if not m_lq:
                sep_beats.append(b)
                continue
            lead_part = re.sub(r'\s+\band\s*$', '', m_lq.group("lead").strip(), flags=re.IGNORECASE).strip(" ,;:-")
            quote_part = m_lq.group("quote").strip()
            if len(lead_part.split()) <= 3:
                b_q = dict(b)
                b_q["narration"] = quote_part
                b_q["speak_mode"] = "dialogue"
                sep_beats.append(b_q)
            elif len(sep_beats) + (len(raw_lq) - bi) < 12:
                b_lead = dict(b)
                b_lead["narration"] = lead_part if lead_part.endswith((".", "!", "?", "।")) else lead_part + "."
                b_lead["speak_mode"] = "narrator"
                b_dlg = dict(b)
                b_dlg["narration"] = quote_part
                b_dlg["speak_mode"] = "dialogue"
                b_dlg["headline"] = ""
                b_dlg["stat_value"] = ""
                b_dlg["stat_label"] = ""
                b_dlg["cues"] = []
                b_dlg["scene_type"] = SceneType.TIMELINE_CARD.value if b.get("scene_type") == SceneType.HOOK_CARD.value else b.get("scene_type", SceneType.TIMELINE_CARD.value)
                sep_beats.extend([b_lead, b_dlg])
            else:
                sep_beats.append(b)
        for idx_sb, sb_item in enumerate(sep_beats, start=1):
            sb_item["beat_id"] = f"beat_{idx_sb}"
        payload["beats"] = sep_beats

    # Merge tiny non-opening narrator sentence fragments (<= 4 words) into the adjacent beat smoothly
    if is_creative and len(payload.get("beats") or []) > 4:
        merged_beats: list[dict[str, Any]] = []
        raw_b = list(payload.get("beats") or [])
        idx_m = 0
        while idx_m < len(raw_b):
            cur_b = dict(raw_b[idx_m])
            n_toks = str(cur_b.get("narration") or "").split()
            frag = str(cur_b.get("narration") or "").strip()
            if (
                idx_m > 0
                and str(cur_b.get("speak_mode") or "narrator") == "narrator"
                and len(n_toks) <= 4
                and not frag.endswith((".", "!", "?", "।"))
                and len(raw_b) - 1 >= 4
            ):
                if idx_m + 1 < len(raw_b):
                    nxt_b = dict(raw_b[idx_m + 1])
                    nxt_b["narration"] = f"{frag} {str(nxt_b.get('narration') or '').strip()}".strip()
                    raw_b[idx_m + 1] = nxt_b
                elif merged_beats:
                    merged_beats[-1]["narration"] = f"{str(merged_beats[-1].get('narration') or '').strip()} {frag}".strip()
                idx_m += 1
                continue
            merged_beats.append(cur_b)
            idx_m += 1
        for idx_mb, mb in enumerate(merged_beats, start=1):
            mb["beat_id"] = f"beat_{idx_mb}"
        payload["beats"] = merged_beats

    # Auto-split overly long (>= 18 words) creative animated beats only at natural clause/punctuation boundaries
    if is_creative and visual_style in ("cartoon", "remotion_kit", "ricks_v11"):
        raw_beats = list(payload.get("beats") or [])
        if 3 <= len(raw_beats) <= 8:
            alt_cams = ["close_up", "over_shoulder", "dramatic_zoom", "dutch_tilt", "reaction_cut", "two_shot"]
            split_beats: list[dict[str, Any]] = []
            for bi, b in enumerate(raw_beats):
                n_words = str(b.get("narration") or "").split()
                min_split_w = 21 if bi == 0 else 18
                best_i: int | None = None
                if len(n_words) >= min_split_w and len(split_beats) + (len(raw_beats) - bi) < 12:
                    best_i = _find_clause_split_index(n_words)
                if best_i is not None:
                    b1 = dict(b)
                    b2 = dict(b)
                    b1["narration"] = " ".join(n_words[:best_i]).strip()
                    b2["narration"] = " ".join(n_words[best_i:]).strip()
                    c_words = str(b.get("caption") or "").split()
                    if len(c_words) >= 6:
                        c_mid = max(2, min(len(c_words) - 2, round(len(c_words) * (best_i / len(n_words)))))
                        b1["caption"] = " ".join(c_words[:c_mid]).strip().rstrip(",;—")
                        b2["caption"] = " ".join(c_words[c_mid:]).strip()
                    b2["headline"] = ""
                    b2["stat_value"] = ""
                    b2["stat_label"] = ""
                    b2["scene_type"] = SceneType.TIMELINE_CARD.value if b.get("scene_type") == SceneType.HOOK_CARD.value else b.get("scene_type", SceneType.TIMELINE_CARD.value)
                    cur_cam = str(b.get("camera") or "two_shot")
                    next_cam = str(raw_beats[bi + 1].get("camera") or "") if bi + 1 < len(raw_beats) else ""
                    b2["camera"] = next((c for c in alt_cams if c not in (cur_cam, next_cam)), "over_shoulder")
                    cur_act = str(b.get("action") or "talk").strip().lower()
                    follow_act_map = {
                        "recoil": "point",
                        "sneak": "inspect",
                        "walk": "point",
                        "run": "recoil",
                        "talk": "inspect",
                        "point": "lean_in",
                        "hold_card": "point",
                    }
                    b2["action"] = follow_act_map.get(cur_act, "inspect" if cur_act != "inspect" else "point")
                    objs_orig = list(b.get("story_objects") or [])
                    if len(objs_orig) >= 2:
                        b2["story_objects"] = objs_orig[1:]
                    b2["transition"] = "whip_left" if bi % 2 == 0 else "cut"
                    b2["cues"] = []
                    split_beats.extend([b1, b2])
                else:
                    split_beats.append(b)
            _ensure_distinct_adjacent_cameras(split_beats, alt_cams)
            for idx_b, sb in enumerate(split_beats, start=1):
                sb["beat_id"] = f"beat_{idx_b}"
            payload["beats"] = split_beats
    enrich_locations_and_secondary_cast(payload, visual_style=visual_style)


_CLAUSE_PUNCT_ENDINGS = (",", "—", ";", "!", "?", "।")
_CLAUSE_CONJUNCTIONS = {
    "aur", "par", "toh", "lekin", "magar", "phir", "jab", "kyunki", "taaki",
    "and", "but", "then", "so", "when", "because", "while", "until",
    "और", "पर", "तो", "लेकिन", "मगर", "फिर", "जब", "क्योंकि",
}


def _find_clause_split_index(words: list[str]) -> int | None:
    """Return word index inside [4..len-4] at a natural punctuation or clause-conjunction boundary outside quotes, else None."""
    n = len(words)
    if n < 9:
        return None
    inside_quote: list[bool] = [False] * (n + 1)
    q_straight = 0
    q_curly = 0
    for idx_w, w_tok in enumerate(words):
        q_curly += w_tok.count("“") - w_tok.count("”")
        q_straight ^= (w_tok.count('"') % 2)
        inside_quote[idx_w + 1] = (q_curly > 0) or (q_straight == 1)
    mid_i = n // 2
    valid_range = [k for k in range(4, n - 3) if not inside_quote[k]]
    if not valid_range:
        return None
    punct_cands = [k for k in valid_range if words[k - 1].endswith(_CLAUSE_PUNCT_ENDINGS)]
    if punct_cands:
        return min(punct_cands, key=lambda k: abs(k - mid_i))
    conj_cands = [
        k for k in valid_range
        if words[k].strip(".,;!?—।\"'").lower() in _CLAUSE_CONJUNCTIONS
    ]
    if conj_cands:
        return min(conj_cands, key=lambda k: abs(k - mid_i))
    return None


def _ensure_distinct_adjacent_cameras(beats: list[dict[str, Any]], cam_pool: list[str]) -> None:
    """Ensure every beat camera differs from both its previous and next neighbor beat cameras."""
    for idx in range(1, len(beats)):
        prev_cam = str(beats[idx - 1].get("camera") or "")
        next_cam = str(beats[idx + 1].get("camera") or "") if idx + 1 < len(beats) else ""
        cur_cam = str(beats[idx].get("camera") or "")
        if cur_cam == prev_cam or (next_cam and cur_cam == next_cam):
            beats[idx]["camera"] = next(
                (c for c in cam_pool if c not in (prev_cam, next_cam)),
                "over_shoulder",
            )


def enrich_locations_and_secondary_cast(payload: dict[str, Any], *, visual_style: str = "cartoon") -> None:
    """Enforce 3-4 distinct story locations (>= 5 beats) and visually distinct secondary cast styling."""
    final_beats = payload.get("beats") or []
    if visual_style in ("cartoon", "remotion_kit", "ricks_v11") and isinstance(final_beats, list) and len(final_beats) >= 5:
        companion_map = {
            "apartment_room": ["city_avenue", "cafe_street", "office_desk"],
            "office_desk": ["city_avenue", "cafe_street", "courtroom"],
            "city_avenue": ["cafe_street", "village_square", "office_desk"],
            "cafe_street": ["city_avenue", "apartment_room", "office_desk"],
            "village_square": ["outback_plains", "city_avenue", "cafe_street"],
            "outback_plains": ["village_square", "city_avenue", "courtroom"],
            "train_car": ["snowy_rails", "city_avenue", "village_square"],
            "grand_hall": ["city_avenue", "vault_bank", "cafe_street"],
            "workshop_lab": ["city_avenue", "office_desk", "village_square"],
            "courtroom": ["city_avenue", "office_desk", "grand_hall"],
            "vault_bank": ["city_avenue", "office_desk", "grand_hall"],
        }
        uniq_settings = {str(b.get("setting") or "city_avenue") for b in final_beats}
        lead_setting = str(final_beats[0].get("setting") or "city_avenue")
        if len(uniq_settings) < 3 and lead_setting not in ("space_cosmos", "ocean_ship"):
            comps = [s for s in companion_map.get(lead_setting, ["city_avenue", "cafe_street", "village_square"]) if s not in uniq_settings]
            target_indices = sorted({len(final_beats) // 3, (2 * len(final_beats)) // 3})
            indoor_only_objs = {"desk", "office_chair", "sofa", "bed", "fridge", "projector", "vault_door"}
            outdoor_sets = {"city_avenue", "cafe_street", "village_square", "outback_plains", "snowy_rails", "ocean_ship"}
            for ti, comp_set in zip(target_indices, comps):
                if 0 < ti < len(final_beats) - 1:
                    bt = final_beats[ti]
                    objs_low = {str(o).strip().lower() for o in (bt.get("story_objects") or [])}
                    nar_s = str(bt.get("narration") or "").strip()
                    # Do not teleport indoor furniture beats or ongoing quotes onto an outdoor street
                    if comp_set in outdoor_sets and (
                        (objs_low & indoor_only_objs)
                        or nar_s.startswith(("'", '"', "‘", "“"))
                        or str(bt.get("setting") or "") == "office_desk"
                    ):
                        continue
                    bt["setting"] = comp_set
                    if bt.get("world_spec"):
                        bt["world_spec"] = None

        alt_outfits = ["#dc2626", "#0d9488", "#d97706", "#7c3aed"]
        alt_shirts = ["vest", "overalls", "hoodie", "suit"]
        alt_hats = ["cap", "bowler", "beret", "none"]
        alt_accs = ["glasses", "mustache", "none", "glasses"]
        sec_styles: dict[str, dict[str, str]] = {}
        for b in final_beats:
            cast_list = b.get("cast") or []
            if len(cast_list) < 2:
                continue
            lead = cast_list[0]
            lead_col = str(lead.get("outfit_color") or "").lower()
            for ci in range(1, len(cast_list)):
                sec = cast_list[ci]
                sname = str(sec.get("name") or f"Partner_{ci}").strip()
                same_col = str(sec.get("outfit_color") or "").lower() == lead_col
                plain_match = (
                    sec.get("hat", "none") == lead.get("hat", "none")
                    and sec.get("shirt_style", "casual") == lead.get("shirt_style", "casual")
                    and sec.get("accessory", "none") == lead.get("accessory", "none")
                )
                if sname not in sec_styles and (same_col or plain_match):
                    k = len(sec_styles) + ci
                    pick_col = next((c for c in alt_outfits if c != lead_col), "#dc2626")
                    sec_styles[sname] = {
                        "outfit_color": pick_col,
                        "shirt_style": alt_shirts[k % len(alt_shirts)],
                        "hat": alt_hats[k % len(alt_hats)],
                        "accessory": alt_accs[k % len(alt_accs)],
                    }
                if sname in sec_styles:
                    sec.update(sec_styles[sname])


def _ensure_min_storyboard_beats(payload: dict[str, Any]) -> None:
    """Split multi-clause narrations deterministically if LLM returned fewer than 3 beats."""
    beats_final = payload.get("beats")
    if not isinstance(beats_final, list) or not beats_final:
        return
    while 1 <= len(beats_final) < 3:
        longest_idx = max(range(len(beats_final)), key=lambda idx_b: len(str(beats_final[idx_b].get("narration") or "")))
        src_b = beats_final[longest_idx]
        nar_s = str(src_b.get("narration") or "Watch what happens next.").strip()
        clauses = [c.strip() for c in re.split(r"(?<=[.!?।,])\s+|\s+[—-]\s+", nar_s) if c.strip()]
        if len(clauses) >= 2:
            mid_c = max(1, len(clauses) // 2)
            part_a = " ".join(clauses[:mid_c]).strip()
            part_b = " ".join(clauses[mid_c:]).strip()
        else:
            words_s = nar_s.split()
            if len(words_s) >= 6:
                half_w = len(words_s) // 2
                part_a = " ".join(words_s[:half_w]).strip()
                part_b = " ".join(words_s[half_w:]).strip()
            else:
                part_a = nar_s
                part_b = "And wait for what happened right after."
        clone_b = dict(src_b)
        src_b["narration"] = part_a
        clone_b["narration"] = part_b
        clone_b["beat_id"] = f"beat_{len(beats_final) + 1}"
        clone_b["camera"] = "close_up" if src_b.get("camera") != "close_up" else "dramatic_zoom"
        beats_final.insert(longest_idx + 1, clone_b)
    for idx_renum, b_renum in enumerate(beats_final):
        b_renum["beat_id"] = f"beat_{idx_renum + 1}"


_PLACEHOLDER_PROP_LABELS = {
    "body", "torso", "head", "arm", "leg", "part", "parts",
    "object", "screen", "item", "mesh", "cube", "box", "sphere", "prop",
    "seat", "chair", "table", "desk", "back", "base", "cushion",
}


def evaluate_script_visualizability(payload: dict[str, Any]) -> dict[str, Any]:
    """Deterministically audit a storyboard payload for Beat-1 hook strength, visual grounding, and staging variety."""
    beats = [b for b in (payload.get("beats") or []) if isinstance(b, dict)]
    if not beats:
        return {
            "score": 0,
            "passed": False,
            "hook_issues": ["Storyboard contains zero beats."],
            "missing_beats": ["beat_1"],
            "placeholder_props": [],
            "diversity_score": 0.0,
            "notes": ["Storyboard contains zero beats."],
        }

    score = 100
    hook_issues: list[str] = []
    missing_beats: list[str] = []
    placeholder_props: list[str] = []
    notes: list[str] = []

    b0 = beats[0]
    b0_nar = str(b0.get("narration") or "").strip()
    b0_words = [w for w in b0_nar.split() if w]
    if not b0_nar:
        hook_issues.append("Beat 1 narration is empty.")
        score -= 25
    elif len(b0_words) > 14:
        hook_issues.append(f"Beat 1 opener too long ({len(b0_words)} words > 14).")
        score -= 10
    b0_has_visual = bool(
        (b0.get("story_objects") or [])
        or (b0.get("custom_props") or [])
        or (isinstance(b0.get("world_spec"), dict) and (b0["world_spec"].get("elements") or []))
        or str(b0.get("stat_value") or "").strip()
        or (str(b0.get("prop") or "none").strip().lower() not in {"", "none"})
    )
    if not b0_has_visual:
        hook_issues.append("Beat 1 lacks a concrete visual prop, world_spec, or stat anchor at t=0.")
        score -= 20
    if re.search(
        r"^(?:born in|at age|at the age|dropped out at|in \d{4}\b|on (?:january|february|march|april|may|june|july|august|september|october|november|december)|आठ साल|साल की उम्र|सन् \d{4})",
        b0_nar.lower(),
    ):
        hook_issues.append("Beat 1 opens chronologically — rewrite into an In Medias Res paradox hook!")
        score -= 15

    passive_count = 0
    mixed_script_glitches: list[str] = []
    cameras: set[str] = set()
    settings_used: set[str] = set()
    for idx, beat in enumerate(beats):
        bid = str(beat.get("beat_id") or f"beat_{idx + 1}")
        nar_str = str(beat.get("narration") or "")
        if re.search(r"[\u0900-\u097f][a-zA-Z]|[a-zA-Z][\u0900-\u097f]", nar_str):
            mixed_script_glitches.append(bid)
            score -= 12
        objs = [str(o).strip() for o in (beat.get("story_objects") or []) if str(o).strip()]
        raw_cprops = [cp for cp in (beat.get("custom_props") or []) if isinstance(cp, dict)]
        cprops = [
            cp for cp in raw_cprops
            if cp.get("shape") or (isinstance(cp.get("parts"), list) and cp.get("parts"))
        ]
        wspec = beat.get("world_spec") if isinstance(beat.get("world_spec"), dict) else None
        welems = list(wspec.get("elements") or []) if wspec else []
        prop_val = str(beat.get("prop") or "none").strip().lower()
        prop_txt = str(beat.get("prop_text") or "").strip().lower()

        if prop_txt in _PLACEHOLDER_PROP_LABELS:
            placeholder_props.append(f"{bid}.prop_text:{prop_txt}")
            score -= 8
        for cp in raw_cprops:
            cp_lbl = str(cp.get("label") or "").strip().lower()
            if cp_lbl in _PLACEHOLDER_PROP_LABELS:
                placeholder_props.append(f"{bid}.custom_prop:{cp_lbl}")
                score -= 6
            for part in (cp.get("parts") or []):
                if not isinstance(part, dict):
                    continue
                lbl = str(part.get("label") or "").strip().lower()
                if lbl in _PLACEHOLDER_PROP_LABELS:
                    placeholder_props.append(f"{bid}.custom_prop:{lbl}")
                    score -= 6

        has_visual_ground = bool(objs or cprops or welems or prop_val not in {"", "none"})
        if not has_visual_ground:
            missing_beats.append(bid)
            score -= 12

        action = str(beat.get("action") or "talk").strip().lower()
        staging = str(beat.get("staging") or "dialogue_pair").strip().lower()
        if action in {"talk", "stand", ""} and staging in {"dialogue_pair", "solo_center", ""}:
            passive_count += 1
        cam = str(beat.get("camera") or "").strip()
        if cam:
            cameras.add(cam)
        st = str(beat.get("setting") or "").strip()
        if st:
            settings_used.add(st)

    passive_ratio = passive_count / max(1, len(beats))
    if passive_ratio > 0.55:
        notes.append(f"High passive talking ratio ({passive_count}/{len(beats)} beats).")
        score -= 15
    if len(beats) >= 4 and len(cameras) < 3:
        notes.append(f"Low camera variety ({len(cameras)} unique shots across {len(beats)} beats).")
        score -= 10

    diversity_score = round(min(1.0, (len(cameras) + len(settings_used)) / max(2, len(beats) * 1.4)), 2)
    clamped = max(0, min(100, int(score)))
    if missing_beats:
        notes.append(f"Missing visual objects/worlds in: {', '.join(missing_beats)}.")
    if mixed_script_glitches:
        notes.append(f"Mixed Devanagari+Latin typo words in: {', '.join(mixed_script_glitches)}.")
    if placeholder_props:
        notes.append(f"Placeholder labels detected: {', '.join(placeholder_props[:5])}.")
    return {
        "score": clamped,
        "passed": clamped >= 70 and not missing_beats and not hook_issues,
        "hook_issues": hook_issues,
        "missing_beats": missing_beats,
        "mixed_script_glitches": mixed_script_glitches,
        "placeholder_props": placeholder_props,
        "diversity_score": diversity_score,
        "notes": notes,
    }


_BANNED_NONSENSE_TOPIC_RE = re.compile(
    r"\b(?:alien\s+fridge|talking\s+toast|memory[-\s]*eating\s+mint|fridge\s+ordering|"
    r"talking\s+pizza|toaster\s+superpower|traffic\s+lights.*heart\s+rate|"
    r"chalk\w*.*(?:tire|tyre).*(?:fuel|friction)|(?:tire|tyre).*chalk\w*.*(?:fuel|friction))\b",
    re.IGNORECASE,
)


def is_coherent_topic_premise(topic: str, *, story_mode: str = "auto") -> tuple[bool, str]:
    """Reject illogical surreal gibberish or empty titles before script generation."""
    t = re.sub(r"\s+", " ", (topic or "").strip())
    if len(t) < 8:
        return False, "topic too short"
    if story_mode != "true_story" and len(t.split()) < 4:
        return False, "premise too vague (< 4 words)"
    if _BANNED_NONSENSE_TOPIC_RE.search(t):
        return False, "matches surreal nonsense pattern"
    return True, "ok"


def evaluate_script_logic(payload: dict[str, Any], *, language: str = "en") -> dict[str, Any]:
    """Audit storyboard beats for cause-and-effect coherence, 3s stop-scroll hook, payoff alignment, and cliche freedom."""
    beats = [b for b in (payload.get("beats") or []) if isinstance(b, dict)]
    if len(beats) < 3:
        return {
            "score": 0,
            "passed": False,
            "hook_issues": ["Too few beats (< 3) for a complete cause-and-effect story arc."],
            "cliche_hits": [],
            "continuity_issues": ["Missing middle escalation or climax payoff."],
            "weak_beat_ids": [str(b.get("beat_id") or f"beat_{i+1}") for i, b in enumerate(beats)],
        }

    score = 100
    hook_issues: list[str] = []
    cliche_hits: list[str] = []
    continuity_issues: list[str] = []
    weak_beat_ids: list[str] = []

    b0 = beats[0]
    b0_nar = str(b0.get("narration") or "").strip()
    b0_words = [w for w in b0_nar.split() if w]
    if not b0_nar or len(b0_words) > 15:
        hook_issues.append(f"Beat 1 opener should be 4-14 words (got {len(b0_words)}).")
        score -= 15
        weak_beat_ids.append(str(b0.get("beat_id") or "beat_1"))
    if re.search(
        r"^(?:welcome back|hey guys|once upon a time|today we|in this video|aaj hum|ek din ek|बहुत समय पहले|नमस्ते दोस्तों)",
        b0_nar.lower(),
    ):
        hook_issues.append("Beat 1 uses slow filler intro instead of immediate contradiction/paradox hook.")
        score -= 18
        weak_beat_ids.append(str(b0.get("beat_id") or "beat_1"))
    elif b0_nar and not (
        "?" in b0_nar
        or "!" in b0_nar
        or "—" in b0_nar
        or _HOOK_CONTRADICTION_RE.search(b0_nar)
        or _HOOK_THREAT_ODDITY_RE.search(b0_nar)
    ):
        hook_issues.append("Beat 1 reads like a flat statement lacking a curiosity gap, contradiction, or urgent stakes.")
        score -= 14
        weak_beat_ids.append(str(b0.get("beat_id") or "beat_1"))

    cliche_re = re.compile(
        r"\b(?:you\s+see|turns\s+out|let\s+us\s+find\s+out|like\s+and\s+subscribe|comment\s+below|thanks\s+for\s+watching)\b"
        r"|बट\s+सड्डनली|टर्न्स\s+आउट|(?<!\S)थेन\s+|(?<!\S)सो\s+पहला",
        re.IGNORECASE,
    )
    nar_blobs: list[str] = []
    full_story_text = f"{payload.get('topic', '')} " + " ".join(str(b.get("narration") or "") for b in beats)
    has_police_story = bool(re.search(r"\b(?:police|cop|detective|arrest|jail|crime|theft|precinct|thana|court)\b", full_story_text, re.IGNORECASE))

    for idx, b in enumerate(beats):
        bid = str(b.get("beat_id") or f"beat_{idx + 1}")
        nar = str(b.get("narration") or "").strip()
        nar_blobs.append(nar)
        if cliche_re.search(nar):
            cliche_hits.append(f"{bid}: banned filler/CTA cliche")
            score -= 8
            weak_beat_ids.append(bid)
        if 0 < idx < len(beats) - 1 and len(nar.split()) < 4:
            continuity_issues.append(f"{bid}: abruptly short line (< 4 words) breaks narrative flow.")
            score -= 10
            weak_beat_ids.append(bid)
        if idx > 0 and nar and nar == nar_blobs[idx - 1]:
            continuity_issues.append(f"{bid}: exact duplicate narration repeated from previous beat.")
            score -= 15
            weak_beat_ids.append(bid)
        set_l = str(b.get("setting") or b.get("biome") or "").lower()
        if "police" in set_l and not has_police_story:
            continuity_issues.append(f"{bid}: illogical 'police_precinct' setting inside non-police story.")
            score -= 14
            weak_beat_ids.append(bid)

    # Hook-to-Payoff coherence check (topic/Beat 1 concepts must connect to payoff beats)
    stop_w = {"the", "and", "for", "with", "that", "this", "what", "when", "your", "from", "into", "about", "why", "how", "have", "you", "ek", "aur", "mein", "par", "hai", "kya"}
    def _kw(txt: str) -> set[str]:
        return {w for w in re.findall(r"[a-zA-Z0-9\u0900-\u097f]{3,}", txt.lower()) if w not in stop_w}

    core_kw = _kw(f"{payload.get('topic', '')} {b0_nar}")
    payoff_kw = _kw(" ".join(str(b.get("narration") or "") for b in beats[-2:]))
    if core_kw and payoff_kw and not (core_kw & payoff_kw) and len(beats) >= 4:
        # Semantic fallback: accept when final beats explain brain/time/reason/truth words
        bridge_ok = bool(re.search(r"\b(?:because|reason|secret|physics|brain|mind|control|trick|never|actually)\b|क्योंकि|दिमाग|वजह|सच", " ".join(str(b.get("narration") or "") for b in beats[-2:]).lower()))
        if not bridge_ok:
            continuity_issues.append("Payoff fails to answer or connect back to the opening hook/topic.")
            score -= 14
            weak_beat_ids.append(str(beats[-1].get("beat_id") or f"beat_{len(beats)}"))

    clamped = max(0, min(100, int(score)))
    uniq_weak = list(dict.fromkeys(weak_beat_ids))
    return {
        "score": clamped,
        "passed": clamped >= 80 and not hook_issues and not continuity_issues,
        "hook_issues": hook_issues,
        "cliche_hits": cliche_hits,
        "continuity_issues": continuity_issues,
        "weak_beat_ids": uniq_weak,
    }


def audit_script_logic_with_llm(
    payload: dict[str, Any],
    settings: Settings,
    router: LLMRouter | None = None,
    *,
    language: str = "en",
    genre: str = "auto",
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Validate story logic, cause-and-effect continuity, and 3-second scroll-stop hook; rewrite weak beats cleanly."""
    pre_report = evaluate_script_logic(payload, language=language)
    has_llm = bool(getattr(settings, "gemini_api_key", "") or getattr(settings, "groq_api_key", "") or getattr(settings, "openrouter_api_key", ""))
    needs_upgrade = pre_report["score"] < 88 or bool(pre_report["hook_issues"] or pre_report["continuity_issues"] or pre_report["cliche_hits"])
    if not has_llm or (not needs_upgrade and len(payload.get("beats") or []) >= 5):
        return payload, pre_report, False

    own_router = router is None
    active_router = router or LLMRouter(settings)
    lang_note = (
        "Keep spoken `narration` in crisp everyday Hindi (Devanagari script) and `caption`/`title_candidates` in natural Roman Hinglish."
        if str(language).lower() in ("hi", "hinglish")
        else "Keep `narration`, `caption`, and `title_candidates` in sharp natural English."
    )
    sys_p = (
        "You are a ruthlessly logical YouTube Shorts Story Doctor & Retention Editor (RicksClips x Sambucha level).\n"
        f"Genre: {genre}. {lang_note}\n"
        "Audit the draft storyboard JSON and FIX EVERY ILLOGICAL PLOT HOLE, NON-SEQUITUR, OR WEAK HOOK:\n"
        "1. **CAUSE -> EFFECT COHERENCE**: Every beat MUST happen FOR A CLEAR REASON caused by the previous beat. Never let events teleport randomly (e.g., if Beat 1 shows a ₹5,000 phone charge, Beat 2 MUST show why/how that trap worked — never jump randomly to unrelated markets or a police precinct!).\n"
        "2. **3-SECOND STOP-SCROLL HOOK (Beat 1 <= 14 words)**: Open directly on a physical paradox, numerical anomaly, or relatable question using the Zeigarnik Open Loop. ZERO 'Once upon a time / Welcome / Ek din'.\n"
        "3. **PAYOFF & SEAMLESS LOOP**: The final beats MUST logically explain the mystery/mechanism promised in Beat 1 and land a tight closing punchline or loop question (NO 'Like and subscribe' or 'You see').\n"
        "4. **PRESERVE VISUAL GROUNDING**: Keep `setting`, `biome`, `story_objects`, `custom_props`, and `cues` accurately aligned to the fixed story (never keep stale wrong settings like `police_precinct` inside a shopping/psychology story!).\n"
        "Return strict JSON matching the EXACT input schema."
    )
    usr_p = (
        f"LOGIC AUDIT REPORT:\n{json.dumps(pre_report, ensure_ascii=False)}\n\n"
        f"STORYBOARD JSON TO REPAIR & SHARPEN:\n{json.dumps(payload, ensure_ascii=False)}"
    )
    try:
        upgraded, up_prov = active_router.complete_json(sys_p, usr_p)
        if isinstance(upgraded, dict) and isinstance(upgraded.get("beats"), list) and len(upgraded["beats"]) >= 3:
            upgraded.setdefault("llm_provider_used", payload.get("llm_provider_used") or up_prov)
            post_report = evaluate_script_logic(upgraded, language=language)
            if post_report["score"] >= pre_report["score"]:
                notes_list = [str(n).strip() for n in (upgraded.get("fact_check_notes") or payload.get("fact_check_notes") or []) if str(n).strip()]
                notes_list.append(f"Logic & Hook Doctor verified coherence (score={post_report['score']}/100).")
                upgraded["fact_check_notes"] = notes_list
                return upgraded, post_report, True
    except Exception:
        pass
    finally:
        if own_router:
            active_router.close()
    return payload, pre_report, False


def audit_script_with_groq(
    payload: dict[str, Any],
    settings: Settings,
    router: LLMRouter | None = None,
    *,
    language: str = "en",
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Run deterministic visualizability gate and fast Groq Story-to-Visual upgrade pass when score < 88.

    Returns (updated_payload, report, upgraded_via_groq).
    """
    report = evaluate_script_visualizability(payload)
    if (
        report["score"] >= 88
        and not report["missing_beats"]
        and not report["placeholder_props"]
        and not report["hook_issues"]
        and not report.get("mixed_script_glitches")
    ):
        return payload, report, False
    if not getattr(settings, "groq_api_key", ""):
        return payload, report, False

    own_router = router is None
    active_router = router or LLMRouter(settings)
    lang_hint = "Hinglish/Hindi (natural colloquial speech, clean script with ZERO mixed Hindi+English mid-word typos like तanner)" if str(language).lower().startswith("hi") else "English"
    sys_prompt = (
        "You are a Viral Shorts Story Doctor & 3D Animation Visualizability Critic for vertical 9:16 animated shorts.\n"
        f"Language: {lang_hint}.\n"
        "You receive a draft storyboard JSON and a visualizability/hook audit listing weak beats.\n"
        "Fix ALL hook, language, and visualizability gaps while preserving true story logic:\n"
        "1. If hook_issues exist (e.g. chronological age/year opener like 'At 8...' or 'आठ साल के...'), rewrite Beat 1 (`narration` <= 12 words + `chosen_opener`) into an In Medias Res PARADOX HOOK starting at the single strangest anomaly!\n"
        "2. Every beat listed in missing_beats MUST get concrete `story_objects` (2-4 recognizable objects matching narration) "
        "and, for special environments or machinery (earth crust layers, subterranean rock/magma, massive flood wave, giant robot, "
        "drilling rig, laboratory), include either 4-8 `custom_props` primitives (`{shape: box|sphere|cylinder|cone|torus|glow_halo, color, x, y, z, sx, sy, sz, motion, label}`, NO generic labels like 'body', 'torso', 'head', 'part', 'item') "
        "OR a `world_spec` with domain elements.\n"
        "3. Fix passive talking beats by upgrading `action` (point, panic, dig, run, dodge, inspect, gasp, chase, lean_in) "
        "and `camera` variety across beats.\n"
        "4. Fix any mixed_script_glitches (never combine Devanagari+English inside one word like 'तanner'; use clean full words) and remove placeholder labels.\n"
        "Return strict JSON matching the exact input schema."
    )
    user_prompt = (
        f"VISUALIZABILITY AUDIT REPORT:\n{json.dumps(report, ensure_ascii=False)}\n\n"
        f"STORYBOARD JSON TO UPGRADE:\n{json.dumps(payload, ensure_ascii=False)}"
    )
    try:
        raw = active_router._call_groq(sys_prompt, user_prompt)
        upgraded = _extract_json_block(raw)
        min_beats_keep = max(3, len(payload.get("beats") or []) - 1)
        if isinstance(upgraded, dict) and isinstance(upgraded.get("beats"), list) and len(upgraded["beats"]) >= min_beats_keep:
            notes_list = [str(n).strip() for n in (upgraded.get("fact_check_notes") or payload.get("fact_check_notes") or []) if str(n).strip()]
            notes_list.append(f"Groq visualizability critic upgraded script (pre-score={report['score']}).")
            upgraded["fact_check_notes"] = notes_list
            post_report = evaluate_script_visualizability(upgraded)
            if post_report["score"] >= report["score"]:
                return upgraded, post_report, True
    except Exception:
        pass
    finally:
        if own_router:
            active_router.close()
    return payload, report, False


_DEVA_RE = re.compile(r"[\u0900-\u097f]")

_DEVA_MAP = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ट": "t", "ठ": "th",
    "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph",
    "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s",
    "ह": "h", "ड़": "d", "ढ़": "rh", "ज़": "z", "फ़": "f", "ख़": "kh", "ग़": "gh",
    "ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ँ": "n", "ः": "h", "्": "", "़": "", "।": ".",
}


def _phonetic_romanize(text: str) -> str:
    out: list[str] = []
    for ch in text:
        out.append(_DEVA_MAP.get(ch, ch))
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _ensure_roman_hinglish_captions(payload: dict[str, Any], router: LLMRouter) -> None:
    """Guarantee Hinglish `title_candidates`, `caption`, and `headline` fields stay 100% Roman Latin script."""
    if not isinstance(payload, dict):
        return
    needs_fix = any(_DEVA_RE.search(str(t or "")) for t in (payload.get("title_candidates") or []))
    for b in (payload.get("beats") or []):
        if isinstance(b, dict) and (_DEVA_RE.search(str(b.get("caption") or "")) or _DEVA_RE.search(str(b.get("headline") or ""))):
            needs_fix = True
            break
    if needs_fix and router.available_providers():
        try:
            sys_m = "Transliterate Hindi/Devanagari strings into natural, crisp Roman Hinglish Latin script (no Devanagari characters). Keep English words intact. Return STRICT JSON."
            titles_in = list(payload.get("title_candidates") or [])
            caps_in = {str(b.get("beat_id") or i): str(b.get("caption") or b.get("narration") or "") for i, b in enumerate(payload.get("beats") or []) if isinstance(b, dict)}
            usr_m = json.dumps({"title_candidates": titles_in, "beat_captions": caps_in}, ensure_ascii=False)
            res, _ = router.complete_json(sys_m, f"Convert to natural Roman Hinglish JSON (`title_candidates` list, `beat_captions` dict):\n{usr_m}")
            if isinstance(res, dict):
                if isinstance(res.get("title_candidates"), list) and res["title_candidates"]:
                    payload["title_candidates"] = [str(x).strip() for x in res["title_candidates"] if str(x).strip()][:5]
                bc = res.get("beat_captions") if isinstance(res.get("beat_captions"), dict) else {}
                for i, b in enumerate(payload.get("beats") or []):
                    if isinstance(b, dict):
                        bid = str(b.get("beat_id") or i)
                        if bid in bc and str(bc[bid]).strip():
                            b["caption"] = str(bc[bid]).strip()
        except Exception:
            pass
    # Deterministic safety net so zero Devanagari ever leaks into Hinglish captions/titles
    if isinstance(payload.get("title_candidates"), list):
        payload["title_candidates"] = [_phonetic_romanize(str(t)) if _DEVA_RE.search(str(t or "")) else str(t) for t in payload["title_candidates"]]
    for b in (payload.get("beats") or []):
        if isinstance(b, dict):
            if _DEVA_RE.search(str(b.get("caption") or "")):
                b["caption"] = _phonetic_romanize(str(b["caption"]))
            if _DEVA_RE.search(str(b.get("headline") or "")):
                b["headline"] = _phonetic_romanize(str(b["headline"]))[:70]


_ROMAN_HINDI_TOKENS_RE = re.compile(
    r"\b(?:mein|hai|hain|tha|thi|the|kuch|dino|log|logon|shamil|zyada|nachne|naach|achanak|"
    r"bimari|rahasya|kehne|lage|jaadu|par|toh|aur|bhi|nahi|kya|kyun|lekin|phir|sab|usne|"
    r"uske|uska|iski|iske|woh|yeh|ye|raha|rahe|rahi|gaya|gayi|gaye|laga|zaharile|khane|"
    r"asar|wajah|hafte|ghatna|yaad|karte|dekhte|baaki|jaisa|ise|baad|pehle|samajh|bolte|"
    r"dekh|karna|karne|kiya|karke|hogaya|hogayi|wali|wala|wale|ghar|shehar|raat)\b",
    re.IGNORECASE,
)


def _needs_devanagari_narration(text: str) -> bool:
    """Return True when a Hindi/Hinglish narration line contains Romanized Hindi, mixed-script typos, or lacks Devanagari."""
    txt = str(text or "").strip()
    if not txt:
        return False
    if re.search(r"[\u0900-\u097F][A-Za-z]+|[A-Za-z]+[\u0900-\u097F]", txt):
        return True
    if len(_ROMAN_HINDI_TOKENS_RE.findall(txt)) >= 1:
        return True
    ascii_words = re.findall(r"[A-Za-z]{2,}", txt)
    deva_chars = len(_DEVA_RE.findall(txt))
    return len(ascii_words) >= 4 and deva_chars < 4


def ensure_devanagari_hindi_narration(
    payload: dict[str, Any],
    router_or_settings: Any,
) -> bool:
    """Convert any Romanized Hindi words inside `beats[*].narration` to clean Devanagari Hindi for accurate TTS.

    Returns True when any beat narration was updated. Preserves Roman Hinglish captions/titles untouched.
    """
    if not isinstance(payload, dict):
        return False
    beats = payload.get("beats") or []
    changed = False
    _eng_prefix_map = [
        (re.compile(r"^\s*turns out[,:]?\s+", re.IGNORECASE), "दरअसल, "),
        (re.compile(r"^\s*actually[,:]?\s+", re.IGNORECASE), "असल में, "),
        (re.compile(r"^\s*then[,:]?\s+", re.IGNORECASE), "तभी "),
        (re.compile(r"^\s*so[,:]?\s+", re.IGNORECASE), "तो "),
        (re.compile(r"^\s*meanwhile[,:]?\s+", re.IGNORECASE), "उधर "),
        (re.compile(r"^\s*basically[,:]?\s+", re.IGNORECASE), "मतलब "),
    ]
    dirty: dict[str, str] = {}
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        nar = str(b.get("narration") or "").strip()
        if re.search(r"[\u0900-\u097F]", nar):
            for pat, repl in _eng_prefix_map:
                if pat.search(nar):
                    nar = pat.sub(repl, nar, count=1)
                    b["narration"] = nar
                    changed = True
        if _needs_devanagari_narration(nar):
            dirty[str(b.get("beat_id") or idx)] = nar
    if not dirty:
        return changed

    own_router = not hasattr(router_or_settings, "complete_json")
    active_router = LLMRouter(router_or_settings) if own_router else router_or_settings
    try:
        if not active_router.available_providers():
            return False
        sys_m = (
            "Convert every spoken Indian Hindi / Hinglish line below into crystal-clear everyday Devanagari Hindi script (हिंदी) "
            "so an Indian Hindi voice actor (hi-IN Neural / Gemini TTS) pronounces every word naturally.\n"
            "- Rewrite ALL Romanized Hindi words cleanly in Devanagari (e.g. 'Kuch hi dino mein' -> 'कुछ ही दिनों में', "
            "'Log kehne lage' -> 'लोग कहने लगे', 'zaharile khane' -> 'ज़हरीले खाने').\n"
            "- Also write common English loanwords naturally in Devanagari phonetics when spoken inside a Hindi sentence "
            "(e.g. 'husband' -> 'हस्बैंड', 'stress' -> 'स्ट्रेस', 'truck' -> 'ट्रक', 'coffee' -> 'कॉफ़ी') so the Hindi TTS voice stays fluent.\n"
            "- Preserve exact meaning, numbers, quotes, punctuation, and conversational flow. Do NOT leave Romanized Hindi!\n"
            "Return STRICT JSON mapping beat_id -> converted Devanagari string under `narrations`."
        )
        res, _ = active_router.complete_json(
            sys_m,
            json.dumps({"narrations": dirty}, ensure_ascii=False),
        )
        conv = res.get("narrations") if isinstance(res, dict) and isinstance(res.get("narrations"), dict) else res
        if isinstance(conv, dict):
            for idx, b in enumerate(beats):
                if not isinstance(b, dict):
                    continue
                bid = str(b.get("beat_id") or idx)
                new_val = str(conv.get(bid) or "").strip()
                if new_val and _DEVA_RE.search(new_val) and new_val != str(b.get("narration") or "").strip():
                    b["narration"] = new_val
                    changed = True
    except Exception:
        pass
    finally:
        if own_router:
            active_router.close()
    return changed


def generate_grounded_script(
    dossier: ResearchDossier,
    settings: Settings,
    aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    allow_template_fallback: bool = True,
    playbook_guidance: list[str] | None = None,
    visual_style: str = "cartoon",
    story_mode: str = "auto",
    language: str = "en",
    style_profile: str | None = None,
) -> VideoScript:
    """Two-pass script generation (What-If / Plot-Twist / Comedy / Mystery OR true-story) + critic."""
    from creatoros.style_profiles import apply_style_profile_to_script, select_style_profile

    router = LLMRouter(settings)
    context = _format_dossier_context(dossier)
    lang_block = _language_directive(language)
    guidance_block = ""
    if playbook_guidance:
        guidance_block = "\nPLAYBOOK STYLE RULES (learned from niche winners):\n" + "\n".join(
            f"- {g}" for g in playbook_guidance[:5]
        ) + "\n"

    resolved_genre = classify_story_mode(dossier.topic, story_mode)
    active_profile = select_style_profile(dossier.topic, resolved_genre, style_override=style_profile)
    profile_guide = (
        f"\nSTYLE PROFILE [{active_profile.display_name}]: "
        f"Prefer palette={active_profile.scene_palette}, arch_theme={active_profile.arch_theme}, "
        f"settings={','.join(active_profile.setting_pool[:4])}, props={','.join(active_profile.prop_pool[:5])}, "
        f"cameras={','.join(active_profile.camera_tendencies[:4])}, particles={active_profile.particle_type}, "
        f"character_style={active_profile.default_character_style}.\n"
    )
    is_creative = resolved_genre in _CREATIVE_STORY_MODES
    hook_word_limit = _resolve_hook_word_limit(language, settings=settings)
    hook_schema_block = ""
    if visual_style in ("cartoon", "remotion_kit", "ricks_v11") and aspect_ratio == AspectRatio.SHORTS:
        script_rule = (
            "In HINGLISH/HINDI: EVERY spoken `opener` MUST be written strictly in DEVANAGARI HINDI SCRIPT (देवनागरी हिंदी e.g. 'रात के 3 बजे फ्रिज अपने आप खुला!'), "
            "NEVER Roman Latin script like 'Raat ke 3 baje...', while `caption` stays Roman Hinglish! "
            if (language or "en").strip().lower() in ("hi", "hinglish")
            else "In ENGLISH: write `opener` strictly in crisp natural English! "
        )
        hook_schema_block = (
            "PHASE S7 HOOK LAB RULE (MANDATORY BEFORE `beats`!):\n"
            f"- Write `hook_candidates`: EXACTLY 5 wildly distinct candidate opening lines (`opener` <= {hook_word_limit} spoken words!) tailored strictly to THIS topic.\n"
            f"- {script_rule}"
            "- STANDALONE PREMISE + ANCHOR: Opener MUST make 100% sense on its own without the title (never drop the core rule/premise like shrinking 5 cm!), and include a concrete oddity, physical contradiction, number, threat, or question. "
            "BAN setting the scene calmly, starting with a year/date ('In 1932...'), 'Ek...', 'Ek din...', 'एक लड़का...', 'A woman...', 'A man...', or repeating the title!\n"
            "- For EACH candidate include: `opener`, `caption`, `visual_element` (1-4 word strangest object/creature/number already visible at frame 0 t=0!), "
            "and FORCED COMPARATIVE RANK (`rank` strictly 1..5 unique — NO TIES — plus a 1-line `rank_reason`).\n"
            "- Pick Rank 1 compliant opener as `chosen_opener` AND use it as Beat 1's `narration` (with its `visual_element` in Beat 1's `story_objects`/`custom_props`/`stat_value` + `staging: 'center_object'` so it is ALREADY on screen at t=0)!\n"
        )

    lang_norm = (language or "en").strip().lower()
    if lang_norm == "hi":
        lang_voice_rule = "- Speak ONLY in ultra-natural everyday conversational Indian Hindi (Devanagari: हिंदी, mixed with casual spoken words like बॉस, कॉफ़ी, फ़ोन written in Devanagari). NEVER write narration sentences in English!\n"
        example_block = (
            "QUALITY EXAMPLE (THIS IS HOW DIRECT, VISUAL & NATURAL THE HINDI STORY MUST SOUND — NO 'अरे सुनो!' FILLER!):\n"
            "  Beat 1: 'रात के दो बजे मेरा पड़ोसी नकली पौधों को पानी दे रहा था!'\n"
            "  Beat 2: 'हर रात वह चुपचाप बालकनी पर आकर ऐसे ही खड़ा रहता था जैसे कुछ हुआ ही ना हो।'\n"
            "  Beat 3: 'तो मैंने कैमरे से ज़ूम करके देखा... और मेरे होश उड़ गए!'\n"
        )
    elif lang_norm == "hinglish":
        lang_voice_rule = (
            "- `narration` MUST be spoken in natural everyday Indian Hindi (Devanagari + casual words like ऑफिस, बॉस, लैपटॉप, फ़ोन). "
            "`caption`, `title_candidates`, `headline`, `subtext`, and `description` MUST ALL be in natural **ROMAN HINGLISH** (Hindi + casual English words in Latin letters, e.g. 'Raat ke 3 baje anjaan number se call aaya!' — NEVER pure English translations like 'At 3 AM an unknown number called!').\n"
        )
        example_block = (
            "SCROLL-STOPPER QUALITY EXAMPLES (HINGLISH = ROMAN HINGLISH TITLES/CAPTIONS + NATURAL SPOKEN HINDI VOICE):\n"
            "  BAD Beat 1 (BLAND OR ENGLISH CAPTION!): 'बॉस का मग झूठ पकड़ता है' | caption: 'Your boss has a lie-detector coffee mug.'\n"
            "  GREAT Beat 1 (INSTANT HOOK + ROMAN HINGLISH CAPTION!): 'दो घंटे लेट आने पर मैंने बॉस से झूठ बोला—पर उनका कॉफ़ी मग अचानक लाल जल उठा!' | caption: 'Do ghante late aane par maine boss se jhoot bola—par unka mug laal jal utha!'\n"
            "  BAD Filler Beat 2 (BORING!): 'राहुल ने आराम से ऑफिस में एंट्री ली' ('Rahul walked in and made an excuse')\n"
            "  GREAT Beat 2 (STAKES!): 'मग की चमक देख पूरा ऑफिस सन्न रह गया, और बॉस मुस्कुराते हुए पास आए।' | caption: 'Mug ki chamak dekh poora office sann reh gaya, aur boss paas aaye.'\n"
            "  BAD Stiff Dialogue: '\"आप लेट क्यों हो गए भाई?\"' (A boss NEVER calls an employee 'भाई' like that!)\n"
            "  GREAT Dialogue: 'बॉस ने ताली बजाकर पूछा, \"राहुल, सुबह दस बजे कौन-सा जाम था ज़रा दिखाना?\"' (speak_mode: 'dialogue') | caption: '\"Rahul, subah 10 baje kaun sa jam tha zara dikhana?\"'\n"
            "  LOGIC RULE: Every twist MUST obey real logic (e.g., if a prank uses a hidden Bluetooth speaker, say it played fake sound—NEVER claim an audio speaker streamed live video!).\n"
        )
    else:
        lang_voice_rule = "- Speak in plain, everyday human English (simple conversational words, NO confusing sci-fi jargon, NO stiff literary sentences like 'the flavor remains', NO vague poetry).\n"
        example_block = (
            "QUALITY EXAMPLE (THIS IS HOW NATURAL & FUN THE WRITING SHOULD SOUND):\n"
            "  Beat 1: 'My entire apartment is quiet—except for the neighbor across from me watering plastic plants at 2 AM.'\n"
            "  Beat 2: 'Every single night he steps onto the balcony with a watering can like it is totally normal.'\n"
            "  Beat 3: 'So I zoomed in with my camera... and froze.' -> (Wait, simple, relatable, instantly interesting!)\n"
            "  AVOID BAD STIFF WRITING LIKE: 'I ate a forbidden mint and saw history erased. The flavor remains.'\n"
        )

    if is_creative and visual_style in ("cartoon", "remotion_kit", "ricks_v11") and aspect_ratio == AspectRatio.SHORTS:
        target_words = "145 to 210 words total (42-60 seconds spoken at ~3.6 words/s — full RicksClips micro-story arc!)"
        beat_count = "8 to 11 crisp actable scenes (14-22 words per beat, each with a specific physical verb, prop, and location transition!)"
        genre_guide = _STORY_STYLE_GUIDES.get(resolved_genre, _STORY_STYLE_GUIDES["twist_story"]) + (
            "\nRICKS-CLIPS CINEMATIC STORYTELLING RULES (WRITE FOR THE CAMERA — ZERO FILLER / ZERO CLICHÉS!):\n"
            "1. TRIPLE HOOK BEAT 1 (<=14 words): Past-tense physical deed + contradiction in frame 0 ('He wiped the parking warden's chalk off his own tire every two hours') — NEVER empty setup or dates.\n"
            "2. PRESENT-TENSE REPLAY & MOCKERY (Beats 2-4): Switch into vivid present tense showing the rule, skeptics mocking in short quotes ('Why not just move the car?'), and specific numbers ('every two hours', 'five tickets').\n"
            "3. ESCALATE IN STEPS WITH TIME MARKERS (Beats 5-7): Advance time visually ('Each time she passes...', 'All week...', 'But on Friday...') — every clause MUST show a real visible object or character action the camera can shoot!\n"
            "4. MECHANICAL REVEAL WITHOUT CLICHÉS (Beats 8-10): Reveal the clever real-world physics/detail directly through concrete visuals ('Her page has a little clock for each wheel... the nozzle sits on the wheel and only moves when it rolls').\n"
            "5. SHARPLY LANDED PAYOFF (Final Beat): End directly on the final ironic outcome image ('because his own wheel told on him'). ZERO 'Comment below!', ZERO outro CTA! Put any poll question strictly in `pinned_comment`.\n"
            "STRICTLY BANNED PHRASES IN SPOKEN NARRATION: 'You see', 'Turns out', 'Actually', 'So phir', 'Comment', 'Subscribe', 'Like this video', 'Let us find out'!\n"
        )
        draft_system = (
            "You are an elite RicksClips / @notsodumbtoons Shorts Storywriter & Visual Director.\n"
            "Write ONE gripping, airtight, 100% logical 42-60 second story (145-210 words) strictly matching the requested GENRE and LANGUAGE.\n"
            "- WRITE FOR THE CAMERA (MOST IMPORTANT RULE!): Every single sentence MUST describe an actable physical verb on a tangible prop in a real place (so 3D/2D animators can literally show every word!). Abstract philosophical filler is strictly forbidden.\n"
            "- BANNED CLICHÉS: NEVER use 'You see', 'Turns out', 'Comment karo!', 'बचाओ!', 'Today we see', or 'In this town' (outside ALT_WORLD). Use natural direct storytelling connectors ('Every night...', 'Then on Friday...', 'पर अगली सुबह...', 'तभी...').\n"
            "- NATURAL CONVERSATIONAL HINDI (when Hinglish/Hindi): Sound like a crisp, witty Indian storyteller & believable characters—NEVER robotic Google-Translate Hindi.\n"
            "- CLEAN ENDING: End the spoken script sharply on the story's physical twist/irony (ZERO closing questions or 'Comment!' inside `narration`; put the story debate poll ONLY in `pinned_comment`).\n"
            f"{lang_voice_rule}"
            f"{genre_guide}\n{lang_block}"
        )
        draft_prompt = (
            f"Create an original RicksClips animated YouTube Short storyboard strictly in genre [{resolved_genre.upper()}] for PREMISE: {dossier.topic}\n"
            f"{genre_guide}\n{lang_block}"
            f"Length constraint: {target_words} across {beat_count} (Beat 1 <= 14 words opening mid-action!).\n"
            f"{example_block}"
            "STORY CONTINUITY & COHERENCE RULES (CRITICAL — VIEWERS MUST UNDERSTAND EVERY BEAT!):\n"
            "- Write ONE continuous, connected story from Beat 1 to the final beat: every beat must pick up directly from the beat before it using natural story bridges.\n"
            "- TITLE FIDELITY & LOGICAL CONTINUITY (CRITICAL): `title_candidates[0]` MUST match the ACTUAL twist/events in your beats (never promise money theft or events that never happen!). Never contradict physics across beats (e.g. if a door wouldn't open, don't throw something through that closed door on the next beat without opening/stepping inside!).\n"
            "- Keep character names consistent across beats! NEVER rename characters mid-story; make secondary cast (`cast[1]`) visually distinct from `cast[0]` with contrasting `outfit_color`, `shirt_style` (`overalls|vest|hoodie|suit`), `hat` (`cap|bowler|beret`), or `accessory` (`glasses|mustache`).\n"
            "- Move smoothly across **3 to 4 distinct visual locations/settings** per story (e.g., `apartment_room` -> `city_avenue` -> `cafe_street` -> `office_desk`) as scenes progress or flash back — NEVER trap every beat inside one static empty room! Create visual variety with 3-layer depth (foreground -> characters -> scenic background/roads/trees/buildings) plus switching `camera`, `action`, `mood`, `speak_mode`, and `cues`.\n"
            "NARRATOR vs CHARACTER SPEAKING RULE (CRITICAL — DO NOT LIP-FLAP DURING COMMENTARY!):\n"
            "- Use `speak_mode: 'narrator'` whenever the line is 3rd-person narrator OR internal thoughts describing what happens ('Every night he crept out...', 'I rushed home to check...'). Characters perform silent expressive `action` (`walk|run|shiver|type|sneak|film|water_plant|recoil`) with reactive faces and CLOSED mouths!\n"
            "- Use `speak_mode: 'dialogue'` (AND pick the talking character index in `active_speaker`: 0, 1, or 2) whenever a character actually speaks out loud or confronts someone (e.g. 'Stop the engine!', 'Who are you?!', 'I did it because...'). NEVER put screenplay labels like 'Warden (calm):' or 'Driver:' inside `narration`, and NEVER mix 'Neighbor sips coffee and asks, \"...\"' on one beat—keep narrator actions (`narrator`) and pure spoken quotes (`dialogue`) on separate beats!\n"
            "- ALWAYS include at least 1 character in `cast` on story beats where a person acts or reacts (`cast: []` ONLY for pure wide vehicle/machine establishing shots).\n"
            "STORY-SPECIFIC IMMERSIVE PROCEDURAL WORLD & ACTION RULES (NEVER USE GENERIC REPEATED BACKDROPS!):\n"
            "- Design a custom `world_spec` object whenever a story takes place in a specific environment (forest, desert, border, runway, harbor, prison cell, hospital, kitchen, classroom, alley, vault, etc.) instead of forcing every beat into plain streets:\n"
            "  `world_spec`: `{\"room_type\": \"enclosed_room|hallway_catwalk|shop_counter|outdoor_street|lab_stage|open_landscape|open_plaza\", \"wall_color\": \"#hex\", \"wall_pattern\": \"brick|tile|wood|concrete|plaster\", \"floor_color\": \"#hex\", \"floor_pattern\": \"concrete|wood|tile|grass|cobble|grid\", \"ground_detail\": \"none|road_path|river_stream|runway_strip|fence_border\", \"scatter_type\": \"none|trees|rocks|pillars|crates|crystals|lamps\", \"landmark_type\": \"none|arch_gate|tower|bridge|dome|monument|watchtower\", \"hill_color\": \"#hex\", \"foliage_color\": \"#hex\", \"window_bars\": false, \"light_shaft\": true, \"ceiling_fixture\": \"fluorescent|chandelier|spotlight|none\", \"sign_text\": \"SHORT LABEL\", \"inner_door_color\": \"#hex or ''\"}`\n"
            "- Match `arch_theme` (`luxury_gold|gritty_slum|lush_greenhouse|industrial_engine|spooky_haunted|cyber_tech|royal_palace|default`) to the mood.\n"
            "- WHENEVER a beat contrasts two worlds or sides ('starving in the tail vs luxury in the front', 'before vs after'), set `split_view`: `{\"left_setting\":\"train_car\",\"left_theme\":\"gritty_slum\",\"left_label\":\"THE TAIL\",\"right_setting\":\"train_car\",\"right_theme\":\"luxury_gold\",\"right_label\":\"LUXURY\"}` with 2 contrasting characters!\n"
            "- NEVER use boring abstract text cards — use `shot_type: 'character_scene'` showing LIVE physical interaction + custom props, OR use `cutaway_document` / `cutaway_tag` ONLY when reading a handwritten note/recipe!\n"
            "- Populate BOTH `story_objects` (e.g. `television`, `doorbell_camera`, `lottery_ticket`, `projector`, `delivery_bag`, `smartphone`, `fountain`, `desk`, `sofa`, `newspaper`, `vault_door`, `car`, `server_rack`) AND rich labeled `custom_props` (`shape`: box|cylinder|sphere|cone|torus|arch|screen|plant|tree|vehicle|sign_board|story_card|shelf_rack|liquid_pour|paint_roller_wall|stopwatch_dial|swatch_card|floor_crack|bucket_bowl|table_counter|cell_bars|sun_disc|light_beam|glow_halo|nebula_cloud|foliage_cluster|water_ripples|planet_ringed, `label`: crisp readable label like '[money] $100 BILLS', '[bird] 20K EMUS', 'P-618', or 'PAINT SHOP', `color` hex, `x/y/z`, `sx/sy/sz`, `motion`: static|spin|bob|pour|drip|glide|sway|pulse|paint_stroke|tick|grow|travel_x|orbit|flicker_fade|trail) so every beat shows story-grounded visuals instead of empty rooms or placeholders!\n"
            "- NEVER leave held `document`, `blueprint`, `book`, `newspaper`, or `clipboard` props unlabelled: whenever a beat sets `prop` to one of those, ALWAYS populate `prop_text` with a crisp 1-3 word title grounded in the scene (e.g. 'CLASSIFIED', 'RETREAT ORDER', 'CASE #1932', 'BLUEPRINT')!\n"
            "- Match `prop` (`none|paint_roller|stopwatch|swatch_card|paint_can|welding_torch|coffee_mug|wrench|spear|shield|sword|candle|crown|camera|laptop|phone|flashlight|key|book|knife|plate|box|bottle|flower|coffee|microphone|money_bag|cash_stack|blueprint|document|trophy|magnifying_glass|megaphone|briefcase`) whenever a character holds something!\n"
            "- VISUAL SHOT-TABLE FIELDS (REQUIRED ON EVERY BEAT FOR CONCRETE 3D STAGING):\n"
            "  * `action_verb`: Pick ONE universal physics verb (`hold_tool|emit_at_tip|launch_and_hit|move_along_path|point_or_inspect|react|intercept_and_land`) matching the physical verb in `narration` (e.g. welding sparks -> `emit_at_tip`, truck stopping -> `move_along_path`, wheel hitting a person -> `launch_and_hit`, catching falling people -> `intercept_and_land`, drinking coffee/holding wrench -> `hold_tool`, checking car tire -> `point_or_inspect`).\n"
            "  * `action_target`: Exact tangible prop or actor name in `narration` (e.g. `truck`, `car_wheel`, `welding_torch`, `coffee_mug`, `snow_roof`, `falling_person`).\n"
            "  * `biome`: Composable 3D zone (`deep_ocean|submersible_cockpit|space_cosmos|xray_cutaway|control_room|town_street|snow_mountain|highway_road|workshop_garage|office_interior|police_precinct|outback_open|market_square|gaming_bedroom|living_room|shopping_mall|airport_terminal|aircraft_cabin|hospital_clinic`) matching THIS beat's setting.\n"
            "  * `weather_fx`: `none|snow|rain|dust|sparks|steam|embers` matching climate or tool action.\n"
            "- Give characters distinct silhouettes & costumes (`body_build`: slim|average|heavy|muscular, `hat`: none|cap|top_hat|bowler|beret|hard_hat|captain|detective|crown, `shirt_style`: hoodie|casual|suit|vest|lab_coat|overalls|uniform|tank_top|apron, `hair_style`: short|spiky|parted|curly|bun|hoodie|bald, `skin_tone`: warm|tan|fair|deep). Optionally for alternate/fantasy worlds set `scale` (0.2-2.2, default 1.0), `power_aura` (''|fire|electric|psychic|shadow|ice|gold|shield), `float_y` (0.0-2.5), and `badge_text` (overhead tag <=16 chars).\n"
            "- Use expressive choreographed physical `action` (`chop|dig|operate|inspect|read|phone|recoil|walk|run|sit|drive|open_door|throw|pour|hold_card|drag|talk|dance|sweat|lean_in|peek|drop|nod|shiver|sneak|film|water_plant|type|whisper|shush|point|celebrate|panic|facepalm`) & `camera` (`top_down|prop_zoom|establishing_crane|crane_pullback|desk_closeup|impact_shake|over_shoulder|two_shot|close_up|dramatic_zoom|reaction_cut|dutch_tilt|orbit_pan|tracking_shot|handheld_shake|low_angle|wide_shot`)! Never keep characters statically talking — make every beat show a physical task or reaction!\n"
            "- ACTION FIDELITY RULE (CRITICAL): Match `action` strictly to what happens in that beat's `narration`—use calm grounded poses (`talk|nod|lean_in|point|hold_card|type|film|whisper`) unless the line literally says someone is dancing (`dance`), cheering (`celebrate`), screaming (`panic`), running (`run`), or shivering (`shiver`)!\n"
            "- WORD-ANCHORED ACTION SYNC (`cues` — CRITICAL SO ACTIONS HAPPEN EXACTLY WHEN SPOKEN!):\n"
            "  Include 2 to 3 `cues` per beat every 1.5-2.0s tied to exact 1-3 word phrases inside `narration`, alternating `close_up`, `two_shot`, `over_shoulder`, `reaction_cut`, `dramatic_zoom` (NEVER repeat the same camera twice in a row!):\n"
            "  `{\"trigger_phrase\": \"sparkled\", \"actor\": 1, \"action\": \"block\", \"mood\": \"smug|smirk|laughing|shocked\", \"camera\": \"dramatic_zoom\", \"prop\": \"shield\", \"prop_fx\": \"sparkle\", \"sfx\": \"ding\"}`.\n"
            "  Use `prop_fx` (`sparkle|flash|shake|speed_lines|web|nest|sweat|dust|glow`) for visual comedy/impact moments!\n"
            "- Pick `weather` matching scenario: `snow` (blizzard/winter), `rain` (storm), `night_stars` (outdoor night), `embers` (danger/fire), `clouds` (daytime outdoor sky only — NEVER clouds inside rooms!), `clear`, or `none`.\n"
            "- Pick `staging` matching what actually happens (SHOW, DON'T TELL): use `sky_flyover` (aerial flyovers/birds/sky objects), `vehicle_move` (moving cars/trucks/trains/ships), `crowd_march` (groups walking/marching), `chase` (running/fleeing), `dramatic_reveal` (center reveal), `center_object`, `spy_balcony`, `bed_danger`, `desk_work`, `money_harvest`, `hero_solo`, or `dialogue_pair` (ONLY when two characters converse!).\n"
            "- Vary `setting` across **matching story locations** (`deep_ocean|space_cosmos|xray_cutaway|library_hall|earth_crust|desert_pipeline|airfield_sky|grocery_store|medieval_bridge|blacksmith_shop|royal_tent|train_car|snowy_rails|apartment_room|city_avenue|cafe_street|village_square|office_desk|grand_hall|courtroom|workshop_lab|outback_plains|ocean_ship|vault_bank`) cleanly aligned to story progression! Include numeric `stat_value` + `stat_label` on key reveal beats (e.g. `12km`, `180°C`, `80 BAR`).\n"
            "- NEVER repeat the exact same `camera` on two consecutive beats!\n"
            "- Vary `scene_palette` (warm_day|sunset_gold|noir_night|tension_red|royal_interior|ocean_breeze), `transition` (iris_pop|whip_left|whip_right|zoom_punch|fade_black|cut), `bg_crowd` (0 to 6), and `mood` (deadpan|smug|shocked|wide_eyed|sweating|worried|excited|scheming|embarrassed).\n"
            "Set `requires_citation`: false and `source_fact_ids`: [] on beats.\n"
            "Valid scene_type: hook_card, stat_callout, timeline_card, diagram_split, outro_loop.\n"
            "Valid sfx: none, whoosh, pop, riser, impact, tick, boing, ding, cash.\n"
            f"{guidance_block}"
            + f"{profile_guide}"
            + f"{hook_schema_block}"
            + (f"STORY CONTEXT / USER DIRECTION:\n{context}\n\n" if context else "")
            + "Return strict JSON matching:\n"
            "{\n"
            '  "title_candidates": ["...", "...", "..."],\n'
            '  "description": "...",\n'
            '  "hashtags": ["#storytime", "#plottwist", "#animation", "#shorts"],\n'
            '  "hook_summary": "...",\n'
            '  "loop_bridge": "...",\n'
            '  "pinned_comment": "A crisp story-tied debate/poll question for comments with 👇",\n'
            f'  "chosen_opener": "<exact Rank-1 opener <= {hook_word_limit} words>",\n'
            '  "hook_candidates": [\n'
            '    {"opener": "...", "caption": "...", "visual_element": "...", "rank": 1, "rank_reason": "..."}\n'
            "  ],\n"
            '  "beats": [\n'
            "    {\n"
            '      "beat_id": "beat_1",\n'
            '      "narration": "...",\n'
            '      "caption": "...",\n'
            '      "scene_type": "hook_card",\n'
            '      "headline": "...",\n'
            '      "subtext": "...",\n'
            '      "stat_value": "",\n'
            '      "stat_label": "",\n'
            '      "visual_query": "",\n'
            '      "media_asset_id": null,\n'
            '      "sfx": "pop",\n'
            '      "source_fact_ids": [],\n'
            '      "requires_citation": false,\n'
            '      "setting": "apartment_room",\n'
            '      "shot_type": "character_scene",\n'
            '      "staging": "spy_balcony",\n'
            '      "story_objects": ["balcony_railing", "potted_plant", "watering_can"],\n'
            '      "prop_text": "",\n'
            '      "scene_palette": "noir_night",\n'
            '      "transition": "iris_pop",\n'
            '      "bg_crowd": 0,\n'
            '      "camera": "establishing_crane",\n'
            '      "mood": "worried",\n'
            '      "action": "film",\n'
            '      "action_verb": "point_or_inspect",\n'
            '      "action_target": "balcony_plant",\n'
            '      "biome": "town_street",\n'
            '      "weather_fx": "none",\n'
            '      "prop": "phone",\n'
            '      "active_speaker": 0,\n'
            '      "cast": [\n'
            '        {"name": "Hero", "hat": "none", "hair_style": "curly", "skin_tone": "warm", "outfit_color": "#2563eb", "shirt_style": "hoodie", "accessory": "glasses", "scale": 1.0, "power_aura": "", "float_y": 0.0, "badge_text": ""},\n'
            '        {"name": "Neighbor", "hat": "none", "hair_style": "spiky", "skin_tone": "tan", "outfit_color": "#0f172a", "shirt_style": "casual", "accessory": "none", "scale": 1.0, "power_aura": "", "float_y": 0.0, "badge_text": ""}\n'
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}"
        )
    elif visual_style in ("cartoon", "remotion_kit", "ricks_v11") and aspect_ratio == AspectRatio.SHORTS:
        target_words = "145 to 210 words total (42-60 seconds spoken at ~3.6 words/s)"
        beat_count = "8 to 11 crisp visual beats (14-22 words per beat, 2-4.5s each)"
        draft_system = (
            "You are a master RicksClips true-story & curiosity YouTube Shorts storyteller. Write gripping, witty, "
            "conversational narration grounded strictly in VERIFIED FACTS: Context-Lean-Snapback Hook -> Skeptics Laugh -> "
            "Chronological Escalation -> Concrete Physical Mechanism Reveal -> Crisp Result Ending (NO 'You see' cliché, NO CTA!). "
            "WRITE FOR THE CAMERA: Every clause MUST map cleanly to concrete 3D/2D objects, signs, clocks, diagrams, and physical actions. "
            "Never invent fake dates or names, and list valid source_fact_ids.\n"
            f"{lang_block}"
        )
        draft_prompt = (
            f"Create a fast-cut RicksClips 3D animated JSON storyboard for aspect_ratio={aspect_ratio.value}.\n"
            f"{lang_block}"
            f"Length constraint: {target_words}, split across {beat_count} (AT LEAST 7 BEATS!).\n"
            "STORYTELLING RULES (RICKSCLIPS D1 STANDARD):\n"
            "- Beat 1 MUST open IN MEDIAS RES with an absurd concrete deed or paradox (6-11 words MAX, <4.0s spoken!) — BAN dates/years, 'Today we see', or calm setup! Switch into present-tense replay by Beat 2. Keep Beats 2..N substantive (10-18 words each — NEVER create tiny 1-3 word micro-beats!).\n"
            "- Include 1-3 short quoted character dialogue lines (`speak_mode: 'dialogue'` with `active_speaker`) showing skeptics mocking or reacting!\n"
            "- STRICTLY BANNED PHRASES IN SPOKEN NARRATION: 'You see', 'Turns out', 'Actually', 'Comment', 'Subscribe', 'Like this', and robotic transliterations ('बट सड्डनली', 'टर्न्स आउट', 'थेन', 'सो पहला'). Put any discussion prompt ONLY in `pinned_comment` and end Beat Last cleanly on the outcome sentence.\n"
            "- Write clean natural language — NEVER glue English + Devanagari inside one word. When Hinglish: `caption` & `title_candidates` MUST be pure Roman Latin Hinglish (ZERO Devanagari characters!).\n"
            "- Escalate sequentially (e.g. step 1 -> step 2 -> step 3 crisis) and reveal the logical cause-and-effect science/human trick before looping back to Beat 1.\n"
            "- VISCERAL PHYSICAL SCIENCE (CRITICAL FOR 'WHY/HOW/WHAT IF' EXPLAINERS): Lead with dramatic, visualizable forces and real-world comparisons (e.g. crushing 1,100 atm pressure flattening a submersible hull, 1,000m pitch-black zone swallowing sunlight, 0% GPS/radio signal penetration underwater, Mars mapped better than our own seabed) instead of dry 18th-century historical math! Alternate between explorer/scientist inside a pressurized cockpit/lab AND deep-world/X-ray cutaway visuals.\n\n"
            "VISUAL VARIETY & STORY-MATCHED SCENE RULES (CRITICAL — NEVER USE UNRELATED BACKDROPS OR PROPS!):\n"
            "- STORY-MATCHED LOCATIONS & ZERO BORING OFFICE DETOURS: Pick exact `setting` matching THIS story (`deep_ocean|submersible_cockpit|space_cosmos|xray_cutaway|library_hall|earth_crust|desert_pipeline|airfield_sky|grocery_store|medieval_bridge|blacksmith_shop|royal_tent|village_square|grand_hall|courtroom|train_car|snowy_rails|apartment_room|city_avenue|cafe_street|office_desk|workshop_lab|outback_plains|ocean_ship|vault_bank`). Stay inside the real action location(s) (max 2-3 cohesive places) — NEVER invent random filler beats like 'accountant checks an invoice in an office' during outdoor/vehicle/science stories!\n"
            "- Set `stat_value` + `stat_label` on key numeric/temperature/pressure/depth beats (e.g. `stat_value: '180°C'`, `stat_label: 'CORE HEAT'`) AND specify clear 3D `story_objects` (gauges, open books, pipes, planes, thermometers, monitors) matching that beat!\n"
            "- Design a custom `world_spec` object whenever a beat takes place in a specific historical or indoor environment (`room_type`: enclosed_room|hallway_catwalk|shop_counter|outdoor_street|lab_stage, `wall_color`, `wall_pattern`: brick|tile|wood|concrete|plaster, `floor_color`, `floor_pattern`: cobble|wood|concrete|tile|grass|grid, `sign_text`) + `story_objects` matching the real items mentioned in that beat (e.g. `emu`, `wheat_crop`, `army_truck`, `stage`, `fountain`, `television`, `doorbell_camera`, `lottery_ticket`, `projector`, `delivery_bag`, `smartphone`, `document`, `desk`)!\n"
            "- NEVER use `cutaway_tag` or `cutaway_sign` flat posters! Use `shot_type: 'character_scene'` with live characters (`cast`) + 3D `story_objects` on every story beat (reserve `cutaway_newspaper` or `cutaway_document` strictly for at most 1 beat when reading an actual newspaper/order), and NEVER repeat the same `camera` on two consecutive beats.\n"
            "- On `character_scene` beats, keep `cast` names & outfits consistent across beats with 2 or 3 distinct characters wearing era-appropriate `hat` (none|top_hat|bowler|beret|hard_hat|captain|detective|crown), `outfit_color` (distinct vibrant hex), `shirt_style` (casual|suit|vest|stripes|lab_coat|overalls|apron|hoodie), and `accessory` (none|mustache|glasses|monocle|beard).\n"
            "- Set `speak_mode`: `'narrator'` for narrator storytelling lines and `'dialogue'` (+ `active_speaker` index) ONLY when a character speaks a quoted line out loud!\n"
            "- VISUAL SHOT-TABLE FIELDS (REQUIRED ON EVERY BEAT): set `action_verb` (`hold_tool|emit_at_tip|launch_and_hit|move_along_path|point_or_inspect|react|intercept_and_land`), `action_target` (concrete object/actor), `biome` (`deep_ocean|space_cosmos|xray_cutaway|control_room|town_street|snow_mountain|highway_road|workshop_garage|office_interior|police_precinct|outback_open|market_square`), and `weather_fx` (`none|snow|rain|dust|sparks|steam|embers`) strictly matching what happens in `narration`!\n"
            "- Add 1-2 word-synced `cues` per beat (`{\"trigger_phrase\": \"...\", \"actor\": 0, \"action\": \"...\", \"mood\": \"...\", \"camera\": \"...\", \"sfx\": \"pop\"}`).\n"
            "- ACTION FIDELITY: Match `action` (`talk|walk|run|dance|whisper|shush|point|celebrate|panic|facepalm|stamp|recoil|sweat|lean_in|nod|film|type`) strictly to what happens in that beat's narration (use `dance` whenever characters dance!). Vary `scene_palette`, `camera`, `transition`, and `bg_crowd` (0 to 6) to match the story crowd.\n"
            "`prop` (none|phone|coffee|microphone|money_bag|cash_stack|blueprint|document|trophy|wrench|magnifying_glass|megaphone|crown|briefcase).\n"
            "Valid scene_type: hook_card, archival_media, stat_callout, timeline_card, diagram_split, outro_loop.\n"
            "Valid sfx: none, whoosh, pop, riser, impact, tick, boing, ding, cash.\n"
            f"{guidance_block}"
            f"{hook_schema_block}"
            "Return strict JSON matching:\n"
            "{\n"
            '  "title_candidates": ["...", "...", "..."],\n'
            '  "description": "Write 2-3 vivid, curiosity-driven sentences about this story (40-70 words) without spoiling the ending twist.",\n'
            '  "hashtags": ["#storytime", "#history", "#comedy", "#shorts"],\n'
            '  "hook_summary": "...",\n'
            '  "loop_bridge": "...",\n'
            '  "pinned_comment": "A crisp story-tied debate/poll question for comments with 👇",\n'
            f'  "chosen_opener": "<exact Rank-1 opener <= {hook_word_limit} words>",\n'
            '  "hook_candidates": [\n'
            '    {"opener": "...", "caption": "...", "visual_element": "...", "rank": 1, "rank_reason": "..."}\n'
            "  ],\n"
            '  "beats": [\n'
            "    {\n"
            '      "beat_id": "beat_1",\n'
            '      "narration": "...",\n'
            '      "caption": "...",\n'
            '      "scene_type": "hook_card",\n'
            '      "headline": "...",\n'
            '      "subtext": "...",\n'
            '      "stat_value": "",\n'
            '      "stat_label": "",\n'
            '      "visual_query": "",\n'
            '      "media_asset_id": null,\n'
            '      "sfx": "pop",\n'
            '      "source_fact_ids": ["f1"],\n'
            '      "requires_citation": true,\n'
            '      "setting": "outback_plains",\n'
            '      "shot_type": "character_scene",\n'
            '      "prop_text": "",\n'
            '      "scene_palette": "warm_day",\n'
            '      "camera": "dramatic_zoom",\n'
            '      "mood": "smug",\n'
            '      "action": "point",\n'
            '      "action_verb": "move_along_path",\n'
            '      "action_target": "army_truck",\n'
            '      "biome": "outback_open",\n'
            '      "weather_fx": "dust",\n'
            '      "prop": "megaphone",\n'
            '      "active_speaker": 0,\n'
            '      "cast": [\n'
            '        {"name": "Major", "hat": "captain", "outfit_color": "#1e293b", "shirt_style": "suit", "accessory": "mustache"},\n'
            '        {"name": "Soldier", "hat": "hard_hat", "outfit_color": "#15803d", "shirt_style": "overalls", "accessory": "glasses"}\n'
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}\n\n"
            f"SOURCE DOSSIER:\n{context}"
        )
    else:
        target_words = "105 to 130 words total (40-52 seconds spoken)" if aspect_ratio == AspectRatio.SHORTS else "450 to 700 words"
        beat_count = "6 to 7 beats" if aspect_ratio == AspectRatio.SHORTS else "10 to 16 beats"

        draft_system = (
            "You are an elite YouTube documentary scriptwriter in the Extreme Engineering & History niche "
            "(style: high tension, visceral clarity, zero fluff). "
            "CRITICAL: Every factual claim MUST strictly come from VERIFIED FACTS provided. Never invent numbers, dates, or events. "
            "Every beat with factual claims must list valid source_fact_ids.\n"
            f"{lang_block}"
        )

        draft_prompt = (
            f"Create a high-retention storyboard JSON for aspect_ratio={aspect_ratio.value}.\n"
            f"{lang_block}"
            f"Length constraint: {target_words}, split across {beat_count}.\n"
            "Beat 1 MUST be a gripping hook_card (<18 words) with immediate stakes/curiosity — never say 'Today we will learn'. You may attach the most relevant media_asset_id to hook_card as a moody background.\n"
            "Final beat MUST be outro_loop (media_asset_id=null) with a concise punchy closing line (no repeated phrases) that loops cleanly back to Beat 1.\n"
            "Valid scene_type values: hook_card, archival_media, stock_clip, stat_callout, timeline_card, diagram_split, outro_loop.\n"
            "Include 2 to 3 archival_media/stock_clip beats when matching assets exist in AVAILABLE MEDIA ASSETS (pick the best title match; avoid modern photos for historical collapse beats if an older photo exists); "
            "for other middle beats, vary across stat_callout (include stat_value & stat_label), timeline_card, and diagram_split (set media_asset_id=null on those cards).\n"
            "Valid sfx values: none, whoosh, pop, riser, impact, tick.\n\n"
            f"{guidance_block}"
            "Return strict JSON matching:\n"
            "{\n"
            '  "title_candidates": ["...", "...", "..."],\n'
            '  "description": "Write 2-3 vivid, curiosity-driven sentences about this story (40-70 words) without spoiling the ending twist.",\n'
            '  "hashtags": ["#engineering", "#shorts"],\n'
            '  "hook_summary": "...",\n'
            '  "loop_bridge": "...",\n'
            '  "pinned_comment": "A crisp story-tied debate/poll question for comments with 👇",\n'
            '  "beats": [\n'
            "    {\n"
            '      "beat_id": "beat_1",\n'
            '      "narration": "...",\n'
            '      "caption": "...",\n'
            '      "scene_type": "hook_card",\n'
            '      "headline": "...",\n'
            '      "subtext": "...",\n'
            '      "stat_value": "",\n'
            '      "stat_label": "",\n'
            '      "visual_query": "...",\n'
            '      "media_asset_id": null,\n'
            '      "sfx": "impact",\n'
            '      "source_fact_ids": ["fact_1"],\n'
            '      "requires_citation": true\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            f"SOURCE DOSSIER:\n{context}"
        )

    try:
        draft_json, provider = router.complete_json(draft_system, draft_prompt)

        hook_candidates_scored, chosen_hook = _score_hook_candidates_list(
            list(draft_json.get("hook_candidates") or []) if isinstance(draft_json, dict) else [],
            genre=resolved_genre,
            language=language,
            topic=dossier.topic,
            settings=settings,
            allow_llm_refinements=False,
        )
        draft_beats = draft_json.get("beats") if isinstance(draft_json, dict) else None
        needs_critic = True
        if is_creative and isinstance(draft_beats, list) and len(draft_beats) >= 6:
            unique_narrs = {str(b.get("narration") or "").strip().lower() for b in draft_beats if isinstance(b, dict)}
            unique_cams = {str(b.get("camera") or "two_shot").strip() for b in draft_beats if isinstance(b, dict)}
            unique_acts = {str(b.get("action") or "talk").strip() for b in draft_beats if isinstance(b, dict)}
            b0 = draft_beats[0] if isinstance(draft_beats[0], dict) else {}
            hook_nar = str(b0.get("narration") or "")
            hook_cap = str(b0.get("caption") or "")
            hook_valid, _ = validate_opening_hook(hook_nar, genre=resolved_genre, language=language, topic=dossier.topic, settings=settings)
            topic_toks = {w for w in re.findall(r"[a-z0-9]+", (dossier.topic or "").lower()) if len(w) > 3}
            cap_toks = {w for w in re.findall(r"[a-z0-9]+", hook_cap.lower()) if len(w) > 3}
            repeats_premise_flatly = bool(topic_toks and cap_toks and (len(topic_toks & cap_toks) / max(1, len(topic_toks))) >= 0.55)
            has_thin_filler = any(
                isinstance(b, dict)
                and str(b.get("speak_mode") or "narrator") == "narrator"
                and len(str(b.get("narration") or "").split()) <= 5
                for b in draft_beats
            )
            has_dialogue = any(isinstance(b, dict) and str(b.get("speak_mode") or "") == "dialogue" for b in draft_beats)
            stiff_hinglish = any(isinstance(b, dict) and ("भाई?" in str(b.get("narration") or "") or "my friend" in str(b.get("caption") or "").lower()) for b in draft_beats)
            all_narr = " ".join(str(b.get("narration") or "") for b in draft_beats if isinstance(b, dict)).lower()
            no_cliches = not re.search(r"\byou\s+see\b|\bturns?\s+out\b|\bsubscribe\b|\bcomment\b|कमेंट", all_narr)
            total_w_draft = sum(len(str(b.get("narration") or "").split()) for b in draft_beats if isinstance(b, dict))
            visual_obj_beats = sum(
                1 for b in draft_beats
                if isinstance(b, dict) and (b.get("story_objects") or b.get("custom_props") or b.get("world_spec"))
            )
            has_good_visuals = visual_obj_beats >= max(3, int(len(draft_beats) * 0.65))
            draft_logic_ok = evaluate_script_logic(draft_json, language=language)["passed"]
            if (
                len(unique_narrs) >= len(draft_beats)
                and len(unique_cams) >= 4
                and len(unique_acts) >= 4
                and hook_valid
                and draft_logic_ok
                and len(hook_candidates_scored) >= 5
                and has_good_visuals
                and not repeats_premise_flatly
                and not has_thin_filler
                and not stiff_hinglish
                and no_cliches
                and total_w_draft >= 135
                and bool(str(draft_json.get("pinned_comment") or "").strip())
                and (has_dialogue or resolved_genre in ("horror", "movie_series"))
            ):
                needs_critic = False

        if not needs_critic:
            payload = draft_json
            payload.setdefault("fact_check_notes", ["Validated cohesive creative storyboard on primary LLM pass."])
        else:
            if is_creative:
                critic_system = (
                    f"You are a ruthless Viral Shorts Script Doctor, Logic Auditor & Visual Director for genre [{resolved_genre.upper()}]. "
                    "Inspect this draft end-to-end and rewrite weak parts so every sentence reads naturally and animates visually:\n"
                    "1. FIX WEAK OR OFF-GENRE HOOK (Beat 1 + `hook_candidates`): Ensure `hook_candidates` has 5 distinct <=14-word openers scored 1-10 across curiosity, specificity, clarity, emotional_pull with `visual_element`, and set Beat 1 `narration` to the winning opener! Must contain a concrete oddity/contradiction/number/threat/question; BAN dates, 'Ek...', 'A woman...', or scene setup!\n"
                    "2. AUDIT LOGIC, EXPAND STORY DEPTH (145-210 WORDS), & KILL FILLER: Check Beat 2 -> Finale for strict physical cause-and-effect! Every beat MUST have concrete actable verbs & objects the camera can literally depict. Strip out ALL 'You see', 'Turns out', 'Comment!', and abstract fluff.\n"
                    "3. FIX NATURAL HINGLISH/HINDI: Make dialogue authentic (real boss/friend/neighbor tone, never 'भाई?' from an angry boss!), punchy, and emotionally expressive with mix of narrator + character `speak_mode: 'dialogue'`.\n"
                    "4. FAST 2-3 SECOND CUTS & T=0 VISUALS: Place the strangest hook visual element cleanly in Beat 1's `story_objects` so it renders at t=0! And EVERY beat must have concrete matching `story_objects` matching what is spoken!\n"
                    "5. LAND THE FINAL OUTCOME IMAGE CLEANLY: End the spoken script sharply on the final physical twist/result connected to Beat 1 (ZERO 'Comment!' / CTA inside narration — put any debate poll strictly in `pinned_comment`).\n"
                    "Keep character names/outfits consistent, keep `cues` trigger_phrases matching exact words inside updated `narration`, and vary `camera` shots!\n"
                    f"{lang_block}"
                )
                critic_prompt = (
                    "Tighten and upgrade this animated story JSON while keeping the exact schema, exact language, and adding 'fact_check_notes' list of strings:\n\n"
                    f"DRAFT JSON:\n{json.dumps(draft_json, ensure_ascii=False)}"
                )
            else:
                critic_system = (
                    "You are a strict fact-checker and SegmentZero / Haze's Clips visual pacing editor. Verify every date, number, and causal claim in the draft "
                    "against VERIFIED FACTS. Ensure `hook_candidates` has 5 distinct <=10-word openers scored 1-10 with `visual_element`, "
                    "and Beat 1 opens with the strongest compliant hook (never a date or calm setup). Keep AT LEAST 6 to 8 vivid chronological visual beats "
                    "(NEVER collapse a story into 3 rushed summary beats!), mixing narrator progression with short quoted character dialogue reactions (`speak_mode: 'dialogue'`), "
                    "setting exact visual `setting` (`library_hall|earth_crust|desert_pipeline|airfield_sky|...`), `story_objects`, and `cues`. "
                    "If language is Hinglish, ensure EVERY `caption` and `title_candidates` is 100% Roman Latin script (ZERO Devanagari characters in captions/titles!).\n"
                    f"{lang_block}"
                )
                critic_prompt = (
                    "Audit and return the corrected JSON in the exact same schema and language, adding a 'fact_check_notes' list of strings.\n\n"
                    f"VERIFIED DOSSIER:\n{context}\n\nDRAFT JSON:\n{json.dumps(draft_json, ensure_ascii=False)}"
                )
            try:
                checked_json, provider = router.complete_json(critic_system, critic_prompt)
                if isinstance(checked_json, dict) and len(checked_json.get("beats") or []) >= max(len(draft_beats or []), 6 if visual_style in ("cartoon", "remotion_kit", "ricks_v11") and aspect_ratio == AspectRatio.SHORTS else 3):
                    payload = checked_json
                else:
                    payload = draft_json if len(draft_beats or []) > len((checked_json or {}).get("beats") or []) else checked_json
            except Exception:
                payload = draft_json
                payload.setdefault("fact_check_notes", ["Critic pass skipped; validated against schema."])

        # Enforce 6-8 vivid visual beats on live Remotion/Cartoon Shorts (never collapse to 3 rushed beats!)
        is_fake_test_key = bool(settings.gemini_api_key) and len(settings.gemini_api_key) < 25
        if (
            visual_style in ("cartoon", "remotion_kit", "ricks_v11")
            and aspect_ratio == AspectRatio.SHORTS
            and isinstance(payload, dict)
            and isinstance(payload.get("beats"), list)
            and 0 < len(payload["beats"]) < 6
            and not is_fake_test_key
            and router.available_providers()
        ):
            try:
                exp_sys = (
                    "You are a RicksClips Shorts Pacing Editor. Expand this short script into 8 to 10 fast actable visual beats "
                    "(40-58s total, ~145-195 words total, Beat 1 <= 14 words hook, cause-and-effect middle with short bystander dialogue, "
                    "clear visual mechanism reveal, sharp physical payoff ending on the last word with NO 'You see' cliché and NO CTA!). "
                    "Strictly respect any corrections in `fact_check_notes` (NO false claims!). Return exact same JSON schema.\n"
                    f"{lang_block}"
                )
                exp_json, _ = router.complete_json(exp_sys, f"VERIFIED FACTS:\n{context}\n\nEXPAND TO 7-8 BEATS:\n{json.dumps(payload, ensure_ascii=False)}")
                if isinstance(exp_json, dict) and len(exp_json.get("beats") or []) >= 6:
                    payload = exp_json
            except Exception:
                pass

        # Re-score, tighten length-only rejects once, force-rank valid ones, and fact-check true_story/mystery
        final_cands_raw = list(payload.get("hook_candidates") or []) if isinstance(payload, dict) else []
        if not final_cands_raw and hook_candidates_scored:
            final_cands_raw = hook_candidates_scored
        scored_final, chosen_final = _score_hook_candidates_list(
            final_cands_raw,
            genre=resolved_genre,
            language=language,
            topic=dossier.topic,
            router=router,
            lang_block=lang_block,
            settings=settings,
            allow_llm_refinements=bool(visual_style in ("cartoon", "remotion_kit", "ricks_v11") and aspect_ratio == AspectRatio.SHORTS),
        )
        if chosen_final and visual_style in ("cartoon", "remotion_kit", "ricks_v11") and aspect_ratio == AspectRatio.SHORTS:
            chosen_final = _verify_hook_claims_against_sources(
                router,
                chosen_hook=chosen_final,
                topic=dossier.topic,
                context=context,
                genre=resolved_genre,
                language=language,
                word_limit=hook_word_limit,
                lang_block=lang_block,
                settings=settings,
            )
            for c_item in scored_final:
                if c_item.get("rank") == chosen_final.get("rank") and c_item.get("valid"):
                    c_item["opener"] = chosen_final["opener"]
                    if chosen_final.get("caption"):
                        c_item["caption"] = chosen_final["caption"]
                    if chosen_final.get("rank_reason"):
                        c_item["rank_reason"] = chosen_final["rank_reason"]
        if (
            visual_style in ("cartoon", "remotion_kit", "ricks_v11")
            and aspect_ratio == AspectRatio.SHORTS
            and scored_final
            and not any(c.get("valid") for c in scored_final)
        ):
            rep_cands, rep_best = generate_and_score_hook_candidates(
                router,
                topic=dossier.topic,
                context=context,
                genre=resolved_genre,
                language=language,
                lang_block=lang_block,
                settings=settings,
            )
            if rep_cands and any(c.get("valid") for c in rep_cands):
                scored_final, chosen_final = rep_cands, rep_best

        if scored_final:
            payload["hook_candidates"] = scored_final
        if chosen_final and isinstance(payload.get("beats"), list) and payload["beats"] and isinstance(payload["beats"][0], dict):
            b0_nar = str(payload["beats"][0].get("narration") or "").strip()
            ok_b1, _ = validate_opening_hook(b0_nar, genre=resolved_genre, language=language, topic=dossier.topic, settings=settings)
            if chosen_final.get("valid") or not ok_b1:
                payload["beats"][0]["narration"] = chosen_final["opener"]
                if chosen_final.get("caption"):
                    payload["beats"][0]["caption"] = chosen_final["caption"]
                payload["chosen_opener"] = chosen_final["opener"]
            else:
                payload["chosen_opener"] = b0_nar
            payload["hook_summary"] = str(payload["chosen_opener"])[:140]
            _attach_beat0_visual_element(
                payload["beats"][0],
                visual_element=chosen_final.get("visual_element", ""),
                opener=str(payload["chosen_opener"]),
            )
        elif chosen_final:
            payload["chosen_opener"] = chosen_final["opener"]
            payload["hook_summary"] = chosen_final["opener"][:140]
        payload["topic"] = dossier.topic
        payload["llm_provider_used"] = provider

        valid_facts = {f.fact_id for f in dossier.facts}
        valid_media = [m.asset_id for m in dossier.media_candidates if m.local_path]
        fallback_facts = [dossier.facts[0].fact_id] if dossier.facts else []
        _sanitize_storyboard_payload(
            payload,
            valid_facts=valid_facts,
            valid_media=valid_media,
            visual_style=visual_style,
            is_creative=is_creative,
            fallback_facts=fallback_facts,
        )
        # Logical coherence & 3-second scroll-stop hook gate before visual/TTS synthesis
        is_fake_test_key_logic = bool(settings.gemini_api_key) and len(settings.gemini_api_key) < 25
        if aspect_ratio == AspectRatio.SHORTS:
            logic_rep = evaluate_script_logic(payload, language=language)
            if not is_fake_test_key_logic and not logic_rep["passed"]:
                payload, logic_rep, logic_upgraded = audit_script_logic_with_llm(
                    payload,
                    settings,
                    router=router,
                    language=language,
                    genre=resolved_genre,
                )
            else:
                logic_upgraded = False
            if logic_upgraded:
                payload.setdefault("llm_provider_used", provider)
                _sanitize_storyboard_payload(
                    payload,
                    valid_facts=valid_facts,
                    valid_media=valid_media,
                    visual_style=visual_style,
                    is_creative=is_creative,
                    fallback_facts=fallback_facts,
                )
            else:
                notes_list = list(payload.get("fact_check_notes") or [])
                notes_list.append(f"Logic gate: score={logic_rep['score']}/100, issues={len(logic_rep['continuity_issues']) + len(logic_rep['hook_issues'])}")
                payload["fact_check_notes"] = notes_list
        if visual_style in ("cartoon", "remotion_kit", "ricks_v11"):
            payload, vis_report, upgraded_by_groq = audit_script_with_groq(
                payload,
                settings,
                router=router,
                language=language,
            )
            if upgraded_by_groq:
                _sanitize_storyboard_payload(
                    payload,
                    valid_facts=valid_facts,
                    valid_media=valid_media,
                    visual_style=visual_style,
                    is_creative=is_creative,
                    fallback_facts=fallback_facts,
                )
            notes_list = list(payload.get("fact_check_notes") or [])
            notes_list.append(
                f"Visualizability gate: score={vis_report['score']}/100, diversity={vis_report['diversity_score']}, missing={len(vis_report['missing_beats'])}"
            )
            payload["fact_check_notes"] = notes_list
        from creatoros.asset_library import resolve_and_cache_missing_assets

        resolve_and_cache_missing_assets(payload, settings, router=router, allow_remote=(visual_style != "ricks_v11"))
        lang_low = str(language or "").strip().lower()
        if lang_low in ("hi", "hinglish"):
            ensure_devanagari_hindi_narration(payload, router)
        if lang_low == "hinglish":
            _ensure_roman_hinglish_captions(payload, router)

        _ensure_min_storyboard_beats(payload)
        payload.setdefault("topic", dossier.topic)
        script_out = VideoScript.model_validate(payload)
        return apply_style_profile_to_script(script_out, active_profile)
    except Exception:
        has_cloud_key = bool(settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key)
        if allow_template_fallback and not has_cloud_key:
            fb_script = build_grounded_template_script(dossier, aspect_ratio=aspect_ratio, language=language)
            return apply_style_profile_to_script(fb_script, active_profile, apply_visual_defaults=True)
        raise
    finally:
        router.close()


_FALLBACK_TOPICS_BY_MODE = {
    "whatif": [
        "Why a failing store owner hired fake shoppers to push empty carts until customers fought over them",
        "What happens when you drill 12 kilometers straight down into Earth's blistering crust",
        "Why pouring a barrel of cheap storm oil calms a deadly ocean tempest around a sinking ship",
        "What happens when one apartment owner builds a 10-foot thin Spite House purely to block his neighbor's sun",
    ],
    "alt_world": [
        "Why every window on a passenger airplane has one tiny hole that stops it from blowing out mid-air",
        "Why one small town legally banned round parking meters until shoppers noticed every street had an empty space",
    ],
    "comedy_skit": [
        "Why a clever tailor left one wrong button on every jacket until fashion kings lined up to pay triple",
        "A strict boss installs a decibel meter in the meeting room until his own whisper triggers the alarm",
        "Two rival street vendors sabotaged each other's prices until an old man bought both stalls for pennies",
        "Why a baker deliberately burned the top of three cakes in front of an arrogant food critic",
    ],
    "horror": [
        "Every night at 3:14 AM a small town stationmaster stops every train clock—until a passenger refuses to freeze",
        "Why a night watchman noticed the street mannequins moved 3 inches closer every hour the rain stopped",
        "Why residents of one 1518 town literally danced in the square until people began collapsing",
    ],
    "mystery": [
        "Why a 1937 grocery clerk told strangers to steal items from his counter—making him a millionaire",
        "Why skyscraper builders leave steel train rails unbolted every 30 feet in summer heat",
        "Why an uneducated 18th-century merchant shipped 42,000 winter bed-warmers to a blazing tropical island and got rich",
        "Why a famous museum left one shattered ceramic shard inside a locked gold vault",
    ],
    "movie_series": [
        "Snowpiercer tail section starvation vs the luxury dining car front of the train",
        "Why the Severance office floor employees never know what happens after the elevator doors close",
        "How an unstoppable spear craftsman outsmarted two rival kings at once",
    ],
    "twist_story": [
        "Why a bank teller slipped a stray cat leash inside a robber's bag instead of locking the vault",
        "Why a grumpy street sweeper kept sweeping one wet corner at midnight until the gold truck overturned",
        "Why a blind watchmaker built one missing gear inside every king's clock",
    ],
    "true_story": [
        "Sylvan Goldman 1937 shopping cart trick",
        "Kola Superdeep Borehole Earth crust mystery",
        "Timothy Dexter 42000 bed warmers",
        "Boston Great Molasses Flood 1919",
        "1518 Dancing Plague",
    ],
}

_FALLBACK_MIXED_STORY_TOPICS = (
    _FALLBACK_TOPICS_BY_MODE["mystery"]
    + _FALLBACK_TOPICS_BY_MODE["whatif"]
    + _FALLBACK_TOPICS_BY_MODE["comedy_skit"]
    + _FALLBACK_TOPICS_BY_MODE["twist_story"]
)


_FALLBACK_TOPICS_BY_MODE_HI = {
    "whatif": [
        "क्यों एक दुकानदार ने खाली ट्रॉलियाँ धकेलने के लिए अजनबियों को पैसे दिए और रातोंरात करोड़पति बन गया",
        "ज़मीन के 12 किलोमीटर नीचे ड्रिल करने पर वैज्ञानिकों ने मशीनें क्यों बंद कर दीं",
        "आसमान में उड़ते प्लेन की खिड़की में एक छोटा सा छेद क्यों होता है जो आपकी जान बचाता है",
    ],
    "alt_world": [
        "जब पूरे शहर ने बिना घड़ी वाले पार्किंग मीटर का मज़ाक उड़ाया—फिर एक आदमी ने खेल पलट दिया",
        "एक पागल व्यापारी ने गर्मी वाले द्वीप पर 42,000 रज़ाइयाँ बेचकर करोड़ों कैसे छापे",
    ],
    "comedy_skit": [
        "सख्त बॉस ने मीटिंग रूम में झूठ पकड़ने वाला सेंसर लगाया—पर पहला अलार्म उन्हीं की जेब से बजा",
        "दो दुश्मन दुकानदारों की लड़ाई में एक बुज़ुर्ग ग्राहक ने दोनों की पूरी दुकान 10 रुपये में कैसे जीती",
        "एक हलवाई ने घमंडी फूड क्रिटिक के सामने जानबूझकर जले समोसे परोस कर सबको चौंका दिया",
    ],
    "horror": [
        "1518 में एक छोटे शहर के लोग बिना रुके चौराहे पर नाचते-नाचते क्यों गिरने लगे",
        "स्टेशन मास्टर की जेब घड़ी को छोड़कर पूरे शहर की हर घड़ी 11:47 पर क्यों रुक गई",
    ],
    "mystery": [
        "क्यों समंदर के तूफ़ान में एक रसोइए ने डूबते जहाज़ के चारों तरफ सस्ता तेल डालकर लहरें रोक दीं",
        "क्यों 1919 में एक शहर की सड़क पर गुड़ की 25 फीट ऊंची लहर ने घरों को चकनाचूर कर दिया",
    ],
}

_FALLBACK_MIXED_HI = (
    _FALLBACK_TOPICS_BY_MODE_HI["comedy_skit"][:2]
    + _FALLBACK_TOPICS_BY_MODE_HI["horror"][:2]
    + _FALLBACK_TOPICS_BY_MODE_HI["whatif"][:1]
)


def suggest_original_topics(
    settings: Settings,
    *,
    niche: str = "viral plot-twist stories, relatable comedy skits, gripping mysteries, and wild What-If scenarios",
    exclude_topics: set[str] | None = None,
    count: int = 5,
    story_mode: str = "auto",
    language: str = "en",
) -> list[str]:
    """Generate fresh, scroll-stopping YouTube Shorts story premises across genres avoiding past runs."""
    blocked = {t.strip().lower() for t in (exclude_topics or set()) if t.strip()}
    router = LLMRouter(settings)
    lang_note = (
        "Write the premise titles STRICTLY in natural everyday Devanagari Hindi script (हिंदी, e.g. 'बॉस ने मीटिंग रूम में सच बोलने वाली AI मशीन लगा दी')."
        if language == "hi"
        else (
            "Write crisp, scroll-stopping viral ROMAN HINGLISH story premises (Hindi + casual English in Latin letters ONLY, e.g. 'Is shehar mein roz aasman se asli note baraste hain' — NEVER pure English and NEVER Devanagari!)."
            if language == "hinglish"
            else "Write crisp, scroll-stopping viral ENGLISH story premises (Latin script ONLY — NEVER Devanagari Hindi titles!)."
        )
    )
    try:
        if story_mode == "true_story":
            sys_msg = (
                "You are a viral YouTube Shorts showrunner who finds weird, funny true stories in history and science "
                "with real English Wikipedia articles."
            )
            usr_msg = (
                f"NICHE: {niche}\n"
                f"AVOID PAST TOPICS: {sorted(blocked)[:40]}\n"
                f"Return strict JSON with {count} concise Wikipedia article titles:\n"
                '{"topics": ["Emu War", "1904 Summer Olympics marathon"]}'
            )
        else:
            mode_desc = {
                "whatif": "imaginative 'What If...' thought experiments",
                "alt_world": (
                    "vivid 'In This Town...' alternate-reality story premises—EVERY topic MUST start with 'In this town, people...' (English), 'Is shehar mein log...' (Hinglish), or 'इस शहर में लोग...' (Hindi), "
                    "inventing COMPLETELY ORIGINAL bizarre town rules every time "
                    "(micro/giant human sizes, absurd superpowers, weird weather/rainfall, weird gravity/time laws, bizarre social rules, etc.—NEVER repeat the same concept!)"
                ),
                "twist_story": "shocking plot-twist micro-stories (not 'What If')",
                "comedy_skit": "hilarious relatable comedy/banter skits (workplace, friend, coding mishap, awkward misunderstandings)",
                "horror": "chilling short horror stories (late-night dread, cursed objects, creepy twists)",
                "mystery": "unsettling 30-second suspense mysteries with a clever reveal",
                "movie_series": "gripping story breakdowns or hidden twists of famous movies/series (e.g. Snowpiercer, Severance, Parasite, Dark, Inception, Squid Game)",
            }.get(
                story_mode,
                "a fresh DIVERSE MIX across 'In This World' Alternate Realities (tiny humans, superpowers, weird laws), Funny Comedy Skits, Horror Stories, Movie/Series Breakdowns, Plot Twists, Mysteries, and 'What If' scenarios (never repeat similar themes!)",
            )
            sys_msg = (
                f"You are an elite YouTube Shorts / Reels viral strategist (RicksClips x Sambucha level). Invent scroll-stopping, 100% LOGICAL story premises: {mode_desc}.\n"
                "PROVEN STOP-SCROLL ARCHETYPES (65% swipe away in 3s unless frame 1 creates an immediate curiosity gap!):\n"
                "1. EVERYDAY PARADOX: Why common things work counter-intuitively (airplane window pinholes, supermarket cart bait, decoy popcorn pricing).\n"
                "2. WEIRD TRUE HISTORY / ENGINEERING: Real documented mysteries with bizarre physics (1518 dancing plague, 1919 molasses tsunami, Spite Houses).\n"
                "3. PSYCHOLOGY MIRROR TEST: Relatable brain glitches everyone experiences (why walking into a room erases memory, why time flies while gaming vs crawls waiting).\n"
                "4. CAUSE-AND-EFFECT 'WHAT IF': Grounded step-by-step physical chain reactions (World stops for 10s, Earth halts spin for 1s, 3-second city grid blackout).\n"
                "5. HIDDEN ENGINEERING / SURVIVAL PHYSICS: Real physical mysteries & surprising engineering facts (why airplane windows have a pin-sized hole, why ripping a car door underwater fails until water fills, why rip currents pull you sideways instead of back to shore).\n"
                "CRITICAL RULES FOR TOPICS (ZERO RANDOM NONSENSE!):\n"
                "- Every premise MUST be 100% logically sound with a clear cause-and-effect twist — viewers must think 'Wait WHY?! I need to know!'\n"
                "- Strictly BAN surreal nonsense slop (NO sentient appliances, NO magic mints, NO random gibberish, NO vague boring statements).\n"
                "- Keep every premise crisp (8 to 16 concrete words) with strong visualizable nouns/locations.\n"
                f"{lang_note}"
            )
            usr_msg = (
                f"STYLE/NICHE: {niche}\n"
                f"OUTPUT TITLE LANGUAGE: {'Devanagari Hindi (हिंदी)' if language == 'hi' else ('Roman Hinglish (Hindi + English in Latin letters ONLY)' if language == 'hinglish' else 'Standard English ONLY (pure crisp English words, zero Hindi/Devanagari)')}\n"
                f"AVOID PAST TOPICS: {sorted(blocked)[:40]}\n"
                f"Return strict JSON with {count} distinct gripping story premises:\n"
                '{"topics": ["..."]}'
            )
        data, _ = router.complete_json(sys_msg, usr_msg)
        picks = [str(t).strip() for t in data.get("topics", []) if str(t).strip()]
        fresh = [t for t in picks if t.lower() not in blocked and is_coherent_topic_premise(t, story_mode=story_mode)[0]]
        if fresh:
            return fresh[:count]
    except Exception:
        if settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key:
            try:
                data2, _ = router.complete_json(sys_msg, usr_msg)
                picks2 = [
                    str(t).strip()
                    for t in data2.get("topics", [])
                    if str(t).strip() and str(t).strip().lower() not in blocked and is_coherent_topic_premise(str(t), story_mode=story_mode)[0]
                ]
                if picks2:
                    return picks2[:count]
            except Exception:
                pass
    finally:
        router.close()

    import random

    lang_l = (language or "en").strip().lower()
    if lang_l == "hi":
        pool = list(_FALLBACK_TOPICS_BY_MODE_HI.get(story_mode, _FALLBACK_MIXED_HI))
    else:
        pool = list(_FALLBACK_TOPICS_BY_MODE.get(story_mode, _FALLBACK_MIXED_STORY_TOPICS))
    unseen = [t for t in pool if t.lower() not in blocked]
    candidates = unseen or pool
    random.shuffle(candidates)
    return candidates[:count]


def rewrite_existing_script(
    existing_script: VideoScript,
    user_instruction: str,
    settings: Settings,
    *,
    language: str = "en",
) -> VideoScript:
    """Apply a user prompt/instruction to edit scenes, visuals, or dialogue of an existing VideoScript."""
    router = LLMRouter(settings)
    lang_block = _language_directive(language)
    sys_msg = (
        "You are the Lead Story & Visual Director for an animated YouTube Shorts studio. "
        "The user is giving you a direct edit instruction to modify an existing storyboard JSON. "
        "Apply ONLY the changes the user requested cleanly across narration, `speak_mode` ('narrator' vs 'dialogue'), "
        "`setting`, `arch_theme`, `split_view`, `weather`, `camera`, `mood`, `action`, `cues` (word-anchored trigger phrases!), `cast`, and `custom_props`, "
        "while preserving untouched beats smoothly and keeping the exact valid JSON schema.\n"
        f"{lang_block}"
    )
    usr_msg = (
        f"USER EDIT INSTRUCTION:\n{user_instruction}\n\n"
        f"CURRENT STORYBOARD JSON:\n{existing_script.model_dump_json(indent=2)}\n\n"
        "Return the complete updated VideoScript JSON matching the exact schema."
    )
    try:
        updated_json, provider = router.complete_json(sys_msg, usr_msg)
        updated_json["topic"] = existing_script.topic
        updated_json["llm_provider_used"] = provider
        _sanitize_storyboard_payload(
            updated_json,
            valid_facts=set(),
            valid_media=[],
            visual_style="cartoon",
            is_creative=True,
        )
        return VideoScript.model_validate(updated_json)
    finally:
        router.close()
