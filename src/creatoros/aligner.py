"""Word-level forced alignment via faster-whisper and kinetic ASS subtitle generator."""

from __future__ import annotations

from difflib import SequenceMatcher
import logging
import re
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    ResolvedCue,
    SFXType,
    StoryboardBeat,
    WordTimestamp,
)

logger = logging.getLogger(__name__)
_MODEL_LOCK = threading.Lock()
_WHISPER_CACHE: dict[str, tuple[object, bool]] = {}


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        secs += 1
        cs -= 100
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


_VALID_HI_TOKEN_RE = re.compile(r"[\u0900-\u097FA-Za-z0-9]")
_STRIP_PUNCT_RE = re.compile(r"[^\w\u0900-\u097F]+")


def _norm_align_token(token: str) -> str:
    return _STRIP_PUNCT_RE.sub("", token).lower()


_DEV_CONSONANTS: dict[str, str] = {
    "क": "k", "क़": "q", "ख": "kh", "ख़": "kh", "ग": "g", "ग़": "gh", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "ज़": "z", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ड़": "r", "ढ": "dh", "ढ़": "rh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "ऩ": "n",
    "प": "p", "फ": "ph", "फ़": "f", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}
_DEV_VOWELS: dict[str, str] = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e",
}
_DEV_MATRAS: dict[str, str] = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e", "्": "",
}
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEV_WORDS_OVERRIDES: dict[str, str] = {
    "हैं": "hain", "है": "hai", "में": "mein", "नहीं": "nahi", "क्यों": "kyun", "कैसे": "kaise",
    "क्या": "kya", "यहाँ": "yahaan", "वहाँ": "wahaan", "जहाँ": "jahaan", "तब": "tab", "अरे": "arey",
    "सिर्फ": "sirf", "सिर्फ़": "sirf", "लेकिन": "lekin", "बल्कि": "balki", "इतना": "itna", "ज़्यादा": "zyada",
    "पानी": "paani", "गहराई": "gehraai", "वज़न": "wazan", "खतरा": "khatra", "असली": "asli", "सिग्नल": "signal",
    "चमक": "chamak", "अजीब": "ajeeb", "नीचे": "neeche", "ऊपर": "oopar", "तक": "tak", "जा": "jaa",
    "सकते": "sakte", "चुकी": "chuki", "टूट": "toot", "गई": "gayi", "गया": "gaya", "देखी": "dekhi",
    "पिचक": "pichak", "भाप": "bhaap", "ज़िंदा": "zinda", "हज़ार": "hazaar", "हज़ारों": "hazaaron",
    "पहुँच": "pahunch", "होता": "hota", "होती": "hoti", "भरा": "bhara",
    "की": "ki", "का": "ka", "के": "ke", "को": "ko", "से": "se", "पर": "par", "तो": "toh", "और": "aur",
    "सबमरीन": "submarine", "सबमरिन": "submarine", "चुनौती": "chunauti", "दबाव": "dabaav", "सुरक्षित": "surakshit",
    "टाइटेनियम": "titanium", "टाइटनियम": "titanium", "टाइटैनिक": "Titanic", "एटीएम": "ATM",
    "पैनल": "panel", "मिलीसेकंड": "millisecond", "मिली-सेकंड": "millisecond", "सेकंड": "second", "सेकंड्स": "seconds",
    "समुद्र": "samudra", "सतह": "satah", "खोज": "khoj", "मीटर": "meter", "प्रेशर": "pressure",
    "इम्प्लोज़न": "implosion", "बनावट": "banawat", "शक्ति": "shakti", "कल्पना": "kalpana",
    "गहराई": "gehraai", "गलती": "galti", "अंजाम": "anjaam", "हाथियों": "hathiyon", "वजन": "wazan",
    "क्रैक": "crack", "तुरंत": "turant", "कुचल": "kuchal", "खत्म": "khatam", "गायब": "gayab", "मलबा": "malba",
    "फीट": "feet", "कितना": "kitna", "कुचलता": "kuchalta", "कमजोर": "kamzor", "कमज़ोर": "kamzor",
    "मलबे": "malbe", "चीरता": "cheerta", "चीरथा": "cheerta", "बाहर": "baahar", "बाहر": "baahar", "पड़ता": "padta", "पड़ती": "padti",
    "हैकर्स": "hackers", "ऑफ़लाइन": "offline", "ऑफलाइन": "offline", "जेनरेटर्स": "generators", "हर्ट्ज़": "Hertz",
    "फ़्रीक्वेंसी": "frequency", "फ्रीक्वेंसी": "frequency", "ब्लैकआउट": "blackout", "ग्रिड": "grid", "साइबरअटैक": "cyberattack",
    "यूक्रेन": "Ukraine", "फ़ाइनेंशियल": "financial", "हॉस्पिटल्स": "hospitals", "वोल्टेज": "voltage",
    "ट्रांसफॉर्मर्स": "transformers", "सर्किट": "circuit", "कैस्केडिंग": "cascading", "फ़ेलियर": "failure",
    "मॉडर्न": "modern", "लाइफ़": "life", "लाइफ़-सपोर्ट": "life-support", "सर्वर्स": "servers", "फ़ेल": "fail", "सिंक": "sync",
    "हार्ट": "heart", "ब्रेन": "brain", "किडनी": "kidney", "किडनीज़": "kidneys", "लिवर": "liver", "लंग्स": "lungs",
    "स्टमक": "stomach", "ग्लाइकोजन": "glycogen", "ग्लूकोज़": "glucose", "कीटोन्स": "ketones", "ऑटोफैजी": "autophagy",
    "इलेक्ट्रोलाइट्स": "electrolytes", "सोडियम": "sodium", "पोटैशियम": "potassium", "मसल्स": "muscles",
    "सेल्स": "cells", "ऑर्गन्स": "organs", "ब्लड": "blood", "ऑक्सीजन": "oxygen", "कैलोरीज़": "calories",
    "डीहाइड्रेशन": "dehydration", "अनस्टेबल": "unstable", "रिसाइकल": "recycle", "रिज़र्व": "reserve",
    "फ़ोकस": "focus", "फोकस": "focus", "फ़िल्टर": "filter", "स्टोर": "store", "स्टोर्ड": "stored",
    "बॉडी": "body", "हेल्दी": "healthy", "नर्व्स": "nerves", "न्यूरॉन": "neuron", "न्यूरॉन्स": "neurons",
    "डिज़ीनेस": "dizziness", "हार्टबीट": "heartbeat", "पंप": "pump", "फ्लश": "flush", "फैट": "fat",
}

