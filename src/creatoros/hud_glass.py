"""Reusable Editorial Frosted-Glass Telemetry Card specification & layout validator.

Enforces clean vertical framing for 9:16 shorts:
- NO bulky top banners (`card_y >= 900` unless explicitly marked as a small badge)
- NO boxes behind bottom subtitles (strict clearance above `subtitle_top_y`)
- WCAG AA contrast (`>= 4.5:1` for text readouts, `>= 3.0:1` for graphical accents)
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re

_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

DEFAULT_SAFE_AREA: tuple[int, int, int, int] = (72, 900, 1008, 1490)
DEFAULT_SUBTITLE_TOP_Y: int = 1510


@dataclass(frozen=True)
class HudCard:
    """Compact editorial frosted-glass telemetry card specification."""

    eyebrow: str
    value: str
    accent: str = "#38bdf8"
    progress: float = 0.0
    card_y: int = 1180
    safe_area: tuple[int, int, int, int] = DEFAULT_SAFE_AREA
    card_w: int = 560
    card_h: int = 148
    is_small_badge: bool = False
    bg_color: str = "#0b1220"
    text_color: str = "#f8fafc"
    eyebrow_color: str = "#cbd5e1"
    segments: int = 12


def _parse_hex_rgb(color: str) -> tuple[int, int, int]:
    """Parse `#RGB`, `#RRGGBB`, or `#RRGGBBAA` into an (R, G, B) integer tuple."""
    s = color.strip()
    if not _HEX_RE.match(s):
        raise ValueError(f"Invalid hex color: {color!r}")
    hex_body = s[1:]
    if len(hex_body) == 3:
        r, g, b = (int(ch * 2, 16) for ch in hex_body)
    else:
        r = int(hex_body[0:2], 16)
        g = int(hex_body[2:4], 16)
        b = int(hex_body[4:6], 16)
    return r, g, b


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 relative luminance for an sRGB (0..255) triple."""
    channels = []
    for c in rgb:
        srgb = c / 255.0
        lin = srgb / 12.92 if srgb <= 0.03928 else ((srgb + 0.055) / 1.055) ** 2.4
        channels.append(lin)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Compute WCAG 2.1 contrast ratio between two hex colors (1.0 .. 21.0)."""
    l1 = _relative_luminance(_parse_hex_rgb(fg_hex))
    l2 = _relative_luminance(_parse_hex_rgb(bg_hex))
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


def validate_hud_card_layout(
    card: HudCard,
    frame_w: int = 1080,
    frame_h: int = 1920,
    subtitle_top_y: int = DEFAULT_SUBTITLE_TOP_Y,
) -> tuple[bool, list[str]]:
    """Validate an Editorial Glass HUD card against safe-area, subtitle, banner, and contrast rules."""
    errors: list[str] = []

    eyebrow = card.eyebrow.strip()
    value = card.value.strip()

    if not eyebrow:
        errors.append("eyebrow must not be empty")
    elif len(eyebrow) > 32:
        errors.append(f"eyebrow too long ({len(eyebrow)} > 32 chars)")

    if not value:
        errors.append("value must not be empty")
    elif len(value) > 28:
        errors.append(f"value too long ({len(value)} > 28 chars)")

    if not math.isfinite(card.progress) or not (0.0 <= card.progress <= 1.0):
        errors.append(f"progress must be finite in [0.0, 1.0], got {card.progress!r}")

    if card.segments < 1 or card.segments > 32:
        errors.append(f"segments must be in [1, 32], got {card.segments}")

    if card.card_w <= 0 or card.card_h <= 0:
        errors.append(f"card dimensions must be positive, got {card.card_w}x{card.card_h}")

    if frame_w <= 0 or frame_h <= 0:
        errors.append(f"frame dimensions must be positive, got {frame_w}x{frame_h}")
        return False, errors

    max_banner_w = int(frame_w * 0.85)
    if card.card_w > max_banner_w:
        errors.append(f"card_w {card.card_w} exceeds compact telemetry limit ({max_banner_w}px)")

    safe_l, safe_t, safe_r, safe_b = card.safe_area
    if not (0 <= safe_l < safe_r <= frame_w and 0 <= safe_t < safe_b <= frame_h):
        errors.append(f"safe_area {card.safe_area} is out of frame bounds ({frame_w}x{frame_h})")
    elif card.card_w > (safe_r - safe_l):
        errors.append(f"card_w {card.card_w} exceeds safe_area width {safe_r - safe_l}")

    min_top_y = int(round(900 * frame_h / 1920))
    if card.is_small_badge:
        if card.card_w > int(frame_w * 0.42) or card.card_h > 96:
            errors.append(
                f"is_small_badge card ({card.card_w}x{card.card_h}) exceeds small-badge limit "
                f"({int(frame_w * 0.42)}x96)"
            )
        if card.card_y < 64:
            errors.append(f"card_y {card.card_y} too close to top edge (< 64px)")
    else:
        if card.card_y < min_top_y:
            errors.append(
                f"top-banner violation: card_y={card.card_y} < {min_top_y} (set is_small_badge=True for small badges)"
            )
        if card.card_y < safe_t:
            errors.append(f"card_y={card.card_y} is above safe_area top={safe_t}")

    card_bottom = card.card_y + card.card_h
    subtitle_clearance = 20
    if card_bottom > subtitle_top_y - subtitle_clearance:
        errors.append(
            f"subtitle overlap: card bottom={card_bottom} invades bottom subtitle safe band "
            f"(subtitle_top_y={subtitle_top_y}, min clearance={subtitle_clearance}px)"
        )
    if card_bottom > safe_b:
        errors.append(f"card bottom={card_bottom} exceeds safe_area bottom={safe_b}")
    if card_bottom > frame_h:
        errors.append(f"card bottom={card_bottom} exceeds frame height={frame_h}")

    # Contrast validation (WCAG AA: >= 4.5 for text, >= 3.0 for accent UI chrome)
    bg_valid = True
    try:
        _parse_hex_rgb(card.bg_color)
    except ValueError:
        bg_valid = False
        errors.append(f"invalid bg_color: {card.bg_color!r}")

    if bg_valid:
        for field_name, fg, min_ratio in (
            ("text_color", card.text_color, 4.5),
            ("eyebrow_color", card.eyebrow_color, 4.5),
            ("accent", card.accent, 3.0),
        ):
            try:
                ratio = contrast_ratio(fg, card.bg_color)
            except ValueError:
                errors.append(f"invalid {field_name}: {fg!r}")
                continue
            if ratio < min_ratio:
                errors.append(
                    f"low contrast for {field_name} ({fg} on {card.bg_color}): "
                    f"{ratio:.2f} < {min_ratio:.1f}"
                )

    return len(errors) == 0, errors


GLASS_HUD_JS_SNIPPET = r"""
/**
 * Draw an Editorial Frosted-Glass Telemetry Card on a 2D HUD canvas overlay.
 * Reusable across Three.js / Playwright vertical renders without bulky top banners
 * or boxes behind the bottom subtitle safe band.
 *
 * @param {CanvasRenderingContext2D} hctx
 * @param {Object} cfg
 * @param {string} cfg.eyebrow        Short uppercase telemetry label
 * @param {string} cfg.value          Crisp tabular readout
 * @param {string} [cfg.accent]       Hairline border & energy bar accent (default '#38bdf8')
 * @param {number} [cfg.progress]     0..1 fill ratio for the segmented bar
 * @param {number} [cfg.card_y]       Top Y in canvas px (defaults to ~0.615 * H)
 * @param {number} [cfg.card_w]       Card width in px (defaults to ~0.52 * W)
 * @param {number} [cfg.card_h]       Card height in px (defaults to 148 scaled to H/1920)
 * @param {number} [cfg.segments]     Segment count for slim energy bar (default 12)
 * @param {number} [cfg.opacity]      Overall opacity 0..1 (default 1)
 * @param {number} W                  Canvas width
 * @param {number} H                  Canvas height
 */
