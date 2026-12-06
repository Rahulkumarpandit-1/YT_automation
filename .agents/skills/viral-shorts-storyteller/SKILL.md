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
- **Hinglish:** Spoken `narration` uses natural conversational Hindi (Devanagari + everyday loanwords like ऑफिस, बॉस, मीटिंग, फ़ोन); NEVER splice English transition crutches (`"Turns out,"`, `"So phir"`, `"Actually"`) onto Hindi sentences. Use natural Hindi connectors (`पर`, `तभी`, `अगले ही पल`, `और फिर`).
- **Captions & Titles (Hinglish):** Natural Roman Hinglish (`"Meeting mein jhoot bolte hi mooh se frog nikla!"`).

## 3. Visual-Beat Synchronization ("Show, Don't Tell")
- **Location Grounding:** `setting` MUST match the physical place spoken in `narration` (e.g., meeting/boss/office -> `office_desk`, kitchen/bedroom/home -> `apartment_room`, cafe/coffee -> `cafe_street`, street -> `city_avenue`).
- **Concrete Visible Objects:** Every key noun in `narration` (e.g., `frog`, `table`, `coffee`, `bomb`, `fire`, `ghost`) MUST be listed in `story_objects` as clean single/two-word nouns so the 3D engine renders and animates the actual object on screen.
- **Narrator vs. Dialogue:** Use `speak_mode: "narrator"` with action stagings (`center_object`, `sky_flyover`, `vehicle_move`, `chase`, `dramatic_reveal`) during narration; use `speak_mode: "dialogue"` with `active_speaker` ONLY when characters speak aloud.