_ARABIC_CLEANUP_MAP = str.maketrans({"ر": "र"})


def _devanagari_word_to_roman(word: str) -> str:
    """Transliterate one Devanagari word to crisp readable Roman Hinglish, preserving punctuation/English."""
    if not word or not re.search(r"[\u0900-\u097f]", word):
        return word
    word = word.translate(_ARABIC_CLEANUP_MAP)
    m = re.match(r"^([^\w\u0900-\u097f]*)(.*?)([^\w\u0900-\u097f]*)$", word)
    if not m:
        return word
    pre, core, post = m.group(1), m.group(2).translate(_DEV_DIGITS), m.group(3)
    if core in _DEV_WORDS_OVERRIDES:
        return f"{pre}{_DEV_WORDS_OVERRIDES[core]}{post}"
    if not re.search(r"[\u0900-\u097f]", core):
        return f"{pre}{core}{post}"

    out: list[str] = []
    n = len(core)
    i = 0
    while i < n:
        ch = core[i]
        # Combine base + nukta if present
        if i + 1 < n and core[i + 1] == "\u093c" and (ch + "\u093c") in _DEV_CONSONANTS:
            ch = ch + "\u093c"
            i += 1
        if ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
        elif ch in _DEV_CONSONANTS:
            out.append(_DEV_CONSONANTS[ch])
            nxt = core[i + 1] if i + 1 < n else ""
            if nxt in _DEV_MATRAS:
                out.append(_DEV_MATRAS[nxt])
                i += 1
            elif i + 1 < n and core[i + 1] not in ("ं", "ँ", "ः"):
                out.append("a")
        elif ch in ("ं", "ँ"):
            out.append("n")
        elif ch == "ः":
            out.append("h")
        elif ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
        elif ch != "\u093c":
            out.append(ch)
        i += 1
    roman = "".join(out).replace("।", "")
    return f"{pre}{roman}{post}"


def _is_usable_hindi_whisper(
    wh_words: list[WordTimestamp],
    expected_total: int,
    total_dur: float,
) -> bool:
    """Return True when Whisper Hindi/Hinglish word timings match script length and timing without hallucination."""
    if not wh_words:
        return False
    if len(wh_words) < max(2, int(expected_total * 0.60)):
        return False
    if len(wh_words) > int(expected_total * 1.65) + 4:
        return False
    if wh_words[0].start >= 2.0 or wh_words[-1].end <= total_dur * 0.60:
        return False
    if max((w.end - w.start) for w in wh_words) > 2.5:
        return False
    valid_script_tokens = sum(1 for w in wh_words if _VALID_HI_TOKEN_RE.search(w.word))
    if valid_script_tokens < max(2, int(len(wh_words) * 0.50)):
        return False
    return True


def _distribute_tokens_over_voiced(
    tokens: list[str],
    wh_slice: list[WordTimestamp],
    span_start: float,
    span_end: float,
) -> list[WordTimestamp]:
    """Map clean script tokens onto real Whisper voiced spans (skipping silent pauses)."""
    if not tokens:
        return []
    if len(tokens) == len(wh_slice) and wh_slice:
        return [
            WordTimestamp(word=tok, start=round(w.start, 3), end=round(w.end, 3))
            for tok, w in zip(tokens, wh_slice)
        ]

    voiced: list[tuple[float, float]] = []
    for w in wh_slice:
        ws = max(0.0, float(w.start))
        we = max(ws + 0.02, float(w.end))
        if voiced and ws <= voiced[-1][1]:
            voiced[-1] = (voiced[-1][0], max(voiced[-1][1], we))
        else:
            voiced.append((ws, we))

    if not voiced:
        safe_end = max(span_start + 0.04 * len(tokens), span_end)
        # Keep missing-word fill tight instead of stretching across a dramatic pause
        if safe_end - span_start > 0.35 * len(tokens):
            safe_end = span_start + 0.28 * len(tokens)
        return _proportional_word_timestamps(" ".join(tokens), span_start, safe_end)

    total_voiced = sum(e - s for s, e in voiced)
    weights = [max(1, len(_norm_align_token(t)) or len(t)) for t in tokens]
    total_w = float(sum(weights))

    def _voiced_pos_to_time(v_off: float) -> float:
        rem = max(0.0, min(total_voiced, v_off))
        for vs, ve in voiced:
            seg_d = ve - vs
            if rem <= seg_d + 1e-9:
                return vs + rem
            rem -= seg_d
        return voiced[-1][1]

    out: list[WordTimestamp] = []
    cum_w = 0.0
    for tok, w_val in zip(tokens, weights):
        t0 = _voiced_pos_to_time(total_voiced * (cum_w / total_w))
        cum_w += w_val
        t1 = _voiced_pos_to_time(total_voiced * (cum_w / total_w))
        if t1 <= t0:
            t1 = t0 + 0.02
        out.append(WordTimestamp(word=tok, start=round(t0, 3), end=round(t1, 3)))
    return out


