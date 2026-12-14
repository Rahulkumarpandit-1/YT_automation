---
name: viral-shorts-storyteller
description: Retention-engineered YouTube Shorts storytelling & visual synchronization rules (Hook-Escalation-Twist-Loop, zero filler, natural Hinglish/Hindi/English dialogue, and strict narration-to-visual grounding).
---

# Viral Shorts Storyteller Skill

## 1. Narrative Retention Blueprint (22-35s Shorts)
1. **Beat 1 (0-3s Hook, <= 12 words):** Drop straight into the physical contradiction, oddity, or stakes. Zero setup filler ("Ek din...", "In 1932...", "Lekin asli kahani tab shuru hui...").
2. **Escalating Beats (No Filler!):** Every middle beat must introduce a concrete visual escalation or consequence (Rule of 3: Attempt 1 -> Worse Consequence -> Peak Crisis). Never pad with empty transition lines.
3. **Payoff + Seamless Loop (Final Beat):** Deliver an ironic twist that flips the setup and ends with a natural 4-7 word hook/question tied to the story.

## 2. Language Purity (Hinglish / Hindi / English)
- **Hinglish Spoken Audio Purity:** Spoken `narration` MUST use natural conversational Hindi in **Devanagari** script (अ-ह) with common everyday loanwords written in Devanagari when spoken smoothly (`ऑफिस`, `ट्रक`, `बॉस`, `कॉफ़ी`), OR crisp English technical words where natural; NEVER generate raw Romanized Hindi (`"kya aap..."`, `"usne kaha..."`) because multilingual TTS mispronounces Roman Hindi with a foreign accent. NEVER splice English transition crutches (`"Turns out,"`, `"So phir"`, `"Actually"`) onto Hindi sentences. Use natural Hindi connectors (`पर`, `तभी`, `अगले ही पल`, `और फिर`).
- **Captions & Titles (Hinglish):** Natural Roman Hinglish (`"Barf mein phanse truck ka tire seedha coffee shop tod gaya!"`).

## 3. Visual-Beat Synchronization & V1.1 3D Director Rules ("Show, Don't Tell")
- **PICTURE_PLAN Contract (Word -> Visual):** Every concrete noun, creature, vehicle, weather element, or physical event in `narration` MUST map directly to visible 3D props + active kinetic motion (`action_verb` / `action_target`), NEVER a character standing still talking.
- **Location Grounding (Supported 3D Biomes):** `biome` / `setting` MUST align with the spoken scene using V1.1 biomes (`town_street`, `highway_road`, `diner_interior`, `scholar_study`, `office_interior`, `workshop_garage`, `snow_mountain`, `market_square`, `police_precinct`) — NEVER leave an indoor diner/study inside an outdoor street, or spawn modern cars/neon office banners in pre-1870 historical scenes.
- **Concrete Visible Objects & Physics Verbs:** Populate `story_objects` with concrete physical nouns (e.g., `semi_truck`, `welding_torch`, `coffee_mug`, `frozen_crowd`, `wristwatch`, `alarm_bell`) and drive physical contact with V1.1 verbs: `hold_tool`, `emit_at_tip`, `launch_and_hit`, `move_along_path`, `point_or_inspect`, `react`, `intercept_and_land`.
- **Crowd & Multi-Character Stories:** Whenever narration mentions groups/crowds/bystanders (`400 people`, `everyone froze`), stage multiple in-frame characters (`x in [-0.88, +0.88]`, wide establishing camera) acting/reacting together instead of a single speaker.
- **Narrator vs. Dialogue:** Use `speak_mode: "narrator"` during third-person narration; switch to `speak_mode: "dialogue"` with `active_speaker` ONLY when characters speak quoted dialogue aloud.
