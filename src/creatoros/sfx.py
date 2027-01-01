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


def _write_stereo_bed(path: Path, samples_l: np.ndarray, samples_r: np.ndarray, gain: float = 0.22) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = max(float(np.max(np.abs(samples_l))), float(np.max(np.abs(samples_r))), 1e-6)
    stereo = np.stack([samples_l / peak * gain, samples_r / peak * gain], axis=-1).astype(np.float32)
    sf.write(str(path), stereo, SAMPLE_RATE, subtype="PCM_16")
    return path


def _synth_pad_bed(freqs_hz: list[float], duration_sec: float = 20.0, pulse_hz: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    n = int(SAMPLE_RATE * duration_sec)
    t = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float64)
    # Seamless loop modulation (integer cycles over duration_sec)
    swell = 0.65 + 0.35 * np.sin(2.0 * np.pi * (2.0 / duration_sec) * t)
    l_ch = np.zeros(n, dtype=np.float64)
    r_ch = np.zeros(n, dtype=np.float64)
    for idx, f in enumerate(freqs_hz):
        w = 1.0 / (1.0 + 0.35 * idx)
        # Integer cycle snap ensures zero click on wraparound
        f_loop = max(1.0, round(f * duration_sec) / duration_sec)
        l_ch += w * np.sin(2.0 * np.pi * f_loop * t + idx * 0.4)
        r_ch += w * np.sin(2.0 * np.pi * (f_loop + 1.0 / duration_sec) * t + idx * 0.9)
    l_ch *= swell
    r_ch *= swell
    if pulse_hz > 0.0:
        beat_period = 1.0 / pulse_hz
        phase = (t % beat_period)
        tick_env = np.exp(-phase * 28.0) * np.sin(2.0 * np.pi * 62.0 * t) * 0.55
        l_ch += tick_env
        r_ch += tick_env
    # Soft 0.08s edge cross-taper for click-free loop
    fade = int(SAMPLE_RATE * 0.08)
    env = np.linspace(0.0, 1.0, fade)
    l_ch[:fade] *= env
    r_ch[:fade] *= env
    l_ch[-fade:] *= env[::-1]
    r_ch[-fade:] *= env[::-1]
    return l_ch, r_ch


def ensure_documentary_music_beds(music_dir: Path) -> dict[str, Path]:
    """Generate cohesive stereo documentary music beds into `.cache/music/` so VideoComposer matches `music_mood`."""
    specs: dict[str, tuple[list[float], float]] = {
        "space_ambient": ([55.0, 82.41, 164.81, 246.94, 329.63], 0.0),       # A1 open cosmic fifth + shimmer
        "tension_pulse": ([73.42, 110.0, 174.61, 220.0], 2.0),               # D minor low pulse + 120 BPM subtle tick
        "wonder_orchestral": ([65.41, 98.0, 146.83, 196.0, 293.66], 0.0),    # Csus2 warm documentary swell
        "dark_mystery": ([69.30, 103.83, 155.56, 207.65], 1.0),              # C# minor suspense drone
    }
    out: dict[str, Path] = {}
    for mood, (freqs, pulse) in specs.items():
        p = music_dir / f"{mood}.wav"
        if not p.exists() or p.stat().st_size < 10_000:
            l_ch, r_ch = _synth_pad_bed(freqs, duration_sec=20.0, pulse_hz=pulse)
            _write_stereo_bed(p, l_ch, r_ch)
        out[mood] = p
    return out


# ---------------------------------------------------------------------------
# Multi-layered CC0 procedural foley pack
# ---------------------------------------------------------------------------

FOLEY_NAMES: tuple[str, ...] = (
    "finger_snap",
    "knuckle_pop",
    "sub_reveal",
    "cloth_whoosh",
    "stopwatch_tick",
    "heartbeat_low",
    "tension_drone",
)