def _map_script_words_to_whisper_timings(
    full_text: str,
    wh_words: list[WordTimestamp],
    total_dur: float,
) -> list[WordTimestamp]:
    """Map clean script words onto real Whisper word timings using anchors and voiced intervals."""
    script_tokens = [w.strip() for w in full_text.replace("—", " ").replace("–", " ").split() if w.strip()]
    if not script_tokens:
        return []
    if not wh_words:
        return _proportional_word_timestamps(full_text, 0.0, max(0.3, total_dur - 0.15))

    s_norms = [_norm_align_token(t) for t in script_tokens]
    w_norms = [_norm_align_token(w.word) for w in wh_words]

    def _align_block(i0: int, i1: int, j0: int, j1: int) -> list[WordTimestamp]:
        if i0 >= i1:
            return []
        if i1 - i0 == j1 - j0 and (j1 - j0) > 0:
            return [
                WordTimestamp(word=script_tokens[i], start=round(wh_words[j].start, 3), end=round(wh_words[j].end, 3))
                for i, j in zip(range(i0, i1), range(j0, j1))
            ]
        # Inside small uneven replace spans, find best phonetic/character anchor >= 0.58 similarity
        if (i1 - i0) >= 2 and (j1 - j0) >= 2 and (i1 - i0) <= 24 and (j1 - j0) <= 24:
            best_score = 0.0
            best_pair: tuple[int, int] | None = None
            for ii in range(i0, i1):
                sa = s_norms[ii]
                if not sa:
                    continue
                for jj in range(j0, j1):
                    wb = w_norms[jj]
                    if not wb:
                        continue
                    score = SequenceMatcher(None, sa, wb).ratio()
                    if score > best_score:
                        best_score = score
                        best_pair = (ii, jj)
            if best_pair is not None and best_score >= 0.58:
                ai, aj = best_pair
                # Do not steal a merged Whisper token if it leaves neighbor script words with 0 Whisper words
                left_ok = (ai == i0) or (aj > j0)
                right_ok = (ai == i1 - 1) or (aj < j1 - 1)
                if left_ok and right_ok:
                    return (
                        _align_block(i0, ai, j0, aj)
                        + [WordTimestamp(word=script_tokens[ai], start=round(wh_words[aj].start, 3), end=round(wh_words[aj].end, 3))]
                        + _align_block(ai + 1, i1, aj + 1, j1)
                    )

        span_s = wh_words[j0 - 1].end if j0 > 0 else 0.0
        span_e = wh_words[j1].start if j1 < len(wh_words) else total_dur
        return _distribute_tokens_over_voiced(script_tokens[i0:i1], wh_words[j0:j1], span_s, span_e)

    out: list[WordTimestamp] = []
    sm = SequenceMatcher(None, s_norms, w_norms, autojunk=False)
    for tag, i0, i1, j0, j1 in sm.get_opcodes():
        if tag == "equal":
            for i, j in zip(range(i0, i1), range(j0, j1)):
                out.append(WordTimestamp(word=script_tokens[i], start=round(wh_words[j].start, 3), end=round(wh_words[j].end, 3)))
        elif tag in ("replace", "delete"):
            out.extend(_align_block(i0, i1, j0, j1))
        # "insert": extra Whisper token has no corresponding script word -> skip cleanly

    # Guarantee non-decreasing monotonic timestamps
    prev_end = 0.0
    for idx, w in enumerate(out):
        s = max(prev_end, min(total_dur, w.start))
        e = max(s + 0.02, min(total_dur + 0.02, w.end))
        out[idx] = WordTimestamp(word=w.word, start=round(s, 3), end=round(e, 3))
        prev_end = out[idx].start
    return out


def _proportional_word_timestamps(
    text: str, start_sec: float, end_sec: float
) -> list[WordTimestamp]:
    normalized = text.replace("—", " — ").replace("–", " – ")
    words = [w.strip() for w in normalized.split() if w.strip()]
    if not words:
        return []
    total_chars = sum(max(1, len(w)) for w in words)
    dur = max(0.2, end_sec - start_sec)
    cursor = start_sec
    out: list[WordTimestamp] = []
    for w in words:
        share = dur * (max(1, len(w)) / total_chars)
        w_end = min(end_sec, cursor + share)
        out.append(WordTimestamp(word=w, start=round(cursor, 3), end=round(w_end, 3)))
        cursor = w_end
    return out


def _norm_tok(word: str) -> str:
    return re.sub(r"[^a-z0-9\u0900-\u097f]+", "", word.lower()).strip()


