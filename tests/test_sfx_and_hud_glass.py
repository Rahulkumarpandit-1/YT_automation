"""Tests for procedural CC0 foley synthesis and Editorial Frosted-Glass HUD specs."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import soundfile as sf

from creatoros.hud_glass import (
    GLASS_HUD_JS_SNIPPET,
    HudCard,
    contrast_ratio,
    validate_hud_card_layout,
)
from creatoros.models import SFXType
from creatoros.sfx import FOLEY_NAMES, ensure_foley_pack, ensure_sfx_pack


def test_ensure_sfx_pack_produces_all_sfx_types(tmp_path: Path) -> None:
    sfx_dir = tmp_path / "sfx"
    paths = ensure_sfx_pack(sfx_dir)

    expected_types = [t for t in SFXType if t != SFXType.NONE]
    assert set(paths.keys()) == set(expected_types)
    for sfx_type in expected_types:
        wav_path = paths[sfx_type]
        assert wav_path.exists()
        data, sr = sf.read(str(wav_path), dtype="float32")
        assert sr in (44100, 48000)
        assert data.size > 0
        assert np.all(np.isfinite(data))
        assert float(np.max(np.abs(data))) < 1.0


def test_ensure_foley_pack_quality_and_idempotency(tmp_path: Path) -> None:
    foley_dir = tmp_path / "foley"
    paths = ensure_foley_pack(foley_dir)

    expected = {
        "finger_snap",
        "knuckle_pop",
        "sub_reveal",
        "cloth_whoosh",
        "stopwatch_tick",
        "heartbeat_low",
        "tension_drone",
    }
    assert set(FOLEY_NAMES) == expected
    assert set(paths.keys()) == expected

    mtimes: dict[str, int] = {}
    for name in expected:
        wav_path = paths[name]
        assert wav_path.exists()
        data, sr = sf.read(str(wav_path), dtype="float32")
        assert sr in (44100, 48000)
        assert data.size > 0
        assert np.all(np.isfinite(data)), f"{name} contains non-finite samples"

        peak = float(np.max(np.abs(data)))
        rms = float(np.sqrt(np.mean(np.square(data))))
        assert 0.25 <= peak <= 0.95, f"{name} unexpected peak={peak}"
        assert rms >= 0.02, f"{name} RMS too quiet ({rms})"
        mtimes[name] = wav_path.stat().st_mtime_ns

    # Spatial/bed sounds are stereo PCM_16
    whoosh_data, _ = sf.read(str(paths["cloth_whoosh"]), dtype="float32")
    assert whoosh_data.ndim == 2 and whoosh_data.shape[1] == 2

    drone_data, drone_sr = sf.read(str(paths["tension_drone"]), dtype="float32")
    assert drone_data.ndim == 2 and drone_data.shape[1] == 2
    # Check low dynamic variance on tension_drone (1-second window RMS spread well under 2 dB / LU)
    win = drone_sr
    mono = np.mean(drone_data, axis=1)
    win_rms = [
        float(np.sqrt(np.mean(np.square(mono[i : i + win]))))
        for i in range(0, len(mono) - win + 1, win)
    ]
    spread_db = 20.0 * math.log10(max(win_rms) / max(min(win_rms), 1e-6))
    assert spread_db <= 2.0, f"tension_drone RMS spread too wide: {spread_db:.2f} dB"

    # Idempotency: preserve existing files untouched
    paths_second = ensure_foley_pack(foley_dir)
    assert paths_second == paths
    for name in expected:
        assert paths_second[name].stat().st_mtime_ns == mtimes[name]

    # Custom user file is preserved
    custom_snap = foley_dir / "finger_snap.wav"
    custom_snap.write_bytes(b"custom-snap-bytes")
    ensure_foley_pack(foley_dir)
    assert custom_snap.read_bytes() == b"custom-snap-bytes"


def test_validate_hud_card_layout_accepts_valid_cards() -> None:
    card = HudCard(
        eyebrow="PRESSURE DEPTH",
        value="12,500 FT",
        accent="#38bdf8",
        progress=0.72,
        card_y=1180,
    )
    ok, errors = validate_hud_card_layout(card)
    assert ok is True
    assert errors == []

    # Small badge explicitly allowed above y=900
    badge = HudCard(
        eyebrow="LIVE",
        value="REC 60FPS",
        accent="#38bdf8",
        progress=1.0,
        card_y=110,
        card_w=320,
        card_h=84,
        is_small_badge=True,
    )
    ok_badge, badge_errors = validate_hud_card_layout(badge)
    assert ok_badge is True
    assert badge_errors == []

    # Drop-in JS snippet exports expected helper function and styling cues
    assert "function drawGlassHudCard(hctx, cfg, W, H)" in GLASS_HUD_JS_SNIPPET
    assert "#38bdf8" in GLASS_HUD_JS_SNIPPET
    assert contrast_ratio("#f8fafc", "#0b1220") >= 4.5


def test_validate_hud_card_layout_catches_violations() -> None:
    # 1. Subtitle safe-band overlap
    overlap_card = HudCard(eyebrow="TIME", value="00:42", card_y=1410)
    ok, errors = validate_hud_card_layout(overlap_card, frame_w=1080, frame_h=1920, subtitle_top_y=1510)
    assert ok is False
    assert any("subtitle overlap" in e for e in errors)

    # 2. Top-banner violation
    banner_card = HudCard(eyebrow="ALERT", value="PHASE 01", card_y=220)
    ok, errors = validate_hud_card_layout(banner_card)
    assert ok is False
    assert any("top-banner violation" in e for e in errors)

    # 3. Low-contrast text & accent
    low_contrast_card = HudCard(
        eyebrow="DEPTH",
        value="4,000 M",
        accent="#1e293b",
        text_color="#1e293b",
        eyebrow_color="#334155",
        bg_color="#0b1220",
        card_y=1180,
    )
    ok, errors = validate_hud_card_layout(low_contrast_card)
    assert ok is False
    assert any("low contrast for text_color" in e for e in errors)
    assert any("low contrast for eyebrow_color" in e for e in errors)
    assert any("low contrast for accent" in e for e in errors)

    # 4. Empty text & out-of-range progress / excessive length
    empty_card = HudCard(eyebrow="   ", value="", progress=1.4, card_y=1180)
    ok, errors = validate_hud_card_layout(empty_card)
    assert ok is False
    assert any("eyebrow must not be empty" in e for e in errors)
    assert any("value must not be empty" in e for e in errors)
    assert any("progress" in e for e in errors)

    long_card = HudCard(
        eyebrow="X" * 40,
        value="1234567890" * 4,
        card_y=1180,
    )
    ok, errors = validate_hud_card_layout(long_card)
    assert ok is False
    assert any("eyebrow too long" in e for e in errors)
    assert any("value too long" in e for e in errors)