def _fft_bandpass(
    samples: np.ndarray,
    low_hz: float | None = None,
    high_hz: float | None = None,
    slope_oct: float = 0.25,
    sr: int = SAMPLE_RATE,
) -> np.ndarray:
    """Zero-phase FFT bandpass/lowpass/highpass with smooth raised-cosine edges."""
    n = len(samples)
    if n == 0:
        return samples.astype(np.float64)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    mask = np.ones_like(freqs, dtype=np.float64)
    if low_hz is not None and low_hz > 0.0:
        lo_start = low_hz * (2.0 ** (-slope_oct))
        lo_band = np.clip((freqs - lo_start) / max(low_hz - lo_start, 1e-6), 0.0, 1.0)
        mask *= 0.5 - 0.5 * np.cos(np.pi * lo_band)
    if high_hz is not None and high_hz > 0.0:
        hi_end = high_hz * (2.0 ** slope_oct)
        hi_band = np.clip((hi_end - freqs) / max(hi_end - high_hz, 1e-6), 0.0, 1.0)
        mask *= 0.5 - 0.5 * np.cos(np.pi * hi_band)
    spec = np.fft.rfft(samples.astype(np.float64)) * mask
    return np.fft.irfft(spec, n=n)


def _soft_saturate(samples: np.ndarray, drive: float = 1.45) -> np.ndarray:
    return np.tanh(samples * drive) / np.tanh(drive)


def _write_stereo_wav(path: Path, samples_l: np.ndarray, samples_r: np.ndarray, peak_norm: float = 0.85) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = max(float(np.max(np.abs(samples_l))), float(np.max(np.abs(samples_r))), 1e-6)
    stereo = np.stack([samples_l / peak * peak_norm, samples_r / peak * peak_norm], axis=-1).astype(np.float32)
    sf.write(str(path), stereo, SAMPLE_RATE, subtype="PCM_16")
    return path


def _gen_finger_snap(duration: float = 0.28) -> np.ndarray:
    """Fingertip slip crack (2-5kHz) + hollow palm-cavity slap (1.2k->240Hz) + 195Hz thump + micro room tail."""
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(101)

    # Layer 1: pre-slip skin friction + crisp fingertip crack (2-5 kHz)
    t_slip = np.maximum(0.0, t - 0.002)
    friction_env = (t >= 0.002) * np.exp(-t_slip * 420.0) * 0.22
    t_crack = np.maximum(0.0, t - 0.008)
    crack_env = (t >= 0.008) * np.minimum(1.0, t_crack / 0.0005) * np.exp(-t_crack * 310.0)
    crack_noise = _fft_bandpass(rng.normal(0.0, 1.0, n), 2000.0, 5200.0)
    layer_crack = crack_noise * (friction_env + crack_env * 1.15)

    # Layer 2: hollow palm-cavity resonance slap (1200 Hz -> 240 Hz)
    t_slap = np.maximum(0.0, t - 0.010)
    active_slap = (t >= 0.010).astype(np.float64)
    slap_freq = 240.0 + 960.0 * np.exp(-t_slap * 135.0)
    slap_phase = 2.0 * np.pi * np.cumsum(slap_freq) / SAMPLE_RATE
    slap_tone = (
        0.78 * np.sin(slap_phase)
        + 0.34 * np.sin(2.05 * slap_phase + 0.4) * np.exp(-t_slap * 90.0)
    )
    slap_noise = _fft_bandpass(rng.normal(0.0, 1.0, n), 780.0, 2600.0) * 0.72
    slap_env = active_slap * np.minimum(1.0, t_slap / 0.0008) * np.exp(-t_slap * 62.0)
    layer_slap = _soft_saturate((slap_tone + slap_noise) * slap_env, drive=1.6) * 1.15

    # Layer 3: 195 Hz palm/body thump
    thump_freq = 182.0 + 38.0 * np.exp(-t_slap * 110.0)
    thump_phase = 2.0 * np.pi * np.cumsum(thump_freq) / SAMPLE_RATE
    layer_thump = active_slap * np.sin(thump_phase) * np.exp(-t_slap * 52.0) * 0.55

    dry = layer_crack + layer_slap + layer_thump

    # Layer 4: micro room slap tail (early taps + diffused low-passed air)
    room = np.zeros(n, dtype=np.float64)
    for delay_ms, gain in ((11.0, 0.14), (19.0, 0.09), (31.0, 0.055), (47.0, 0.035), (71.0, 0.02)):
        shift = int(SAMPLE_RATE * delay_ms / 1000.0)
        if shift < n:
            room[shift:] += dry[: n - shift] * gain
    room = _fft_bandpass(room, 280.0, 3800.0)
    diffuse = _fft_bandpass(rng.normal(0.0, 1.0, n), 360.0, 3200.0) * active_slap * np.exp(-t_slap * 24.0) * 0.045

    out = dry + room + diffuse
    fade = int(SAMPLE_RATE * 0.015)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out