def resolve_beat_cues(
    beat: StoryboardBeat,
    beat_words: list[WordTimestamp],
    beat_start: float,
    beat_dur: float,
    *,
    insert_camera_cues: bool = False,
    prev_end_cam: str | None = None,
) -> list[ResolvedCue]:
    """Map word-anchored `ActionCue` triggers onto real `t_offset_sec` audio timings."""
    cues = list(getattr(beat, "cues", None) or [])
    norm_words = [_norm_tok(w.word) for w in beat_words]
    narr_tokens = [_norm_tok(w) for w in beat.narration.split() if _norm_tok(w)]
    resolved: list[ResolvedCue] = []
    max_off = max(0.05, beat_dur - 0.12)

    for idx, cue in enumerate(cues):
        phrase_tokens = [_norm_tok(t) for t in cue.trigger_phrase.split() if _norm_tok(t)]
        t_off: float | None = None

        # 1. Exact sliding match on Whisper audio word timestamps
        if phrase_tokens and norm_words:
            plen = len(phrase_tokens)
            for wi in range(0, len(norm_words) - plen + 1):
                if norm_words[wi : wi + plen] == phrase_tokens:
                    t_off = max(0.0, beat_words[wi].start - beat_start)
                    break
            # Fallback to single rarest token in phrase
            if t_off is None:
                best_tok = max(phrase_tokens, key=len)
                for wi, nw in enumerate(norm_words):
                    if nw == best_tok or (len(best_tok) >= 4 and best_tok in nw):
                        t_off = max(0.0, beat_words[wi].start - beat_start)
                        break

        # 2. Text-position interpolation fallback if audio token differs slightly
        if t_off is None and phrase_tokens and narr_tokens:
            plen = len(phrase_tokens)
            for ti in range(0, max(1, len(narr_tokens) - plen + 1)):
                if narr_tokens[ti : ti + plen] == phrase_tokens or (phrase_tokens[0] in narr_tokens[ti]):
                    t_off = (ti / max(1, len(narr_tokens))) * beat_dur
                    break

        # 3. Clean sequential fraction fallback
        if t_off is None:
            t_off = (idx / max(1, len(cues))) * max_off

        resolved.append(
            ResolvedCue(
                t_offset_sec=round(min(max_off, max(0.0, float(t_off))), 3),
                actor=max(-1, min(5, int(cue.actor))),
                action=cue.action,
                mood=cue.mood,
                camera=cue.camera,
                prop=cue.prop,
                prop_fx=cue.prop_fx,
                sfx=cue.sfx,
                speak_mode=cue.speak_mode,
            )
        )

    resolved.sort(key=lambda c: c.t_offset_sec)

    # Deduplicate adjacent identical camera cues across beat boundaries so shots actually cut
    cam_cycle = ["close_up", "over_shoulder", "reaction_cut", "dramatic_zoom", "two_shot"]
    entry_cam = beat.camera or "two_shot"
    if prev_end_cam and prev_end_cam == entry_cam:
        entry_cam = next((c for c in cam_cycle if c != prev_end_cam), "close_up")
        resolved = [c for c in resolved if c.t_offset_sec > 0.05]
        resolved.insert(0, ResolvedCue(t_offset_sec=0.0, actor=0, camera=entry_cam))

    # Phase S5: Tighter pacing cap — guarantee a distinct camera change at least every <= 2.1s (~1.45s step)
    if beat_dur > 1.85 and (not cues or insert_camera_cues):
        existing_cam_cues = sorted([c for c in resolved if c.camera], key=lambda c: c.t_offset_sec)
        cur_cam = entry_cam
        last_t = 0.0
        inserted: list[ResolvedCue] = []
        checkpoints = [c for c in existing_cam_cues if c.t_offset_sec > 0.05] + [None]
        for nxt in checkpoints:
            end_t = nxt.t_offset_sec if nxt is not None else beat_dur
            nxt_cam = nxt.camera if nxt is not None else ""
            while (end_t - last_t) > 1.85:
                target_t = round(last_t + 1.45, 3)
                if (end_t - target_t) < 0.35:
                    target_t = round(last_t + (end_t - last_t) * 0.5, 3)
                    if target_t - last_t < 0.35:
                        break
                if beat_words:
                    best_w = min(beat_words, key=lambda w: abs((w.start - beat_start) - target_t))
                    w_off = best_w.start - beat_start
                    if abs(w_off - target_t) <= 0.30 and w_off > last_t + 0.45 and w_off < end_t - 0.35:
                        target_t = round(w_off, 3)
                # Avoid matching either previous cam OR upcoming checkpoint cam
                avoid_next = nxt_cam if (end_t - target_t) <= 1.85 else ""
                next_cam = next((c for c in cam_cycle if c != cur_cam and c != avoid_next), None) or next((c for c in cam_cycle if c != cur_cam), "close_up")
                cam_cycle = cam_cycle[1:] + cam_cycle[:1]
                cur_cam = next_cam
                inserted.append(
                    ResolvedCue(
                        t_offset_sec=target_t,
                        actor=0,
                        camera=next_cam,
                    )
                )
                last_t = target_t
            if nxt is not None:
                if nxt.camera == cur_cam:
                    nxt.camera = next((alt for alt in cam_cycle if alt != cur_cam), "reaction_cut")
                cur_cam = nxt.camera
                last_t = nxt.t_offset_sec
        if inserted:
            resolved.extend(inserted)
            resolved.sort(key=lambda c: c.t_offset_sec)

        # Single final sequential pass: ensure zero two adjacent camera cues share the exact same camera
        run_cam = entry_cam
        for c in resolved:
            if not c.camera or c.t_offset_sec <= 0.05:
                if c.camera:
                    run_cam = c.camera
                continue
            if c.camera == run_cam:
                c.camera = next((alt for alt in cam_cycle if alt != run_cam), "reaction_cut")
                cam_cycle = cam_cycle[1:] + cam_cycle[:1]
            run_cam = c.camera

    return resolved


def measure_max_held_shot_sec(script: VideoScript | None, aligned_beats: list[AlignedBeat]) -> float:
    """Measure longest contiguous camera hold across consecutive aligned beats + sub-beat cues."""
    if not aligned_beats:
        return 0.0
    beat_map = {b.beat_id: b for b in script.beats} if script else {}
    events: list[tuple[float, str]] = []
    for ab in aligned_beats:
        sb = beat_map.get(ab.beat_id)
        base_cam = sb.camera if sb else "two_shot"
        events.append((ab.start_sec, base_cam))
        for cue in getattr(ab, "cues", None) or []:
            if cue.camera:
                events.append((round(ab.start_sec + cue.t_offset_sec, 3), cue.camera))
    events.sort(key=lambda x: x[0])

    prev_cam: str | None = None
    change_times: list[float] = []
    for t, cam in events:
        if prev_cam is None or cam != prev_cam:
            prev_cam = cam
            change_times.append(t)
    total_end = aligned_beats[-1].end_sec
    boundaries = change_times + [total_end]
    return round(max((boundaries[i + 1] - boundaries[i] for i in range(len(boundaries) - 1)), default=0.0), 2)


