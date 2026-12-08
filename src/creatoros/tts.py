"""Expressive continuous narration via Gemini TTS with auto genre-adaptive Edge Neural & Kokoro fallbacks."""

from __future__ import annotations

import base64
import logging
import re
import time
from pathlib import Path

import httpx
import numpy as np
import soundfile as sf

from creatoros.config import Settings
from creatoros.models import AlignedBeat, SceneType, StoryboardBeat, VideoScript

logger = logging.getLogger(__name__)

KOKORO_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
)
KOKORO_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
)

_HORROR_HINTS = (
    "horror", "ghost", "haunt", "spooky", "3 am", "3:14 am", "blood", "shadow",
    "coffin", "murder", "cursed", "scream", "creepy", "nightmare", "demon", "stalker",
)
_COMEDY_HINTS = (
    "awkward silence", "comedy", "funny", "meme", "npc", "intern", "money tree",
    "coffee machine", "cringe", "haha", "laugh", "bill", "what if", "vibecod",
)


def normalize_for_tts(text: str, *, language: str = "en") -> str:
    """Clean markdown/symbols so TTS reads numbers and punctuation smoothly in any language."""
    cleaned = re.sub(r"[*_`#]", "", text)
    lang = (language or "en").strip().lower()
    if lang in ("hi", "hinglish"):
        cleaned = cleaned.replace("%", " percent").replace("&", " aur ").replace("।", "। ")
    else:
        cleaned = cleaned.replace("%", " percent").replace("&", " and ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _trim_edges(samples: np.ndarray, sr: int, threshold: float = 0.004, pad_sec: float = 0.06) -> np.ndarray:
    mask = np.abs(samples) > threshold
    if not np.any(mask):
        return samples
    idx = np.where(mask)[0]
    pad = int(pad_sec * sr)
    start = max(0, int(idx[0]) - pad)
    end = min(len(samples), int(idx[-1]) + pad)
    return samples[start:end]


def resolve_story_voice(
    script: VideoScript,
    *,
    story_mode: str = "auto",
    requested_voice: str = "auto",
    language: str = "en",
) -> dict[str, str | float]:
    """Select expressive default (`Puck` / lively storyteller) and auto-adapt voice mood for Horror/Mystery/Cinema."""
    lang = (language or "en").strip().lower()
    req = (requested_voice or "auto").strip()
    mode = (story_mode or "auto").strip().lower()

    blob = f"{script.topic} " + " ".join(b.narration for b in script.beats)
    low = blob.lower()
    dark_hits = sum(1 for kw in _HORROR_HINTS if kw in low)
    comedy_hits = sum(1 for kw in _COMEDY_HINTS if kw in low)
    spooky_beats = sum(1 for b in script.beats if getattr(b, "arch_theme", "") in ("spooky_haunted", "gritty_slum"))
    tense_moods = sum(1 for b in script.beats if getattr(b, "mood", "") in ("worried", "shocked", "scheming"))
    playful_moods = sum(1 for b in script.beats if getattr(b, "mood", "") in ("smug", "embarrassed", "excited"))

    if mode == "horror" or (dark_hits >= 3 and comedy_hits == 0) or (spooky_beats >= 2 and comedy_hits == 0):
        mood_profile = "horror"
    elif mode in ("mystery", "movie_series") or (dark_hits >= 2 and tense_moods > playful_moods and comedy_hits == 0):
        mood_profile = "suspense"
    elif mode in ("true_story",):
        mood_profile = "documentary"
    else:
        mood_profile = "lively_story"

    profiles = {
        "horror": {
            "gemini_voice": "Fenrir",
            "edge_voice": "hi-IN-MadhurNeural" if lang in ("hi", "hinglish") else "en-US-ChristopherNeural",
            "edge_rate": "-4%",
            "edge_pitch": "-12Hz" if lang == "en" else "-14Hz",
            "bass_db": 7.5,
            "kokoro_voice": "am_fenrir",
            "kokoro_speed": 0.98,
            "cue": (
                "Voice direction (HORROR / SUSPENSE): Speak in a hushed, eerie, slow, deep chest-resonance storyteller voice—"
                "drop lower during dread and shadows, pause briefly before scary reveals, NEVER sound cheerful or peppy."
            ),
        },
        "suspense": {
            "gemini_voice": "Charon",
            "edge_voice": "hi-IN-MadhurNeural" if lang in ("hi", "hinglish") else "en-US-SteffanNeural",
            "edge_rate": "+14%",
            "edge_pitch": "-8Hz" if lang in ("hi", "hinglish") else "-2Hz",
            "bass_db": 6.5,
            "kokoro_voice": "bm_fable",
            "kokoro_speed": 1.12,
            "cue": (
                "Voice direction (MYSTERY / CINEMA): Perform with deep cinematic bass, gripping dramatic tension, sharp curiosity on clues, "
                "lower hushed stakes during confrontation, and crisp brisk Shorts pacing."
            ),
        },
        "documentary": {
            "gemini_voice": "Orus",
            "edge_voice": "hi-IN-MadhurNeural" if lang in ("hi", "hinglish") else "en-US-AndrewMultilingualNeural",
            "edge_rate": "+16%",
            "edge_pitch": "-6Hz" if lang in ("hi", "hinglish") else "+0Hz",
            "bass_db": 6.5,
            "kokoro_voice": "bm_fable",
            "kokoro_speed": 1.14,
            "cue": (
                "Voice direction (WILD TRUE STORY): Perform like a deep, charismatic storytelling host—rich warm low-end, crisp fast Shorts cadence, "
                "incredulous on absurd true facts, never flat or slow."
            ),
        },
        "lively_story": {
            "gemini_voice": "Puck",
            "edge_voice": "hi-IN-MadhurNeural" if lang in ("hi", "hinglish") else "en-US-RogerNeural",
            "edge_rate": "+17%" if lang in ("hi", "hinglish") else "+14%",
            "edge_pitch": "-4Hz" if lang in ("hi", "hinglish") else "+2Hz",
            "bass_db": 5.5,
            "kokoro_voice": "am_puck",
            "kokoro_speed": 1.15,
            "cue": (
                "Voice direction (LIVELY VIRAL STORYTELLER): Perform with warm rich bass and animated human charisma like a top Indian YouTube Shorts narrator—"
                "urgent punchy hook on sentence 1, playful shifts in cadence, natural whispers on secrets, genuine shock on twists, NEVER robotic or thin."
            ),
        },
    }

    if req.lower() in ("", "auto"):
        selected = dict(profiles[mood_profile])
        selected["profile"] = mood_profile
        return selected

    manual_map = {
        "kabir": ("edge:hi-IN-MadhurNeural", "hi-IN-MadhurNeural", "+5%", "-14Hz", "am_fenrir", 1.02, 7.5),
        "aarav": ("edge:hi-IN-MadhurNeural", "hi-IN-MadhurNeural", "+9%", "-5Hz", "am_puck", 1.07, 5.5),
        "brian": ("edge:en-US-BrianMultilingualNeural", "en-US-BrianMultilingualNeural", "+5%", "-8Hz", "bm_george", 1.04, 6.5),
        "neerja": ("edge:en-IN-NeerjaExpressiveNeural", "en-IN-NeerjaExpressiveNeural", "+6%", "-1Hz", "af_bella", 1.05, 4.5),
        "prabhat": ("edge:en-IN-PrabhatNeural", "en-IN-PrabhatNeural", "+6%", "-6Hz", "bm_fable", 1.05, 6.0),
        "puck": ("Puck", "en-US-RogerNeural", "+4%", "+1Hz", "am_puck", 1.08, 5.5),
        "zephyr": ("Zephyr", "en-US-AvaMultilingualNeural", "+5%", "+2Hz", "af_bella", 1.06, 4.5),
        "fenrir": ("Fenrir", "en-US-ChristopherNeural", "-4%", "-10Hz", "am_fenrir", 0.99, 7.5),
        "orus": ("Orus", "en-US-AndrewMultilingualNeural", "+4%", "+0Hz", "bm_fable", 1.05, 6.5),
        "charon": ("Charon", "en-US-SteffanNeural", "+3%", "-2Hz", "bm_george", 1.04, 6.5),
        "aoede": ("Aoede", "en-US-EmmaMultilingualNeural", "+5%", "+2Hz", "af_aoede", 1.06, 4.5),
        "kore": ("Kore", "en-US-AvaMultilingualNeural", "+4%", "+1Hz", "af_heart", 1.05, 4.5),
        "roger": ("edge:en-US-RogerNeural", "en-US-RogerNeural", "+4%", "+1Hz", "am_puck", 1.06, 5.5),
        "ava": ("edge:en-US-AvaMultilingualNeural", "en-US-AvaMultilingualNeural", "+6%", "+3Hz", "af_heart", 1.05, 4.5),
        "swara": ("edge:hi-IN-SwaraNeural", "hi-IN-SwaraNeural", "+8%", "-1Hz", "af_heart", 1.05, 4.5),
        "madhur": ("edge:hi-IN-MadhurNeural", "hi-IN-MadhurNeural", "+8%", "-5Hz", "am_puck", 1.06, 6.0),
        "andrew": ("edge:en-US-AndrewMultilingualNeural", "en-US-AndrewMultilingualNeural", "+8%", "-3Hz", "am_puck", 1.06, 5.5),
        "fable": ("kokoro:bm_fable", "en-GB-RyanNeural", "+3%", "+0Hz", "bm_fable", 1.06, 6.0),
        "kpuck": ("kokoro:am_puck", "en-US-RogerNeural", "+4%", "+1Hz", "am_puck", 1.08, 5.5),
    }
    gem_v, en_edge, erate, epitch, k_v, k_spd, bass_db = manual_map.get(
        req.lower(),
        (req, "en-US-GuyNeural", "+8%", "+0Hz", "am_puck", 1.06, 5.5),
    )
    female = gem_v.lower() in ("aoede", "kore", "leda", "zephyr") or req.lower() in ("ava", "swara", "neerja")
    hi_curated = req.lower() in ("kabir", "aarav", "brian", "neerja", "prabhat", "andrew", "swara", "madhur")
    if hi_curated:
        edge_v = en_edge
    elif lang in ("hi", "hinglish"):
        edge_v = "hi-IN-SwaraNeural" if female else "hi-IN-MadhurNeural"
    else:
        edge_v = en_edge
    if lang in ("hi", "hinglish"):
        # Never route Hindi/Hinglish spoken Hindi to English-only Kokoro; preserve deep pitch & warm bass
        if gem_v.startswith("kokoro:"):
            gem_v = "Puck" if gem_v == "kokoro:am_puck" else "Orus"
        if hi_curated:
            if mood_profile == "horror":
                base_p = _parse_signed_int(epitch, -5)
                epitch = f"{max(-18, base_p - 4):+d}Hz"
                erate = "-4%"
                bass_db = max(bass_db, 7.5)
        else:
            if mood_profile == "horror":
                erate, epitch, bass_db = "-5%", "-14Hz", 7.5
            elif mood_profile == "suspense":
                erate, epitch, bass_db = "+4%", "-8Hz", 6.5
            elif female:
                erate, epitch, bass_db = "+8%", "-1Hz", 4.5
            else:
                erate, epitch, bass_db = "+8%", "-5Hz", 6.0
    return {
        "profile": mood_profile,
        "gemini_voice": gem_v,
        "edge_voice": edge_v,
        "edge_rate": erate,
        "edge_pitch": epitch,
        "bass_db": bass_db,
        "kokoro_voice": k_v,
        "kokoro_speed": k_spd,
        "cue": profiles[mood_profile]["cue"],
    }


class KokoroVoiceEngine:
    """Generates beat-aligned narration WAV files using kokoro-onnx."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._kokoro = None

    def ensure_models(self) -> tuple[Path, Path]:
        kokoro_dir = self.settings.models_dir / "kokoro"
        kokoro_dir.mkdir(parents=True, exist_ok=True)
        model_path = kokoro_dir / "kokoro-v1.0.onnx"
        voices_path = kokoro_dir / "voices-v1.0.bin"

        with httpx.Client(timeout=180.0, follow_redirects=True) as client:
            for url, dest in ((KOKORO_MODEL_URL, model_path), (KOKORO_VOICES_URL, voices_path)):
                if dest.exists() and dest.stat().st_size > 100_000:
                    continue
                tmp = dest.with_suffix(dest.suffix + ".tmp")
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    with tmp.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                            fh.write(chunk)
                tmp.replace(dest)
        return model_path, voices_path

    def _load(self):
        if self._kokoro is None:
            from kokoro_onnx import Kokoro

            model_path, voices_path = self.ensure_models()
            self._kokoro = Kokoro(str(model_path), str(voices_path))
        return self._kokoro

    def synthesize_script(
        self,
        script: VideoScript,
        audio_dir: Path,
        *,
        pause_between_beats_sec: float = 0.14,
        voice: str | None = None,
        speed: float | None = None,
    ) -> tuple[list[AlignedBeat], Path]:
        """Generate per-beat WAV files and stitched `narration.wav`."""
        audio_dir.mkdir(parents=True, exist_ok=True)
        kokoro = self._load()
        chosen_k_voice = voice or self.settings.kokoro_voice
        chosen_speed = speed or self.settings.kokoro_speed

        aligned_beats: list[AlignedBeat] = []
        stitched_chunks: list[np.ndarray] = []
        cursor_sec = 0.0
        sample_rate = 24000

        for idx, beat in enumerate(script.beats):
            text = normalize_for_tts(beat.narration)
            samples, sr = kokoro.create(
                text,
                voice=chosen_k_voice,
                speed=chosen_speed,
                lang="en-us",
            )
            sample_rate = sr
            trimmed = _trim_edges(np.asarray(samples, dtype=np.float32), sr)
            if idx < len(script.beats) - 1 and pause_between_beats_sec > 0:
                pause = np.zeros(int(pause_between_beats_sec * sr), dtype=np.float32)
                beat_audio = np.concatenate([trimmed, pause])
            else:
                tail = np.zeros(int(0.18 * sr), dtype=np.float32)
                beat_audio = np.concatenate([trimmed, tail])

            beat_wav = audio_dir / f"{beat.beat_id}.wav"
            sf.write(str(beat_wav), beat_audio, sr, subtype="PCM_16")

            dur = len(beat_audio) / float(sr)
            aligned_beats.append(
                AlignedBeat(
                    beat_id=beat.beat_id,
                    start_sec=round(cursor_sec, 4),
                    end_sec=round(cursor_sec + dur, 4),
                    duration_sec=round(dur, 4),
                    audio_path=str(beat_wav),
                    sfx=beat.sfx,
                )
            )
            stitched_chunks.append(beat_audio)
            cursor_sec += dur

        narration_path = audio_dir / "narration.wav"
        full_audio = np.concatenate(stitched_chunks) if stitched_chunks else np.zeros(sample_rate, dtype=np.float32)
        sf.write(str(narration_path), full_audio, sample_rate, subtype="PCM_16")
        return aligned_beats, narration_path


def _parse_signed_int(raw: str, default: int = 0) -> int:
    m = re.search(r"([+-]?\d+)", str(raw or ""))
    return int(m.group(1)) if m else default


def _beat_edge_prosody(
    beat: StoryboardBeat,
    idx: int,
    total: int,
    base_rate: str,
    base_pitch: str,
) -> tuple[str, str, float]:
    """Compute per-beat dynamic speaking rate, pitch, and dramatic breath pause for expressive Edge TTS."""
    base_p = _parse_signed_int(base_pitch, 0)
    r = _parse_signed_int(base_rate, 6)
    p = base_p
    mood = (getattr(beat, "mood", "deadpan") or "deadpan").lower()
    act = (getattr(beat, "action", "talk") or "talk").lower()
    spk_mode = (getattr(beat, "speak_mode", "narrator") or "narrator").lower()
    txt = beat.narration or ""
    pause_after = 0.06

    if idx == 0 or mood == "excited":
        r += 5
        p += 2 if base_p <= -8 else 3
        pause_after = 0.06
    if mood in ("shocked", "panic", "wide_eyed") or act in ("panic", "recoil", "land_heavy") or "!" in txt:
        r += 6
        p += 3 if base_p <= -8 else 4
        pause_after = 0.07
    elif mood in ("worried", "scheming") or act in ("whisper", "sneak", "shiver"):
        r -= 3
        p -= 6
        pause_after = 0.09
    elif mood in ("smug", "embarrassed", "deadpan") or act in ("facepalm", "shush"):
        r += 0
        p -= 2
        pause_after = 0.08

    if spk_mode == "dialogue":
        p += 3 if (getattr(beat, "active_speaker", 0) % 2 == 1) else -3
    if "..." in txt or "—" in txt or "?" in txt:
        pause_after = max(pause_after, 0.15)
    if idx == max(0, total - 2):
        # Dramatic beat pause right before final payoff line
        pause_after = max(pause_after, 0.18)

    r = max(-22, min(28, r))
    p = max(-20, min(16 if base_p > -8 else 2, p))
    return f"{r:+d}%", f"{p:+d}Hz", pause_after


def _master_voice_wav(wav_path: Path, ffmpeg: Path | None, *, bass_db: float = 5.5) -> None:
    """Apply YouTube studio vocal mastering (deep chest bass, mid-cut warmth, crisp presence, broadcast punch)."""
    if ffmpeg is None or not wav_path.exists():
        return
    import subprocess

    tmp_out = wav_path.with_name(f"_master_{wav_path.name}")
    g_bass = max(1.0, min(9.0, float(bass_db or 5.5)))
    af = (
        f"highpass=f=65,"
        f"equalizer=f=125:t=q:w=1.0:g={g_bass:.1f},"
        f"equalizer=f=320:t=q:w=1.2:g=-2.5,"
        f"equalizer=f=3200:t=q:w=1.1:g=2.5,"
        f"acompressor=threshold=-16dB:ratio=3.0:attack=12:release=140:makeup=2.5,"
        f"alimiter=limit=0.95"
    )
    try:
        res = subprocess.run(
            [str(ffmpeg), "-y", "-loglevel", "error", "-i", str(wav_path), "-af", af, "-ar", "24000", "-ac", "1", str(tmp_out)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 1000:
            tmp_out.replace(wav_path)
    except Exception:
        pass
    finally:
        tmp_out.unlink(missing_ok=True)


_FEMALE_CHAR_HINTS = (
    "woman", "girl", "wife", "mom", "mother", "sister", "queen", "nurse",
    "princess", "lady", "grandma", "aunt", "priya", "ananya", "neha", "sara",
    "maya", "rina", "meera", "kavita", "pooja", "she", "her", "actress",
    "teacher_f", "waitress",
)


def _is_female_character(beat: StoryboardBeat, speaker_idx: int) -> bool:
    cast = list(getattr(beat, "cast", None) or [])
    if not cast:
        return False
    ch = cast[max(0, min(len(cast) - 1, speaker_idx))]
    hair = (getattr(ch, "hair_style", "") or "").lower()
    if hair in ("long", "ponytail", "bun", "pigtails"):
        return True
    name = (getattr(ch, "name", "") or "").lower()
    return any(tok in name for tok in _FEMALE_CHAR_HINTS)


def _beat_edge_voice(
    beat: StoryboardBeat,
    narrator_voice: str,
    *,
    language: str = "en",
    force_dialogue: bool = False,
) -> str:
    """Choose Narrator voice or a distinct Character voice based on beat speak_mode & cast."""
    spk_mode = "dialogue" if force_dialogue else (getattr(beat, "speak_mode", "narrator") or "narrator").lower()
    if spk_mode != "dialogue":
        return narrator_voice

    lang = (language or "en").strip().lower()
    sp_idx = max(0, int(getattr(beat, "active_speaker", 0) or 0))
    female = _is_female_character(beat, sp_idx)

    if lang in ("hi", "hinglish"):
        fem_pool = ["hi-IN-SwaraNeural", "en-IN-NeerjaExpressiveNeural", "en-US-AvaMultilingualNeural"]
        male_pool = ["en-US-BrianMultilingualNeural", "en-US-AndrewMultilingualNeural", "hi-IN-MadhurNeural", "en-IN-PrabhatNeural"]
        pool = fem_pool if female else male_pool
        alts = [v for v in pool if v != narrator_voice]
        if not alts:
            all_hi = ["en-US-BrianMultilingualNeural", "hi-IN-SwaraNeural", "en-US-AndrewMultilingualNeural", "hi-IN-MadhurNeural", "en-IN-NeerjaExpressiveNeural"]
            alts = [v for v in all_hi if v != narrator_voice]
        return alts[sp_idx % len(alts)]

    fem_en = ["en-US-JennyNeural", "en-US-AriaNeural", "en-US-AvaMultilingualNeural"]
    male_en = ["en-US-ChristopherNeural", "en-US-GuyNeural", "en-US-SteffanNeural", "en-US-AndrewMultilingualNeural"]
    pool = fem_en if female else male_en
    alts = [v for v in pool if v != narrator_voice] or ["en-US-ChristopherNeural"]
    return alts[sp_idx % len(alts)]


def _split_narrator_and_quotes(text: str, speak_mode: str) -> list[tuple[bool, str]]:
    """Split mixed narrator+quote beats into spoken segments: (is_dialogue, chunk_text)."""
    if speak_mode == "dialogue":
        return [(True, text)]
    parts: list[tuple[bool, str]] = []
    # Match double or single-quoted dialogue containing at least 4 chars & 2 words
    pattern = re.compile(r'(["“\'])([^"”\'\n]{4,}?)\1')
    last = 0
    for m in pattern.finditer(text):
        pre = text[last:m.start()].strip(" ,—:-")
        quoted = m.group(2).strip()
        if len(quoted.split()) >= 2 and pre:
            parts.append((False, pre))
            parts.append((True, quoted))
            last = m.end()
    tail = text[last:].strip(" ,—:-")
    if parts:
        if tail:
            parts.append((False, tail))
        return parts
    return [(False, text)]


def build_dynamic_voice_direction(script: VideoScript, base_cue: str) -> str:
    """Enrich TTS vocal direction with the story's emotional arc, dialogue shifts, and comedic/suspense beats."""
    beats = list(script.beats or [])
    moods = {getattr(b, "mood", "deadpan") for b in beats}
    actions = {getattr(b, "action", "talk") for b in beats}
    has_dialogue = any(getattr(b, "speak_mode", "narrator") == "dialogue" for b in beats)
    arc_notes = ["Start with an immediate, punchy, breath-tight opening hook."]
    if moods & {"shocked", "panic", "wide_eyed"} or "recoil" in actions:
        arc_notes.append("Spike vocal surprise and urgency when shocking reveals hit.")
    if moods & {"scheming", "worried"} or "whisper" in actions or "sneak" in actions:
        arc_notes.append("Drop into an intimate, conspiratorial lower tone during sneaky/secret lines.")
    if moods & {"smug", "embarrassed"} or "facepalm" in actions:
        arc_notes.append("Deliver comedic twists with wry timing and expressive smirk.")
    if has_dialogue:
        arc_notes.append("Distinctly shift pitch/cadence when performing spoken character quotes.")
    arc_notes.append("Leave a crisp dramatic micro-pause right before the final payoff line.")
    return f"{base_cue} Scene emotional arc: {' '.join(arc_notes)}"


class ExpressiveVoiceEngine:
    """Story-adaptive storyteller TTS (Gemini Flash TTS -> Expressive Edge Neural -> Kokoro-82M)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.kokoro_fallback = KokoroVoiceEngine(settings)

    def _synthesize_text_with_spec(
        self,
        full_text: str,
        narration_path: Path,
        spec: dict[str, str | float],
        *,
        language: str = "en",
        kokoro_fallback_script: VideoScript | None = None,
    ) -> tuple[Path, str]:
        """Run Gemini TTS -> Edge Neural TTS -> Kokoro-82M fallback into `narration_path`."""
        narration_path.parent.mkdir(parents=True, exist_ok=True)
        chosen_gem = str(spec["gemini_voice"])
        cue = str(spec["cue"])
        bass_db = float(spec.get("bass_db", 5.5) or 5.5)
        try:
            ffmpeg_bin = self.settings.resolve_ffmpeg()
        except Exception:
            ffmpeg_bin = None
        lang_norm = (language or "en").strip().lower()
        prefer_kokoro = chosen_gem.startswith("kokoro:") and lang_norm == "en"
        prefer_edge = chosen_gem.startswith("edge:")

        if self.settings.gemini_api_key and not prefer_kokoro and not prefer_edge:
            try:
                pcm_samples, sr = self._call_gemini_tts(
                    full_text,
                    language=language,
                    voice=chosen_gem,
                    style_cue=cue,
                    speaker_script=kokoro_fallback_script if (
                        kokoro_fallback_script is not None
                        and kokoro_fallback_script.topic != "Voice Audition"
                    ) else None,
                )
                trimmed = _trim_edges(pcm_samples, sr, pad_sec=0.08)
                tail = np.zeros(int(0.22 * sr), dtype=np.float32)
                final_wave = np.concatenate([trimmed, tail])
                sf.write(str(narration_path), final_wave, sr, subtype="PCM_16")
                _master_voice_wav(narration_path, ffmpeg_bin, bass_db=bass_db)
                return narration_path, f"gemini-tts:{chosen_gem}({spec['profile']})"
            except Exception as exc:
                logger.warning("Gemini TTS failed (%s); falling back to Edge Neural TTS (%s).", exc, spec["edge_voice"])

        if not prefer_kokoro:
            try:
                use_per_beat = (
                    kokoro_fallback_script is not None
                    and len(kokoro_fallback_script.beats) >= 3
                    and kokoro_fallback_script.topic != "Voice Audition"
                )
                if use_per_beat:
                    pcm_samples, sr, edge_voice = self._call_edge_story_per_beat(
                        kokoro_fallback_script,
                        narration_path.parent,
                        edge_voice=str(spec["edge_voice"]),
                        base_rate=str(spec["edge_rate"]),
                        base_pitch=str(spec["edge_pitch"]),
                        language=language,
                    )
                    final_wave = np.concatenate([pcm_samples, np.zeros(int(0.20 * sr), dtype=np.float32)])
                else:
                    pcm_samples, sr, edge_voice = self._call_edge_tts(
                        full_text,
                        narration_path.parent,
                        edge_voice=str(spec["edge_voice"]),
                        rate=str(spec["edge_rate"]),
                        pitch=str(spec["edge_pitch"]),
                    )
                    trimmed = _trim_edges(pcm_samples, sr, pad_sec=0.06)
                    tail = np.zeros(int(0.20 * sr), dtype=np.float32)
                    final_wave = np.concatenate([trimmed, tail])
                sf.write(str(narration_path), final_wave, sr, subtype="PCM_16")
                _master_voice_wav(narration_path, ffmpeg_bin, bass_db=bass_db)
                return narration_path, f"edge-tts:{edge_voice}({spec['profile']})"
            except Exception as exc:
                logger.warning("Edge Neural TTS failed (%s); falling back to Kokoro-82M (%s).", exc, spec["kokoro_voice"])

        fallback_script = kokoro_fallback_script or VideoScript(
            topic="Preview",
            title_candidates=["Preview"],
            description="Voice preview",
            hook_summary="Voice preview",
            beats=[
                StoryboardBeat(beat_id="p1", narration=full_text, scene_type=SceneType.HOOK_CARD),
                StoryboardBeat(beat_id="p2", narration=".", scene_type=SceneType.STAT_CALLOUT),
                StoryboardBeat(beat_id="p3", narration=".", scene_type=SceneType.OUTRO_LOOP),
            ],
        )
        _, fallback_wav = self.kokoro_fallback.synthesize_script(
            fallback_script,
            narration_path.parent,
            pause_between_beats_sec=0.08,
            voice=str(spec["kokoro_voice"]),
            speed=float(spec["kokoro_speed"]),
        )
        if fallback_wav != narration_path and fallback_wav.exists():
            fallback_wav.replace(narration_path)
        return narration_path, f"kokoro:{spec['kokoro_voice']}({spec['profile']})"

    def synthesize_continuous(
        self,
        script: VideoScript,
        audio_dir: Path,
        *,
        language: str = "en",
        voice: str | None = None,
        story_mode: str = "auto",
    ) -> tuple[Path, str]:
        """Generate continuous `narration.wav` adapting voice & style to story mood."""
        audio_dir.mkdir(parents=True, exist_ok=True)
        narration_path = audio_dir / "narration.wav"
        spec = dict(
            resolve_story_voice(
                script,
                story_mode=story_mode,
                requested_voice=voice or "auto",
                language=language,
            )
        )
        spec["cue"] = build_dynamic_voice_direction(script, str(spec["cue"]))
        full_text = " ".join(normalize_for_tts(b.narration, language=language) for b in script.beats)
        return self._synthesize_text_with_spec(
            full_text,
            narration_path,
            spec,
            language=language,
            kokoro_fallback_script=script,
        )

    def synthesize_voice_preview(
        self,
        voice: str = "Puck",
        *,
        language: str = "en",
        story_mode: str = "auto",
        cache_dir: Path | None = None,
    ) -> tuple[Path, str]:
        """Return a cached short WAV audition sample for any selectable voice actor."""
        lang = (language or "en").strip().lower()
        req_voice = (voice or "Puck").strip()
        mode = (story_mode or "auto").strip().lower()

        samples_en = {
            "puck": "In this world, your thoughts literally float over your head—and he whispered, you've been running for too long!",
            "zephyr": "Wait a second—you actually traded silent elevator rides for a hundred grand?! No wonder he was smiling!",
            "roger": "Wait a second! Nobody noticed the secret button under the desk until every single light went out!",
            "fable": "In nineteen twenty-five, one smooth talker walked into a Paris hotel and sold the entire Eiffel Tower for scrap metal.",
            "kpuck": "Okay, picture this: every coffee cup in the office suddenly starts snitching on who actually crashed the server!",
            "ava": "She pulled back the velvet curtain in carriage twelve, and the whole frozen train suddenly went dead silent.",
            "fenrir": "At three fourteen AM, the hallway mirror blinked first, and something cold whispered my name from inside the glass.",
            "orus": "In nineteen twenty-five, one calm voice walked into a hotel suite and sold the Eiffel Tower for cash.",
            "charon": "Everyone in the bank had subtitles floating above their heads—except the quiet man standing by the vault.",
            "aoede": "She pulled back the velvet curtain in carriage twelve, and every chandelier on the frozen train stopped swinging.",
            "kore": "Every morning, the cafe owner left one steaming cup on the corner table before a single customer woke up.",
        }
        samples_hi_dev = {
            "kabir": "दो घंटे लेट आने के बाद मैंने बॉस से झूठ बोला—पर उनका कॉफ़ी मग अचानक लाल जल उठा!",
            "aarav": "अरे रुको! क्या आपको पता है, ऑफिस के इस कमरे में लगा छोटा-सा सेंसर हर झूठ पकड़ लेता है?!",
            "brian": "रात के ठीक तीन बजकर चौदह मिनट पर, सामने वाले आईने ने पहले पलक झपकी और मेरा नाम पुकारा!",
            "neerja": "अरे सुनो! जैसे ही मैंने चमकती टॉफ़ी का ढक्कन खोला, पूरा कमरा एक सेकंड में बदल गया!",
            "prabhat": "साल उन्नीस सौ बत्तीस में एक पूरे देश की आर्मी ने पक्षियों से जंग लड़ी—और शर्मनाक हार गई!",
            "puck": "अरे सुनो—इस दुनिया में हर किसी के दिमाग की बात सिर के ऊपर दिखती है, लेकिन ये आदमी बिल्कुल खामोश था!",
            "swara": "अरे सुनो! जैसे ही मैंने चमकती टॉफ़ी का ढक्कन खोला, पूरा कमरा एक सेकंड में बदल गया!",
            "madhur": "बॉस ने मीटिंग रूम में सच बोलने वाली मशीन लगा दी—और सुई सीधे मेरी तरफ़ घूम गई!",
            "andrew": "एक मिनट रुको—क्या तुमने सच में चुप्पी के एक लाख रुपये ले लिए?! इसीलिए वो मुस्कुरा रहा था!",
            "zephyr": "एक सेकंड रुको—तुमने सच में ये राज़ किसी को नहीं बताया?! तभी सब घूर रहे थे!",
            "roger": "अरे देखो! किसी ने टेबल के नीचे छिपा लाल बटन नहीं देखा जब तक पूरी लाइट गुल नहीं हो गई!",
            "ava": "जैसे ही उसने पर्दा हटाया, पूरी ट्रेन के डिब्बे में एकदम सन्नाटा छा गया।",
            "fenrir": "रात के ठीक तीन बजकर चौदह मिनट पर, सामने वाले आईने ने पहले पलक झपकी और मेरा नाम पुकारा।",
            "orus": "साल उन्नीस सौ पच्चीस में एक शांत आदमी ने पूरे पेरिस के सामने असली एफिल टावर बेच डाला।",
            "charon": "बैंक में हर इंसान के ऊपर चमकता सबटाइटल चल रहा था—बस तिजोरी के पास खड़े उस आदमी को छोड़कर।",
            "aoede": "हर रात दो बजे खिड़की के पार कोई चुपचाप नकली पौधों को पानी दे रहा था।",
            "kore": "हर सुबह कैफ़े में एक गरम कॉफ़ी अपने आप टेबल पर इंतज़ार करती मिलती थी।",
        }
        samples_hinglish = {
            "kabir": "दो घंटे लेट आने पर मैंने बॉस से झूठ बोला—पर उनका कॉफ़ी मग अचानक लाल जल उठा!",
            "aarav": "अरे सुनो! बॉस ने मीटिंग में झूठ पकड़ने वाली मशीन लगा दी—और सुई सीधे मेरी तरफ़ घूम गई!",
            "brian": "रात के ठीक तीन बजकर चौदह मिनट पर, मेरी स्मार्ट घंटी ने मुझे ही सीढ़ियाँ चढ़ते दिखा दिया!",
            "neerja": "एक सेकंड रुको! जैसे ही उसने वो पुराना ताला खोला, कमरे के अंदर से किसी ने उसका नाम पुकारा!",
            "prabhat": "क्या आप जानते हैं, इतिहास में एक पूरा देश बीस हज़ार पक्षियों से असली जंग हार गया था?!",
            "puck": "अरे सुनो—इस दुनिया में हर किसी के दिमाग की बात सिर के ऊपर दिखती है, लेकिन ये आदमी बिल्कुल खामोश था!",
            "zephyr": "एक सेकंड रुको—तुमने सच में चुप रहने के एक लाख रुपये ले लिए?! तभी वो हँस रहा था!",
            "swara": "अरे सुनो! काउंटर के पीछे रखे चमकते जार पर किसी ने ध्यान नहीं दिया जब तक मैंने ढक्कन नहीं खोला!",
            "madhur": "बॉस ने मीटिंग रूम में AI झूठ पकड़ने वाली मशीन लगा दी—और सुई सीधे मेरी तरफ़ घूम गई!",
            "andrew": "Wait—tumne sach mein production database delete karke coffee machine pe ilzaam daal diya?!",
            "roger": "एक मिनट रुको! किसी ने डेस्क के नीचे छिपा लाल बटन नहीं देखा जब तक पूरी लाइट गुल नहीं हो गई!",
            "fable": "साल उन्नीस सौ पच्चीस में एक शांत आवाज़ ने पाँच बड़े डीलरों को असली एफिल टावर बेच डाला।",
            "kpuck": "सोचो अगर ऑफिस की कॉफ़ी मशीन सबको सच बता दे कि सर्वर किसने क्रैश किया था!",
            "ava": "जैसे ही उसने बारहवें डिब्बे का पर्दा हटाया, पूरी ट्रेन में एकदम सन्नाटा छा गया।",
            "fenrir": "रात के ठीक तीन बजकर चौदह मिनट पर, सामने वाले आईने ने पहले पलक झपकी और मेरा नाम पुकारा।",
            "orus": "साल उन्नीस सौ पच्चीस में एक शांत आवाज़ ने पूरे पेरिस के सामने असली एफिल टावर बेच डाला।",
            "charon": "बैंक में हर इंसान के ऊपर चमकता सबटाइटल चल रहा था—बस तिजोरी के पास खड़े उस आदमी को छोड़कर।",
            "aoede": "जैसे ही उसने बारहवें डिब्बे का पर्दा हटाया, पूरी ट्रेन में एकदम सन्नाटा छा गया।",
            "kore": "हर सुबह कैफ़े का मालिक कोने वाली टेबल पर एक गरमा-गरम कप अपने आप छोड़ देता था।",
        }

        pool = samples_hi_dev if lang == "hi" else (samples_hinglish if lang == "hinglish" else samples_en)
        dummy_line = pool.get(req_voice.lower(), pool["puck"])
        dummy_script = VideoScript(
            topic="Voice Audition",
            title_candidates=["Voice Audition"],
            description="Voice sample",
            hook_summary="Voice sample",
            beats=[
                StoryboardBeat(beat_id="s1", narration=dummy_line, scene_type=SceneType.HOOK_CARD),
                StoryboardBeat(beat_id="s2", narration="Listen closely.", scene_type=SceneType.STAT_CALLOUT),
                StoryboardBeat(beat_id="s3", narration="Ready to generate.", scene_type=SceneType.OUTRO_LOOP),
            ],
        )
        spec = resolve_story_voice(
            dummy_script,
            story_mode=mode,
            requested_voice=req_voice,
            language=lang,
        )
        resolved_gem = str(spec["gemini_voice"])
        if req_voice.lower() == "auto":
            line = pool.get(resolved_gem.lower(), pool["puck"])
        else:
            line = dummy_line

        root = cache_dir or (self.settings.cache_dir / "voice_previews")
        root.mkdir(parents=True, exist_ok=True)
        safe_key = re.sub(r"[^a-zA-Z0-9_-]+", "_", f"{req_voice}_{resolved_gem}_{spec['profile']}_{lang}_v2bass").lower()
        out_wav = root / f"{safe_key}.wav"
        meta_path = root / f"{safe_key}.txt"
        if out_wav.exists() and out_wav.stat().st_size > 4000 and meta_path.exists():
            cached_eng = meta_path.read_text(encoding="utf-8").strip() or f"gemini-tts:{resolved_gem}"
            # Refresh cached fallback sample if Gemini key is now available
            if not (self.settings.gemini_api_key and not cached_eng.startswith("gemini-tts:")):
                return out_wav, cached_eng

        _, used_engine = self._synthesize_text_with_spec(
            normalize_for_tts(line, language=lang),
            out_wav,
            spec,
            language=lang,
            kokoro_fallback_script=dummy_script,
        )
        meta_path.write_text(used_engine, encoding="utf-8")
        return out_wav, used_engine

    def _call_edge_tts(
        self,
        text: str,
        work_dir: Path,
        *,
        edge_voice: str = "en-US-GuyNeural",
        rate: str = "+10%",
        pitch: str = "+2Hz",
    ) -> tuple[np.ndarray, int, str]:
        """Expressive neural TTS via edge-tts with genre-matched pitch/pacing."""
        import asyncio
        import subprocess
        import edge_tts

        mp3_tmp = work_dir / "_edge_tmp.mp3"
        wav_tmp = work_dir / "_edge_tmp.wav"
        try:
            async def _run() -> None:
                comm = edge_tts.Communicate(text, edge_voice, rate=rate, pitch=pitch)
                await comm.save(str(mp3_tmp))

            asyncio.run(_run())
            ffmpeg = self.settings.resolve_ffmpeg()
            subprocess.run(
                [str(ffmpeg), "-y", "-loglevel", "error", "-i", str(mp3_tmp), "-ar", "24000", "-ac", "1", str(wav_tmp)],
                check=True,
            )
            samples, sr = sf.read(str(wav_tmp), dtype="float32")
            return np.asarray(samples, dtype=np.float32), int(sr), edge_voice
        finally:
            mp3_tmp.unlink(missing_ok=True)
            wav_tmp.unlink(missing_ok=True)

    def _call_edge_story_per_beat(
        self,
        script: VideoScript,
        work_dir: Path,
        *,
        edge_voice: str = "hi-IN-MadhurNeural",
        base_rate: str = "+8%",
        base_pitch: str = "+2Hz",
        language: str = "hi",
    ) -> tuple[np.ndarray, int, str]:
        """Synthesize each story beat with its own emotional prosody and stitch seamlessly."""
        import asyncio
        import subprocess
        import edge_tts

        ffmpeg = self.settings.resolve_ffmpeg()
        lang = (language or "en").strip().lower()
        fallback_voice = "hi-IN-MadhurNeural" if lang in ("hi", "hinglish") else "en-US-GuyNeural"
        beats = list(script.beats)
        total = len(beats)
        # (segment_idx, line, seg_voice, b_rate, b_pitch, pause_sec, mp3_tmp, wav_tmp)
        beat_jobs: list[tuple[int, str, str, str, str, float, Path, Path]] = []
        tmp_files: list[Path] = []
        seg_counter = 0

        for idx, beat in enumerate(beats):
            raw_line = normalize_for_tts(beat.narration, language=language).strip()
            if not raw_line:
                continue
            b_rate, b_pitch, pause_sec = _beat_edge_prosody(beat, idx, total, base_rate, base_pitch)
            b_mode = (getattr(beat, "speak_mode", "narrator") or "narrator").lower()
            segments = _split_narrator_and_quotes(raw_line, b_mode)
            for s_idx, (is_diag, seg_text) in enumerate(segments):
                seg_voice = _beat_edge_voice(
                    beat,
                    edge_voice,
                    language=language,
                    force_dialogue=is_diag,
                )
                seg_rate, seg_pitch = b_rate, b_pitch
                if is_diag and seg_voice != edge_voice:
                    # Extra lively inflection when character steps in vs narrator
                    r_val = max(-20, min(28, _parse_signed_int(b_rate, 6) + 3))
                    p_val = max(-16, min(18, _parse_signed_int(b_pitch, 2) + 2))
                    seg_rate, seg_pitch = f"{r_val:+d}%", f"{p_val:+d}Hz"
                seg_pause = pause_sec if s_idx == len(segments) - 1 else 0.06
                mp3_tmp = work_dir / f"_edge_beat_{seg_counter}.mp3"
                wav_tmp = work_dir / f"_edge_beat_{seg_counter}.wav"
                tmp_files.extend([mp3_tmp, wav_tmp])
                beat_jobs.append((seg_counter, seg_text, seg_voice, seg_rate, seg_pitch, seg_pause, mp3_tmp, wav_tmp))
                seg_counter += 1

        if not beat_jobs:
            return self._call_edge_tts(
                " ".join(b.narration for b in beats) or ".",
                work_dir,
                edge_voice=edge_voice,
                rate=base_rate,
                pitch=base_pitch,
            )

        used_voices: list[str] = []

        async def _synth_all() -> None:
            for _, line, seg_voice, b_rate, b_pitch, _, mp3_tmp, _ in beat_jobs:
                try:
                    comm = edge_tts.Communicate(line, seg_voice, rate=b_rate, pitch=b_pitch)
                    await comm.save(str(mp3_tmp))
                    used_voices.append(seg_voice)
                except Exception:
                    try:
                        comm = edge_tts.Communicate(line, seg_voice)
                        await comm.save(str(mp3_tmp))
                        used_voices.append(seg_voice)
                    except Exception:
                        comm = edge_tts.Communicate(line, fallback_voice, rate=b_rate, pitch=b_pitch)
                        await comm.save(str(mp3_tmp))
                        used_voices.append(fallback_voice)

        try:
            asyncio.run(_synth_all())
            chunks: list[np.ndarray] = []
            sample_rate = 24000
            for j_idx, (_, _, _, _, _, pause_sec, mp3_tmp, wav_tmp) in enumerate(beat_jobs):
                subprocess.run(
                    [str(ffmpeg), "-y", "-loglevel", "error", "-i", str(mp3_tmp), "-ar", "24000", "-ac", "1", str(wav_tmp)],
                    check=True,
                )
                samples, sr = sf.read(str(wav_tmp), dtype="float32")
                sample_rate = int(sr)
                trimmed = _trim_edges(np.asarray(samples, dtype=np.float32), sample_rate, pad_sec=0.04)
                chunks.append(trimmed)
                if j_idx < len(beat_jobs) - 1 and pause_sec > 0:
                    chunks.append(np.zeros(int(pause_sec * sample_rate), dtype=np.float32))
            full_wave = np.concatenate(chunks) if chunks else np.zeros(sample_rate, dtype=np.float32)
            distinct = list(dict.fromkeys(used_voices))
            voice_tag = edge_voice if len(distinct) <= 1 else f"{distinct[0]}+{distinct[1]}"
            return full_wave.astype(np.float32), sample_rate, voice_tag
        finally:
            for p in tmp_files:
                p.unlink(missing_ok=True)

    def _call_gemini_tts(
        self,
        text: str,
        *,
        language: str = "en",
        voice: str | None = None,
        style_cue: str = "",
        speaker_script: VideoScript | None = None,
    ) -> tuple[np.ndarray, int]:
        candidates = list(
            dict.fromkeys(
                [
                    self.settings.gemini_tts_model,
                    "gemini-3.1-flash-tts-preview",
                    "gemini-2.5-flash-preview-tts",
                ]
            )
        )
        chosen_voice = (voice or self.settings.gemini_tts_voice).strip() or "Puck"
        lang = (language or "en").strip().lower()
        if lang in ("hi", "hinglish"):
            extra_cue = f" {style_cue}" if style_cue else ""
            director_note = (
                "Voice direction: Perform as an ultra-expressive, charismatic Indian YouTube Shorts storyteller talking directly to a friend—"
                "warm energetic Hindi intonation, real surprise on shocking moments, hushed whispers during secrets, comic timing on punchlines, NEVER flat or robotic."
                f"{extra_cue}\nSpeak ONLY the exact story lines below:\n\n"
            )
        else:
            cue_line = style_cue or "Voice direction: Expressive human YouTube storyteller, zero robotic flatness."
            director_note = f"{cue_line}\nSpeak ONLY the exact story lines below without adding any extra words:\n\n"

        single_payload = {
            "contents": [{"parts": [{"text": f"{director_note}{text}"}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": chosen_voice}
                    }
                },
            },
        }
        payload = single_payload
        if speaker_script is not None and speaker_script.beats:
            modes = {(getattr(b, "speak_mode", "narrator") or "narrator").lower() for b in speaker_script.beats}
            if "dialogue" in modes and "narrator" in modes:
                char_gem = "Zephyr" if chosen_voice in ("Puck", "Orus", "Charon", "Fenrir") else "Puck"
                role_lines = [
                    f"{'C' if (getattr(b, 'speak_mode', 'narrator') or 'narrator').lower() == 'dialogue' else 'N'}: {normalize_for_tts(b.narration, language=language)}"
                    for b in speaker_script.beats
                    if (b.narration or "").strip()
                ]
                if role_lines:
                    payload = {
                        "contents": [{"parts": [{"text": f"{director_note}" + "\n".join(role_lines)}]}],
                        "generationConfig": {
                            "responseModalities": ["AUDIO"],
                            "speechConfig": {
                                "multiSpeakerVoiceConfig": {
                                    "speakerVoiceConfigs": [
                                        {"speaker": "N", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": chosen_voice}}},
                                        {"speaker": "C", "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": char_gem}}},
                                    ]
                                }
                            },
                        },
                    }
        last_exc: Exception | None = None
        with httpx.Client(timeout=90.0) as client:
            for model_name in candidates:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model_name}:generateContent"
                )
                for attempt in range(3):
                    try:
                        resp = client.post(
                            url,
                            headers={"x-goog-api-key": self.settings.gemini_api_key},
                            json=payload,
                        )
                        if resp.status_code == 400 and payload is not single_payload:
                            payload = single_payload
                            resp = client.post(
                                url,
                                headers={"x-goog-api-key": self.settings.gemini_api_key},
                                json=payload,
                            )
                        if resp.status_code == 404:
                            last_exc = httpx.HTTPStatusError(
                                f"Gemini TTS {model_name} returned HTTP {resp.status_code}",
                                request=resp.request,
                                response=resp,
                            )
                            break
                        if resp.status_code in (429, 500, 502, 503, 504):
                            last_exc = httpx.HTTPStatusError(
                                f"Gemini TTS {model_name} returned HTTP {resp.status_code}",
                                request=resp.request,
                                response=resp,
                            )
                            if attempt < 2:
                                time.sleep(1.2 * (attempt + 1))
                                continue
                            break
                        resp.raise_for_status()
                        data = resp.json()
                        cand = (data.get("candidates") or [{}])[0]
                        parts = (cand.get("content") or {}).get("parts") or []
                        inline = next((p["inlineData"] for p in parts if "inlineData" in p), None)
                        if not inline:
                            reason = cand.get("finishReason", "no_audio")
                            last_exc = RuntimeError(f"Gemini TTS {model_name} returned empty audio ({reason})")
                            if attempt < 2:
                                time.sleep(1.0)
                                continue
                            break
                        raw_bytes = base64.b64decode(inline["data"])
                        mime = inline.get("mimeType", "")
                        rate_match = re.search(r"rate=(\d+)", mime)
                        sr = int(rate_match.group(1)) if rate_match else 24000
                        pcm = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                        return pcm, sr
                    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
                        last_exc = exc
                        if attempt < 2:
                            time.sleep(1.2 * (attempt + 1))
                            continue
                        break
        assert last_exc is not None
        raise last_exc