def _gen_knuckle_pop(duration: float = 0.22) -> np.ndarray:
    """Clean synovial cavity cavitation pop with soft tissue click."""
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(202)

    # Subtle soft-tissue tug click before the pop
    t_pre = np.maximum(0.0, t - 0.004)
    pre_click = (
        (t >= 0.004)
        * _fft_bandpass(rng.normal(0.0, 1.0, n), 1800.0, 4400.0)
        * np.exp(-t_pre * 450.0)
        * 0.18
    )

    # Primary cavitation cavity pop (sharp pitch collapse 1650 Hz -> 420 Hz)
    t_pop = np.maximum(0.0, t - 0.010)
    act = (t >= 0.010).astype(np.float64)
    f_pop = 420.0 + 1230.0 * np.exp(-t_pop * 260.0)
    phase = 2.0 * np.pi * np.cumsum(f_pop) / SAMPLE_RATE
    pop_body = (
        0.85 * np.sin(phase) * np.exp(-t_pop * 110.0)
        + 0.45 * np.sin(2.0 * np.pi * 310.0 * t_pop) * np.exp(-t_pop * 85.0)
        + 0.28 * np.sin(2.0 * np.pi * 890.0 * t_pop) * np.exp(-t_pop * 170.0)
    )
    pop_snap = _fft_bandpass(rng.normal(0.0, 1.0, n), 900.0, 4600.0) * np.exp(-t_pop * 320.0) * 0.65

    # Faint sympathetic micro-tick 14ms later
    t_sym = np.maximum(0.0, t - 0.026)
    sym = (
        (t >= 0.026)
        * (
            np.sin(2.0 * np.pi * 640.0 * t_sym) * np.exp(-t_sym * 190.0) * 0.20
            + _fft_bandpass(rng.normal(0.0, 1.0, n), 1600.0, 4000.0) * np.exp(-t_sym * 360.0) * 0.12
        )
    )

    out = pre_click + act * _soft_saturate(pop_body + pop_snap, drive=1.5) + sym
    fade = int(SAMPLE_RATE * 0.012)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out


def _gen_sub_reveal(duration: float = 1.65) -> np.ndarray:
    """Punchy 95Hz -> 34Hz cinema sub drop with gentle harmonic warmth."""
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(303)

    freq = 34.0 + (95.0 - 34.0) * np.exp(-t * 3.8)
    phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE

    sub_raw = np.sin(phase) + 0.22 * np.sin(2.0 * phase) * np.exp(-t * 1.4) + 0.08 * np.sin(3.0 * phase) * np.exp(-t * 2.2)
    warm = _fft_bandpass(_soft_saturate(sub_raw, drive=1.65), 24.0, 290.0)

    attack = np.minimum(1.0, t / 0.012)
    body_env = attack * np.exp(-t * 1.65)
    knock = _fft_bandpass(rng.normal(0.0, 1.0, n), 110.0, 520.0) * attack * np.exp(-t * 58.0) * 0.22

    out = warm * body_env + knock
    fade = int(SAMPLE_RATE * 0.06)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out