def ensure_dynamic_camera_cadence(
    script: VideoScript | None,
    aligned_beats: list[AlignedBeat],
    *,
    max_hold_sec: float = 1.95,
) -> None:
    """Insert or deduplicate mid-beat camera cuts so no shot holds longer than `max_hold_sec`."""
    if not aligned_beats:
        return
    beat_map = {b.beat_id: b for b in script.beats} if script else {}
    cam_cycle = ["close_up", "over_shoulder", "reaction_cut", "dramatic_zoom", "two_shot"]
    prev_cam: str | None = None
    for ab in aligned_beats:
        sb = beat_map.get(ab.beat_id)
        entry_cam = (sb.camera if sb and sb.camera else "two_shot")
        if prev_cam and entry_cam == prev_cam:
            entry_cam = next((c for c in cam_cycle if c != prev_cam), "close_up")
            if sb is not None:
                sb.camera = entry_cam
        cur_cam = entry_cam
        last_t = 0.0
        beat_dur = max(0.2, float(ab.duration_sec))
        raw_cues = sorted(list(getattr(ab, "cues", None) or []), key=lambda c: c.t_offset_sec)
        existing_cam_cues = [c for c in raw_cues if c.camera and c.t_offset_sec > 0.05]
        extra_cues: list[ResolvedCue] = []
        checkpoints = existing_cam_cues + [None]
        for nxt in checkpoints:
            end_t = min(beat_dur, float(nxt.t_offset_sec)) if nxt is not None else beat_dur
            nxt_cam = nxt.camera if nxt is not None else ""
            while (end_t - last_t) > max_hold_sec:
                step_t = round(last_t + 1.45, 3)
                if (end_t - step_t) < 0.35:
                    step_t = round(last_t + (end_t - last_t) * 0.5, 3)
                    if (step_t - last_t) < 0.35:
                        break
                avoid_next = nxt_cam if (end_t - step_t) <= max_hold_sec else ""
                new_cam = next((c for c in cam_cycle if c != cur_cam and c != avoid_next), None) or next(
                    (c for c in cam_cycle if c != cur_cam), "close_up"
                )
                cam_cycle = cam_cycle[1:] + cam_cycle[:1]
                extra_cues.append(ResolvedCue(t_offset_sec=step_t, actor=0, camera=new_cam))
                cur_cam = new_cam
                last_t = step_t
            if nxt is not None:
                if nxt.camera == cur_cam:
                    nxt.camera = next((alt for alt in cam_cycle if alt != cur_cam), "reaction_cut")
                    cam_cycle = cam_cycle[1:] + cam_cycle[:1]
                cur_cam = nxt.camera
                last_t = float(nxt.t_offset_sec)
        if extra_cues:
            raw_cues.extend(extra_cues)
            raw_cues.sort(key=lambda c: c.t_offset_sec)
            ab.cues = raw_cues
        prev_cam = cur_cam