function drawGlassHudCard(hctx, cfg, W, H) {
  if (!hctx || !cfg) return null;
  const scale = H / 1920;
  const opacity = cfg.opacity === undefined ? 1.0 : Math.max(0, Math.min(1, cfg.opacity));
  if (opacity <= 0.005) return null;

  const eyebrow = String(cfg.eyebrow || "").trim().toUpperCase();
  const value = String(cfg.value || "").trim();
  const accent = cfg.accent || "#38bdf8";
  const progress = Math.max(0, Math.min(1, Number.isFinite(cfg.progress) ? cfg.progress : 0));
  const segments = Math.max(1, Math.min(32, Math.round(cfg.segments || 12)));

  const cardW = Math.round(cfg.card_w || Math.min(580 * scale, W * 0.72));
  const cardH = Math.round(cfg.card_h || 148 * scale);
  const subtitleGuardY = Math.round(H * (1490 / 1920));
  const rawY = cfg.card_y !== undefined ? cfg.card_y : Math.round(H * (1180 / 1920));
  const cardY = Math.min(rawY, subtitleGuardY - cardH);
  const cardX = Math.round((W - cardW) * 0.5);
  const radius = Math.round(22 * scale);
  const padX = Math.round(28 * scale);

  const traceRoundRect = (ctx, x, y, w, h, r) => {
    const rr = Math.min(r, w * 0.5, h * 0.5);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  };

  hctx.save();
  hctx.globalAlpha = opacity;

  // Soft elevation shadow
  hctx.shadowColor = "rgba(2, 6, 23, 0.55)";
  hctx.shadowBlur = 28 * scale;
  hctx.shadowOffsetY = 12 * scale;
  traceRoundRect(hctx, cardX, cardY, cardW, cardH, radius);
  hctx.fillStyle = "rgba(11, 18, 32, 0.76)";
  hctx.fill();

  // Frosted specular sheen gradient inside card
  hctx.shadowColor = "transparent";
  hctx.shadowBlur = 0;
  hctx.shadowOffsetY = 0;
  const sheen = hctx.createLinearGradient(cardX, cardY, cardX, cardY + cardH);
  sheen.addColorStop(0.0, "rgba(255, 255, 255, 0.11)");
  sheen.addColorStop(0.38, "rgba(255, 255, 255, 0.03)");
  sheen.addColorStop(1.0, "rgba(15, 23, 42, 0.22)");
  traceRoundRect(hctx, cardX, cardY, cardW, cardH, radius);
  hctx.fillStyle = sheen;
  hctx.fill();

  // Crisp 1.5px cyan hairline border
  hctx.lineWidth = Math.max(1.25, 1.5 * scale);
  hctx.strokeStyle = accent;
  hctx.globalAlpha = opacity * 0.78;
  traceRoundRect(hctx, cardX, cardY, cardW, cardH, radius);
  hctx.stroke();

  // Subtle top inner glass reflection line
  hctx.globalAlpha = opacity * 0.35;
  hctx.beginPath();
  hctx.moveTo(cardX + radius, cardY + 2 * scale);
  hctx.lineTo(cardX + cardW - radius, cardY + 2 * scale);
  hctx.strokeStyle = "#f8fafc";
  hctx.lineWidth = Math.max(1, scale);
  hctx.stroke();

  hctx.globalAlpha = opacity;

  // Eyebrow dot + label
  const dotR = 4.5 * scale;
  const eyebrowY = cardY + Math.round(36 * scale);
  hctx.beginPath();
  hctx.arc(cardX + padX + dotR, eyebrowY - 1 * scale, dotR, 0, Math.PI * 2);
  hctx.fillStyle = accent;
  hctx.shadowColor = accent;
  hctx.shadowBlur = 10 * scale;
  hctx.fill();
  hctx.shadowBlur = 0;

  hctx.textAlign = "left";
  hctx.textBaseline = "middle";
  hctx.fillStyle = "#cbd5e1";
  hctx.font = `600 ${Math.round(20 * scale)}px "Inter", "JetBrains Mono", system-ui, sans-serif`;
  hctx.fillText(eyebrow, cardX + padX + Math.round(18 * scale), eyebrowY);

  // Tabular bold primary readout
  const valueY = cardY + Math.round(80 * scale);
  hctx.fillStyle = "#f8fafc";
  hctx.font = `800 ${Math.round(48 * scale)}px "JetBrains Mono", "Inter", ui-monospace, system-ui, sans-serif`;
  hctx.fillText(value, cardX + padX, valueY, cardW - padX * 2);

  // Slim segmented energy bar
  const barX = cardX + padX;
  const barY = cardY + cardH - Math.round(28 * scale);
  const barW = cardW - padX * 2;
  const barH = Math.max(4, Math.round(8 * scale));
  const gap = Math.max(3, Math.round(6 * scale));
  const segW = (barW - gap * (segments - 1)) / segments;
  const litCount = Math.round(progress * segments);

  for (let i = 0; i < segments; i++) {
    const sx = barX + i * (segW + gap);
    traceRoundRect(hctx, sx, barY, segW, barH, barH * 0.5);
    if (i < litCount) {
      hctx.fillStyle = accent;
      hctx.shadowColor = accent;
      hctx.shadowBlur = 6 * scale;
      hctx.fill();
      hctx.shadowBlur = 0;
    } else {
      hctx.fillStyle = "rgba(148, 163, 184, 0.24)";
      hctx.fill();
    }
  }

  hctx.restore();
  return { x: cardX, y: cardY, w: cardW, h: cardH, bottom: cardY + cardH };
}
""".strip()