def _gen_cloth_whoosh(duration: float = 0.42) -> tuple[np.ndarray, np.ndarray]:
    """Band-filtered air whip with stereo-feel left-to-right sweep."""
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    u = t / duration
    rng = np.random.default_rng(404)

    base_noise_l = rng.normal(0.0, 1.0, n)
    base_noise_r = rng.normal(0.0, 1.0, n)

    # Smooth overlapping spectral bands sweep low -> bright whip -> settle
    bands = [
        (220.0, 650.0, 0.20, 0.22),
        (550.0, 1300.0, 0.42, 0.20),
        (1100.0, 2600.0, 0.56, 0.18),
        (2200.0, 4800.0, 0.64, 0.16),
    ]
    air_l = np.zeros(n, dtype=np.float64)
    air_r = np.zeros(n, dtype=np.float64)
    for lo, hi, center, width in bands:
        w = np.exp(-0.5 * ((u - center) / width) ** 2)
        air_l += _fft_bandpass(base_noise_l, lo, hi) * w
        air_r += _fft_bandpass(base_noise_r, lo, hi) * w

    # Subtle fabric flutter layer
    flutter = 0.72 + 0.28 * np.sin(2.0 * np.pi * 17.0 * t)
    cloth_l = _fft_bandpass(base_noise_l, 1600.0, 5200.0) * flutter * 0.25
    cloth_r = _fft_bandpass(base_noise_r, 1600.0, 5200.0) * flutter * 0.25

    env = np.sin(np.pi * u) ** 1.75
    pan = 0.18 + 0.64 * u  # smooth left -> right motion (stays balanced, never hard-muted)
    gain_l = np.cos(pan * np.pi * 0.5)
    gain_r = np.sin(pan * np.pi * 0.5)

    out_l = (air_l + cloth_l) * env * gain_l
    out_r = (air_r + cloth_r) * env * gain_r
    fade = int(SAMPLE_RATE * 0.015)
    out_l[-fade:] *= np.linspace(1.0, 0.0, fade)
    out_r[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out_l, out_r


def _gen_stopwatch_tick(duration: float = 0.24) -> np.ndarray:
    """Crisp mechanical precision escapement double-tick."""
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(505)

    def _escapement_impulse(onset: float, scale: float, bright: float) -> np.ndarray:
        dt = np.maximum(0.0, t - onset)
        act = (t >= onset).astype(np.float64)
        ping = (
            0.50 * np.sin(2.0 * np.pi * 3420.0 * dt) * np.exp(-dt * 260.0)
            + 0.35 * np.sin(2.0 * np.pi * (5840.0 * bright) * dt) * np.exp(-dt * 340.0)
            + 0.20 * np.sin(2.0 * np.pi * (8120.0 * bright) * dt) * np.exp(-dt * 420.0)
        )
        click = _fft_bandpass(rng.normal(0.0, 1.0, n), 2400.0, 9200.0) * np.exp(-dt * 520.0) * 0.90
        return act * (ping + click) * scale

    tick_1 = _escapement_impulse(0.014, 1.00, 1.00)
    tick_bounce = _escapement_impulse(0.021, 0.20, 0.94)
    tick_2 = _escapement_impulse(0.098, 0.72, 0.89)

    out = _fft_bandpass(tick_1 + tick_bounce + tick_2, 680.0, 11000.0)
    fade = int(SAMPLE_RATE * 0.010)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out


def _gen_heartbeat_low(duration: float = 0.95) -> np.ndarray:
    """Realistic lub-dub organic 52-68Hz cardiac thump."""
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(606)

    def _thump(onset: float, f_start: float, f_end: float, decay: float, amp: float) -> np.ndarray:
        dt = np.maximum(0.0, t - onset)
        act = (t >= onset).astype(np.float64)
        freq = f_end + (f_start - f_end) * np.exp(-dt * 28.0)
        phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
        attack = np.minimum(1.0, dt / 0.016)
        env = act * attack * np.exp(-dt * decay)
        tone = np.sin(phase) + 0.22 * np.sin(2.0 * phase) * np.exp(-dt * decay * 0.9)
        chest = _fft_bandpass(rng.normal(0.0, 1.0, n), 55.0, 145.0) * 0.35
        return (tone + chest) * env * amp

    lub = _thump(0.06, f_start=64.0, f_end=52.0, decay=13.5, amp=1.00)
    dub = _thump(0.31, f_start=68.0, f_end=56.0, decay=17.5, amp=0.72)

    out = _fft_bandpass(_soft_saturate(lub + dub, drive=1.3), 26.0, 210.0)
    fade = int(SAMPLE_RATE * 0.04)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out


def _gen_tension_drone(duration: float = 20.0) -> tuple[np.ndarray, np.ndarray]:
    """Steady low harmonic bed with ultra-tight dynamic variance (LRA <= 2 LU when mixed behind voice)."""
    n = int(SAMPLE_RATE * duration)
    t = np.linspace(0.0, duration, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(707)

    # Dark D-minor / suspended low harmonic cluster, integer-cycle snapped for click-free loop
    partials = [
        (55.00, 1.00),
        (82.41, 0.62),
        (110.00, 0.45),
        (116.54, 0.22),
        (164.81, 0.20),
    ]
    l_ch = np.zeros(n, dtype=np.float64)
    r_ch = np.zeros(n, dtype=np.float64)
    for idx, (f, weight) in enumerate(partials):
        f_loop = max(1.0, round(f * duration) / duration)
        # Fixed subtle stereo phase/level spread prevents mono beating cancellation & keeps LRA <= 2 LU
        phase_l = idx * 0.55
        phase_r = phase_l + (0.28 if idx >= 2 else 0.08)
        pan_w = 0.0 if idx < 2 else (0.12 if idx % 2 == 0 else -0.12)
        l_ch += weight * (1.0 + pan_w) * np.sin(2.0 * np.pi * f_loop * t + phase_l)
        r_ch += weight * (1.0 - pan_w) * np.sin(2.0 * np.pi * f_loop * t + phase_r)

    # Periodic FFT-filtered low air bed for subtle evolving organic movement
    air_l = _fft_bandpass(rng.normal(0.0, 1.0, n), 70.0, 220.0)
    air_r = _fft_bandpass(rng.normal(0.0, 1.0, n), 70.0, 220.0)
    air_rms = max(float(np.sqrt(np.mean(air_l ** 2))), 1e-6)
    l_ch += air_l / air_rms * 0.14
    r_ch += air_r / air_rms * 0.14

    # Ultra-gentle evolving shimmer kept within +/-5% (~0.45 dB) so LRA stays well below 2 LU
    mod_l = 0.95 + 0.05 * np.sin(2.0 * np.pi * (1.0 / duration) * t)
    mod_r = 0.95 + 0.05 * np.sin(2.0 * np.pi * (1.0 / duration) * t + 0.6)
    l_ch *= mod_l
    r_ch *= mod_r

    # Short click-free RMS-preserving safety taper (10 ms)
    fade = int(SAMPLE_RATE * 0.01)
    env = np.linspace(0.0, 1.0, fade)
    l_ch[:fade] *= env
    r_ch[:fade] *= env
    l_ch[-fade:] *= env[::-1]
    r_ch[-fade:] *= env[::-1]
    return l_ch, r_ch


def ensure_foley_pack(sfx_dir: Path) -> dict[str, Path]:
    """Ensure multi-layered CC0 procedural foley WAVs exist (idempotent; preserves existing files)."""
    sfx_dir.mkdir(parents=True, exist_ok=True)
    mono_generators = {
        "finger_snap": _gen_finger_snap,
        "knuckle_pop": _gen_knuckle_pop,
        "sub_reveal": _gen_sub_reveal,
        "stopwatch_tick": _gen_stopwatch_tick,
        "heartbeat_low": _gen_heartbeat_low,
    }
    stereo_generators = {
        "cloth_whoosh": (_gen_cloth_whoosh, 0.85),
        "tension_drone": (_gen_tension_drone, 0.65),
    }

    out: dict[str, Path] = {}
    for name in FOLEY_NAMES:
        wav_path = sfx_dir / f"{name}.wav"
        if not wav_path.exists() or wav_path.stat().st_size == 0:
            if name in mono_generators:
                _write_mono_wav(wav_path, mono_generators[name]())
            else:
                fn, peak_norm = stereo_generators[name]
                l_ch, r_ch = fn()
                _write_stereo_wav(wav_path, l_ch, r_ch, peak_norm=peak_norm)
        out[name] = wav_path
    return out
