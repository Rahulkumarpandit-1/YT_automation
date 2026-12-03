"""Self-authored CC0 DSP sound effects and subtle ambient bed generator."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from creatoros.models import SFXType

SAMPLE_RATE = 44100


def _write_mono_wav(path: Path, samples: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = np.max(np.abs(samples)) or 1.0
    normalized = (samples / peak * 0.85).astype(np.float32)
    sf.write(str(path), normalized, SAMPLE_RATE, subtype="PCM_16")
    return path


def _gen_whoosh(duration: float = 0.35) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 1, len(t))
    # Smooth band-shaped air sweep
    kernel = np.hanning(35)
    kernel /= kernel.sum()
    filtered = np.convolve(noise, kernel, mode="same")
    env = np.sin(np.pi * t / duration) ** 1.6
    return filtered * env


def _gen_pop(duration: float = 0.12) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    freq = np.linspace(520.0, 190.0, len(t))
    phase = 2 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    env = np.exp(-t * 38.0)
    return np.sin(phase) * env


def _gen_riser(duration: float = 0.90) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    freq = 90.0 * (2.6 ** (t / duration))
    phase = 2 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    rng = np.random.default_rng(7)
    shimmer = np.convolve(rng.normal(0, 0.25, len(t)), np.hanning(15) / 8.0, mode="same")
    env = (t / duration) ** 2.0 * np.exp(-np.maximum(0, t - duration * 0.9) * 40.0)
    return (0.7 * np.sin(phase) + shimmer) * env


def _gen_impact(duration: float = 0.55) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    freq = 120.0 * np.exp(-t * 8.0) + 38.0
    phase = 2 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    thump = np.sin(phase) * np.exp(-t * 7.5)
    rng = np.random.default_rng(99)
    transient = rng.normal(0, 0.5, len(t)) * np.exp(-t * 45.0)
    return thump + transient


def _gen_tick(duration: float = 0.06) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    return np.sin(2 * np.pi * 1350.0 * t) * np.exp(-t * 70.0)


def _gen_boing(duration: float = 0.34) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    wobble = 220.0 + 180.0 * (1.0 - np.exp(-t * 14.0)) + 35.0 * np.sin(2 * np.pi * 24.0 * t)
    phase = 2 * np.pi * np.cumsum(wobble) / SAMPLE_RATE
    return np.sin(phase) * np.exp(-t * 6.5)


def _gen_ding(duration: float = 0.45) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    return (0.7 * np.sin(2 * np.pi * 1567.98 * t) + 0.3 * np.sin(2 * np.pi * 3135.96 * t)) * np.exp(-t * 9.0)


def _gen_cash(duration: float = 0.42) -> np.ndarray:
    t = np.linspace(0, duration, int(SAMPLE_RATE * duration), endpoint=False)
    half = len(t) // 4
    sig = np.zeros_like(t)
    sig += np.sin(2 * np.pi * 1975.5 * t) * np.exp(-t * 12.0) * 0.55
    t2 = np.maximum(0.0, t - t[half])
    mask = t >= t[half]
    sig[mask] += np.sin(2 * np.pi * 2637.0 * t2[mask]) * np.exp(-t2[mask] * 10.0) * 0.75
    return sig


def _pluck(freq: float, duration: float, decay: float = 7.5) -> np.ndarray:
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    tone = (
        0.65 * np.sin(2 * np.pi * freq * t)
        + 0.25 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t * decay * 1.4)
        + 0.10 * np.sin(2 * np.pi * 3 * freq * t) * np.exp(-t * decay * 2.0)
    )
    attack = np.minimum(1.0, t / 0.006)
    return tone * attack * np.exp(-t * decay)


def _gen_caper_music(duration: float = 48.0) -> np.ndarray:
    """Playful pizzicato caper groove in C minor (116 BPM) for storytelling Shorts."""
    total_samples = int(SAMPLE_RATE * duration)
    out = np.zeros(total_samples, dtype=np.float32)
    eighth_sec = 60.0 / 116.0 / 2.0  # ~0.2586s per eighth note

    # 2-bar quirky caper bass + mallet pattern (frequencies in Hz)
    bass_pattern = [130.81, 0, 155.56, 174.61, 196.00, 0, 155.56, 146.83]  # C3, Eb3, F3, G3, Eb3, D3
    mallet_pattern = [0, 523.25, 0, 622.25, 0, 587.33, 783.99, 0]  # C5, Eb5, D5, G5

    rng = np.random.default_rng(17)
    step = 0
    t_pos = 0.0
    while t_pos + 0.3 < duration:
        idx = int(t_pos * SAMPLE_RATE)
        b_freq = bass_pattern[step % len(bass_pattern)]
        m_freq = mallet_pattern[step % len(mallet_pattern)]
        if b_freq > 0:
            note = _pluck(b_freq, 0.28, decay=8.0) * 0.45
            end = min(total_samples, idx + len(note))
            out[idx:end] += note[: end - idx]
        if m_freq > 0:
            note = _pluck(m_freq, 0.20, decay=13.0) * 0.18
            end = min(total_samples, idx + len(note))
            out[idx:end] += note[: end - idx]
        # Soft hi-hat brush tick on off-beats
        if step % 2 == 1:
            hat_n = int(SAMPLE_RATE * 0.035)
            ht = np.linspace(0, 0.035, hat_n, endpoint=False)
            hat = rng.normal(0, 0.06, hat_n) * np.exp(-ht * 95.0)
            end = min(total_samples, idx + hat_n)
            out[idx:end] += hat[: end - idx]
        step += 1
        t_pos += eighth_sec

    fade = int(SAMPLE_RATE * 1.0)
    out[:fade] *= np.linspace(0, 1, fade)
    out[-fade:] *= np.linspace(1, 0, fade)
    return out


def ensure_sfx_pack(sfx_dir: Path) -> dict[SFXType, Path]:
    """Ensure local CC0 SFX pack + music bed exist (preserves user-supplied custom .wav files)."""
    sfx_dir.mkdir(parents=True, exist_ok=True)
    generators = {
        SFXType.WHOOSH: _gen_whoosh,
        SFXType.POP: _gen_pop,
        SFXType.RISER: _gen_riser,
        SFXType.IMPACT: _gen_impact,
        SFXType.TICK: _gen_tick,
        SFXType.BOING: _gen_boing,
        SFXType.DING: _gen_ding,
        SFXType.CASH: _gen_cash,
    }
    paths: dict[SFXType, Path] = {}
    for sfx_type, fn in generators.items():
        wav_path = sfx_dir / f"{sfx_type.value}.wav"
        if not wav_path.exists():
            _write_mono_wav(wav_path, fn())
        paths[sfx_type] = wav_path

    ambient_path = sfx_dir / "ambient_pad.wav"
    _write_mono_wav(ambient_path, _gen_caper_music())
    return paths