class AudioAligner:
    """Extracts word-level timestamps using faster-whisper with clean proportional fallback."""

    def __init__(self, model_size: str = "small") -> None:
        self.model_size = model_size
        self._model = None

    def _load_model(self):
        if self._model is not None:
            return self._model
        with _MODEL_LOCK:
            cached = _WHISPER_CACHE.get(self.model_size)
            if cached is not None:
                self._model, self._using_cuda = cached
                return self._model

            from faster_whisper import WhisperModel

            try:
                import ctranslate2

                if ctranslate2.get_cuda_device_count() > 0:
                    _w_root = str(Path(r"D:\CreatorOS_Cache\whisper")) if Path("D:/").exists() else None
                    if _w_root:
                        Path(_w_root).mkdir(parents=True, exist_ok=True)
                    candidate = WhisperModel(self.model_size, device="cuda", compute_type="float16", download_root=_w_root)
                    segs, _ = candidate.transcribe(np.zeros(1600, dtype=np.float32), language="en")
                    list(segs)
                    self._model = candidate
                    self._using_cuda = True
                    _WHISPER_CACHE[self.model_size] = (self._model, True)
                    return self._model
            except Exception as exc:
                logger.info("CUDA faster-whisper unavailable (%s); using CPU int8.", exc)

            _w_root = str(Path(r"D:\CreatorOS_Cache\whisper")) if Path("D:/").exists() else None
            if _w_root:
                Path(_w_root).mkdir(parents=True, exist_ok=True)
            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8", download_root=_w_root)
            self._using_cuda = False
            _WHISPER_CACHE[self.model_size] = (self._model, False)
            return self._model

    def unload(self) -> None:
        """Release cached Whisper / CTranslate2 CUDA & CPU memory before downstream GPU stages."""
        import gc

        with _MODEL_LOCK:
            self._model = None
            _WHISPER_CACHE.clear()
        gc.collect()

    @staticmethod
    def _load_audio_16k(audio_path: Path) -> np.ndarray:
        """Load WAV via soundfile and resample to 16kHz mono float32 (avoids PyAV metadata_errors)."""
        data, sr = sf.read(str(audio_path), dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = np.mean(data, axis=1)
        if sr != 16000 and len(data) > 0:
            duration = len(data) / float(sr)
            target_len = max(1, int(round(duration * 16000)))
            x_old = np.linspace(0.0, duration, num=len(data), endpoint=False)
            x_new = np.linspace(0.0, duration, num=target_len, endpoint=False)
            data = np.interp(x_new, x_old, data).astype(np.float32)
        return np.ascontiguousarray(data, dtype=np.float32)

    def _transcribe_16k(
        self,
        audio_16k: np.ndarray,
        *,
        initial_prompt: str | None = None,
        condition_on_previous_text: bool = True,
        language: str = "en",
    ) -> list:
        """Run faster-whisper with one-shot CUDA->CPU fallback."""
        model = self._load_model()
        whisper_lang = "hi" if (language or "en").strip().lower() in ("hi", "hinglish") else "en"
        kwargs = {
            "word_timestamps": True,
            "vad_filter": False,
            "language": whisper_lang,
            "condition_on_previous_text": condition_on_previous_text,
        }
        if initial_prompt and whisper_lang == "en":
            kwargs["initial_prompt"] = initial_prompt
        try:
            raw_segs, _ = model.transcribe(audio_16k, **kwargs)
            return list(raw_segs)
        except Exception as cuda_exc:
            if getattr(self, "_using_cuda", False):
                logger.warning("CUDA Whisper transcribe failed (%s); switching to CPU int8.", cuda_exc)
                from faster_whisper import WhisperModel

                _w_root = str(Path(r"D:\CreatorOS_Cache\whisper")) if Path("D:/").exists() else None
                if _w_root:
                    Path(_w_root).mkdir(parents=True, exist_ok=True)
                self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8", download_root=_w_root)
                self._using_cuda = False
                raw_segs, _ = self._model.transcribe(audio_16k, **kwargs)
                return list(raw_segs)
            raise

    @staticmethod
    def _extract_proper_noun_hint(text: str) -> str | None:
        """Build a short proper-noun glossary hint without feeding full script prose into Whisper."""
        tokens = []
        seen: set[str] = set()
        for raw in text.split():
            clean = raw.strip(".,!?;:\"'()[]")
            if len(clean) >= 3 and clean[0].isupper() and clean not in seen:
                seen.add(clean)
                tokens.append(clean)
            if len(tokens) >= 8:
                break
        return ", ".join(tokens) if tokens else None

    def align_beat_audio(
        self,
        beat: StoryboardBeat,
        audio_path: Path,
        start_offset: float,
        duration_sec: float,
        *,
        use_whisper: bool = True,
    ) -> AlignedBeat:
        """Align narration words for one beat audio file."""
        words: list[WordTimestamp] = []
        if use_whisper and audio_path.exists():
            try:
                audio_16k = self._load_audio_16k(audio_path)
                segments = self._transcribe_16k(
                    audio_16k,
                    initial_prompt=self._extract_proper_noun_hint(beat.narration),
                    condition_on_previous_text=False,
                )
                for seg in segments:
                    for w in seg.words or []:
                        token = w.word.strip()
                        if not token or (float(w.end) - float(w.start)) < 0.015:
                            continue
                        words.append(
                            WordTimestamp(
                                word=token,
                                start=round(start_offset + float(w.start), 3),
                                end=round(start_offset + float(w.end), 3),
                            )
                        )
                expected_words = max(3, len(beat.narration.split()))
                if len(words) > int(expected_words * 1.6) + 2 or len(words) < max(1, int(expected_words * 0.55)):
                    words = []
            except Exception as exc:
                logger.warning("Whisper alignment fallback for %s: %s", beat.beat_id, exc)
                words = []

        if not words:
            words = _proportional_word_timestamps(
                beat.narration, start_offset, start_offset + duration_sec
            )

        return AlignedBeat(
            beat_id=beat.beat_id,
            start_sec=round(start_offset, 3),
            end_sec=round(start_offset + duration_sec, 3),
            duration_sec=round(duration_sec, 3),
            audio_path=str(audio_path),
            sfx=beat.sfx,
            words=words,
        )

    def align_script_beats(
        self,
        beats: list[StoryboardBeat],
        preliminary_beats: list[AlignedBeat],
        *,
        use_whisper: bool = True,
    ) -> list[AlignedBeat]:
        """Align every beat in `preliminary_beats` using Whisper word timestamps."""
        beat_map = {b.beat_id: b for b in beats}
        out: list[AlignedBeat] = []
        for pre in preliminary_beats:
            sb = beat_map[pre.beat_id]
            aligned = self.align_beat_audio(
                sb,
                Path(pre.audio_path),
                pre.start_sec,
                pre.duration_sec,
                use_whisper=use_whisper,
            )
            aligned.visual_path = pre.visual_path
            out.append(aligned)
        return out

    def align_continuous_narration(
        self,
        beats: list[StoryboardBeat],
        narration_wav: Path,
        *,
        use_whisper: bool = True,
        language: str = "en",
    ) -> list[AlignedBeat]:
        """Align a single continuous `narration.wav` onto `beats` with exact word boundaries."""
        info = sf.info(str(narration_wav))
        total_dur = max(0.5, float(info.duration))
        full_text = " ".join(b.narration for b in beats)
        all_words: list[WordTimestamp] = []
        lang_norm = (language or "en").strip().lower()

        if use_whisper and narration_wav.exists():
            try:
                audio_16k = self._load_audio_16k(narration_wav)
                segments = self._transcribe_16k(
                    audio_16k,
                    initial_prompt=self._extract_proper_noun_hint(full_text) if lang_norm == "en" else None,
                    condition_on_previous_text=True,
                    language=lang_norm,
                )
                for seg in segments:
                    for w in seg.words or []:
                        token = w.word.strip()
                        if not token or (float(w.end) - float(w.start)) < 0.015:
                            continue
                        all_words.append(
                            WordTimestamp(
                                word=token,
                                start=round(float(w.start), 3),
                                end=round(float(w.end), 3),
                            )
                        )
            except Exception as exc:
                logger.warning("Continuous Whisper alignment fallback: %s", exc)
                all_words = []

        expected_total = sum(max(1, len(b.narration.split())) for b in beats)
        if lang_norm in ("hi", "hinglish"):
            if _is_usable_hindi_whisper(all_words, expected_total, total_dur):
                # Map clean Hindi/Hinglish script words directly onto real Whisper word timings
                # so breathing/dramatic pauses remain synchronized with audio instead of drifting.
                all_words = _map_script_words_to_whisper_timings(full_text, all_words, total_dur)
            else:
                speech_start = all_words[0].start if (all_words and all_words[0].start < 2.0) else 0.0
                speech_end = (
                    all_words[-1].end
                    if (all_words and all_words[-1].end > total_dur * 0.6)
                    else max(0.3, total_dur - 0.15)
                )
                all_words = _proportional_word_timestamps(full_text, speech_start, min(total_dur, speech_end))
        else:
            too_few = len(all_words) < max(2, int(expected_total * 0.65))
            too_many = len(all_words) > int(expected_total * 1.6) + 4
            has_gap = bool(all_words) and (
                max((w.end - w.start) for w in all_words) > 2.5 or all_words[0].start > 2.0
            )
            if not all_words or too_few or too_many or has_gap:
                all_words = _proportional_word_timestamps(full_text, 0.0, max(0.3, total_dur - 0.15))

        # Partition global word timestamps cleanly across beats by normalized word count
        aligned_beats: list[AlignedBeat] = []
        word_cursor = 0
        time_cursor = 0.0
        total_spoken_words = len(all_words)
        prev_end_cam: str | None = None

        for idx, b in enumerate(beats):
            b_wc = max(1, len(b.narration.split()))
            if idx == len(beats) - 1:
                beat_words = all_words[word_cursor:]
                b_end = total_dur
            else:
                remaining_beats_wc = sum(max(1, len(x.narration.split())) for x in beats[idx:])
                remaining_words = max(0, total_spoken_words - word_cursor)
                take = max(1, int(round(remaining_words * (b_wc / max(1, remaining_beats_wc)))))
                take = min(take, max(1, total_words_left := total_spoken_words - word_cursor))
                beat_words = all_words[word_cursor : word_cursor + take]
                word_cursor += len(beat_words)
                if word_cursor < total_spoken_words and beat_words:
                    next_w = all_words[word_cursor]
                    b_end = round((beat_words[-1].end + next_w.start) / 2.0, 3)
                elif beat_words:
                    b_end = beat_words[-1].end
                else:
                    b_end = min(total_dur, time_cursor + (total_dur / len(beats)))

            b_start = round(time_cursor, 3)
            b_end = round(max(b_start + 0.4, min(total_dur, b_end)), 3)
            b_dur = round(b_end - b_start, 3)
            cap_text = (getattr(b, "caption", "") or "").strip()
            nar_wc = max(1, len((b.narration or "").split()))
            cap_wc = len(cap_text.split())
            cap_is_exact_1to1 = bool(
                cap_text
                and abs(cap_wc - nar_wc) <= 1
                and cap_wc >= max(3, int(nar_wc * 0.85))
                and not (
                    lang_norm in ("hi", "hinglish")
                    and bool(re.search(r"[\u0900-\u097f]", b.narration or ""))
                    and len(re.findall(r"\b(?:the|is|are|was|were|and|this|that|depth|exceeded|threat|pressure)\b", cap_text.lower())) >= max(2, cap_wc // 2)
                )
            )
            if cap_is_exact_1to1:
                cap_tokens = cap_text.split()
                if len(cap_tokens) == len(beat_words) and beat_words:
                    display_words = [
                        WordTimestamp(word=ctok, start=bw.start, end=bw.end)
                        for ctok, bw in zip(cap_tokens, beat_words, strict=True)
                    ]
                else:
                    display_words = _proportional_word_timestamps(cap_text, b_start, b_end)
            else:
                display_words = beat_words
            resolved_cues = resolve_beat_cues(
                b,
                beat_words,
                b_start,
                b_dur,
                insert_camera_cues=True,
                prev_end_cam=prev_end_cam,
            )
            beat_cams = [c.camera for c in resolved_cues if c.camera]
            prev_end_cam = beat_cams[-1] if beat_cams else (b.camera or "two_shot")
            aligned_beats.append(
                AlignedBeat(
                    beat_id=b.beat_id,
                    start_sec=b_start,
                    end_sec=b_end,
                    duration_sec=b_dur,
                    audio_path=str(narration_wav),
                    sfx=b.sfx,
                    words=display_words,
                    cues=resolved_cues,
                )
            )
            time_cursor = b_end

        # Sanity guard: if Whisper Devanagari/number drift collapsed any beat (<42% share) or stretched one (>195% share),
        # re-partition all beats proportionally by spoken word count so pacing stays clean and synced.
        if use_whisper and len(aligned_beats) >= 2 and total_dur >= 2.0:
            total_wc = sum(max(1, len((x.narration or "").split())) for x in beats)
            drifted = False
            for b_obj, ab_obj in zip(beats, aligned_beats, strict=True):
                wc = max(1, len((b_obj.narration or "").split()))
                exp_dur = total_dur * (wc / max(1, total_wc))
                if ab_obj.duration_sec < max(0.75, exp_dur * 0.42) or ab_obj.duration_sec > max(4.5, exp_dur * 1.95):
                    drifted = True
                    break
            if drifted:
                logger.warning(
                    "Continuous alignment duration drift detected (beats=%d, dur=%.2fs); rebalancing proportionally.",
                    len(aligned_beats),
                    total_dur,
                )
                return self.align_continuous_narration(beats, narration_wav, use_whisper=False, language=language)

        return aligned_beats


def _hex_to_ass_color(hex_str: str | None, fallback: str) -> str:
    """Convert CSS #RRGGBB hex string into ASS &H00BBGGRR format."""
    s = (hex_str or "").strip().lstrip("#")
    if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
        rr, gg, bb = s[0:2].upper(), s[2:4].upper(), s[4:6].upper()
        return f"&H00{bb}{gg}{rr}"
    return fallback


def write_kinetic_ass_subtitles(
    aligned_beats: list[AlignedBeat],
    out_path: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    words_per_chunk: int = 2,
    caption_colors: dict[str, str] | None = None,
    language: str = "en",
) -> Path:
    """Generate viral 2-word ASS subtitles with bundled fonts, \\t pop scale, and Shorts safe zones."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_words = [w for b in aligned_beats for w in b.words]
    if (language or "en").strip().lower() == "hinglish":
        all_words = [
            WordTimestamp(word=_devanagari_word_to_roman(w.word), start=w.start, end=w.end)
            for w in raw_words
        ]
    else:
        all_words = raw_words
    has_devanagari = any("\u0900" <= ch <= "\u097f" for w in all_words for ch in w.word)
    font_size = (88 if has_devanagari else 96) if aspect_ratio == AspectRatio.SHORTS else (50 if has_devanagari else 56)
    margin_v = 500 if aspect_ratio == AspectRatio.SHORTS else 95
    font_name = "Noto Sans Devanagari" if has_devanagari else "Montserrat"
    c_map = caption_colors or {}
    prim_ass = _hex_to_ass_color(c_map.get("primary_hex"), "&H00FFFFFF")
    outl_ass = _hex_to_ass_color(c_map.get("outline_hex"), "&H00000000")
    hi_ass = _hex_to_ass_color(c_map.get("highlight_hex"), "&H003CE6FF")
    key_ass = _hex_to_ass_color(c_map.get("key_highlight_hex"), "&H0080DE4A")

    header = f"""[Script Info]
Title: CreatorOS Kinetic Subtitles
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{prim_ass},&H0000D4FF,{outl_ass},&H90000000,-1,0,0,0,100,100,0,0,1,10,4,2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines: list[str] = [header]

    for i in range(0, len(all_words), words_per_chunk):
        chunk = all_words[i : i + words_per_chunk]
        if not chunk:
            continue
        for active_idx, active_word in enumerate(chunk):
            w_start = active_word.start
            w_end = max(w_start + 0.08, active_word.end)
            if active_idx + 1 < len(chunk):
                w_end = max(w_end, chunk[active_idx + 1].start)
            elif i + words_per_chunk < len(all_words):
                next_start = all_words[i + words_per_chunk].start
                if next_start - w_end < 0.15:
                    w_end = next_start

            styled_tokens: list[str] = []
            for j, token_obj in enumerate(chunk):
                clean_tok = token_obj.word.replace("{", "").replace("}", "")
                if j == active_idx:
                    is_key = (
                        any(c.isdigit() for c in clean_tok)
                        or any(p in clean_tok for p in ("!", "?"))
                        or (len(clean_tok) >= 2 and clean_tok.isupper())
                        or len(re.sub(r"[^\w\u0900-\u097f]", "", clean_tok)) >= 7
                    )
                    col_tag = f"\\c{key_ass}&" if is_key else f"\\c{hi_ass}&"
                    styled_tokens.append(
                        r"{\fscx75\fscy75\t(0,80,\fscx118\fscy118)" + col_tag + "}" + clean_tok + r"{\r}"
                    )
                else:
                    styled_tokens.append(clean_tok)
            text = " ".join(styled_tokens)
            lines.append(
                f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Default,,0,0,0,,{text}\n"
            )

    out_path.write_text("".join(lines), encoding="utf-8")
    return out_path


def classify_word_viseme(word: str, progress: float = 0.5) -> int:
    """Map an active spoken word + normalized progress [0..1] into 7 distinct mouth viseme shapes (0..6)."""
    clean = re.sub(r"[^\w\u0900-\u097f]", "", (word or "").lower())
    if not clean:
        return 0
    idx = min(len(clean) - 1, max(0, int(progress * len(clean))))
    ch = clean[idx]
    if ch in ("m", "b", "p", "म", "ब", "भ", "प", "फ"):
        return 6  # pressed lips (MBP)
    if ch in ("f", "v", "w", "व"):
        return 5  # upper teeth on lower lip (FV)
    if ch in ("o", "u", "ो", "ौ", "उ", "ऊ", "ु", "ू"):
        return 3  # rounded OO
    if ch in ("a", "आ", "अ", "ा"):
        return 4  # wide AA
    if ch in ("e", "i", "y", "इ", "ई", "ए", "ऐ", "ि", "ी", "े", "ै"):
        return 2  # wide EE smile
    return 1


def extract_stressed_word_times(words: list[WordTimestamp], min_spacing: float = 0.5) -> list[float]:
    """Identify stressed word timestamps (punctuation, numbers, caps, key terms) spaced >= min_spacing."""
    stressed: list[float] = []
    last_t = -999.0
    for w in words:
        tok = (w.word or "").strip()
        if not tok:
            continue
        is_key = (
            any(p in tok for p in ("!", "?", "—"))
            or any(c.isdigit() for c in tok)
            or (len(tok) >= 2 and tok.isupper())
            or len(re.sub(r"[^\w\u0900-\u097f]", "", tok)) >= 7
        )
        if is_key and (w.start - last_t) >= min_spacing:
            stressed.append(round(w.start, 3))
            last_t = w.start
    return stressed


def build_lip_sync_and_stress_track(
    aligned_beats: list[AlignedBeat],
    rms_frames: list[float],
    *,
    fps: int = 30,
) -> tuple[list[float], list[int], list[float]]:
    """Build fast-attack/slow-release mouth open, 7-shape phoneme visemes, and stress-hit age per frame."""
    n = max(1, len(rms_frames))
    all_words = [w for b in aligned_beats for w in b.words]
    stressed_times = extract_stressed_word_times(all_words, min_spacing=0.5)

    mouth_env: list[float] = []
    visemes: list[int] = []
    stress_ages: list[float] = []
    prev_m = 0.0
    w_idx = 0

    for f in range(n):
        t = f / float(fps)
        raw_m = rms_frames[f]
        # Fast attack (0.72), slower smooth release (0.34)
        alpha = 0.72 if raw_m >= prev_m else 0.34
        prev_m = prev_m + (raw_m - prev_m) * alpha
        mouth_env.append(round(prev_m, 3))

        while w_idx + 1 < len(all_words) and all_words[w_idx].end < t:
            w_idx += 1
        cur_w = all_words[w_idx] if w_idx < len(all_words) else None
        if cur_w and cur_w.start - 0.02 <= t <= cur_w.end + 0.02 and prev_m >= 0.08:
            dur = max(0.05, cur_w.end - cur_w.start)
            prog = max(0.0, min(1.0, (t - cur_w.start) / dur))
            visemes.append(classify_word_viseme(cur_w.word, prog))
        elif prev_m >= 0.68:
            visemes.append(4)
        elif prev_m >= 0.32:
            visemes.append(2)
        elif prev_m >= 0.08:
            visemes.append(1)
        else:
            visemes.append(0)

        s_age = 9.0
        for st in stressed_times:
            if 0.0 <= (t - st) < s_age:
                s_age = t - st
        stress_ages.append(round(s_age, 3))

    return mouth_env, visemes, stress_ages
