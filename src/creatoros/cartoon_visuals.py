"""30fps 3D Cel-Shaded Cartoon & Cutaway World Engine (Three.js WebGL -> FFmpeg pipe)."""

from __future__ import annotations

import base64
from collections.abc import Callable
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from creatoros.config import Settings
from creatoros.ffmpeg_utils import h264_encoder_args
from creatoros.models import (
    AlignedBeat,
    AspectRatio,
    VideoScript,
)

_THREE_JS_PATH = Path(__file__).parent / "vendor" / "three.min.js"
_THREE_JS_SRC = _THREE_JS_PATH.read_text(encoding="utf-8") if _THREE_JS_PATH.exists() else ""
_GLTF_LOADER_PATH = Path(__file__).parent / "vendor" / "GLTFLoader.js"
_GLTF_LOADER_SRC = _GLTF_LOADER_PATH.read_text(encoding="utf-8") if _GLTF_LOADER_PATH.exists() else ""


def compute_frame_rms(
    wav_path: Path,
    *,
    fps: int = 30,
    total_duration: float | None = None,
    aligned_beats: list[AlignedBeat] | None = None,
) -> list[float]:
    """Compute word-gated normalized speech energy [0.0 .. 1.0] for smooth viseme lip-sync."""
    if not wav_path.exists():
        n = max(1, int(round((total_duration or 1.0) * fps)))
        return [0.0] * n

    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    dur = total_duration or (len(data) / float(sr))
    n_frames = max(1, int(round(dur * fps)))
    samples_per_frame = max(1, int(sr / fps))

    # Build word-active mask so pauses stay closed cleanly instead of chattering
    word_spans: list[tuple[float, float]] = []
    if aligned_beats:
        for ab in aligned_beats:
            for w in ab.words:
                word_spans.append((max(0.0, w.start - 0.025), w.end + 0.025))

    rms_vals: list[float] = []
    for f in range(n_frames):
        t_sec = f / float(fps)
        if word_spans and not any(s <= t_sec <= e for s, e in word_spans):
            rms_vals.append(0.0)
            continue
        s0 = f * samples_per_frame
        s1 = min(len(data), s0 + samples_per_frame)
        if s0 >= len(data):
            rms_vals.append(0.0)
        else:
            chunk = data[s0:s1]
            rms_vals.append(float(np.sqrt(np.mean(chunk * chunk))))

    arr = np.asarray(rms_vals, dtype=np.float32)
    ref = float(np.percentile(arr, 95)) if len(arr) else 1.0
    ref = max(ref, 1e-4)
    norm = np.clip((arr - ref * 0.08) / (ref * 0.92), 0.0, 1.0)
    out: list[float] = []
    prev = 0.0
    for idx, v in enumerate(norm.tolist()):
        t_sec = idx / float(fps)
        # Phonetic syllable envelope creates realistic jaw close/open vowel transitions instead of flat buzzing
        syllable_wave = 0.72 + 0.28 * float(np.sin(t_sec * 24.5))
        shaped = float(v) * syllable_wave
        sm = prev * 0.38 + shaped * 0.62 if word_spans else prev * 0.35 + shaped * 0.65
        if word_spans and sm < 0.12:
            sm = 0.0
        out.append(round(min(1.0, max(0.0, sm)), 3))
        prev = sm
    return out


_STAGE_BODY = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * { margin: 0; padding: 0; }
  html, body { width: 100%; height: 100%; overflow: hidden; background: #0b1120; }
  #gl { position: absolute; left: -9999px; top: -9999px; }
  #stage { display: block; width: 1080px; height: 1920px; }
</style>
__THREE_SCRIPT__
__GLTF_LOADER_SCRIPT__
</head>
<body>
<canvas id="gl" width="1080" height="1920"></canvas>
<canvas id="stage" width="1080" height="1920"></canvas>
<script>
const glCanvas = document.getElementById('gl');
const stageCanvas = document.getElementById('stage');
const ctx = stageCanvas.getContext('2d');
const INK = '#141824';

let glContextLost = false;
glCanvas.addEventListener('webglcontextlost', (e) => {
  e.preventDefault();
  glContextLost = true;
}, false);
glCanvas.addEventListener('webglcontextrestored', () => {
  glContextLost = false;
}, false);

const renderer = new THREE.WebGLRenderer({ canvas: glCanvas, antialias: true, preserveDrawingBuffer: true });
renderer.setSize(1080, 1920, false);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.outputEncoding = THREE.sRGBEncoding;

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1080 / 1920, 0.1, 160);

// 3-tone crisp cel-shading gradient map
const gradData = new Uint8Array([92, 92, 92, 255, 188, 188, 188, 255, 255, 255, 255, 255]);
const toonGrad = new THREE.DataTexture(gradData, 3, 1, THREE.RGBAFormat);
toonGrad.minFilter = THREE.NearestFilter;
toonGrad.magFilter = THREE.NearestFilter;
toonGrad.needsUpdate = true;

const charGradData = new Uint8Array([188, 188, 188, 255, 255, 255, 255, 255]);
const charToonGrad = new THREE.DataTexture(charGradData, 2, 1, THREE.RGBAFormat);
charToonGrad.minFilter = THREE.NearestFilter;
charToonGrad.magFilter = THREE.NearestFilter;
charToonGrad.needsUpdate = true;

const outlineMat = new THREE.MeshBasicMaterial({ color: 0x090b10, side: THREE.BackSide });
const inkLimbMat = new THREE.MeshBasicMaterial({ color: 0x0b0f17 });

const maxAniso = Math.min(8, (renderer.capabilities && renderer.capabilities.getMaxAnisotropy ? renderer.capabilities.getMaxAnisotropy() : 4) || 4);

function _toLinearColor(colorHex) {
  const c = new THREE.Color(colorHex != null ? colorHex : 0xffffff);
  if (typeof c.convertSRGBToLinear === 'function') c.convertSRGBToLinear();
  return c;
}

function toonMat(colorHex, extra) {
  return new THREE.MeshToonMaterial(Object.assign({ color: _toLinearColor(colorHex), gradientMap: toonGrad }, extra || {}));
}

function charToonMat(colorHex, extra) {
  return new THREE.MeshToonMaterial(Object.assign({ color: _toLinearColor(colorHex), gradientMap: charToonGrad }, extra || {}));
}

function addOutline(mesh, pad) {
  const s = pad || 1.055;
  const out = new THREE.Mesh(mesh.geometry, outlineMat);
  out.scale.set(s, s, s);
  mesh.add(out);
  return mesh;
}

function makeMesh(geo, mat, outlineScale, castShadow, receiveShadow) {
  const m = new THREE.Mesh(geo, mat);
  if (castShadow !== false) m.castShadow = true;
  if (receiveShadow) m.receiveShadow = true;
  if (outlineScale) addOutline(m, outlineScale);
  return m;
}

function easeOutBack(t) {
  const c1 = 1.70158, c3 = c1 + 1;
  return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2);
}

// Deterministic Seeded PRNG (mulberry32) & Configurable Spring Easing
function hashSeed(str) {
  let h = 2166136261 >>> 0;
  const s = String(str || 'beat_1');
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function mulberry32(seed) {
  let a = seed >>> 0;
  return function() {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const SPRING_PRESETS = {
  whip: { stiffness: 190, damping: 14 },
  punch: { stiffness: 240, damping: 13 },
  dramatic: { stiffness: 135, damping: 15 },
  smooth: { stiffness: 110, damping: 18 },
};

function springEase(t, stiffness, damping) {
  if (t <= 0) return 0;
  if (t >= 1) return 1;
  const w0 = Math.sqrt(stiffness || 160);
  const zeta = (damping || 15) / (2 * w0);
  const tau = t * 0.42;
  if (zeta < 1) {
    const wd = w0 * Math.sqrt(1 - zeta * zeta);
    return Math.max(0, Math.min(1.16, 1 - Math.exp(-zeta * w0 * tau) * (Math.cos(wd * tau) + (zeta * w0 / wd) * Math.sin(wd * tau))));
  }
  return 1 - Math.exp(-w0 * tau) * (1 + w0 * tau);
}

// ---------- Procedural Canvas Textures ----------
const texCache = {};

function makeCanvasTex(key, w, h, drawFn, repeatX, repeatY) {
  if (key && texCache[key]) return texCache[key];
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  drawFn(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c);
  t.encoding = THREE.sRGBEncoding;
  t.anisotropy = maxAniso;
  if (repeatX || repeatY) {
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(repeatX || 1, repeatY || 1);
  }
  if (key) texCache[key] = t;
  return t;
}

function getCobbleTex() {
  return makeCanvasTex('cobble_v2', 512, 512, (g, w, h) => {
    g.fillStyle = '#526071'; g.fillRect(0, 0, w, h);
    const cols = ['#64748b', '#566578', '#475569', '#5c6b7e'];
    for (let r = 0; r < 8; r++) {
      const off = (r % 2) * 32;
      for (let col = -1; col < 8; col++) {
        g.fillStyle = cols[(r * 5 + col + 8) % cols.length];
        g.strokeStyle = 'rgba(30,41,59,0.55)'; g.lineWidth = 3;
        g.beginPath();
        g.roundRect(col * 64 + off + 4, r * 64 + 4, 56, 56, 12);
        g.fill(); g.stroke();
      }
    }
  }, 5, 10);
}

function getAsphaltTex() {
  return makeCanvasTex('asphalt_v2', 512, 512, (g, w, h) => {
    g.fillStyle = '#3b4758'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 450; i++) {
      g.fillStyle = i % 2 === 0 ? 'rgba(255,255,255,0.035)' : 'rgba(15,23,42,0.08)';
      g.beginPath();
      g.arc((i * 89) % w, (i * 149) % h, 2.5, 0, Math.PI * 2);
      g.fill();
    }
    // Crisp roadside edge lines
    g.fillStyle = 'rgba(255,255,255,0.14)';
    g.fillRect(14, 0, 8, h);
    g.fillRect(w - 22, 0, 8, h);
  }, 1, 8);
}

function getBrickTex(base, mortar) {
  return makeCanvasTex('brick_' + base, 512, 512, (g, w, h) => {
    g.fillStyle = mortar || '#334155'; g.fillRect(0, 0, w, h);
    for (let r = 0; r < 8; r++) {
      const off = (r % 2) * 48;
      for (let col = -1; col < 6; col++) {
        g.fillStyle = (r + col) % 3 === 0 ? '#7c2d12' : base;
        g.fillRect(col * 96 + off + 4, r * 64 + 4, 88, 56);
      }
    }
  }, 3, 2);
}

function getProceduralTex(pattern, hexColor, repX, repY) {
  const pat = (pattern || 'concrete').toLowerCase();
  const base = hexColor || '#475569';
  return makeCanvasTex(`proc_${pat}_${base}_${repX}_${repY}`, 512, 512, (g, w, h) => {
    g.fillStyle = base; g.fillRect(0, 0, w, h);
    if (pat === 'brick') {
      g.fillStyle = 'rgba(15,23,42,0.42)'; g.fillRect(0, 0, w, h);
      for (let r = 0; r < 8; r++) {
        const off = (r % 2) * 48;
        for (let col = -1; col < 7; col++) {
          g.fillStyle = base;
          g.fillRect(col * 96 + off + 4, r * 64 + 4, 88, 56);
          if ((r + col) % 3 === 0) {
            g.fillStyle = 'rgba(0,0,0,0.08)';
            g.fillRect(col * 96 + off + 4, r * 64 + 4, 88, 56);
          }
        }
      }
    } else if (pat === 'tile' || pat === 'grid') {
      for (let r = 0; r < 8; r++) {
        for (let c = 0; c < 8; c++) {
          g.fillStyle = (r + c) % 2 === 0 ? 'rgba(255,255,255,0.10)' : 'rgba(0,0,0,0.07)';
          g.fillRect(c * 64, r * 64, 64, 64);
          g.strokeStyle = 'rgba(15,23,42,0.28)'; g.lineWidth = 3;
          g.strokeRect(c * 64, r * 64, 64, 64);
        }
      }
    } else if (pat === 'wood') {
      for (let i = 0; i < 8; i++) {
        g.fillStyle = i % 2 === 0 ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.12)';
        g.fillRect(0, i * 64, w, 62);
        g.fillStyle = 'rgba(0,0,0,0.22)'; g.fillRect(0, i * 64, w, 3);
      }
    } else if (pat === 'cobble') {
      for (let r = 0; r < 8; r++) {
        const off = (r % 2) * 32;
        for (let col = -1; col < 8; col++) {
          g.fillStyle = (r + col) % 2 === 0 ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.12)';
          g.strokeStyle = 'rgba(15,23,42,0.35)'; g.lineWidth = 4;
          g.beginPath(); g.roundRect(col * 64 + off + 4, r * 64 + 4, 56, 56, 10); g.fill(); g.stroke();
        }
      }
    } else if (pat === 'grass') {
      for (let i = 0; i < 240; i++) {
        g.fillStyle = i % 2 === 0 ? 'rgba(255,255,255,0.07)' : 'rgba(0,0,0,0.10)';
        g.fillRect((i * 73) % w, (i * 137) % h, 14, 6);
      }
    } else {
      for (let i = 0; i < 160; i++) {
        g.fillStyle = i % 2 === 0 ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.06)';
        g.fillRect((i * 97) % w, (i * 151) % h, 24, 18);
      }
    }
  }, repX || 3, repY || 2);
}

function makePropLabelTex(labelText, bgHex, fgHex) {
  const txt = String(labelText || '').slice(0, 26);
  const bg = bgHex || '#f8fafc';
  const fg = fgHex || '#0f172a';
  return makeCanvasTex(`lbl_${txt}_${bg}_${fg}`, 512, 256, (g, w, h) => {
    g.fillStyle = bg; g.fillRect(0, 0, w, h);
    g.strokeStyle = INK; g.lineWidth = 14; g.strokeRect(10, 10, w - 20, h - 20);
    g.fillStyle = fg;
    g.font = '900 54px "Nirmala UI", "Segoe UI", "Arial Black", sans-serif';
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(txt, w / 2, h / 2, w - 48);
  });
}

function makeHeldPropDocTex(propKind, propLabel) {
  const pk = String(propKind || 'document').toLowerCase();
  const title = String(propLabel || (pk === 'blueprint' ? 'BLUEPRINT' : (pk === 'book' ? 'CASE FILE' : (pk === 'newspaper' ? 'DAILY NEWS' : 'OFFICIAL BRIEF')))).trim().slice(0, 22).toUpperCase();
  return makeCanvasTex(`hdoc_${pk}_${title}`, 384, 512, (g, w, h) => {
    if (pk === 'blueprint') {
      g.fillStyle = '#1e3a8a'; g.fillRect(0, 0, w, h);
      g.strokeStyle = 'rgba(186, 230, 253, 0.35)'; g.lineWidth = 2;
      for (let i = 0; i < w; i += 32) {
        g.beginPath(); g.moveTo(i, 0); g.lineTo(i, h); g.stroke();
        g.beginPath(); g.moveTo(0, i); g.lineTo(w, i); g.stroke();
      }
      g.strokeStyle = '#f8fafc'; g.lineWidth = 6; g.strokeRect(18, 18, w - 36, h - 36);
      g.beginPath(); g.arc(w / 2, h / 2 + 25, 78, 0, Math.PI * 2); g.stroke();
      g.beginPath(); g.moveTo(72, h / 2 + 25); g.lineTo(w - 72, h / 2 + 25); g.stroke();
      g.fillStyle = '#fde047'; g.font = '900 34px "Montserrat", "Nirmala UI", "Arial Black", sans-serif';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(title, w / 2, 74, w - 56);
    } else if (pk === 'book') {
      g.fillStyle = '#7c2d12'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#451a03'; g.fillRect(0, 0, 44, h);
      g.strokeStyle = '#facc15'; g.lineWidth = 10; g.strokeRect(58, 28, w - 82, h - 56);
      g.fillStyle = '#fef3c7'; g.font = '900 38px "Montserrat", "Nirmala UI", "Arial Black", sans-serif';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(title, (w + 36) / 2, h * 0.42, w - 110);
      g.fillStyle = '#facc15'; g.fillRect(96, h * 0.64, w - 150, 10);
    } else if (pk === 'newspaper') {
      g.fillStyle = '#e2e8f0'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#0f172a'; g.fillRect(18, 22, w - 36, 68);
      g.fillStyle = '#ffffff'; g.font = '900 32px "Montserrat", "Arial Black", sans-serif';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(title, w / 2, 56, w - 52);
      g.fillStyle = '#64748b'; g.fillRect(24, 114, 155, 130);
      g.fillStyle = '#334155';
      for (let ly = 114; ly < h - 40; ly += 26) {
        const lx = ly < 252 ? 194 : 24;
        g.fillRect(lx, ly, w - lx - 24, 10);
      }
    } else if (pk === 'tablet') {
      g.fillStyle = '#0f172a'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#0284c7'; g.fillRect(22, 28, w - 44, 62);
      g.fillStyle = '#ffffff'; g.font = '900 30px "Montserrat", "Nirmala UI", sans-serif';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(title, w / 2, 59, w - 60);
      const bars = [['#4ade80', 140], ['#38bdf8', 220], ['#facc15', 180], ['#f43f5e', 250]];
      bars.forEach(([bc, bh], bi) => {
        g.fillStyle = bc; g.fillRect(46 + bi * 76, 430 - bh, 52, bh);
      });
    } else {
      // Cream paper document / clipboard / letter / brief with rules & tilted red seal
      g.fillStyle = '#fffbeb'; g.fillRect(0, 0, w, h);
      g.strokeStyle = '#334155'; g.lineWidth = 10; g.strokeRect(14, 14, w - 28, h - 28);
      g.fillStyle = '#1e293b'; g.fillRect(28, 32, w - 56, 66);
      g.fillStyle = '#fde047'; g.font = '900 32px "Montserrat", "Nirmala UI", "Arial Black", sans-serif';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(title, w / 2, 65, w - 72);
      g.fillStyle = '#64748b';
      for (let ly = 128; ly < 395; ly += 32) {
        g.fillRect(36, ly, ly % 64 === 0 ? w - 96 : w - 72, 10);
      }
      g.save();
      g.translate(w * 0.62, 345); g.rotate(-0.22);
      g.strokeStyle = '#dc2626'; g.lineWidth = 8; g.strokeRect(-92, -32, 184, 64);
      g.fillStyle = '#dc2626'; g.font = '900 24px "Arial Black", sans-serif';
      g.fillText('VERIFIED', 0, 2);
      g.restore();
    }
  });
}

function makeStoryCardTex(labelSpec, accentHex) {
  let raw = String(labelSpec || 'STORY CLUE').trim();
  let icon = '';
  const m = raw.match(/^\[([a-z0-9_]+)\]\s*(.*)$/i);
  if (m) {
    icon = m[1].toLowerCase();
    raw = m[2].trim();
  }
  const low = raw.toLowerCase();
  if (!icon) {
    if (/money|cash|\$|₹|wealth|rich|bank|loan/.test(low)) icon = 'money';
    else if (/emu|bird|flock/.test(low)) icon = 'bird';
    else if (/cm|inch|tiny|shrink|giant|scale/.test(low)) icon = 'scale';
    else if (/code|bug|app|server|internet/.test(low)) icon = 'code';
    else if (/train|rail/.test(low)) icon = 'train';
    else if (/clock|am|pm|time|late/.test(low)) icon = 'clock';
    else if (/plant|tree|leaf/.test(low)) icon = 'plant';
    else if (/warn|alert|danger|retreat|fear/.test(low)) icon = 'warning';
    else if (/\d|%/.test(low)) icon = 'chart';
    else icon = 'clue';
  }
  const title = (raw || icon.toUpperCase()).slice(0, 20).toUpperCase();
  const acc = accentHex || '#2563eb';
  return makeCanvasTex(`scard_${icon}_${title}_${acc}`, 512, 360, (g, w, h) => {
    g.fillStyle = '#f8fafc';
    g.fillRect(0, 0, w, h);
    g.fillStyle = acc;
    g.fillRect(0, 0, w, 72);
    g.strokeStyle = INK;
    g.lineWidth = 14;
    g.strokeRect(7, 7, w - 14, h - 14);
    g.fillStyle = '#ffffff';
    g.font = '900 32px "Montserrat", "Nirmala UI", "Arial Black", sans-serif';
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(icon.toUpperCase(), w / 2, 38);

    // Draw bold crisp vector pictogram centered at (w/2, 168)
    g.save();
    g.translate(w / 2, 166);
    g.strokeStyle = INK; g.fillStyle = acc; g.lineWidth = 7;
    if (icon === 'money') {
      g.fillStyle = '#4ade80'; g.fillRect(-74, -38, 148, 76); g.strokeRect(-74, -38, 148, 76);
      g.fillStyle = '#14532d'; g.font = '900 54px "Arial Black", sans-serif'; g.fillText('$', 0, 3);
    } else if (icon === 'warning') {
      g.fillStyle = '#ef4444';
      g.beginPath(); g.moveTo(0, -56); g.lineTo(64, 52); g.lineTo(-64, 52); g.closePath(); g.fill(); g.stroke();
      g.fillStyle = '#ffffff'; g.font = '900 58px "Arial Black", sans-serif'; g.fillText('!', 0, 18);
    } else if (icon === 'clock') {
      g.fillStyle = '#fef08a';
      g.beginPath(); g.arc(0, 0, 56, 0, Math.PI * 2); g.fill(); g.stroke();
      g.beginPath(); g.moveTo(0, 0); g.lineTo(0, -34); g.moveTo(0, 0); g.lineTo(28, 14); g.stroke();
    } else if (icon === 'code') {
      g.fillStyle = '#0f172a'; g.fillRect(-78, -46, 156, 92); g.strokeRect(-78, -46, 156, 92);
      g.fillStyle = '#22d3ee'; g.font = '900 44px monospace'; g.fillText('</>', 0, 3);
    } else if (icon === 'chart') {
      [['#38bdf8', -54, 40], ['#2563eb', -12, 72], ['#22c55e', 30, 102]].forEach(([bc, bx, bh]) => {
        g.fillStyle = bc; g.fillRect(bx, 52 - bh, 30, bh); g.strokeRect(bx, 52 - bh, 30, bh);
      });
    } else if (icon === 'scale') {
      g.fillStyle = '#facc15'; g.fillRect(-84, -24, 168, 48); g.strokeRect(-84, -24, 168, 48);
      for (let tx = -60; tx <= 60; tx += 24) {
        g.beginPath(); g.moveTo(tx, -24); g.lineTo(tx, -2); g.stroke();
      }
    } else if (icon === 'bird') {
      g.fillStyle = '#d97706';
      g.beginPath(); g.ellipse(0, 10, 48, 30, -0.2, 0, Math.PI * 2); g.fill(); g.stroke();
      g.beginPath(); g.arc(46, -30, 20, 0, Math.PI * 2); g.fill(); g.stroke();
      g.fillStyle = '#facc15';
      g.beginPath(); g.moveTo(64, -34); g.lineTo(90, -26); g.lineTo(64, -18); g.closePath(); g.fill(); g.stroke();
    } else if (icon === 'plant') {
      g.fillStyle = '#16a34a';
      g.beginPath(); g.ellipse(-28, -8, 34, 18, -0.5, 0, Math.PI * 2); g.fill(); g.stroke();
      g.beginPath(); g.ellipse(28, -14, 34, 18, 0.5, 0, Math.PI * 2); g.fill(); g.stroke();
      g.beginPath(); g.moveTo(0, 52); g.lineTo(0, -18); g.stroke();
    } else if (icon === 'train') {
      g.fillStyle = '#0284c7'; g.fillRect(-76, -34, 152, 68); g.strokeRect(-76, -34, 152, 68);
      g.fillStyle = '#fef08a'; g.fillRect(-52, -16, 40, 26); g.fillRect(12, -16, 40, 26);
    } else {
      g.fillStyle = '#bae6fd';
      g.beginPath(); g.arc(-12, -10, 36, 0, Math.PI * 2); g.fill(); g.stroke();
      g.beginPath(); g.moveTo(16, 16); g.lineTo(48, 48); g.stroke();
    }
    g.restore();

    // Bottom punchy label pill
    g.fillStyle = '#0f172a';
    g.fillRect(22, h - 94, w - 44, 68);
    g.fillStyle = '#fef08a';
    g.font = '900 38px "Montserrat", "Nirmala UI", "Arial Black", sans-serif';
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(title, w / 2, h - 60, w - 72);
  });
}

function getWoodTex() {
  return makeCanvasTex('wood', 512, 512, (g, w, h) => {
    g.fillStyle = '#78350f'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 8; i++) {
      g.fillStyle = i % 2 === 0 ? '#92400e' : '#713f12';
      g.fillRect(0, i * 64, w, 62);
      g.strokeStyle = '#451a03'; g.lineWidth = 3;
      g.beginPath(); g.moveTo(0, i * 64); g.lineTo(w, i * 64); g.stroke();
    }
  }, 2, 4);
}

function getMarbleTex() {
  return makeCanvasTex('marble', 512, 512, (g, w, h) => {
    for (let r = 0; r < 4; r++) {
      for (let c = 0; c < 4; c++) {
        g.fillStyle = (r + c) % 2 === 0 ? '#f8fafc' : '#cbd5e1';
        g.fillRect(c * 128, r * 128, 128, 128);
        g.strokeStyle = '#94a3b8'; g.lineWidth = 3;
        g.strokeRect(c * 128, r * 128, 128, 128);
      }
    }
  }, 4, 6);
}

function getDamaskTex() {
  return makeCanvasTex('damask', 512, 512, (g, w, h) => {
    g.fillStyle = '#7f1d1d'; g.fillRect(0, 0, w, h);
    for (let x = 0; x < w; x += 64) {
      g.fillStyle = x % 128 === 0 ? '#991b1b' : '#7f1d1d';
      g.fillRect(x, 0, 64, h);
      g.fillStyle = '#fbbf24';
      for (let y = 48; y < h; y += 96) {
        g.beginPath(); g.ellipse(x + 32, y, 10, 18, 0, 0, Math.PI * 2); g.fill();
      }
    }
  }, 4, 2);
}

function getBuildingFacadeTex(wallHex, winGlow) {
  return makeCanvasTex('bld_' + wallHex + '_' + winGlow, 512, 512, (g, w, h) => {
    g.fillStyle = wallHex; g.fillRect(0, 0, w, h);
    g.strokeStyle = '#1e293b'; g.lineWidth = 4;
    for (let y = 36; y < h - 40; y += 92) {
      for (let x = 32; x < w - 32; x += 88) {
        g.fillStyle = winGlow;
        g.fillRect(x, y, 52, 64);
        g.strokeRect(x, y, 52, 64);
        g.beginPath(); g.moveTo(x + 26, y); g.lineTo(x + 26, y + 64); g.stroke();
        g.beginPath(); g.moveTo(x, y + 32); g.lineTo(x + 52, y + 32); g.stroke();
      }
    }
  }, 1, 1);
}

function getDirtTex() {
  return makeCanvasTex('dirt_v2', 512, 512, (g, w, h) => {
    g.fillStyle = '#8b5e34'; g.fillRect(0, 0, w, h);
    for (let i = 0; i < 650; i++) {
      g.fillStyle = i % 3 === 0 ? '#744b27' : (i % 3 === 1 ? '#a47148' : '#5e3c1e');
      g.fillRect((i * 73) % w, (i * 137) % h, 16, 8);
    }
  }, 6, 8);
}

function getGrassTex() {
  return makeCanvasTex('grass_v2', 512, 512, (g, w, h) => {
    g.fillStyle = '#6f8238'; g.fillRect(0, 0, w, h);
    const tones = ['#849442', '#95843c', '#5b6d2d', '#7c6f38'];
    for (let i = 0; i < 900; i++) {
      const px = (i * 67 + 19) % w;
      const py = (i * 131 + 37) % h;
      g.fillStyle = tones[i % tones.length];
      g.fillRect(px, py, 14 + (i % 10), 6 + (i % 5));
      if (i % 14 === 0) {
        g.fillStyle = '#52525b';
        g.beginPath(); g.ellipse(px, py, 7, 5, 0, 0, Math.PI * 2); g.fill();
      }
    }
  }, 8, 10);
}

function getOutfitTex(colorHex, shirtStyle) {
  const cleanHex = (colorHex || '#334155').toLowerCase();
  const st = (shirtStyle || 'casual').toLowerCase();
  const key = `outfit_v3_${cleanHex}_${st}`;
  return makeCanvasTex(key, 512, 512, (g, w, h) => {
    const cx = w / 2;
    g.fillStyle = cleanHex;
    g.fillRect(0, 0, w, h);
    g.strokeStyle = '#090b10';
    g.lineCap = 'round';
    g.lineJoin = 'round';
    if (st === 'plaid' || st === 'striped' || st === 'stripes') {
      for (let x = 0; x < w; x += 36) {
        g.fillStyle = (x / 36) % 2 === 0 ? 'rgba(15,23,42,0.18)' : 'rgba(255,255,255,0.10)';
        g.fillRect(x, 0, 14, h);
      }
      if (st === 'plaid') {
        for (let y = 0; y < h; y += 64) {
          g.fillStyle = 'rgba(15,23,42,0.12)';
          g.fillRect(0, y, w, 10);
        }
      }
    } else if (st === 'overalls') {
      // Crisp 2D cartoon denim overalls over tee shirt centered on front (+Z, u=0.5)
      g.fillStyle = '#1d4ed8';
      g.fillRect(0, Math.round(h * 0.62), w, Math.round(h * 0.38));
      g.beginPath();
      g.roundRect(cx - 72, Math.round(h * 0.30), 144, Math.round(h * 0.42), 14);
      g.fill();
      g.lineWidth = 7;
      g.stroke();
      // Shoulder straps + brass buttons
      [-52, 34].forEach((sx) => {
        g.fillStyle = '#1d4ed8';
        g.fillRect(cx + sx, Math.round(h * 0.04), 22, Math.round(h * 0.28));
        g.lineWidth = 6;
        g.strokeRect(cx + sx, Math.round(h * 0.04), 22, Math.round(h * 0.28));
        g.fillStyle = '#facc15';
        g.beginPath(); g.arc(cx + sx + 11, Math.round(h * 0.34), 8, 0, Math.PI * 2); g.fill(); g.stroke();
      });
      // Center front pocket
      g.strokeStyle = '#090b10'; g.lineWidth = 5;
      g.beginPath(); g.roundRect(cx - 34, Math.round(h * 0.42), 68, 52, 10); g.stroke();
    } else if (st === 'suit' || st === 'lab_coat' || st === 'tux') {
      // Crisp white V-collar shirt + red necktie centered on chest
      g.fillStyle = '#f8fafc';
      g.beginPath();
      g.moveTo(cx - 46, Math.round(h * 0.02));
      g.lineTo(cx + 46, Math.round(h * 0.02));
      g.lineTo(cx, Math.round(h * 0.44));
      g.closePath();
      g.fill();
      g.lineWidth = 7; g.stroke();
      g.fillStyle = st === 'lab_coat' ? '#0284c7' : '#dc2626';
      g.beginPath();
      g.moveTo(cx - 14, Math.round(h * 0.08));
      g.lineTo(cx + 14, Math.round(h * 0.08));
      g.lineTo(cx + 18, Math.round(h * 0.48));
      g.lineTo(cx, Math.round(h * 0.56));
      g.lineTo(cx - 18, Math.round(h * 0.48));
      g.closePath();
      g.fill();
      g.lineWidth = 5.5; g.stroke();
    } else if (st === 'vest') {
      // White shirt top V + brass vest buttons
      g.fillStyle = '#f8fafc';
      g.beginPath();
      g.moveTo(cx - 40, Math.round(h * 0.02));
      g.lineTo(cx + 40, Math.round(h * 0.02));
      g.lineTo(cx, Math.round(h * 0.36));
      g.closePath();
      g.fill(); g.lineWidth = 6; g.stroke();
      g.fillStyle = '#dc2626';
      g.beginPath(); g.arc(cx, Math.round(h * 0.14), 12, 0, Math.PI * 2); g.fill(); g.stroke();
      [0.44, 0.58, 0.72].forEach((fy) => {
        g.fillStyle = '#facc15';
        g.beginPath(); g.arc(cx, Math.round(h * fy), 9, 0, Math.PI * 2); g.fill(); g.stroke();
      });
    } else if (st === 'hoodie') {
      // Bold front drawstrings + kangaroo pocket matching STORYTELLER sheet
      g.strokeStyle = '#f8fafc'; g.lineWidth = 9;
      [-24, 24].forEach((dx) => {
        g.beginPath(); g.moveTo(cx + dx, Math.round(h * 0.06)); g.lineTo(cx + dx, Math.round(h * 0.34)); g.stroke();
      });
      g.fillStyle = '#1e3a8a'; g.strokeStyle = '#090b10'; g.lineWidth = 7;
      g.beginPath(); g.roundRect(cx - 64, Math.round(h * 0.50), 128, Math.round(h * 0.24), 18); g.fill(); g.stroke();
    } else if (st === 'uniform') {
      g.fillStyle = '#0f172a';
      g.fillRect(0, Math.round(h * 0.70), w, Math.round(h * 0.14));
      g.fillStyle = '#facc15';
      g.beginPath(); g.roundRect(cx - 26, Math.round(h * 0.68), 52, Math.round(h * 0.18), 8); g.fill();
      g.lineWidth = 6; g.stroke();
    } else if (st === 'apron') {
      g.fillStyle = '#f8fafc';
      g.beginPath(); g.roundRect(cx - 68, Math.round(h * 0.26), 136, Math.round(h * 0.58), 14); g.fill();
      g.lineWidth = 6; g.stroke();
    } else {
      // Casual tee collar arc
      g.lineWidth = 6;
      g.beginPath(); g.arc(cx, Math.round(h * 0.04), 38, 0.1 * Math.PI, 0.9 * Math.PI); g.stroke();
    }
    const sh = g.createLinearGradient(0, 0, 0, h);
    sh.addColorStop(0, 'rgba(255,255,255,0.03)');
    sh.addColorStop(0.76, 'rgba(0,0,0,0)');
    sh.addColorStop(1, 'rgba(0,0,0,0.12)');
    g.fillStyle = sh; g.fillRect(0, 0, w, h);
  }, 1, 1);
}

const PALETTES = {
  warm_day:       { top: '#1d4ed8', mid: '#60a5fa', lowMid: '#fbcfe8', bot: '#fde68a', fog: '#e0e7ff', sun: '#fff7ed', sunInt: 1.05, amb: '#e0f2fe', ambInt: 0.78 },
  sunset_gold:    { top: '#3b0764', mid: '#9333ea', lowMid: '#fb7185', bot: '#fde68a', fog: '#e9d5ff', sun: '#fed7aa', sunInt: 1.02, amb: '#fde68a', ambInt: 0.76 },
  noir_night:     { top: '#020617', mid: '#0f172a', lowMid: '#1e293b', bot: '#312e81', fog: '#1e1b4b', sun: '#93c5fd', sunInt: 0.94, amb: '#475569', ambInt: 0.68 },
  tension_red:    { top: '#18181b', mid: '#7f1d1d', lowMid: '#dc2626', bot: '#fb923c', fog: '#7f1d1d', sun: '#fca5a5', sunInt: 1.08, amb: '#991b1b', ambInt: 0.62 },
  royal_interior: { top: '#450a0a', mid: '#7f1d1d', lowMid: '#9a3412', bot: '#d97706', fog: '#451a03', sun: '#fef3c7', sunInt: 1.08, amb: '#fde68a', ambInt: 0.76 },
  ocean_breeze:   { top: '#0369a1', mid: '#38bdf8', lowMid: '#bae6fd', bot: '#fef08a', fog: '#cbd5e1', sun: '#ffffff', sunInt: 1.10, amb: '#e0f2fe', ambInt: 0.78 },
};

let celestialRig = null;
function ensureCelestialRig() {
  if (celestialRig) return celestialRig;
  const grp = new THREE.Group();
  const glowTex = makeCanvasTex('celestial_glow_v1', 256, 256, (g, w, h) => {
    const gr = g.createRadialGradient(w / 2, h / 2, 4, w / 2, h / 2, w / 2);
    gr.addColorStop(0.0, 'rgba(255,255,255,0.95)');
    gr.addColorStop(0.22, 'rgba(254,240,138,0.65)');
    gr.addColorStop(0.55, 'rgba(251,146,60,0.20)');
    gr.addColorStop(1.0, 'rgba(251,146,60,0.0)');
    g.fillStyle = gr; g.fillRect(0, 0, w, h);
  });
  const core = new THREE.Mesh(
    new THREE.SphereGeometry(2.8, 24, 18),
    new THREE.MeshBasicMaterial({ color: 0xfffbeb, fog: false })
  );
  const haloMat = new THREE.SpriteMaterial({
    map: glowTex,
    color: 0xfde68a,
    transparent: true,
    opacity: 0.78,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    fog: false,
  });
  const halo = new THREE.Sprite(haloMat);
  halo.scale.set(22, 22, 1);
  grp.add(core);
  grp.add(halo);
  grp.position.set(11.5, 16.5, -42);
  scene.add(grp);
  celestialRig = { grp, core, halo, haloMat };
  return celestialRig;
}

let currentShadowRes = 1024;
function setSkyAndLight(paletteName, sunRig, ambRig, rimRig, spotRig, prof) {
  const baseP = PALETTES[paletteName] || PALETTES.warm_day;
  const ps = (prof && prof.palette_spec && prof.palette_spec.top) ? prof.palette_spec : null;
  const p = ps ? Object.assign({}, baseP, ps) : baseP;
  const skyKey = ps && prof.profile_id ? ('sky_prof_' + prof.profile_id + '_' + paletteName) : ('sky_v3_' + paletteName);
  scene.background = makeCanvasTex(skyKey, 64, 512, (g, w, h) => {
    const gr = g.createLinearGradient(0, 0, 0, h);
    gr.addColorStop(0, p.top);
    gr.addColorStop(0.24, p.mid);
    gr.addColorStop(0.41, p.lowMid || p.mid);
    gr.addColorStop(0.56, p.bot);
    gr.addColorStop(1, p.bot);
    g.fillStyle = gr; g.fillRect(0, 0, w, h);
  });
  scene.fog = new THREE.Fog(p.fog, 48, 128);
  sunRig.color.set(_toLinearColor(p.sun));
  sunRig.intensity = (p.sunInt != null ? p.sunInt : 1.05) * 0.85;
  ambRig.color.set(_toLinearColor(p.amb));
  ambRig.intensity = (p.ambInt != null ? p.ambInt : 0.78) * 0.72;
  if (rimRig) {
    const rimCol = p.rim || ((paletteName === 'noir_night' || paletteName === 'tension_red') ? 0x60a5fa : (p.lowMid || p.sun));
    rimRig.color.set(_toLinearColor(rimCol));
    const baseRim = p.rimInt != null ? p.rimInt : ((paletteName === 'noir_night' || paletteName === 'tension_red') ? 1.15 : 0.90);
    rimRig.intensity = baseRim * 0.65;
  }
  if (spotRig && prof && prof.lighting) {
    if (prof.lighting.spotColor) spotRig.color.set(_toLinearColor(prof.lighting.spotColor));
    if (prof.lighting.spotInt != null) spotRig.intensity = prof.lighting.spotInt * 0.44;
  } else if (spotRig) {
    spotRig.color.set(_toLinearColor(0xfff3c4));
    spotRig.intensity = 0.82;
  }
  const rq = (prof && prof.render_quality) ? prof.render_quality : 'balanced';
  const targetRes = rq === 'fast' ? 768 : (rq === 'rich' ? 1536 : 1024);
  if (targetRes !== currentShadowRes && sunRig.shadow && sunRig.shadow.mapSize) {
    currentShadowRes = targetRes;
    sunRig.shadow.mapSize.set(targetRes, targetRes);
    if (sunRig.shadow.map) { sunRig.shadow.map.dispose(); sunRig.shadow.map = null; }
  }
  const cel = ensureCelestialRig();
  const isNight = paletteName === 'noir_night';
  const isTense = paletteName === 'tension_red';
  const isInterior = paletteName === 'royal_interior';
  cel.grp.visible = !isInterior;
  cel.core.material.color.set(isNight ? 0xe0f2fe : (isTense ? 0xfca5a5 : 0xfffbeb));
  cel.haloMat.color.set(isNight ? 0x60a5fa : (isTense ? 0xf97316 : (paletteName === 'sunset_gold' ? 0xfb923c : 0xfde047)));
  cel.haloMat.opacity = isNight ? 0.55 : (paletteName === 'sunset_gold' ? 0.88 : 0.72);
}

// Persistent 3-Point Stylized Rig + Overhead Warm Spotlight Pool (RicksClips3000 Contrast)
const ambLight = new THREE.HemisphereLight(0xdbeafe, 0x0f172a, 0.44);
scene.add(ambLight);
const sunLight = new THREE.DirectionalLight(0xfffbeb, 1.28);
sunLight.position.set(14, 19, 12);
sunLight.castShadow = true;
sunLight.shadow.mapSize.set(1024, 1024);
sunLight.shadow.normalBias = 0.02;
sunLight.shadow.bias = -0.0001;
sunLight.shadow.camera.near = 2;
sunLight.shadow.camera.far = 70;
sunLight.shadow.camera.left = -18;
sunLight.shadow.camera.right = 18;
sunLight.shadow.camera.top = 18;
sunLight.shadow.camera.bottom = -18;
scene.add(sunLight);
const rimLight = new THREE.DirectionalLight(0x60a5fa, 0.90);
rimLight.position.set(-10, 12, -14);
scene.add(rimLight);
const stageSpot = new THREE.SpotLight(0xfff3c4, 1.95, 26, Math.PI * 0.28, 0.52, 1.2);
stageSpot.position.set(0.5, 9.5, 3.8);
stageSpot.target.position.set(0, 1.2, 0);
scene.add(stageSpot);
scene.add(stageSpot.target);

// ---------- Expressive Hybrid 3D+2D Character Builder ----------
const SKIN_PALETTES = {
  warm: ['#fce3c4', 'rgba(194,110,50,0.34)'],
  tan: ['#e5b287', 'rgba(146,64,14,0.36)'],
  fair: ['#fff1e0', 'rgba(225,112,85,0.24)'],
  deep: ['#9c5d37', 'rgba(69,26,3,0.42)'],
  cartoon_white: ['#ffffff', 'rgba(0,0,0,0)'],
  stickman_white: ['#ffffff', 'rgba(0,0,0,0)'],
  noir_shadow: ['#090d16', 'rgba(56,189,248,0.26)'],
};
const faceTexCache = {};
function makeFaceTexture(mood, mouthOpen, blink, accessory, lookDir, skinTone, mouthShapeMix, visemeOverride, browRaise, sunBiasX) {
  const rawVis = (visemeOverride != null && visemeOverride >= 0)
    ? visemeOverride
    : (mouthOpen >= 0.72 ? 4 : (mouthOpen >= 0.46 ? (mouthShapeMix ? 3 : 2) : (mouthOpen >= 0.20 ? 2 : (mouthOpen >= 0.08 ? 1 : 0))));
  const viseme = rawVis;
  const lookBucket = lookDir > 0.25 ? 1 : (lookDir < -0.25 ? -1 : 0);
  const st = SKIN_PALETTES[skinTone] ? skinTone : 'stickman_white';
  const isVectorWhite = (st === 'stickman_white' || st === 'cartoon_white');
  const brB = browRaise ? 1 : 0;
  const sb = sunBiasX > 0.2 ? 1 : (sunBiasX < -0.2 ? -1 : 0);
  const fKey = `v2_${mood}|${viseme}|${blink ? 1 : 0}|${accessory || 'none'}|${lookBucket}|${st}|${brB}|${sb}`;
  if (faceTexCache[fKey]) return faceTexCache[fKey];
  const c = document.createElement('canvas');
  c.width = 768; c.height = 768;
  const g = c.getContext('2d');
  g.scale(1.5, 1.5);

  const [baseSkin, rimSkin] = SKIN_PALETTES[st];
  g.fillStyle = baseSkin;
  g.fillRect(0, 0, 512, 512);
  if (isVectorWhite) {
    // Sun-following ball face shading (highlight + opposite crescent shadow)
    const sx = sb * 42;
    const wHi = g.createRadialGradient(210 + sx, 168, 20, 224 + sx, 190, 210);
    wHi.addColorStop(0.0, 'rgba(255,255,255,1)');
    wHi.addColorStop(1.0, 'rgba(255,255,255,0)');
    g.fillStyle = wHi; g.fillRect(0, 0, 512, 512);
    const wRim = g.createRadialGradient(246 - sx, 202, 126, 256 - sx * 1.1, 286, 276);
    wRim.addColorStop(0.0, 'rgba(255,255,255,0)');
    wRim.addColorStop(0.65, 'rgba(255,255,255,0)');
    wRim.addColorStop(1.0, 'rgba(148,163,184,0.48)');
    g.fillStyle = wRim; g.fillRect(0, 0, 512, 512);
  } else {
    const rim = g.createRadialGradient(225, 220, 70, 256, 256, 260);
    rim.addColorStop(0, 'rgba(255,255,255,0)');
    rim.addColorStop(0.68, 'rgba(255,255,255,0)');
    rim.addColorStop(1, rimSkin);
    g.fillStyle = rim; g.fillRect(0, 0, 512, 512);
  }

  // Face features centered around (256, 250)
  const cx = 256, cy = 250;
  const gx = lookBucket * 7;

  // Cheek blush only on non-vector full-body skins
  if (!isVectorWhite && (mood === 'embarrassed' || mood === 'excited' || mood === 'smug')) {
    g.fillStyle = mood === 'smug' ? 'rgba(251,113,133,0.22)' : 'rgba(244,63,94,0.38)';
    g.beginPath(); g.ellipse(cx - 78, cy + 28, 30, 17, 0, 0, Math.PI * 2); g.fill();
    g.beginPath(); g.ellipse(cx + 78, cy + 28, 30, 17, 0, 0, Math.PI * 2); g.fill();
  }

  // Eyes: @RicksClips3000 / @segmentzero crisp 2D ink expression sheet on vector-white heads
  const eyeY = cy - 16;
  [-44, 44].forEach((dx, ei) => {
    const ex = cx + dx;
    if (blink) {
      g.strokeStyle = INK; g.lineWidth = 10; g.lineCap = 'round';
      g.beginPath();
      g.moveTo(ex - 19, eyeY + 2); g.quadraticCurveTo(ex, eyeY + 9, ex + 19, eyeY + 2);
      g.stroke();
    } else if (isVectorWhite && (mood === 'strain' || mood === 'embarrassed' || mood === 'pain')) {
      // Crisp '> <' chevron eyes matching approved STRAIN expression sheet
      g.strokeStyle = INK; g.lineWidth = 11; g.lineCap = 'round'; g.lineJoin = 'round';
      const dir = ei === 0 ? 1 : -1;
      g.beginPath();
      g.moveTo(ex - 16 * dir, eyeY - 14);
      g.lineTo(ex + 14 * dir, eyeY);
      g.lineTo(ex - 16 * dir, eyeY + 14);
      g.stroke();
    } else if (mood === 'laughing') {
      g.strokeStyle = INK; g.lineWidth = 11; g.lineCap = 'round';
      g.beginPath();
      g.moveTo(ex - 20, eyeY + 6); g.quadraticCurveTo(ex, eyeY - 15, ex + 20, eyeY + 6);
      g.stroke();
    } else if (mood === 'scheming' && !isVectorWhite) {
      g.strokeStyle = INK; g.lineWidth = 10; g.lineCap = 'round';
      g.beginPath();
      g.moveTo(ex - 20, eyeY - 2); g.quadraticCurveTo(ex, eyeY - 10, ex + 20, eyeY + 2);
      g.stroke();
    } else if (mood === 'shocked' || mood === 'wide_eyed' || mood === 'panic' || (!isVectorWhite && mood === 'worried')) {
      g.fillStyle = '#ffffff'; g.strokeStyle = INK; g.lineWidth = isVectorWhite ? 6.5 : 8.5;
      const ew = isVectorWhite ? 20 : 24;
      const eh = isVectorWhite ? 21 : 26;
      g.beginPath(); g.ellipse(ex, eyeY, ew, eh, 0, 0, Math.PI * 2); g.fill(); g.stroke();
      g.fillStyle = INK;
      const pupilR = (mood === 'shocked' || mood === 'panic') ? 5.8 : 7.5;
      g.beginPath(); g.arc(ex + gx, eyeY + (mood === 'worried' ? 3 : 0), pupilR, 0, Math.PI * 2); g.fill();
      if (!isVectorWhite) {
        g.fillStyle = '#ffffff';
        g.beginPath(); g.arc(ex + gx - 2.5, eyeY - 3, 2.8, 0, Math.PI * 2); g.fill();
      }
    } else if (isVectorWhite) {
      // Crisp flat-white vector oval eyes / sleek half-lidded DEADPAN eyes
      const isHalfLidded = (mood === 'deadpan' || mood === 'neutral' || mood === 'focused' || mood === 'smug' || mood === 'smirk' || mood === 'scheming');
      const ix = ex + gx * 0.75 + (mood === 'smug' ? 2 : 0);
      g.fillStyle = INK;
      g.beginPath(); g.ellipse(ix, eyeY + 2, 11.5, 16.5, 0, 0, Math.PI * 2); g.fill();
      if (!isHalfLidded) {
        g.fillStyle = '#ffffff';
        g.beginPath(); g.arc(ix - 3.5, eyeY - 4.5, 3.8, 0, Math.PI * 2); g.fill();
      }
      if (isHalfLidded) {
        g.fillStyle = baseSkin;
        g.beginPath(); g.rect(ex - 20, eyeY - 20, 40, 16); g.fill();
        g.strokeStyle = INK; g.lineWidth = 7; g.lineCap = 'round';
        g.beginPath();
        const tilt = mood === 'scheming' ? (ei === 0 ? 5 : -5) : (mood === 'smug' ? (ei === 0 ? 3 : -2) : 0);
        g.moveTo(ex - 17, eyeY - 3 + tilt);
        g.lineTo(ex + 17, eyeY - 3 - tilt);
        g.stroke();
      }
    } else {
      const isSmug = mood === 'smug';
      const isExcited = mood === 'excited';
      g.fillStyle = '#ffffff'; g.strokeStyle = INK; g.lineWidth = 5.5;
      g.beginPath(); g.ellipse(ex, eyeY + 1, 20, isExcited ? 22 : 19, 0, 0, Math.PI * 2); g.fill(); g.stroke();
      const ix = ex + gx * 0.85 + (isSmug ? 3 : 0);
      const iy = eyeY + (isSmug ? 3 : 1);
      g.fillStyle = '#1e293b';
      g.beginPath(); g.ellipse(ix, iy, 10.5, 11.5, 0, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#09090b';
      g.beginPath(); g.arc(ix, iy, 5.5, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#ffffff';
      g.beginPath(); g.arc(ix - 3.2, iy - 3.5, 3.2, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.arc(ix + 3.2, iy + 3.0, 1.5, 0, Math.PI * 2); g.fill();
      if (isSmug) {
        g.fillStyle = baseSkin;
        g.beginPath(); g.rect(ex - 22, eyeY - 22, 44, 17); g.fill();
      }
      g.strokeStyle = INK; g.lineWidth = 7.5; g.lineCap = 'round';
      g.beginPath();
      const lidLift = isSmug ? 5 : (isExcited ? -3 : 0);
      g.moveTo(ex - 21, eyeY - 7 + lidLift + (ei === 0 ? 1 : -1) * (isSmug ? 2 : 0));
      g.quadraticCurveTo(ex, eyeY - 13 + lidLift, ex + 21, eyeY - 7 + lidLift);
      g.stroke();
    }
  });

  // Curved nose ONLY for realistic full-body skins; omitted on approved flat-white vector stickman
  if (!isVectorWhite) {
    g.fillStyle = 'rgba(120,53,15,0.12)';
    g.beginPath(); g.ellipse(cx + gx * 0.45, cy + 16, 12, 8, 0, 0, Math.PI * 2); g.fill();
    g.strokeStyle = 'rgba(120,53,15,0.58)';
    g.lineWidth = 5.5;
    g.lineCap = 'round';
    g.beginPath();
    g.moveTo(cx + gx * 0.45 - 2, cy + 3);
    g.quadraticCurveTo(cx + gx * 0.45 - 11, cy + 18, cx + gx * 0.45 + 5, cy + 21);
    g.stroke();
  }

  // Dynamic Eyebrows
  const browLift = (browRaise ? -9 : 0) + (viseme >= 3 ? -7 : (viseme >= 1 ? -3 : 0));
  g.strokeStyle = INK; g.lineWidth = isVectorWhite ? 8.0 : 10.5; g.lineCap = 'round';
  [-46, 46].forEach((dx, i) => {
    const bx = cx + dx, by = eyeY - 34 + browLift;
    const s = i === 0 ? 1 : -1;
    g.beginPath();
    if (mood === 'smug' || mood === 'smirk') {
      if (i === 0) {
        g.moveTo(bx - 21, by + 3); g.quadraticCurveTo(bx, by - 3, bx + 21, by + 2);
      } else {
        g.moveTo(bx - 21, by - 5); g.quadraticCurveTo(bx, by - 14, bx + 21, by - 3);
      }
    } else if (mood === 'scheming') {
      g.moveTo(bx - 22 * s, by - 10); g.lineTo(bx + 22 * s, by + 10);
    } else if (mood === 'shocked' || mood === 'panic' || mood === 'wide_eyed' || mood === 'excited' || mood === 'happy') {
      g.moveTo(bx - 22, by - 5); g.quadraticCurveTo(bx, by - 20, bx + 22, by - 5);
    } else if (mood === 'worried' || mood === 'embarrassed' || mood === 'strain') {
      g.moveTo(bx - 21 * s, by + 8); g.lineTo(bx + 21 * s, by - 11);
    } else if (isVectorWhite && (mood === 'deadpan' || mood === 'neutral' || mood === 'focused')) {
      g.moveTo(bx - 20, by + 2); g.lineTo(bx + 20, by + 2);
    } else {
      g.moveTo(bx - 21, by); g.quadraticCurveTo(bx, by - 7, bx + 21, by);
    }
    g.stroke();
  });

  // Accessories (glasses, monocle, mustache, beard)
  if (accessory === 'glasses') {
    g.strokeStyle = '#1e293b'; g.lineWidth = 8;
    g.beginPath(); g.arc(cx - 46, eyeY, 33, 0, Math.PI * 2); g.stroke();
    g.beginPath(); g.arc(cx + 46, eyeY, 33, 0, Math.PI * 2); g.stroke();
    g.beginPath(); g.moveTo(cx - 13, eyeY); g.lineTo(cx + 13, eyeY); g.stroke();
  } else if (accessory === 'monocle') {
    g.strokeStyle = '#eab308'; g.lineWidth = 8;
    g.beginPath(); g.arc(cx + 46, eyeY, 33, 0, Math.PI * 2); g.stroke();
    g.strokeStyle = '#ca8a04'; g.lineWidth = 4;
    g.beginPath(); g.moveTo(cx + 78, eyeY + 12); g.quadraticCurveTo(cx + 92, eyeY + 60, cx + 68, eyeY + 108); g.stroke();
  }
  if (accessory === 'mustache') {
    g.fillStyle = INK;
    g.beginPath();
    g.moveTo(cx, cy + 28);
    g.quadraticCurveTo(cx - 32, cy + 16, cx - 54, cy + 40);
    g.quadraticCurveTo(cx - 24, cy + 44, cx, cy + 36);
    g.quadraticCurveTo(cx + 24, cy + 44, cx + 54, cy + 40);
    g.quadraticCurveTo(cx + 32, cy + 16, cx, cy + 28);
    g.fill();
  } else if (accessory === 'beard') {
    g.fillStyle = '#334155';
    g.beginPath();
    g.arc(cx, cy + 62, 72, 0.1 * Math.PI, 0.9 * Math.PI);
    g.fill();
  }

  // Crisp 5-state Articulated Viseme Mouth
  const my = cy + 56;
  if (viseme === 0) {
    if (mood === 'strain' || mood === 'pain') {
      // Ricks-Clips clenched-teeth grimace grid
      g.fillStyle = '#ffffff'; g.strokeStyle = INK; g.lineWidth = 7.5;
      g.beginPath(); g.roundRect(cx - 34, my - 10, 68, 26, 10); g.fill(); g.stroke();
      g.lineWidth = 4.5;
      g.beginPath();
      g.moveTo(cx - 32, my + 3); g.lineTo(cx + 32, my + 3);
      g.moveTo(cx - 14, my - 9); g.lineTo(cx - 14, my + 15);
      g.moveTo(cx + 14, my - 9); g.lineTo(cx + 14, my + 15);
      g.stroke();
    } else if (mood === 'embarrassed' || mood === 'worried') {
      g.strokeStyle = INK; g.lineWidth = 9; g.lineCap = 'round';
      g.beginPath();
      g.moveTo(cx - 26, my + 8);
      g.quadraticCurveTo(cx, my - 7, cx + 26, my + 8);
      g.stroke();
    } else if (mood === 'excited' || mood === 'laughing' || mood === 'happy') {
      g.fillStyle = '#7f1d1d'; g.strokeStyle = INK; g.lineWidth = 7.5;
      g.beginPath(); g.arc(cx, my - 10, 32, 0.08 * Math.PI, 0.92 * Math.PI); g.closePath(); g.fill(); g.stroke();
      g.fillStyle = '#ffffff';
      g.beginPath(); g.roundRect(cx - 22, my - 8, 44, 9, 3); g.fill();
    } else if (mood === 'smug' || mood === 'smirk') {
      g.strokeStyle = INK; g.lineWidth = 9; g.lineCap = 'round';
      g.beginPath(); g.moveTo(cx - 24, my + 2); g.quadraticCurveTo(cx + 6, my + 6, cx + 30, my - 9); g.stroke();
    } else if (mood === 'shocked' || mood === 'panic') {
      g.fillStyle = '#7f1d1d'; g.strokeStyle = INK; g.lineWidth = 8;
      g.beginPath(); g.ellipse(cx, my + 8, 13, 18, 0, 0, Math.PI * 2); g.fill(); g.stroke();
    } else {
      g.strokeStyle = INK; g.lineWidth = 9; g.lineCap = 'round';
      g.beginPath(); g.moveTo(cx - 26, my); g.lineTo(cx + 26, my); g.stroke();
    }
  } else if (viseme === 1) {
    g.fillStyle = '#7f1d1d'; g.strokeStyle = INK; g.lineWidth = 8;
    g.beginPath(); g.ellipse(cx, my + 2, 22, 13, 0, 0, Math.PI * 2); g.fill(); g.stroke();
  } else if (viseme === 2) {
    g.fillStyle = '#7f1d1d'; g.strokeStyle = INK; g.lineWidth = 8;
    g.beginPath(); g.ellipse(cx, my + 4, 34, 21, 0, 0, Math.PI * 2); g.fill(); g.stroke();
    g.fillStyle = '#ffffff';
    g.beginPath(); g.roundRect(cx - 24, my - 14, 48, 10, 4); g.fill();
    g.fillStyle = '#fb7185';
    g.beginPath(); g.ellipse(cx, my + 14, 18, 7, 0, 0, Math.PI * 2); g.fill();
  } else if (viseme === 3) {
    g.fillStyle = '#7f1d1d'; g.strokeStyle = INK; g.lineWidth = 8.5;
    g.beginPath(); g.ellipse(cx, my + 5, 22, 29, 0, 0, Math.PI * 2); g.fill(); g.stroke();
    g.fillStyle = '#fb7185';
    g.beginPath(); g.ellipse(cx, my + 20, 12, 8, 0, 0, Math.PI * 2); g.fill();
  } else if (viseme === 5) {
    g.fillStyle = '#ffffff'; g.strokeStyle = INK; g.lineWidth = 7;
    g.beginPath(); g.roundRect(cx - 24, my - 8, 48, 13, 4); g.fill(); g.stroke();
    g.fillStyle = '#fb7185';
    g.beginPath(); g.ellipse(cx, my + 10, 22, 6, 0, 0, Math.PI * 2); g.fill();
  } else if (viseme === 6) {
    g.strokeStyle = INK; g.lineWidth = 10; g.lineCap = 'round';
    g.beginPath(); g.moveTo(cx - 28, my + 2); g.lineTo(cx + 28, my + 2); g.stroke();
  } else {
    g.fillStyle = '#7f1d1d'; g.strokeStyle = INK; g.lineWidth = 9;
    g.beginPath(); g.ellipse(cx, my + 7, 38, 34, 0, 0, Math.PI * 2); g.fill(); g.stroke();
    g.fillStyle = '#ffffff';
    g.beginPath(); g.roundRect(cx - 26, my - 22, 52, 12, 4); g.fill();
    g.fillStyle = '#fb7185';
    g.beginPath(); g.ellipse(cx, my + 25, 21, 10, 0, 0, Math.PI * 2); g.fill();
  }

  // Sweat drops when sweating / embarrassed / worried / shocked
  if (mood === 'sweating' || mood === 'embarrassed' || mood === 'worried' || mood === 'shocked') {
    g.fillStyle = '#38bdf8'; g.strokeStyle = INK; g.lineWidth = 6;
    [cx + 96, cx - 98].slice(0, mood === 'sweating' ? 2 : 1).forEach((sx, si) => {
      const sy = cy - 76 + si * 28;
      g.beginPath();
      g.moveTo(sx, sy);
      g.quadraticCurveTo(sx + 24, sy + 42, sx, sy + 52);
      g.quadraticCurveTo(sx - 24, sy + 42, sx, sy);
      g.fill(); g.stroke();
    });
  }

  const tex = new THREE.CanvasTexture(c);
  tex.encoding = THREE.sRGBEncoding;
  tex.anisotropy = maxAniso;
  faceTexCache[fKey] = tex;
  return tex;
}

function makePropMesh(propName, propLabel) {
  const g = new THREE.Group();
  const lbl = String(propLabel || '').trim();
  if (propName === 'coffee_cup' || propName === 'cup') {
    const cup = makeMesh(new THREE.CylinderGeometry(0.11, 0.085, 0.28, 12), toonMat(0xf8fafc), 1.07);
    g.add(cup);
    const sleeve = makeMesh(new THREE.CylinderGeometry(0.105, 0.095, 0.12, 12), toonMat(0xb45309), 1.03);
    sleeve.position.y = -0.02; g.add(sleeve);
    const lid = makeMesh(new THREE.CylinderGeometry(0.118, 0.118, 0.04, 12), toonMat(0x1e293b), 1.06);
    lid.position.y = 0.15; g.add(lid);
  } else if (propName === 'money_bag') {
    const bag = makeMesh(new THREE.SphereGeometry(0.32, 18, 16), toonMat(0xf59e0b), 1.08);
    bag.scale.set(1, 1.15, 0.9); g.add(bag);
    const neck = makeMesh(new THREE.CylinderGeometry(0.16, 0.12, 0.16, 12), toonMat(0xd97706), 1.1);
    neck.position.y = 0.34; g.add(neck);
    const rope = makeMesh(new THREE.TorusGeometry(0.14, 0.032, 8, 16), toonMat(0x78350f), 1.04);
    rope.rotation.x = Math.PI / 2; rope.position.y = 0.28; g.add(rope);
    const emblem = makeMesh(new THREE.BoxGeometry(0.18, 0.18, 0.06), toonMat(0xffffff, { map: makePropLabelTex('$', '#fef08a', '#15803d') }), 1.04);
    emblem.position.set(0, 0.02, 0.28); g.add(emblem);
  } else if (propName === 'cash_stack') {
    for (let bi = 0; bi < 3; bi++) {
      const bills = makeMesh(new THREE.BoxGeometry(0.55, 0.08, 0.32), toonMat(bi % 2 === 0 ? 0x22c55e : 0x16a34a), 1.06);
      bills.position.y = (bi - 1) * 0.075; bills.rotation.y = (bi - 1) * 0.08; g.add(bills);
    }
    const band = makeMesh(new THREE.BoxGeometry(0.15, 0.25, 0.34), toonMat(0xfef08a), 1.05);
    g.add(band);
  } else if (propName === 'document' || propName === 'blueprint' || propName === 'letter' || propName === 'contract' || propName === 'passport' || propName === 'ticket') {
    const tex = makeHeldPropDocTex(propName, lbl || (propName === 'blueprint' ? 'BLUEPRINT' : 'OFFICIAL BRIEF'));
    const sheet = makeMesh(new THREE.BoxGeometry(0.48, 0.62, 0.045), toonMat(0xffffff, { map: tex }), 1.06);
    g.add(sheet);
  } else if (propName === 'clipboard') {
    const board = makeMesh(new THREE.BoxGeometry(0.48, 0.64, 0.04), toonMat(0x78350f), 1.06);
    g.add(board);
    const tex = makeHeldPropDocTex('document', lbl || 'CHECKLIST');
    const paper = makeMesh(new THREE.BoxGeometry(0.42, 0.54, 0.05), toonMat(0xffffff, { map: tex }), 1.02);
    paper.position.set(0, -0.02, 0.01); g.add(paper);
    const clip = makeMesh(new THREE.BoxGeometry(0.20, 0.08, 0.07), toonMat(0x94a3b8), 1.05);
    clip.position.set(0, 0.29, 0.02); g.add(clip);
  } else if (propName === 'newspaper') {
    const tex = makeHeldPropDocTex('newspaper', lbl || 'DAILY CHRONICLE');
    const sheet = makeMesh(new THREE.BoxGeometry(0.56, 0.66, 0.045), toonMat(0xffffff, { map: tex }), 1.06);
    g.add(sheet);
  } else if (propName === 'tablet') {
    const frame = makeMesh(new THREE.BoxGeometry(0.48, 0.64, 0.05), toonMat(0x1e293b), 1.06);
    g.add(frame);
    const scrTex = makeHeldPropDocTex('tablet', lbl || 'LIVE FEED');
    const scr = new THREE.Mesh(new THREE.BoxGeometry(0.41, 0.56, 0.056), toonMat(0xffffff, { map: scrTex, emissive: 0x0ea5e9, emissiveIntensity: 0.25 }));
    g.add(scr);
  } else if (propName === 'briefcase') {
    const caseBox = makeMesh(new THREE.BoxGeometry(0.58, 0.42, 0.18), toonMat(0x78350f), 1.06);
    g.add(caseBox);
    const latch = makeMesh(new THREE.BoxGeometry(0.44, 0.08, 0.20), toonMat(0xfacc15), 1.03);
    latch.position.y = 0.09; g.add(latch);
    if (lbl) {
      const tag = makeMesh(new THREE.BoxGeometry(0.28, 0.14, 0.20), toonMat(0xffffff, { map: makePropLabelTex(lbl, '#fef3c7', '#78350f') }), 1.02);
      tag.position.y = -0.05; g.add(tag);
    }
  } else if (propName === 'megaphone') {
    const cone = makeMesh(new THREE.ConeGeometry(0.28, 0.6, 16), toonMat(0xef4444), 1.08);
    cone.rotation.z = -Math.PI / 2;
    g.add(cone);
  } else if (propName === 'trophy' || propName === 'crown') {
    const cup = makeMesh(new THREE.CylinderGeometry(0.24, 0.14, 0.45, 16), toonMat(0xfacc15), 1.08);
    g.add(cup);
  } else if (propName === 'magnifying_glass') {
    const ring = makeMesh(new THREE.TorusGeometry(0.22, 0.05, 10, 20), toonMat(0xfbbf24), 1.1);
    g.add(ring);
    const handle = makeMesh(new THREE.CylinderGeometry(0.04, 0.04, 0.38, 8), toonMat(0x78350f), 1.1);
    handle.position.set(0, -0.36, 0);
    g.add(handle);
  } else if (propName === 'wrench') {
    const bar = makeMesh(new THREE.BoxGeometry(0.14, 0.65, 0.08), toonMat(0x94a3b8), 1.09);
    g.add(bar);
  } else if (propName === 'eiffel_mini') {
    const spire = makeMesh(new THREE.ConeGeometry(0.26, 0.85, 4), toonMat(0xfbbf24), 1.08);
    spire.position.y = 0.2;
    g.add(spire);
  } else if (propName === 'phone') {
    const body = makeMesh(new THREE.BoxGeometry(0.28, 0.50, 0.05), toonMat(0x1e293b), 1.08);
    g.add(body);
    const phoneTex = makeCanvasTex('prop_phone_ui', 128, 256, (pg, pw, ph) => {
      pg.fillStyle = '#0f172a'; pg.fillRect(0, 0, pw, ph);
      pg.fillStyle = '#38bdf8'; pg.fillRect(14, 34, 82, 26);
      pg.fillStyle = '#22c55e'; pg.fillRect(32, 74, 82, 26);
      pg.fillStyle = '#facc15'; pg.fillRect(14, 114, 68, 24);
      pg.fillStyle = '#f8fafc'; pg.fillRect(28, 210, 72, 14);
    });
    const scr = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.41, 0.055), toonMat(0xffffff, { map: phoneTex, emissive: 0x0ea5e9, emissiveIntensity: 0.25 }));
    g.add(scr);
    const camBump = makeMesh(new THREE.BoxGeometry(0.08, 0.08, 0.02), toonMat(0x09090b), 1.04);
    camBump.position.set(-0.07, 0.18, -0.03); g.add(camBump);
  } else if (propName === 'camera') {
    const camBody = makeMesh(new THREE.BoxGeometry(0.46, 0.30, 0.24), toonMat(0x1e293b), 1.07);
    g.add(camBody);
    const lens = makeMesh(new THREE.CylinderGeometry(0.11, 0.13, 0.22, 14), toonMat(0x64748b), 1.08);
    lens.rotation.x = Math.PI / 2; lens.position.set(0, 0, 0.18); g.add(lens);
    const glass = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 0.24, 12), toonMat(0x38bdf8, { emissive: 0x0284c7, emissiveIntensity: 0.55 }));
    glass.rotation.x = Math.PI / 2; glass.position.set(0, 0, 0.19); g.add(glass);
    const btn = makeMesh(new THREE.CylinderGeometry(0.04, 0.04, 0.06, 8), toonMat(0xef4444), 1.04);
    btn.position.set(-0.14, 0.18, 0); g.add(btn);
  } else if (propName === 'laptop') {
    const base = makeMesh(new THREE.BoxGeometry(0.58, 0.055, 0.40), toonMat(0x475569), 1.06);
    g.add(base);
    const kbd = makeMesh(new THREE.BoxGeometry(0.46, 0.06, 0.20), toonMat(0x0f172a), 1.02);
    kbd.position.set(0, 0.005, -0.04); g.add(kbd);
    const pad = makeMesh(new THREE.BoxGeometry(0.18, 0.06, 0.10), toonMat(0x64748b), 1.02);
    pad.position.set(0, 0.005, 0.11); g.add(pad);
    const lid = makeMesh(new THREE.BoxGeometry(0.58, 0.40, 0.04), toonMat(0x1e293b), 1.06);
    lid.position.set(0, 0.20, -0.18); lid.rotation.x = -0.25; g.add(lid);
    const lapTex = makeCanvasTex('prop_lap_ui', 256, 160, (lg, lw, lh) => {
      lg.fillStyle = '#0f172a'; lg.fillRect(0, 0, lw, lh);
      lg.fillStyle = '#38bdf8'; lg.fillRect(16, 22, 130, 14);
      lg.fillStyle = '#4ade80'; lg.fillRect(16, 48, 190, 12);
      lg.fillStyle = '#facc15'; lg.fillRect(16, 72, 110, 12);
      lg.fillStyle = '#f43f5e'; lg.fillRect(16, 98, 160, 16);
    });
    const scr = new THREE.Mesh(new THREE.BoxGeometry(0.50, 0.32, 0.05), toonMat(0xffffff, { map: lapTex, emissive: 0x0284c7, emissiveIntensity: 0.35 }));
    scr.position.set(0, 0.19, -0.16); scr.rotation.x = -0.25; g.add(scr);
  } else if (propName === 'flashlight') {
    const handle = makeMesh(new THREE.CylinderGeometry(0.06, 0.055, 0.36, 10), toonMat(0x1e293b), 1.07);
    handle.rotation.x = Math.PI / 2; g.add(handle);
    const head = makeMesh(new THREE.CylinderGeometry(0.11, 0.07, 0.12, 12), toonMat(0xf59e0b), 1.07);
    head.rotation.x = Math.PI / 2; head.position.z = 0.20; g.add(head);
    const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.09, 0.04, 12), toonMat(0xfef08a, { emissive: 0xfacc15, emissiveIntensity: 0.9 }));
    lens.rotation.x = Math.PI / 2; lens.position.z = 0.26; g.add(lens);
  } else if (propName === 'key') {
    const ring = makeMesh(new THREE.TorusGeometry(0.10, 0.03, 8, 12), toonMat(0xfacc15), 1.08);
    ring.position.y = 0.14; g.add(ring);
    const shaft = makeMesh(new THREE.BoxGeometry(0.05, 0.32, 0.03), toonMat(0xfacc15), 1.06);
    shaft.position.y = -0.06; g.add(shaft);
  } else if (propName === 'book') {
    const bookTex = makeHeldPropDocTex('book', lbl || 'CASE FILE');
    const cov = makeMesh(new THREE.BoxGeometry(0.44, 0.54, 0.12), toonMat(0xffffff, { map: bookTex }), 1.06);
    g.add(cov);
    const pages = makeMesh(new THREE.BoxGeometry(0.38, 0.48, 0.09), toonMat(0xfef3c7), 1.02);
    pages.position.x = 0.02; g.add(pages);
  } else if (propName === 'knife' || propName === 'dagger') {
    const hilt = makeMesh(new THREE.CylinderGeometry(0.04, 0.04, 0.20, 8), toonMat(0x78350f), 1.07);
    g.add(hilt);
    const blade = makeMesh(new THREE.BoxGeometry(0.08, 0.38, 0.03), toonMat(0xe2e8f0), 1.07);
    blade.position.y = 0.26; g.add(blade);
  } else if (propName === 'candy' || propName === 'mint' || propName === 'sweet' || propName === 'lollipop') {
    const candyTex = makeCanvasTex('prop_candy_swirl', 128, 128, (cg, cw, ch) => {
      cg.fillStyle = '#f43f5e'; cg.fillRect(0, 0, cw, ch);
      cg.fillStyle = '#ffffff';
      for (let s = 0; s < 5; s++) {
        cg.beginPath(); cg.moveTo(s * 32, 0); cg.lineTo(s * 32 + 14, 0);
        cg.lineTo(s * 32 - 22, ch); cg.lineTo(s * 32 - 36, ch); cg.closePath(); cg.fill();
      }
      cg.fillStyle = '#fde047'; cg.fillRect(0, 56, cw, 16);
    });
    const core = makeMesh(new THREE.SphereGeometry(0.20, 16, 14), toonMat(0xffffff, { map: candyTex }), 1.07);
    core.scale.set(1.22, 0.90, 0.90); g.add(core);
    const shine = new THREE.Mesh(new THREE.SphereGeometry(0.05, 8, 8), toonMat(0xffffff, { emissive: 0xffffff, emissiveIntensity: 0.6 }));
    shine.position.set(-0.07, 0.11, 0.14); g.add(shine);
    [-0.27, 0.27].forEach((tx) => {
      const twist = makeMesh(new THREE.ConeGeometry(0.13, 0.18, 6), toonMat(0x22d3ee), 1.06);
      twist.rotation.z = tx < 0 ? -Math.PI / 2 : Math.PI / 2;
      twist.position.x = tx; g.add(twist);
      const collar = makeMesh(new THREE.TorusGeometry(0.055, 0.018, 6, 10), toonMat(0xfacc15), 1.04);
      collar.rotation.y = Math.PI / 2; collar.position.x = tx * 0.78; g.add(collar);
    });
  } else if (propName === 'jar' || propName === 'candy_jar') {
    const glass = makeMesh(new THREE.CylinderGeometry(0.19, 0.19, 0.40, 16), toonMat(0xbae6fd, { transparent: true, opacity: 0.50 }), 1.06);
    g.add(glass);
    const lid = makeMesh(new THREE.CylinderGeometry(0.20, 0.20, 0.08, 16), toonMat(0xdc2626), 1.06);
    lid.position.y = 0.22; g.add(lid);
    const jarLbl = makeMesh(new THREE.BoxGeometry(0.24, 0.13, 0.04), toonMat(0xffffff, { map: makePropLabelTex('FLAVOR', '#fef9c3', '#991b1b') }), 1.03);
    jarLbl.position.set(0, -0.02, 0.18); g.add(jarLbl);
    [[0.05, -0.08, 0xf43f5e], [-0.06, -0.02, 0xfacc15], [0.04, 0.08, 0x4ade80], [-0.04, 0.09, 0x38bdf8]].forEach(([cx, cy, ccol]) => {
      const ball = makeMesh(new THREE.SphereGeometry(0.068, 8, 8), toonMat(ccol), 1.04);
      ball.position.set(cx, cy, 0); g.add(ball);
    });
  } else if (propName === 'pizza') {
    const slice = makeMesh(new THREE.CylinderGeometry(0.28, 0.28, 0.06, 3), toonMat(0xfacc15), 1.06);
    g.add(slice);
    const crust = makeMesh(new THREE.BoxGeometry(0.46, 0.08, 0.08), toonMat(0xd97706), 1.06);
    crust.position.z = -0.14; g.add(crust);
    const pep = makeMesh(new THREE.CylinderGeometry(0.06, 0.06, 0.075, 10), toonMat(0xdc2626), 1.04);
    pep.position.set(0.03, 0.01, 0.02); g.add(pep);
  } else if (propName === 'lie_detector') {
    const box = makeMesh(new THREE.BoxGeometry(0.36, 0.24, 0.12), toonMat(0x334155), 1.06);
    g.add(box);
    const led = new THREE.Mesh(new THREE.SphereGeometry(0.055, 10, 8), toonMat(0xef4444, { emissive: 0xef4444, emissiveIntensity: 0.9 }));
    led.position.set(0.09, 0.06, 0.07); g.add(led);
  } else if (propName === 'box' || propName === 'package') {
    const bx = makeMesh(new THREE.BoxGeometry(0.44, 0.34, 0.38), toonMat(0xd97706), 1.06);
    g.add(bx);
    const tape = makeMesh(new THREE.BoxGeometry(0.46, 0.07, 0.10), toonMat(0xfef08a), 1.03);
    tape.position.y = 0.15; g.add(tape);
    const pkgTag = makeMesh(new THREE.BoxGeometry(0.18, 0.11, 0.02), toonMat(0xf8fafc), 1.02);
    pkgTag.position.set(0.08, 0.02, 0.195); g.add(pkgTag);
  } else if (propName === 'plate' || propName === 'food') {
    const pl = makeMesh(new THREE.CylinderGeometry(0.26, 0.20, 0.06, 16), toonMat(0xf8fafc), 1.07);
    g.add(pl);
    const block = makeMesh(new THREE.BoxGeometry(0.22, 0.12, 0.14), toonMat(0x44403c), 1.06);
    block.position.y = 0.08; g.add(block);
  } else if (propName === 'bottle') {
    const btl = makeMesh(new THREE.CylinderGeometry(0.09, 0.11, 0.42, 10), toonMat(0x16a34a), 1.07);
    g.add(btl);
    const neck = makeMesh(new THREE.CylinderGeometry(0.04, 0.06, 0.16, 10), toonMat(0x16a34a), 1.07);
    neck.position.y = 0.26; g.add(neck);
  } else if (propName === 'flower') {
    const stem = makeMesh(new THREE.CylinderGeometry(0.025, 0.025, 0.36, 8), toonMat(0x16a34a), 1.06);
    g.add(stem);
    const bud = makeMesh(new THREE.DodecahedronGeometry(0.13), toonMat(0xf43f5e), 1.08);
    bud.position.y = 0.20; g.add(bud);
  } else if (propName === 'coffee') {
    const mug = makeMesh(new THREE.CylinderGeometry(0.16, 0.13, 0.34, 14), toonMat(0xf8fafc), 1.08);
    g.add(mug);
    const sleeve = makeMesh(new THREE.CylinderGeometry(0.158, 0.145, 0.14, 14), toonMat(0xb45309), 1.04);
    sleeve.position.y = -0.02; g.add(sleeve);
    const lid = makeMesh(new THREE.CylinderGeometry(0.175, 0.175, 0.06, 14), toonMat(0x451a03), 1.06);
    lid.position.y = 0.18; g.add(lid);
    const ear = makeMesh(new THREE.TorusGeometry(0.075, 0.022, 6, 12, Math.PI), toonMat(0xe2e8f0), 1.04);
    ear.rotation.z = -Math.PI / 2; ear.position.set(0.14, 0.01, 0); g.add(ear);
    [[-0.04, 0.30], [0.05, 0.38]].forEach(([sx, sy]) => {
      const puff = new THREE.Mesh(new THREE.SphereGeometry(0.04, 6, 6), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.65 }));
      puff.position.set(sx, sy, 0); g.add(puff);
    });
  } else if (propName === 'microphone') {
    const stick = makeMesh(new THREE.CylinderGeometry(0.04, 0.04, 0.36, 10), toonMat(0x334155), 1.08);
    g.add(stick);
    const bulb = makeMesh(new THREE.SphereGeometry(0.13, 12, 12), toonMat(0x94a3b8), 1.08);
    bulb.position.y = 0.22; g.add(bulb);
  } else if (propName === 'spear') {
    // Stylized medieval long spear pitched diagonally outward in ready combat hold
    const spGrp = new THREE.Group();
    const shaft = makeMesh(new THREE.CylinderGeometry(0.032, 0.032, 2.35, 10), toonMat(0x7c4a26), 1.06);
    spGrp.add(shaft);
    const ferrule = makeMesh(new THREE.CylinderGeometry(0.048, 0.045, 0.14, 10), toonMat(0xf59e0b), 1.06);
    ferrule.position.y = 1.15; spGrp.add(ferrule);
    const tip = makeMesh(new THREE.ConeGeometry(0.12, 0.44, 6), toonMat(0xe2e8f0), 1.06);
    tip.position.y = 1.42; spGrp.add(tip);
    spGrp.rotation.x = 0.78; spGrp.rotation.z = -0.22; spGrp.position.set(0, 0.05, 0.25);
    g.add(spGrp);
  } else if (propName === 'shield') {
    // Ornate circular battle shield angled cleanly facing front-side
    const shGrp = new THREE.Group();
    const rim = makeMesh(new THREE.CylinderGeometry(0.56, 0.56, 0.08, 20), toonMat(0xeab308), 1.05);
    rim.rotation.x = Math.PI / 2; shGrp.add(rim);
    const face = makeMesh(new THREE.CylinderGeometry(0.47, 0.47, 0.095, 20), toonMat(0x0f766e), 1.03);
    face.rotation.x = Math.PI / 2; shGrp.add(face);
    const boss = makeMesh(new THREE.SphereGeometry(0.15, 14, 10), toonMat(0xe2e8f0), 1.06);
    boss.scale.set(1, 1, 0.6); boss.position.z = 0.06; shGrp.add(boss);
    shGrp.rotation.y = -0.55; shGrp.rotation.x = -0.35; shGrp.position.set(-0.08, 0.05, 0.26);
    g.add(shGrp);
  } else if (propName === 'sword') {
    const swGrp = new THREE.Group();
    const hilt = makeMesh(new THREE.CylinderGeometry(0.035, 0.035, 0.24, 8), toonMat(0x451a03), 1.06);
    swGrp.add(hilt);
    const guard = makeMesh(new THREE.BoxGeometry(0.32, 0.06, 0.08), toonMat(0xfacc15), 1.06);
    guard.position.y = 0.13; swGrp.add(guard);
    const blade = makeMesh(new THREE.BoxGeometry(0.09, 0.78, 0.035), toonMat(0xe2e8f0), 1.06);
    blade.position.y = 0.54; swGrp.add(blade);
    swGrp.rotation.z = -0.08; swGrp.rotation.x = -0.42; swGrp.position.set(0.08, 0.05, 0.16);
    g.add(swGrp);
  } else if (propName === 'candle') {
    const plate = makeMesh(new THREE.CylinderGeometry(0.16, 0.14, 0.04, 12), toonMat(0xd97706), 1.06);
    g.add(plate);
    const wax = makeMesh(new THREE.CylinderGeometry(0.06, 0.065, 0.24, 10), toonMat(0xfefce8), 1.06);
    wax.position.y = 0.14; g.add(wax);
    const flame = new THREE.Mesh(
      new THREE.ConeGeometry(0.055, 0.14, 8),
      toonMat(0xfef08a, { emissive: 0xf59e0b, emissiveIntensity: 1.0 })
    );
    flame.position.y = 0.32; g.add(flame);
  } else if (propName === 'paint_roller') {
    const pole = makeMesh(new THREE.CylinderGeometry(0.03, 0.03, 1.35, 8), toonMat(0x94a3b8), 1.05);
    pole.position.y = 0.55; g.add(pole);
    const arm = makeMesh(new THREE.BoxGeometry(0.18, 0.05, 0.05), toonMat(0x334155), 1.05);
    arm.position.set(0.08, 1.24, 0); g.add(arm);
    const roll = makeMesh(new THREE.CylinderGeometry(0.11, 0.11, 0.36, 14), toonMat(0xec4899), 1.06);
    roll.rotation.z = Math.PI / 2; roll.position.set(0.16, 1.24, 0); g.add(roll);
  } else if (propName === 'stopwatch') {
    const rim = makeMesh(new THREE.CylinderGeometry(0.24, 0.24, 0.08, 18), toonMat(0x94a3b8), 1.06);
    rim.rotation.x = Math.PI / 2; g.add(rim);
    const face = makeMesh(new THREE.CylinderGeometry(0.19, 0.19, 0.09, 18), toonMat(0xf8fafc), 1.03);
    face.rotation.x = Math.PI / 2; g.add(face);
    const hand = makeMesh(new THREE.BoxGeometry(0.03, 0.14, 0.03), toonMat(0xdc2626), 1.02);
    hand.position.set(0, 0.03, 0.06); hand.rotation.z = -0.6; g.add(hand);
    const knob = makeMesh(new THREE.CylinderGeometry(0.045, 0.045, 0.09, 10), toonMat(0x475569), 1.05);
    knob.position.y = 0.27; g.add(knob);
  } else if (propName === 'swatch_card') {
    const cardTex = makeHeldPropDocTex('document', lbl || 'COLOR SWATCH');
    const card = makeMesh(new THREE.BoxGeometry(0.46, 0.54, 0.05), toonMat(0xffffff, { map: cardTex }), 1.06);
    g.add(card);
    const swatch = makeMesh(new THREE.BoxGeometry(0.36, 0.24, 0.06), toonMat(0xf472b6), 1.03);
    swatch.position.y = -0.06; g.add(swatch);
  } else if (propName === 'paint_can') {
    const can = makeMesh(new THREE.CylinderGeometry(0.18, 0.18, 0.34, 14), toonMat(0xe2e8f0), 1.06);
    g.add(can);
    const band = makeMesh(new THREE.CylinderGeometry(0.185, 0.185, 0.14, 14), toonMat(0xdc2626), 1.03);
    g.add(band);
  }
  return g;
}

function buildHatMesh(hatType) {
  const g = new THREE.Group();
  if (!hatType || hatType === 'none') return g;
  if (hatType === 'top_hat') {
    g.add(makeMesh(new THREE.CylinderGeometry(0.76, 0.76, 0.08, 22), charToonMat(0x1e293b), 1.08));
    const cyl = makeMesh(new THREE.CylinderGeometry(0.5, 0.48, 0.62, 22), charToonMat(0x1e293b), 1.08);
    cyl.position.y = 0.34; g.add(cyl);
    const band = makeMesh(new THREE.CylinderGeometry(0.505, 0.505, 0.14, 22), charToonMat(0xdc2626), 1.03);
    band.position.y = 0.12; g.add(band);
  } else if (hatType === 'bowler' || hatType === 'detective') {
    g.add(makeMesh(new THREE.CylinderGeometry(0.72, 0.72, 0.08, 22), charToonMat(hatType === 'detective' ? 0x78350f : 0x1e293b), 1.08));
    const dome = makeMesh(new THREE.SphereGeometry(0.52, 20, 14, 0, Math.PI * 2, 0, Math.PI * 0.55), charToonMat(hatType === 'detective' ? 0x78350f : 0x1e293b), 1.08);
    dome.position.y = 0.02; g.add(dome);
  } else if (hatType === 'beret') {
    const pad = makeMesh(new THREE.SphereGeometry(0.56, 20, 12), charToonMat(0xdc2626), 1.08);
    pad.scale.set(1.15, 0.36, 1.05); pad.position.set(0.08, 0.08, 0);
    g.add(pad);
  } else if (hatType === 'hard_hat') {
    const cap = makeMesh(new THREE.SphereGeometry(0.57, 28, 18, 0, Math.PI * 2, 0, Math.PI * 0.52), charToonMat(0xfacc15), 1.075);
    g.add(cap);
    const visor = makeMesh(new THREE.CylinderGeometry(0.46, 0.48, 0.055, 24), charToonMat(0xeab308), 1.075);
    visor.scale.set(1.04, 1.0, 0.78);
    visor.rotation.x = 0.10;
    visor.position.set(0, 0.01, 0.39); g.add(visor);
  } else if (hatType === 'captain') {
    const top = makeMesh(new THREE.CylinderGeometry(0.68, 0.50, 0.26, 26), charToonMat(0xf8fafc), 1.075);
    top.position.y = 0.16; g.add(top);
    const band = makeMesh(new THREE.CylinderGeometry(0.52, 0.52, 0.11, 26), charToonMat(0x1e3a8a), 1.05);
    band.position.y = 0.04; g.add(band);
  } else if (hatType === 'crown') {
    const base = makeMesh(new THREE.CylinderGeometry(0.54, 0.48, 0.22, 16), charToonMat(0xfacc15), 1.075);
    base.position.y = 0.10; g.add(base);
    for (let ci = 0; ci < 5; ci++) {
      const ang = -0.9 + ci * 0.45;
      const pt = makeMesh(new THREE.ConeGeometry(0.10, 0.28, 6), charToonMat(0xfacc15), 1.075);
      pt.position.set(Math.sin(ang) * 0.45, 0.32, Math.cos(ang) * 0.45);
      g.add(pt);
      const gem = makeMesh(new THREE.SphereGeometry(0.055, 10, 8), charToonMat(ci % 2 === 0 ? 0xdc2626 : 0x0ea5e9), 1.05);
      gem.position.set(Math.sin(ang) * 0.50, 0.10, Math.cos(ang) * 0.50);
      g.add(gem);
    }
  } else if (hatType === 'cap') {
    const dome = makeMesh(new THREE.SphereGeometry(0.56, 28, 18, 0, Math.PI * 2, 0, Math.PI * 0.52), charToonMat(0x1d4ed8), 1.075);
    g.add(dome);
    const btn = makeMesh(new THREE.SphereGeometry(0.06, 12, 10), charToonMat(0xdc2626), 1.06);
    btn.position.set(0, 0.56, 0); g.add(btn);
    const brim = makeMesh(new THREE.CylinderGeometry(0.44, 0.47, 0.05, 24), charToonMat(0xdc2626), 1.075);
    brim.scale.set(1.02, 1.0, 0.84);
    brim.rotation.x = 0.12;
    brim.position.set(0, 0.01, 0.40); g.add(brim);
  }
  return g;
}

function shadeHex(hexInt, factor) {
  const r = Math.min(255, Math.max(0, Math.round(((hexInt >> 16) & 255) * factor)));
  const g = Math.min(255, Math.max(0, Math.round(((hexInt >> 8) & 255) * factor)));
  const b = Math.min(255, Math.max(0, Math.round((hexInt & 255) * factor)));
  return (r << 16) | (g << 8) | b;
}

function makeJointedArm(upperRotZ, upperRotX, foreRotZ, foreRotX, propName, sleeveCol, skinCol, isRightSide, radiusScale, propLabel) {
  const rs = radiusScale || 1.0;
  const isStickLimb = rs < 0.80;
  const shoulder = new THREE.Group();
  shoulder.rotation.z = upperRotZ;
  shoulder.rotation.x = upperRotX;
  const sc = sleeveCol || 0x0b0f17;
  const sk = skinCol || 0xd4a373;
  const armMat = isStickLimb ? inkLimbMat : charToonMat(sc);
  const handMat = isStickLimb ? inkLimbMat : charToonMat(sk);
  const shoulderCap = makeMesh(new THREE.SphereGeometry(0.052 * rs, 10, 10), armMat, 0);
  shoulder.add(shoulderCap);
  const upper = makeMesh(new THREE.CylinderGeometry(0.046 * rs, 0.042 * rs, 0.34, 10), armMat, 0);
  upper.position.y = -0.17;
  shoulder.add(upper);

  const elbow = new THREE.Group();
  elbow.position.y = -0.34;
  elbow.rotation.z = foreRotZ;
  elbow.rotation.x = foreRotX;
  const elbowCap = makeMesh(new THREE.SphereGeometry(0.042 * rs, 10, 8), armMat, 0);
  elbow.add(elbowCap);
  const fore = makeMesh(new THREE.CylinderGeometry(0.040 * rs, 0.036 * rs, 0.30, 10), armMat, 0);
  fore.position.y = -0.15;
  elbow.add(fore);
  if (!isStickLimb) {
    const cuff = makeMesh(new THREE.CylinderGeometry(0.044 * rs, 0.044 * rs, 0.035, 10), charToonMat(shadeHex(sc, 1.18)), 1.04);
    cuff.position.y = -0.29;
    elbow.add(cuff);
  }
  const hScale = isStickLimb ? 0.96 : 1.0;
  const hand = makeMesh(new THREE.SphereGeometry(0.082 * hScale, 12, 12), handMat, isStickLimb ? 0 : 1.06);
  hand.scale.set(0.95, 1.12, 0.78);
  hand.position.y = -0.33;
  elbow.add(hand);
  const thumb = makeMesh(new THREE.SphereGeometry(0.034 * hScale, 8, 8), handMat, isStickLimb ? 0 : 1.05);
  thumb.scale.set(0.80, 1.35, 0.80);
  thumb.position.set(isRightSide ? -0.068 * hScale : 0.068 * hScale, -0.315, 0.035);
  thumb.rotation.z = isRightSide ? 0.55 : -0.55;
  elbow.add(thumb);

  if (propName && propName !== 'none') {
    const pMesh = makePropMesh(propName, propLabel || '');
    pMesh.position.set(0, -0.35, 0.18);
    elbow.add(pMesh);
  }
  shoulder.add(elbow);
  return shoulder;
}

function buildHairMesh(hairStyle, outfitColorInt) {
  const g = new THREE.Group();
  const hairCol = (hairStyle === 'spiky') ? 0x292524 : 0x4a2c18;
  const hairMat = charToonMat(hairCol);
  if (hairStyle === 'bald') return g;
  if (hairStyle === 'spiky') {
    const cap = makeMesh(new THREE.SphereGeometry(0.57, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.42), hairMat, 1.07);
    cap.rotation.x = -0.22; cap.position.y = -0.27; g.add(cap);
    const quiff = makeMesh(new THREE.SphereGeometry(0.24, 16, 12), hairMat, 1.07);
    quiff.scale.set(1.38, 0.72, 1.12);
    quiff.position.set(0.06, 0.20, 0.14);
    quiff.rotation.z = -0.18;
    g.add(quiff);
  } else if (hairStyle === 'curly') {
    const backCap = makeMesh(new THREE.SphereGeometry(0.58, 22, 14, 0, Math.PI * 2, 0, Math.PI * 0.46), hairMat, 1.06);
    backCap.rotation.x = -0.32; backCap.position.y = -0.27; g.add(backCap);
    for (let i = 0; i < 7; i++) {
      const ang = -0.9 + i * 0.30;
      const puff = makeMesh(new THREE.SphereGeometry(0.20, 12, 10), hairMat, 1.06);
      puff.position.set(Math.sin(ang) * 0.44, 0.16 + Math.cos(ang * 1.4) * 0.12, Math.cos(ang) * 0.18 - 0.10);
      g.add(puff);
    }
  } else if (hairStyle === 'bun') {
    const cap = makeMesh(new THREE.SphereGeometry(0.575, 22, 16, 0, Math.PI * 2, 0, Math.PI * 0.44), hairMat, 1.06);
    cap.rotation.x = -0.22; cap.position.y = -0.27; g.add(cap);
    const bun = makeMesh(new THREE.SphereGeometry(0.23, 14, 12), hairMat, 1.07);
    bun.position.set(0, 0.28, -0.34); g.add(bun);
  } else if (hairStyle === 'hoodie') {
    const hood = makeMesh(new THREE.SphereGeometry(0.68, 24, 18, 0, Math.PI * 2, 0, Math.PI * 0.56), charToonMat(outfitColorInt), 1.06);
    hood.rotation.x = -0.64; hood.position.set(0, -0.35, -0.22);
    g.add(hood);
  } else {
    // Sleek sculpted brown swept hair matching BOSS character sheet (high above brows, layered side swoop)
    const cap = makeMesh(new THREE.SphereGeometry(0.57, 28, 18, 0, Math.PI * 2, 0, Math.PI * 0.40), hairMat, 1.065);
    cap.rotation.x = -0.22; cap.position.y = -0.27; g.add(cap);
    const wave = makeMesh(new THREE.SphereGeometry(0.24, 18, 14), hairMat, 1.065);
    wave.scale.set(1.55, 0.54, 1.02);
    wave.position.set(-0.08, 0.21, 0.15);
    wave.rotation.z = 0.18;
    g.add(wave);
    const sideLock = makeMesh(new THREE.SphereGeometry(0.15, 14, 10), hairMat, 1.06);
    sideLock.scale.set(1.15, 0.55, 0.88);
    sideLock.position.set(0.22, 0.14, 0.18);
    sideLock.rotation.z = -0.24;
    g.add(sideLock);
  }
  return g;
}

const ANIM_CLIP_CACHE = {};
const _tmpEuler = new THREE.Euler();
const _tmpQuat = new THREE.Quaternion();

function _qKeys(times, eulerArr) {
  const vals = [];
  for (let i = 0; i < eulerArr.length; i++) {
    const e = eulerArr[i];
    _tmpEuler.set(e[0] || 0, e[1] || 0, e[2] || 0, 'XYZ');
    _tmpQuat.setFromEuler(_tmpEuler);
    vals.push(_tmpQuat.x, _tmpQuat.y, _tmpQuat.z, _tmpQuat.w);
  }
  return vals;
}

function _makeLoopClip(name, dur, boneKeyframes, hipPosKeys) {
  const tracks = [];
  if (hipPosKeys && hipPosKeys.times && hipPosKeys.vals) {
    tracks.push(new THREE.VectorKeyframeTrack('hips.position', hipPosKeys.times, hipPosKeys.vals));
  }
  for (const [bName, kf] of Object.entries(boneKeyframes || {})) {
    tracks.push(new THREE.QuaternionKeyframeTrack(`${bName}.quaternion`, kf.times, _qKeys(kf.times, kf.eulers)));
  }
  return new THREE.AnimationClip(name, dur, tracks);
}

function getHumanoidAnimClips() {
  if (Object.keys(ANIM_CLIP_CACHE).length > 0) return ANIM_CLIP_CACHE;
  const t3 = [0, 0.6, 1.2];
  const t4 = [0, 0.35, 0.7, 1.05];
  const tWalk = [0, 0.25, 0.5, 0.75, 1.0];
  const tRun = [0, 0.16, 0.32, 0.48, 0.64];

  ANIM_CLIP_CACHE.idle_breathe = _makeLoopClip('idle_breathe', 1.2, {
    spine: { times: t3, eulers: [[0.02, 0, 0], [-0.02, 0, 0.015], [0.02, 0, 0]] },
    head: { times: t3, eulers: [[0, 0, 0], [-0.03, 0.02, 0], [0, 0, 0]] },
  });
  ANIM_CLIP_CACHE.talk_gesture = _makeLoopClip('talk_gesture', 1.05, {
    spine: { times: t4, eulers: [[0.03, -0.04, 0], [0.06, 0.05, 0.02], [0.02, -0.02, -0.01], [0.03, -0.04, 0]] },
    rUpperArm: { times: t4, eulers: [[-0.25, 0, 0.28], [-0.55, 0, 0.48], [-0.32, 0, 0.24], [-0.25, 0, 0.28]] },
    lUpperArm: { times: t4, eulers: [[-0.18, 0, -0.18], [-0.36, 0, -0.32], [-0.14, 0, -0.15], [-0.18, 0, -0.18]] },
  });
  ANIM_CLIP_CACHE.walk_confident = _makeLoopClip('walk_confident', 1.0, {
    spine: { times: tWalk, eulers: [[0.05, -0.08, 0.03], [0.04, 0, 0], [0.05, 0.08, -0.03], [0.04, 0, 0], [0.05, -0.08, 0.03]] },
    lThigh: { times: tWalk, eulers: [[0.38, 0, 0], [0, 0, 0], [-0.38, 0, 0], [0, 0, 0], [0.38, 0, 0]] },
    rThigh: { times: tWalk, eulers: [[-0.38, 0, 0], [0, 0, 0], [0.38, 0, 0], [0, 0, 0], [-0.38, 0, 0]] },
    lShin: { times: tWalk, eulers: [[0.08, 0, 0], [0.42, 0, 0], [0.12, 0, 0], [0.06, 0, 0], [0.08, 0, 0]] },
    rShin: { times: tWalk, eulers: [[0.12, 0, 0], [0.06, 0, 0], [0.08, 0, 0], [0.42, 0, 0], [0.12, 0, 0]] },
    lUpperArm: { times: tWalk, eulers: [[-0.36, 0, -0.12], [0, 0, -0.10], [0.32, 0, -0.12], [0, 0, -0.10], [-0.36, 0, -0.12]] },
    rUpperArm: { times: tWalk, eulers: [[0.32, 0, 0.12], [0, 0, 0.10], [-0.36, 0, 0.12], [0, 0, 0.10], [0.32, 0, 0.12]] },
  }, { times: tWalk, vals: [0, 0, 0, 0, 0.045, 0, 0, 0, 0, 0, 0.045, 0, 0, 0, 0] });
  ANIM_CLIP_CACHE.run_panic = _makeLoopClip('run_panic', 0.64, {
    spine: { times: tRun, eulers: [[0.24, -0.14, 0.05], [0.22, 0, 0], [0.24, 0.14, -0.05], [0.22, 0, 0], [0.24, -0.14, 0.05]] },
    lThigh: { times: tRun, eulers: [[0.65, 0, 0], [0, 0, 0], [-0.62, 0, 0], [0, 0, 0], [0.65, 0, 0]] },
    rThigh: { times: tRun, eulers: [[-0.62, 0, 0], [0, 0, 0], [0.65, 0, 0], [0, 0, 0], [-0.62, 0, 0]] },
    lShin: { times: tRun, eulers: [[0.15, 0, 0], [0.85, 0, 0], [0.22, 0, 0], [0.12, 0, 0], [0.15, 0, 0]] },
    rShin: { times: tRun, eulers: [[0.22, 0, 0], [0.12, 0, 0], [0.15, 0, 0], [0.85, 0, 0], [0.22, 0, 0]] },
    lUpperArm: { times: tRun, eulers: [[-0.72, 0, -0.25], [0, 0, -0.20], [0.58, 0, -0.25], [0, 0, -0.20], [-0.72, 0, -0.25]] },
    rUpperArm: { times: tRun, eulers: [[0.58, 0, 0.25], [0, 0, 0.20], [-0.72, 0, 0.25], [0, 0, 0.20], [0.58, 0, 0.25]] },
  }, { times: tRun, vals: [0, 0, 0, 0, 0.075, 0, 0, 0, 0, 0, 0.075, 0, 0, 0, 0] });
  ANIM_CLIP_CACHE.sit_chair = _makeLoopClip('sit_chair', 1.2, {
    spine: { times: t3, eulers: [[0.06, 0, 0], [0.09, 0.03, 0], [0.06, 0, 0]] },
    lThigh: { times: t3, eulers: [[-1.45, 0, -0.06], [-1.45, 0, -0.06], [-1.45, 0, -0.06]] },
    rThigh: { times: t3, eulers: [[-1.45, 0, 0.06], [-1.45, 0, 0.06], [-1.45, 0, 0.06]] },
    lShin: { times: t3, eulers: [[1.42, 0, 0], [1.42, 0, 0], [1.42, 0, 0]] },
    rShin: { times: t3, eulers: [[1.42, 0, 0], [1.42, 0, 0], [1.42, 0, 0]] },
    lUpperArm: { times: t3, eulers: [[-0.38, 0, -0.15], [-0.42, 0, -0.18], [-0.38, 0, -0.15]] },
    rUpperArm: { times: t3, eulers: [[-0.38, 0, 0.15], [-0.42, 0, 0.18], [-0.38, 0, 0.15]] },
  }, { times: t3, vals: [0, -0.34, 0, 0, -0.34, 0, 0, -0.34, 0] });
  ANIM_CLIP_CACHE.drive_wheel = _makeLoopClip('drive_wheel', 1.05, {
    spine: { times: t4, eulers: [[0.10, -0.03, -0.02], [0.12, 0.04, 0.02], [0.10, -0.02, 0], [0.10, -0.03, -0.02]] },
    lThigh: { times: t4, eulers: [[-1.38, 0, -0.05], [-1.38, 0, -0.05], [-1.38, 0, -0.05], [-1.38, 0, -0.05]] },
    rThigh: { times: t4, eulers: [[-1.38, 0, 0.05], [-1.38, 0, 0.05], [-1.38, 0, 0.05], [-1.38, 0, 0.05]] },
    lShin: { times: t4, eulers: [[1.25, 0, 0], [1.25, 0, 0], [1.25, 0, 0], [1.25, 0, 0]] },
    rShin: { times: t4, eulers: [[1.25, 0, 0], [1.25, 0, 0], [1.25, 0, 0], [1.25, 0, 0]] },
    lUpperArm: { times: t4, eulers: [[-0.95, 0.15, -0.12], [-0.90, 0.15, -0.18], [-0.95, 0.15, -0.12], [-0.95, 0.15, -0.12]] },
    rUpperArm: { times: t4, eulers: [[-0.95, -0.15, 0.12], [-1.00, -0.15, 0.18], [-0.95, -0.15, 0.12], [-0.95, -0.15, 0.12]] },
  }, { times: t4, vals: [0, -0.32, 0, 0, -0.30, 0, 0, -0.32, 0, 0, -0.32, 0] });
  ANIM_CLIP_CACHE.open_door = _makeLoopClip('open_door', 1.05, {
    spine: { times: t4, eulers: [[0.08, -0.10, 0], [0.16, 0.08, 0], [0.06, 0.15, 0], [0.08, -0.10, 0]] },
    rUpperArm: { times: t4, eulers: [[-0.75, 0, 0.18], [-1.05, 0, 0.25], [-0.62, 0, 0.45], [-0.75, 0, 0.18]] },
  });
  ANIM_CLIP_CACHE.throw_toss = _makeLoopClip('throw_toss', 1.05, {
    spine: { times: t4, eulers: [[-0.14, 0.28, -0.06], [0.22, -0.32, 0.08], [0.10, -0.18, 0.04], [-0.14, 0.28, -0.06]] },
    rUpperArm: { times: t4, eulers: [[0.65, 0, 0.85], [-1.45, 0, 0.32], [-0.95, 0, 0.18], [0.65, 0, 0.85]] },
  });
  ANIM_CLIP_CACHE.point_forward = _makeLoopClip('point_forward', 1.2, {
    spine: { times: t3, eulers: [[0.10, -0.12, 0], [0.14, -0.15, 0.02], [0.10, -0.12, 0]] },
    rUpperArm: { times: t3, eulers: [[-1.12, 0, 0.22], [-1.22, 0, 0.26], [-1.12, 0, 0.22]] },
  });
  ANIM_CLIP_CACHE.shock_recoil = _makeLoopClip('shock_recoil', 1.05, {
    spine: { times: t4, eulers: [[-0.24, 0, 0], [-0.30, 0.06, -0.05], [-0.22, -0.04, 0.04], [-0.24, 0, 0]] },
    head: { times: t4, eulers: [[-0.16, 0, 0], [-0.22, 0.08, 0], [-0.15, -0.06, 0], [-0.16, 0, 0]] },
    lUpperArm: { times: t4, eulers: [[-0.55, 0, -0.68], [-0.72, 0, -0.82], [-0.55, 0, -0.68], [-0.55, 0, -0.68]] },
    rUpperArm: { times: t4, eulers: [[-0.55, 0, 0.68], [-0.72, 0, 0.82], [-0.55, 0, 0.68], [-0.55, 0, 0.68]] },
  });
  ANIM_CLIP_CACHE.laugh_bounce = _makeLoopClip('laugh_bounce', 0.8, {
    spine: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[-0.10, 0, -0.04], [-0.18, 0, 0.04], [-0.10, 0, -0.04], [-0.18, 0, 0.04], [-0.10, 0, -0.04]] },
    head: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[-0.12, 0, 0], [-0.24, 0, 0.05], [-0.12, 0, 0], [-0.24, 0, -0.05], [-0.12, 0, 0]] },
  }, { times: [0, 0.2, 0.4, 0.6, 0.8], vals: [0, 0, 0, 0, 0.06, 0, 0, 0, 0, 0, 0.06, 0, 0, 0, 0] });
  ANIM_CLIP_CACHE.type_desk = _makeLoopClip('type_desk', 0.6, {
    spine: { times: [0, 0.3, 0.6], eulers: [[0.14, 0, 0], [0.16, 0.02, 0], [0.14, 0, 0]] },
    lUpperArm: { times: [0, 0.15, 0.3, 0.45, 0.6], eulers: [[-0.65, 0, -0.14], [-0.75, 0, -0.16], [-0.65, 0, -0.14], [-0.72, 0, -0.15], [-0.65, 0, -0.14]] },
    rUpperArm: { times: [0, 0.15, 0.3, 0.45, 0.6], eulers: [[-0.75, 0, 0.16], [-0.65, 0, 0.14], [-0.75, 0, 0.16], [-0.66, 0, 0.15], [-0.75, 0, 0.16]] },
  });
  ANIM_CLIP_CACHE.nod_agree = _makeLoopClip('nod_agree', 0.8, {
    head: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[0.18, 0, 0], [-0.04, 0, 0], [0.18, 0, 0], [-0.04, 0, 0], [0.18, 0, 0]] },
  });
  ANIM_CLIP_CACHE.sneak_tiptoe = _makeLoopClip('sneak_tiptoe', 1.0, {
    spine: { times: tWalk, eulers: [[0.26, -0.06, 0], [0.28, 0, 0], [0.26, 0.06, 0], [0.28, 0, 0], [0.26, -0.06, 0]] },
    lThigh: { times: tWalk, eulers: [[0.28, 0, 0], [0, 0, 0], [-0.28, 0, 0], [0, 0, 0], [0.28, 0, 0]] },
    rThigh: { times: tWalk, eulers: [[-0.28, 0, 0], [0, 0, 0], [0.28, 0, 0], [0, 0, 0], [-0.28, 0, 0]] },
    lShin: { times: tWalk, eulers: [[0.38, 0, 0], [0.55, 0, 0], [0.38, 0, 0], [0.42, 0, 0], [0.38, 0, 0]] },
    rShin: { times: tWalk, eulers: [[0.38, 0, 0], [0.42, 0, 0], [0.38, 0, 0], [0.55, 0, 0], [0.38, 0, 0]] },
  }, { times: tWalk, vals: [0, -0.12, 0, 0, -0.09, 0, 0, -0.12, 0, 0, -0.09, 0, 0, -0.12, 0] });
  ANIM_CLIP_CACHE.celebrate_jump = _makeLoopClip('celebrate_jump', 0.9, {
    spine: { times: [0, 0.3, 0.6, 0.9], eulers: [[-0.08, 0, 0], [-0.14, 0, 0.05], [-0.14, 0, -0.05], [-0.08, 0, 0]] },
    lUpperArm: { times: [0, 0.3, 0.6, 0.9], eulers: [[-0.2, 0, -1.65], [-0.2, 0, -1.85], [-0.2, 0, -1.75], [-0.2, 0, -1.65]] },
    rUpperArm: { times: [0, 0.3, 0.6, 0.9], eulers: [[-0.2, 0, 1.65], [-0.2, 0, 1.85], [-0.2, 0, 1.75], [-0.2, 0, 1.65]] },
  }, { times: [0, 0.3, 0.6, 0.9], vals: [0, 0, 0, 0, 0.16, 0, 0, 0.04, 0, 0, 0, 0] });
  ANIM_CLIP_CACHE.facepalm = _makeLoopClip('facepalm', 1.2, {
    spine: { times: t3, eulers: [[0.14, 0, 0], [0.18, 0, -0.04], [0.14, 0, 0]] },
    head: { times: t3, eulers: [[0.22, 0, 0], [0.26, -0.05, 0], [0.22, 0, 0]] },
    rUpperArm: { times: t3, eulers: [[-0.85, 0, 0.65], [-0.90, 0, 0.68], [-0.85, 0, 0.65]] },
  });
  ANIM_CLIP_CACHE.whisper_lean = _makeLoopClip('whisper_lean', 1.2, {
    spine: { times: t3, eulers: [[0.16, 0.18, 0.08], [0.20, 0.22, 0.10], [0.16, 0.18, 0.08]] },
    rUpperArm: { times: t3, eulers: [[-0.65, 0, 0.95], [-0.70, 0, 1.00], [-0.65, 0, 0.95]] },
  });
  ANIM_CLIP_CACHE.shiver_cold = _makeLoopClip('shiver_cold', 0.4, {
    spine: { times: [0, 0.1, 0.2, 0.3, 0.4], eulers: [[0.10, 0, 0.04], [0.10, 0, -0.04], [0.10, 0, 0.04], [0.10, 0, -0.04], [0.10, 0, 0.04]] },
  });
  ANIM_CLIP_CACHE.look_up = _makeLoopClip('look_up', 1.2, {
    spine: { times: t3, eulers: [[-0.12, 0, 0], [-0.15, 0, 0], [-0.12, 0, 0]] },
    head: { times: t3, eulers: [[-0.36, 0, 0], [-0.40, 0.04, 0], [-0.36, 0, 0]] },
  });
  ANIM_CLIP_CACHE.bow_respect = _makeLoopClip('bow_respect', 1.2, {
    spine: { times: t3, eulers: [[0.08, 0, 0], [0.46, 0, 0], [0.08, 0, 0]] },
    head: { times: t3, eulers: [[0.10, 0, 0], [0.28, 0, 0], [0.10, 0, 0]] },
  });
  ANIM_CLIP_CACHE.panic_flail = _makeLoopClip('panic_flail', 0.6, {
    spine: { times: [0, 0.15, 0.3, 0.45, 0.6], eulers: [[-0.08, 0, -0.08], [-0.10, 0, 0.08], [-0.08, 0, -0.08], [-0.10, 0, 0.08], [-0.08, 0, -0.08]] },
    lUpperArm: { times: [0, 0.15, 0.3, 0.45, 0.6], eulers: [[-0.6, 0, -1.2], [-0.8, 0, -0.6], [-0.6, 0, -1.2], [-0.8, 0, -0.6], [-0.6, 0, -1.2]] },
    rUpperArm: { times: [0, 0.15, 0.3, 0.45, 0.6], eulers: [[-0.8, 0, 0.6], [-0.6, 0, 1.2], [-0.8, 0, 0.6], [-0.6, 0, 1.2], [-0.8, 0, 0.6]] },
  });
  ANIM_CLIP_CACHE.lean_in = _makeLoopClip('lean_in', 1.2, {
    spine: { times: t3, eulers: [[0.22, 0, 0], [0.26, 0.03, 0], [0.22, 0, 0]] },
  });
  ANIM_CLIP_CACHE.water_plant = _makeLoopClip('water_plant', 1.2, {
    spine: { times: t3, eulers: [[0.12, 0.08, 0], [0.16, 0.12, 0], [0.12, 0.08, 0]] },
    rUpperArm: { times: t3, eulers: [[-0.65, 0, 0.85], [-0.72, 0, 0.92], [-0.65, 0, 0.85]] },
  });
  ANIM_CLIP_CACHE.stamp_desk = _makeLoopClip('stamp_desk', 0.8, {
    spine: { times: [0, 0.2, 0.4, 0.8], eulers: [[-0.08, 0, 0], [0.20, -0.06, 0], [0.06, 0, 0], [-0.08, 0, 0]] },
    rUpperArm: { times: [0, 0.2, 0.4, 0.8], eulers: [[-1.1, 0, 0.4], [-0.45, 0, 0.2], [-0.6, 0, 0.25], [-1.1, 0, 0.4]] },
  });
  ANIM_CLIP_CACHE.film_phone = _makeLoopClip('film_phone', 1.2, {
    spine: { times: t3, eulers: [[0.06, 0, 0], [0.08, 0.03, 0], [0.06, 0, 0]] },
    rUpperArm: { times: t3, eulers: [[-1.20, 0, 0.30], [-1.25, 0, 0.32], [-1.20, 0, 0.30]] },
  });
  ANIM_CLIP_CACHE.dance_groove = _makeLoopClip('dance_groove', 0.8, {
    spine: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[0.04, -0.14, 0.10], [0, 0, 0], [0.04, 0.14, -0.10], [0, 0, 0], [0.04, -0.14, 0.10]] },
    lUpperArm: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[-0.4, 0, -1.1], [-0.2, 0, -0.7], [-0.4, 0, -1.3], [-0.2, 0, -0.7], [-0.4, 0, -1.1]] },
    rUpperArm: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[-0.4, 0, 1.3], [-0.2, 0, 0.7], [-0.4, 0, 1.1], [-0.2, 0, 0.7], [-0.4, 0, 1.3]] },
  }, { times: [0, 0.2, 0.4, 0.6, 0.8], vals: [0, 0, 0, 0, 0.07, 0, 0, 0, 0, 0, 0.07, 0, 0, 0, 0] });
  ANIM_CLIP_CACHE.raise_weapon = _makeLoopClip('raise_weapon', 1.0, {
    spine: { times: [0, 0.5, 1.0], eulers: [[-0.08, -0.14, 0], [-0.12, -0.16, 0], [-0.08, -0.14, 0]] },
    rUpperArm: { times: [0, 0.5, 1.0], eulers: [[-0.80, 0, 1.65], [-0.88, 0, 1.72], [-0.80, 0, 1.65]] },
  });
  ANIM_CLIP_CACHE.thrust_lunge = _makeLoopClip('thrust_lunge', 0.8, {
    spine: { times: [0, 0.25, 0.55, 0.8], eulers: [[-0.06, 0.18, 0], [0.24, -0.26, 0], [0.14, -0.14, 0], [-0.06, 0.18, 0]] },
    rUpperArm: { times: [0, 0.25, 0.55, 0.8], eulers: [[-0.4, 0, 0.4], [-1.52, 0, 0.55], [-1.25, 0, 0.45], [-0.4, 0, 0.4]] },
  });
  ANIM_CLIP_CACHE.headache_grip = _makeLoopClip('headache_grip', 0.8, {
    spine: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[0.14, 0, -0.05], [0.18, 0, 0.05], [0.14, 0, -0.05], [0.18, 0, 0.05], [0.14, 0, -0.05]] },
    head: { times: [0, 0.2, 0.4, 0.6, 0.8], eulers: [[0.18, -0.08, 0], [0.22, 0.08, 0], [0.18, -0.08, 0], [0.22, 0.08, 0], [0.18, -0.08, 0]] },
    lUpperArm: { times: [0, 0.4, 0.8], eulers: [[-0.85, 0, -1.25], [-0.90, 0, -1.32], [-0.85, 0, -1.25]] },
    rUpperArm: { times: [0, 0.4, 0.8], eulers: [[-0.85, 0, 1.25], [-0.90, 0, 1.32], [-0.85, 0, 1.25]] },
  });
  ANIM_CLIP_CACHE.kneel_work = _makeLoopClip('kneel_work', 1.2, {
    spine: { times: t3, eulers: [[0.32, 0, 0], [0.38, 0.04, 0], [0.32, 0, 0]] },
    lThigh: { times: t3, eulers: [[-1.35, 0, 0], [-1.35, 0, 0], [-1.35, 0, 0]] },
    rThigh: { times: t3, eulers: [[-0.85, 0, 0], [-0.85, 0, 0], [-0.85, 0, 0]] },
    lShin: { times: t3, eulers: [[1.65, 0, 0], [1.65, 0, 0], [1.65, 0, 0]] },
    rShin: { times: t3, eulers: [[1.45, 0, 0], [1.45, 0, 0], [1.45, 0, 0]] },
    rUpperArm: { times: t3, eulers: [[-0.85, 0, 0.2], [-1.05, 0, 0.25], [-0.85, 0, 0.2]] },
  }, { times: t3, vals: [0, -0.28, 0, 0, -0.28, 0, 0, -0.28, 0] });
  ANIM_CLIP_CACHE.hold_coffee = _makeLoopClip('hold_coffee', 1.2, {
    spine: { times: t3, eulers: [[0.03, 0, 0], [0.05, 0.02, 0], [0.03, 0, 0]] },
    rUpperArm: { times: t3, eulers: [[-0.45, 0, 0.35], [-0.52, 0, 0.38], [-0.45, 0, 0.35]] },
  });
  ANIM_CLIP_CACHE.hold_phone = _makeLoopClip('hold_phone', 1.2, {
    spine: { times: t3, eulers: [[0.10, 0, 0], [0.12, 0.02, 0], [0.10, 0, 0]] },
    head: { times: t3, eulers: [[0.18, 0, 0], [0.20, 0, 0], [0.18, 0, 0]] },
    lUpperArm: { times: t3, eulers: [[-0.65, 0, -0.20], [-0.68, 0, -0.22], [-0.65, 0, -0.20]] },
    rUpperArm: { times: t3, eulers: [[-0.65, 0, 0.20], [-0.68, 0, 0.22], [-0.65, 0, 0.20]] },
  });
  return ANIM_CLIP_CACHE;
}

window.preloadAnimClips = async function(clipGlbMap) {
  if (!clipGlbMap || typeof clipGlbMap !== 'object' || typeof THREE.GLTFLoader !== 'function') return 0;
  const loader = new THREE.GLTFLoader();
  let loaded = 0;
  getHumanoidAnimClips();
  for (const [name, b64] of Object.entries(clipGlbMap)) {
    if (!name || !b64) continue;
    try {
      const binStr = atob(b64);
      const bytes = new Uint8Array(binStr.length);
      for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);
      const gltf = await new Promise((resolve) => loader.parse(bytes.buffer, '', (r) => resolve(r), () => resolve(null)));
      if (gltf && Array.isArray(gltf.animations) && gltf.animations.length > 0) {
        ANIM_CLIP_CACHE[String(name)] = gltf.animations[0];
        loaded++;
      }
    } catch (e) {}
  }
  return loaded;
};

function buildHumanoidRig() {
  const mkBone = (name, x, y, z) => {
    const b = new THREE.Bone();
    b.name = name;
    b.position.set(x, y, z);
    return b;
  };
  const hips = mkBone('hips', 0, 0, 0);
  const spine = mkBone('spine', 0, 0.18, 0);
  const chest = mkBone('chest', 0, 0.34, 0);
  const neck = mkBone('neck', 0, 0.24, 0);
  const head = mkBone('head', 0, 0.14, 0);
  hips.add(spine); spine.add(chest); chest.add(neck); neck.add(head);

  const lShoulder = mkBone('lShoulder', -0.18, 0.18, 0);
  const lUpperArm = mkBone('lUpperArm', -0.06, 0, 0);
  const lForeArm = mkBone('lForeArm', 0, -0.34, 0);
  chest.add(lShoulder); lShoulder.add(lUpperArm); lUpperArm.add(lForeArm);

  const rShoulder = mkBone('rShoulder', 0.18, 0.18, 0);
  const rUpperArm = mkBone('rUpperArm', 0.06, 0, 0);
  const rForeArm = mkBone('rForeArm', 0, -0.34, 0);
  chest.add(rShoulder); rShoulder.add(rUpperArm); rUpperArm.add(rForeArm);

  const lThigh = mkBone('lThigh', -0.13, 0, 0);
  const lShin = mkBone('lShin', 0, -0.43, 0);
  const lFoot = mkBone('lFoot', 0, -0.43, 0);
  hips.add(lThigh); lThigh.add(lShin); lShin.add(lFoot);

  const rThigh = mkBone('rThigh', 0.13, 0, 0);
  const rShin = mkBone('rShin', 0, -0.43, 0);
  const rFoot = mkBone('rFoot', 0, -0.43, 0);
  hips.add(rThigh); rThigh.add(rShin); rShin.add(rFoot);

  const bones = { hips, spine, chest, neck, head, lShoulder, lUpperArm, lForeArm, rShoulder, rUpperArm, rForeArm, lThigh, lShin, lFoot, rThigh, rShin, rFoot };
  const skeleton = new THREE.Skeleton(Object.values(bones));
  return { hips, bones, skeleton };
}

function mapActionToClipName(action, isSpeaking, mood) {
  const m = {
    talk: isSpeaking ? 'talk_gesture' : 'idle_breathe',
    walk: 'walk_confident',
    run: 'run_panic',
    sit: 'sit_chair',
    drive: 'drive_wheel',
    open_door: 'open_door',
    throw: 'throw_toss',
    point: 'point_forward',
    recoil: 'shock_recoil',
    laugh: 'laugh_bounce',
    type: 'type_desk',
    nod: 'nod_agree',
    sneak: 'sneak_tiptoe',
    celebrate: 'celebrate_jump',
    facepalm: 'facepalm',
    whisper: 'whisper_lean',
    shiver: 'shiver_cold',
    look_up: 'look_up',
    bow: 'bow_respect',
    panic: 'panic_flail',
    lean_in: 'lean_in',
    water_plant: 'water_plant',
    stamp: 'stamp_desk',
    film: 'film_phone',
    dance: 'dance_groove',
    raise_weapon: 'raise_weapon',
    thrust: 'thrust_lunge',
    headache_grip: 'headache_grip',
    kneel_work: 'kneel_work',
    hold_coffee: 'hold_coffee',
    hold_phone: 'hold_phone',
  };
  if (m[action]) return m[action];
  if (mood === 'shocked' || mood === 'panic') return 'shock_recoil';
  return isSpeaking ? 'talk_gesture' : 'idle_breathe';
}

function buildCharacter(spec, opts) {
  const root = new THREE.Group();
  const rig = buildHumanoidRig();
  root.add(rig.hips);
  const clips = getHumanoidAnimClips();
  const mixer = new THREE.AnimationMixer(rig.hips);
  const clipName = mapActionToClipName(opts.action || 'talk', Boolean(opts.isSpeaking), opts.mood);
  const prevClipName = opts.prevAction ? mapActionToClipName(opts.prevAction, Boolean(opts.isSpeaking), opts.mood) : null;
  const clipBlend = opts.cueBlend != null ? springEase(opts.cueBlend, 180, 14) : 1.0;
  const curClip = clips[clipName] || clips.idle_breathe;
  const curAct = mixer.clipAction(curClip);
  curAct.enabled = true;
  curAct.setEffectiveWeight(prevClipName && prevClipName !== clipName ? clipBlend : 1.0);
  curAct.play();
  if (prevClipName && prevClipName !== clipName && clips[prevClipName]) {
    const prevAct = mixer.clipAction(clips[prevClipName]);
    prevAct.enabled = true;
    prevAct.setEffectiveWeight(1.0 - clipBlend);
    prevAct.play();
  }
  const mixTime = opts.animateOnTwos ? Math.floor((opts.gt || 0) * 15) / 15 : (opts.gt || 0);
  mixer.setTime(mixTime);
  root.userData.skeleton = rig.skeleton;
  root.userData.bones = rig.bones;
  root.userData.animClip = clipName;
  const colorInt = parseInt((spec.outfit_color || '#1e293b').replace('#', ''), 16) || 0x1e293b;
  const rawGt = opts.gt || 0;
  const rawLt = opts.lt || 0;
  const gt = opts.animateOnTwos ? Math.floor(rawGt * 15) / 15 : rawGt;
  const lt = opts.animateOnTwos ? Math.floor(rawLt * 15) / 15 : rawLt;
  const breath = Math.sin(gt * 2.5) * 0.022;
  const mouth = opts.mouthOpen || 0;
  const action = opts.action || 'talk';
  const entryPop = opts.noEntryPop ? 1.0 : Math.min(1.0, lt / 0.22);
  const scalePop = entryPop < 1.0 ? (0.94 + 0.06 * easeOutBack(entryPop)) : 1.0;
  const reactT = Math.min(lt, opts.cueAge != null ? opts.cueAge : 9.0);
  const reactPulse = reactT < 0.36
    ? (reactT < 0.08 ? -0.07 * (1.0 - reactT / 0.08) : Math.exp(-(reactT - 0.08) * 8.5) * Math.sin((reactT - 0.08) * 24.0) * 0.13)
    : 0;
  const stressAge = opts.stressAge != null ? opts.stressAge : 9.0;
  const stressBounce = stressAge < 0.24 ? Math.sin((stressAge / 0.24) * Math.PI) * 0.09 : 0;
  const speakBounce = (opts.isSpeaking && mouth > 0.35) ? mouth * 0.036 : 0;
  const worldScale = Math.max(0.2, Math.min(2.2, Number(spec.scale) || 1.0));
  // Volume-preserving squash & stretch on emphasis and landings
  const syMult = scalePop * (1.0 + reactPulse + speakBounce + stressBounce);
  const sxzMult = scalePop / Math.sqrt(Math.max(0.65, syMult / Math.max(0.5, scalePop)));
  root.scale.set(worldScale * sxzMult, worldScale * syMult, worldScale * sxzMult);

  if ((Number(spec.float_y) || 0) <= 0.1) {
    const contactShadow = new THREE.Mesh(
      new THREE.CircleGeometry(0.46, 20),
      new THREE.MeshBasicMaterial({ color: 0x090d16, transparent: true, opacity: 0.28, depthWrite: false })
    );
    contactShadow.rotation.x = -Math.PI / 2;
    contactShadow.position.y = 0.015;
    root.add(contactShadow);
  }

  const charStyle = String(spec.character_style || 'pill_stickman').toLowerCase();
  const isPureStickman = charStyle === 'stickman';
  const isPillStick = charStyle === 'pill_stickman';
  const isBeanOrStick = isPureStickman || isPillStick;
  const isNoir = charStyle === 'noir_silhouette';
  const isBot = charStyle === 'bot';
  const isChibi = charStyle === 'chibi';
  const isStocky = charStyle === 'stocky_authority';

  // Two-Segment Jointed Legs (slim crisp ink limbs + flat horizontal L-tick stick feet for pill_stickman/stickman)
  const isWalking = action === 'walk' || action === 'sneak' || action === 'run';
  const isRunning = action === 'run';
  const isDancing = action === 'dance';
  const crouchDrop = action === 'sneak' ? -0.14 : (isDancing ? -Math.abs(Math.sin(gt * 6.8)) * 0.05 : 0.0);
  const shiverX = action === 'shiver' ? Math.sin(gt * 14.0) * 0.007 : 0.0;
  const stepRate = isRunning ? 8.2 : (isDancing ? 6.8 : 4.8);
  const stepBob = isWalking ? Math.abs(Math.sin(gt * stepRate)) * 0.042 : (isDancing ? Math.abs(Math.sin(gt * 6.8)) * 0.070 : 0);
  const pantsCol = isBeanOrStick
    ? 0x0b0f17
    : (isNoir
        ? 0x090d16
        : (isBot
            ? 0x475569
            : ((spec.shirt_style === 'suit' || spec.shirt_style === 'uniform' || spec.shirt_style === 'overalls' || spec.shirt_style === 'tux')
                ? shadeHex(colorInt, 0.35)
                : 0x09090b)));
  const legMat = isBeanOrStick ? inkLimbMat : charToonMat(pantsCol);
  const shoeMat = isBeanOrStick ? inkLimbMat : charToonMat(isBot ? 0x334155 : 0x0f172a);
  const legSpread = isBeanOrStick ? 0.13 : 0.14;
  const legRTop = isBeanOrStick ? 0.038 : 0.046;
  const legRMid = isBeanOrStick ? 0.036 : 0.042;
  const legRBot = isBeanOrStick ? 0.034 : 0.038;
  const hipY = isBeanOrStick ? 0.86 : 0.90;
  const segLen = hipY / 2;
  const mixerHipY = (rig.bones.hips.position.y || 0);
  const mixerSpine = rig.bones.spine.rotation;
  const legBoneArr = [rig.bones.lThigh, rig.bones.rThigh];
  const shinBoneArr = [rig.bones.lShin, rig.bones.rShin];

  [-legSpread, legSpread].forEach((lx, idx) => {
    const phase = idx === 0 ? 0 : Math.PI;
    const boneThighX = legBoneArr[idx].rotation.x || 0;
    const boneShinX = shinBoneArr[idx].rotation.x || 0;
    const procStride = isWalking
      ? Math.sin(gt * stepRate + phase) * (isRunning ? 0.45 : 0.30)
      : (isDancing ? Math.sin(gt * 6.8 + phase) * 0.24 : 0);
    const stride = Math.abs(boneThighX) > 0.01 ? boneThighX : procStride;
    const procKnee = isWalking
      ? Math.max(0.06, -Math.sin(gt * stepRate + phase) * (isRunning ? 0.68 : 0.38))
      : (isDancing ? Math.max(0.12, Math.sin(gt * 6.8 + phase) * 0.32) : (action === 'sneak' ? 0.30 : 0));
    const kneeBend = Math.abs(boneShinX) > 0.01 ? boneShinX : procKnee;

    const hip = new THREE.Group();
    hip.position.set(lx + shiverX, hipY + crouchDrop + stepBob + mixerHipY, 0);
    hip.rotation.x = stride;
    if (isDancing) hip.rotation.z = Math.sin(gt * 6.8) * 0.06;
    const hipBall = makeMesh(new THREE.SphereGeometry(legRTop, 10, 8), legMat, isBeanOrStick ? 0 : 1.02);
    hip.add(hipBall);
    const thigh = makeMesh(new THREE.CylinderGeometry(legRTop, legRMid, segLen, 10), legMat, isBeanOrStick ? 0 : 1.03);
    thigh.position.y = -segLen / 2;
    hip.add(thigh);

    const knee = new THREE.Group();
    knee.position.y = -segLen;
    knee.rotation.x = kneeBend;
    const kneeCap = makeMesh(new THREE.SphereGeometry(legRMid, 8, 8), legMat, isBeanOrStick ? 0 : 1.02);
    knee.add(kneeCap);
    const shin = makeMesh(new THREE.CylinderGeometry(legRMid, legRBot, segLen, 10), legMat, isBeanOrStick ? 0 : 1.03);
    shin.position.y = -segLen / 2;
    knee.add(shin);
    if (isBeanOrStick) {
      // Bold jet-black L-tick stickman foot matching approved sheet
      const stickFoot = makeMesh(new THREE.BoxGeometry(0.082, 0.044, 0.21), shoeMat, 0);
      stickFoot.position.set(0, -segLen + 0.022, 0.072);
      knee.add(stickFoot);
    } else {
      const shoe = makeMesh(new THREE.SphereGeometry(0.095, 10, 8), shoeMat, 1.05);
      shoe.scale.set(0.90, 0.52, 1.48);
      shoe.position.set(0, -segLen + 0.01, 0.05);
      knee.add(shoe);
    }

    hip.add(knee);
    root.add(hip);
  });

  // Hip-anchored upper body with restrained, story-driven posture (dance only when action==='dance')
  const cueAgeVal = opts.cueAge != null ? opts.cueAge : 1.0;
  const burstDamp = Math.exp(-cueAgeVal * 2.2);
  const swayZ = isDancing
    ? Math.sin(gt * 6.8) * 0.12
    : (opts.isSpeaking ? Math.sin(gt * 1.6) * 0.014 * Math.min(1.0, 0.35 + mouth) : (isWalking ? Math.cos(gt * stepRate) * 0.022 : Math.sin(gt * 1.1) * 0.008));
  const idleTwist = isDancing
    ? Math.cos(gt * 6.8) * 0.16
    : (isWalking ? Math.sin(gt * stepRate) * 0.05 : (opts.isSpeaking ? Math.sin(gt * 1.2) * 0.02 : 0.0));
  const upperPivot = new THREE.Group();
  upperPivot.position.set(shiverX, hipY + crouchDrop + stepBob + mixerHipY, 0);
  upperPivot.rotation.z = swayZ + (mixerSpine.z || 0) * 0.7;
  upperPivot.rotation.y = (opts.turnY || 0) + idleTwist + (mixerSpine.y || 0) * 0.8;
  const leanMap = {
    recoil: -0.22 * (0.4 + 0.6 * burstDamp), panic: -0.10, lean_in: 0.24, thrust: 0.18, peek: 0.14, sneak: 0.16,
    type: 0.14, run: 0.16, walk: 0.05, dance: -0.06 + Math.sin(gt * 6.8) * 0.08, shiver: 0.10, sweat: -0.04, nod: 0.03, drop: 0.14,
  };
  const leanT = leanMap[action] != null ? leanMap[action] : 0;
  upperPivot.rotation.x = opts.cueBlend != null ? (leanT * opts.cueBlend) : leanT;

  const effSkinTone = isBeanOrStick ? 'stickman_white' : (isNoir ? 'noir_shadow' : (spec.skin_tone || 'warm'));
  const rawSkinHex = parseInt((SKIN_PALETTES[effSkinTone] || SKIN_PALETTES.stickman_white)[0].slice(1), 16);
  const litSkinHex = isBeanOrStick ? 0xffffff : (isNoir ? 0x090d16 : (isBot ? 0x94a3b8 : shadeHex(rawSkinHex, 0.72)));
  if (!isBeanOrStick) {
    const neckCol = litSkinHex;
    const neck = makeMesh(new THREE.CylinderGeometry(0.095, 0.105, 0.22, 10), toonMat(neckCol), 1.04);
    neck.position.set(0, 1.15, 0.02);
    upperPivot.add(neck);
  }

  // Character-Style Silhouette Torso (`pill_stickman` rounded bean torso, `stickman` ink spine, `noir_silhouette`, `bot`, or `full_body`)
  const outfitHexStr = isNoir ? '#090d16' : (isBot ? '#0f766e' : (spec.outfit_color || '#1e293b'));
  const outfitTex = getOutfitTex(outfitHexStr, spec.shirt_style || 'casual');
  const buildType = (spec.body_build || 'average').toLowerCase();
  const stockyMult = isStocky ? 1.24 : 1.0;
  const buildX = (buildType === 'heavy' ? 1.18 : (buildType === 'muscular' ? 1.06 : (buildType === 'slim' ? 0.82 : 0.94))) * stockyMult;
  const buildZ = (buildType === 'heavy' ? 0.95 : 0.68) * (isPillStick ? 1.08 : 1.0);

  let armAnchorX = 0.27 * buildX;
  let armRadiusScale = 1.0;
  let sleeveTint = (spec.shirt_style === 'suit' || spec.shirt_style === 'hoodie' || spec.shirt_style === 'lab_coat' || spec.shirt_style === 'tux' || spec.shirt_style === 'uniform')
    ? shadeHex(colorInt, 0.70)
    : 0x09090b;

  if (isPureStickman) {
    const spine = makeMesh(new THREE.CylinderGeometry(0.042, 0.038, 0.86, 12), toonMat(0x111827), 1.05);
    spine.position.y = 0.50;
    upperPivot.add(spine);
    const stickShoulder = makeMesh(new THREE.CylinderGeometry(0.036, 0.036, 0.38 * buildX, 10), toonMat(0x111827), 1.05);
    stickShoulder.rotation.z = Math.PI / 2;
    stickShoulder.position.set(0, 0.86, 0.0);
    upperPivot.add(stickShoulder);
    const tieCol = colorInt === 0x1e293b || colorInt === 0x0f172a || colorInt === 0x334155 ? 0xdc2626 : colorInt;
    const stickTie = makeMesh(new THREE.BoxGeometry(0.08, 0.34, 0.05), toonMat(tieCol), 1.04);
    stickTie.position.set(0, 0.68, 0.05);
    upperPivot.add(stickTie);
    armAnchorX = 0.19 * buildX;
    armRadiusScale = 0.44;
    sleeveTint = 0x111827;
  } else if (isPillStick) {
    // Ultra-smooth 18-point 36-segment LatheGeometry pear-bean torso matching approved 2D-on-3D cel sheet
    const pillW = 0.305 * buildX;
    const beanPts = [];
    for (let pi = 0; pi <= 18; pi++) {
      const t = pi / 18;
      const y = 0.08 + t * 0.88;
      // Smooth pear-bean envelope: wide rounded belly at t=0.32, tapering smoothly to rounded shoulders
      const profile = Math.sin(Math.pow(t, 0.48) * Math.PI) * (1.06 - 0.16 * t);
      beanPts.push(new THREE.Vector2(Math.max(0.001, pillW * profile), y));
    }
    const beanGeo = new THREE.LatheGeometry(beanPts, 36, -Math.PI, Math.PI * 2);
    const pillBean = makeMesh(
      beanGeo,
      charToonMat(0xffffff, { map: outfitTex }),
      1.085
    );
    pillBean.scale.set(1.0, 1.0 + breath * 0.35, 0.78);
    upperPivot.add(pillBean);
    armAnchorX = pillW * 0.82;
    armRadiusScale = 0.72;
    sleeveTint = 0x0b0f17;
  } else if (isBot) {
    const torso = makeMesh(new THREE.BoxGeometry(0.46 * buildX, 0.78, 0.34), toonMat(0x0f766e), 1.06);
    torso.position.y = 0.56;
    upperPivot.add(torso);
    const coreLed = new THREE.Mesh(
      new THREE.CylinderGeometry(0.08, 0.08, 0.05, 14),
      toonMat(0x22d3ee, { emissive: 0x06b6d4, emissiveIntensity: 1.0 })
    );
    coreLed.rotation.x = Math.PI / 2;
    coreLed.position.set(0, 0.64, 0.18);
    upperPivot.add(coreLed);
    const shoulders = makeMesh(new THREE.CylinderGeometry(0.09, 0.09, 0.54 * buildX, 10), toonMat(0x475569), 1.05);
    shoulders.rotation.z = Math.PI / 2;
    shoulders.position.set(0, 0.92, 0.0);
    upperPivot.add(shoulders);
    sleeveTint = 0x475569;
    armRadiusScale = 0.82;
  } else {
    const torso = makeMesh(
      new THREE.CylinderGeometry(0.24 * buildX, 0.16 * buildX, 0.94, 16),
      toonMat(0xffffff, { map: outfitTex }),
      1.07
    );
    torso.scale.set(1.0, 1.0 + breath * 0.6, buildZ);
    torso.position.y = 0.56;
    upperPivot.add(torso);
    const shoulders = makeMesh(
      new THREE.CylinderGeometry(0.10, 0.10, 0.52 * buildX, 10),
      toonMat(isNoir ? 0x090d16 : colorInt),
      1.07
    );
    shoulders.rotation.z = Math.PI / 2;
    shoulders.position.set(0, 0.98, 0.0);
    upperPivot.add(shoulders);
    if (isNoir) sleeveTint = 0x090d16;
  }

  // Clothing 3D attachments ONLY on full_body; pill_stickman uses seamless 2D outfit canvas texture
  if (!isBeanOrStick && !isNoir && !isBot) {
    if (spec.shirt_style === 'suit' || spec.shirt_style === 'lab_coat') {
      const shirt = makeMesh(new THREE.ConeGeometry(isPillStick ? 0.11 : 0.14, isPillStick ? 0.24 : 0.30, 4), toonMat(0xffffff), 1.02);
      shirt.rotation.x = Math.PI; shirt.position.set(0, isPillStick ? 0.78 : 0.92, isPillStick ? 0.21 : 0.22);
      upperPivot.add(shirt);
      const tie = makeMesh(new THREE.BoxGeometry(0.075, isPillStick ? 0.28 : 0.34, 0.055), toonMat(0xdc2626), 1.03);
      tie.position.set(0, isPillStick ? 0.58 : 0.76, isPillStick ? 0.25 : 0.28);
      upperPivot.add(tie);
    } else if (spec.shirt_style === 'uniform') {
      const belt = makeMesh(new THREE.BoxGeometry(buildX * 0.52, 0.09, buildZ * 0.44), toonMat(0x0f172a), 1.03);
      belt.position.set(0, 0.28, 0.02); upperPivot.add(belt);
      const buckle = makeMesh(new THREE.BoxGeometry(0.13, 0.11, 0.10), toonMat(0xfacc15), 1.04);
      buckle.position.set(0, 0.28, buildZ * 0.24); upperPivot.add(buckle);
      const badge = makeMesh(new THREE.CylinderGeometry(0.07, 0.07, 0.04, 6), toonMat(0xfacc15), 1.04);
      badge.rotation.x = Math.PI / 2; badge.position.set(-0.14, isPillStick ? 0.66 : 0.78, buildZ * 0.24); upperPivot.add(badge);
    } else if (spec.shirt_style === 'apron') {
      const apron = makeMesh(new THREE.BoxGeometry(buildX * 0.42, 0.65, 0.08), toonMat(0xf8fafc), 1.04);
      apron.position.set(0, 0.50, buildZ * 0.24); upperPivot.add(apron);
    } else if (spec.shirt_style === 'tank_top') {
      const strapL = makeMesh(new THREE.BoxGeometry(0.09, 0.40, 0.09), toonMat(0xf8fafc), 1.03);
      strapL.position.set(-0.14, 0.76, 0.14); upperPivot.add(strapL);
      const strapR = makeMesh(new THREE.BoxGeometry(0.09, 0.40, 0.09), toonMat(0xf8fafc), 1.03);
      strapR.position.set(0.14, 0.76, 0.14); upperPivot.add(strapR);
    } else if (spec.shirt_style === 'hoodie') {
      [-0.08, 0.08].forEach((hx) => {
        const cord = makeMesh(new THREE.CylinderGeometry(0.022, 0.022, 0.26, 6), toonMat(0xf8fafc), 1.02);
        cord.position.set(hx, isPillStick ? 0.68 : 0.80, 0.24);
        upperPivot.add(cord);
      });
    } else if (spec.shirt_style === 'vest') {
      for (let bi = 0; bi < 3; bi++) {
        const btn = new THREE.Mesh(new THREE.SphereGeometry(0.045, 8, 8), toonMat(0xfacc15));
        btn.position.set(0, 0.78 - bi * 0.16, 0.24);
        upperPivot.add(btn);
      }
    } else if (spec.shirt_style === 'overalls') {
      [-0.14, 0.14].forEach((sx) => {
        const strap = makeMesh(new THREE.BoxGeometry(0.075, isPillStick ? 0.44 : 0.54, 0.09), toonMat(0x1e3a8a), 1.04);
        strap.position.set(sx, isPillStick ? 0.64 : 0.76, 0.22);
        upperPivot.add(strap);
      });
    }
  }

function solveArmTargets(action, opts, gt, isWalking, stepRate, isRight) {
  const cueAge = opts.cueAge != null ? opts.cueAge : 0.5;
  const strike = Math.sin(Math.min(Math.PI, cueAge * 9.0));
  const speechWave = opts.isSpeaking ? (opts.mouthOpen || 0) : 0;
  const settle = Math.min(1.0, cueAge / 0.28);
  const eSettle = 1 - Math.pow(1 - settle, 2);

  if (!isRight) {
    // Grounded calm off-arm: rests naturally unless a two-handed story action explicitly demands it
    let upZ = -0.10, upX = -0.04, elbZ = -0.08, elbX = -0.22;
    if (action === 'celebrate') {
      upZ = -1.65 * eSettle - 0.10; elbZ = -0.35; elbX = -0.35;
    } else if (action === 'dance') {
      const dWave = Math.sin(gt * 6.8);
      upZ = -1.18 - dWave * 0.48; upX = -0.32 + Math.cos(gt * 6.8) * 0.24; elbZ = -0.62 - dWave * 0.24; elbX = -0.68;
    } else if (action === 'panic') {
      upZ = -0.38; upX = -0.72; elbZ = -1.15; elbX = -0.95;
    } else if (action === 'recoil') {
      upZ = -0.34; upX = -0.62; elbZ = -0.24; elbX = -0.72;
    } else if (action === 'block') {
      upZ = -0.35; upX = -0.65; elbZ = -0.85; elbX = -0.95;
    } else if (action === 'raise_weapon') {
      upZ = -0.45; upX = -0.40; elbZ = -0.55; elbX = -0.48;
    } else if (action === 'thrust') {
      upZ = -0.55; upX = 0.28; elbZ = -0.45; elbX = -0.25;
    } else if (action === 'sweat' || action === 'facepalm') {
      upZ = -1.55; upX = -0.48; elbZ = -1.05; elbX = -0.55;
    } else if (action === 'shiver') {
      upZ = 0.24; upX = -0.72; elbZ = 1.10; elbX = -0.90;
    } else if (action === 'film') {
      upZ = -0.28; upX = -1.10; elbZ = -0.22; elbX = -0.70;
    } else if (action === 'type') {
      upZ = -0.14; upX = -0.70; elbZ = -0.12; elbX = -0.82 + Math.sin(gt * 11.0) * 0.10;
    } else if (action === 'whisper' || action === 'lean_in') {
      upZ = -0.30; upX = -0.28; elbZ = -0.62; elbX = -0.48;
    } else if (isWalking) {
      upX = Math.sin(gt * stepRate) * 0.34; elbX = -0.22;
    } else if (action === 'stamp' || action === 'drop') {
      upZ = -0.25; elbX = -0.40;
    } else if (opts.isSpeaking && speechWave > 0.15) {
      // Gentle natural conversational balance on left arm ONLY when actually speaking words
      upZ = -0.16 - speechWave * 0.08; elbZ = -0.24; elbX = -0.34 - speechWave * 0.12;
    }
    return { upZ, upX, elbZ, elbX };
  }

  // Grounded dominant right arm: rests calmly when listening; moves purposefully per story verb or spoken emphasis
  let upZ = 0.10, upX = -0.05, elbZ = 0.08, elbX = -0.22;
  const heldProp = opts.heldProp;
  if (action === 'shush') {
    upZ = 1.45; upX = -0.55; elbZ = 1.45; elbX = -0.85;
  } else if (action === 'raise_weapon') {
    upZ = 1.65; upX = -0.80; elbZ = 0.40; elbX = -0.32;
  } else if (action === 'thrust') {
    upZ = 0.60; upX = -1.38 - strike * 0.32; elbZ = 0.12; elbX = -0.12;
  } else if (action === 'block') {
    upZ = 0.35; upX = -0.88; elbZ = 1.15; elbX = -0.75;
  } else if (action === 'lean_in') {
    upZ = 0.42; upX = -0.72; elbZ = 0.34; elbX = -0.52;
  } else if (action === 'peek' || action === 'sweat') {
    upZ = 1.05; upX = -0.45; elbZ = 1.18; elbX = -0.70;
  } else if (action === 'drop') {
    upZ = 0.20; upX = -0.22; elbZ = 0.12; elbX = -0.15;
  } else if (action === 'shiver') {
    upZ = -0.24; upX = -0.72; elbZ = -1.10; elbX = -0.90;
  } else if (action === 'film') {
    upZ = 0.32; upX = -1.22; elbZ = 0.18; elbX = -0.82;
  } else if (action === 'water_plant') {
    upZ = 0.88; upX = -0.62; elbZ = 0.22 + Math.sin(gt * 2.2) * 0.10; elbX = -0.45;
  } else if (action === 'type') {
    upZ = 0.14; upX = -0.70; elbZ = 0.12; elbX = -0.82 + Math.cos(gt * 11.0) * 0.10;
  } else if (action === 'point' || action === 'stamp') {
    upZ = 1.08; upX = -0.48; elbZ = 0.16; elbX = -0.22;
  } else if (action === 'nod') {
    upZ = 0.12; upX = -0.08; elbZ = 0.10; elbX = -0.24;
  } else if (action === 'paint_wall') {
    upZ = 1.55 + Math.sin(gt * 3.6) * 0.32; upX = -0.56; elbZ = 0.16; elbX = -0.18;
  } else if (action === 'pour') {
    upZ = 0.80; upX = -0.90; elbZ = 0.36 + Math.sin(gt * 2.0) * 0.10; elbX = -0.45;
  } else if (action === 'hold_card') {
    upZ = 1.25; upX = -0.42; elbZ = 0.72; elbX = -0.52;
  } else if (action === 'drag') {
    upZ = 0.48; upX = -0.88; elbZ = 0.22; elbX = -0.35;
  } else if (action === 'celebrate') {
    upZ = 1.72 * eSettle + 0.10; elbZ = 0.32; elbX = -0.38;
  } else if (action === 'dance') {
    const dWave = Math.sin(gt * 6.8 + Math.PI * 0.85);
    upZ = 1.18 + dWave * 0.48; upX = -0.32 - Math.cos(gt * 6.8) * 0.24; elbZ = 0.62 + dWave * 0.24; elbX = -0.68;
  } else if (action === 'panic') {
    upZ = 0.38; upX = -0.72; elbZ = 1.15; elbX = -0.95;
  } else if (action === 'recoil') {
    const recPulse = Math.sin(gt * 5.2) * 0.08;
    upZ = 0.34 + recPulse; upX = -0.68 - recPulse; elbZ = 0.28 + recPulse; elbX = -0.78;
  } else if (action === 'land_heavy') {
    upZ = 0.85; upX = -0.35; elbZ = 0.25; elbX = -0.45;
  } else if (action === 'sit') {
    upZ = 0.16; upX = -0.38; elbZ = 0.14; elbX = -0.62;
  } else if (action === 'drive') {
    upZ = 0.18; upX = -0.95; elbZ = 0.12; elbX = -0.48;
  } else if (action === 'open_door') {
    upZ = 0.28; upX = -0.92; elbZ = 0.16; elbX = -0.32;
  } else if (action === 'throw') {
    upZ = 0.42; upX = -1.35 * eSettle; elbZ = 0.20; elbX = -0.18;
  } else if (action === 'headache_grip') {
    upZ = 1.25; upX = -0.68; elbZ = 1.35; elbX = -1.05;
  } else if (action === 'kneel_work') {
    upZ = 0.22; upX = -0.88; elbZ = 0.16; elbX = -0.42;
  } else if (action === 'hold_coffee') {
    upZ = 0.28; upX = -0.52; elbZ = 0.35; elbX = -0.82;
  } else if (action === 'hold_phone') {
    upZ = 0.22; upX = -0.66; elbZ = 0.32; elbX = -0.85;
  } else if (heldProp && heldProp !== 'none') {
    const propBob = Math.sin(gt * 4.2) * 0.09;
    upZ = 0.42 + propBob * 0.5; upX = -0.66 - propBob; elbZ = 0.50; elbX = -0.64 + propBob;
  } else if (opts.isSpeaking && speechWave > 0.10) {
    // Expressive single-hand storytelling emphasis strictly tied to speech envelope (zero windmill dancing!)
    const swing = Math.sin(gt * 3.4) * 0.15 * Math.max(0.4, speechWave);
    upZ = 0.28 + swing; upX = -0.26 - speechWave * 0.16; elbZ = 0.46 + speechWave * 0.20; elbX = -0.58 - swing;
  } else if (isWalking) {
    upX = -Math.sin(gt * stepRate) * 0.40; elbX = -0.24;
  } else if (opts.mood === 'worried' || opts.mood === 'sweating' || opts.mood === 'shocked' || opts.mood === 'panic') {
    // Living tense posture with rhythmic breathing/hand tension instead of stiff mannequin arms
    const tense = Math.sin(gt * 4.8) * 0.08;
    upZ = 0.22 + tense; upX = -0.36; elbZ = 0.52 - tense; elbX = -0.72;
  }
  return { upZ, upX, elbZ, elbX };
}

  const heldProp = action === 'shush' || (action === 'type' && opts.prop === 'laptop')
    ? 'none'
    : (action === 'film' ? (opts.prop === 'camera' ? 'camera' : 'phone') : opts.prop);
  // Anticipation (pull back first ~3-4 frames before big gesture) + spring follow-through
  const bigGestures = new Set(['thrust', 'raise_weapon', 'celebrate', 'recoil', 'stamp', 'land_heavy']);
  const anticSign = (bigGestures.has(action) && cueAgeVal < 0.12) ? -1.0 : 1.0;
  const anticScale = (bigGestures.has(action) && cueAgeVal < 0.12) ? 0.35 : 1.0;
  const blend = opts.cueBlend != null ? springEase(opts.cueBlend, 180, 14) : 1.0;
  const lerpA = (a, b) => a + (b - a) * blend;
  const poseOptsL = Object.assign({}, opts, { heldProp });
  const curL = solveArmTargets(action, poseOptsL, gt, isWalking, stepRate, false);
  const prvL = opts.prevAction ? solveArmTargets(opts.prevAction, poseOptsL, gt, isWalking, stepRate, false) : curL;
  const lArm = makeJointedArm(lerpA(prvL.upZ, curL.upZ) * anticSign * anticScale, lerpA(prvL.upX, curL.upX), lerpA(prvL.elbZ, curL.elbZ), lerpA(prvL.elbX, curL.elbX), 'none', sleeveTint, litSkinHex, false, armRadiusScale);
  lArm.position.set(-armAnchorX, isPillStick ? 0.80 : (isPureStickman ? 0.86 : 0.96), 0.02);
  upperPivot.add(lArm);

  const curR = solveArmTargets(action, poseOptsL, gt, isWalking, stepRate, true);
  const prvR = opts.prevAction ? solveArmTargets(opts.prevAction, poseOptsL, gt, isWalking, stepRate, true) : curR;
  const rArm = makeJointedArm(lerpA(prvR.upZ, curR.upZ) * anticSign * anticScale, lerpA(prvR.upX, curR.upX), lerpA(prvR.elbZ, curR.elbZ), lerpA(prvR.elbX, curR.elbX), heldProp, sleeveTint, litSkinHex, true, armRadiusScale, opts.propText || '');
  rArm.position.set(armAnchorX, isPillStick ? 0.80 : (isPureStickman ? 0.86 : 0.96), 0.02);
  upperPivot.add(rArm);

  // Story comedy/impact overlays attached to active actors (`web`, `sparkle`, `nest`)
  const fxName = (opts.propFx || '').toLowerCase();
  if (fxName === 'web') {
    const web = makeMesh(new THREE.RingGeometry(0.12, 0.48, 6), toonMat(0xf8fafc), 0, false, false);
    web.position.set(0.45, 0.42, 0.72);
    upperPivot.add(web);
  } else if (fxName === 'sparkle' || fxName === 'glow') {
    const burst = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.24 + Math.sin(gt * 9.0) * 0.05),
      toonMat(0xfef08a, { emissive: 0xfacc15, emissiveIntensity: 1.0 })
    );
    burst.position.set(0.42, 0.78, 0.75);
    burst.rotation.y = gt * 4.5;
    upperPivot.add(burst);
  }

  if (!isBeanOrStick && !isBot) {
    const collarCol = isNoir ? 0x1e293b : shadeHex(colorInt, 1.15);
    const neckCollar = makeMesh(new THREE.TorusGeometry(0.15, 0.038, 8, 16), toonMat(collarCol), 1.03);
    neckCollar.rotation.x = Math.PI / 2; neckCollar.position.set(0, 1.06, 0.02);
    upperPivot.add(neckCollar);
  }

  // Expressive Head tucked neatly onto rounded bean shoulders (no tall floating lollipop neck!)
  const headPivot = new THREE.Group();
  const actionNod = action === 'nod' ? Math.sin(lt * 4.0) * 0.12 : 0;
  const listenNod = (!opts.isSpeaking && opts.partnerSpeaking && mouth > 0.50) ? Math.sin(gt * 3.2) * 0.035 : 0;
  const headBaseY = isPillStick ? 1.32 : (isPureStickman ? 1.40 : 1.60);
  headPivot.position.set(0, headBaseY + breath * 0.30 + (opts.isSpeaking ? mouth * 0.022 : 0), 0.03);
  if (isChibi) headPivot.scale.setScalar(1.16);
  headPivot.rotation.z = opts.isSpeaking ? Math.sin(gt * 2.0) * 0.024 * Math.min(1.0, 0.3 + mouth) : 0.012 * Math.sin(gt * 1.1);
  headPivot.rotation.y = (opts.lookDir || 0) * 0.24 + (opts.isSpeaking ? Math.sin(gt * 1.4) * 0.024 : 0.0);
  headPivot.rotation.x = actionNod + (opts.lookUp ? -0.24 : 0) + (mouth > 0.35 ? -0.05 * mouth : listenNod) + ((opts.mood === 'worried' || opts.mood === 'embarrassed') ? 0.07 : 0);

  // Seeded deterministic blinks + micro eye-dart saccades + continuous idle head sway
  const rngBlink = mulberry32(hashSeed((opts.seedKey || spec.name || 'hero') + '_' + Math.floor(gt / 2.7)));
  const blinkAt = 0.35 + rngBlink() * 2.1;
  const blink = Math.abs((gt % 2.7) - blinkAt) < 0.08;
  const rngDart = mulberry32(hashSeed((opts.seedKey || spec.name || 'hero') + '_eye_' + Math.floor(gt * 1.8)));
  const eyeDart = (rngDart() - 0.5) * 0.45;
  const mouthShapeMix = Math.sin(gt * 9.5) > 0.25 ? 1 : 0;
  const browLiftFlag = (opts.stressAge != null && opts.stressAge < 0.25);
  const effMood = (action === 'drag' || action === 'push') && (!opts.mood || opts.mood === 'deadpan' || opts.mood === 'neutral') ? 'strain' : (opts.mood || 'deadpan');

  if (isBot) {
    const botBox = makeMesh(new THREE.BoxGeometry(0.98, 0.84, 0.72), toonMat(0x1e293b), 1.06);
    headPivot.add(botBox);
    const botFaceTex = makeCanvasTex(`bot_${mouth > 0.2 ? 1 : 0}_${blink ? 1 : 0}`, 256, 192, (g, w, h) => {
      g.fillStyle = '#090d16'; g.fillRect(0, 0, w, h);
      g.strokeStyle = '#22d3ee'; g.lineWidth = 8; g.strokeRect(8, 8, w - 16, h - 16);
      g.fillStyle = '#22d3ee';
      if (blink) {
        g.fillRect(58, 74, 42, 10); g.fillRect(156, 74, 42, 10);
      } else {
        g.beginPath(); g.arc(78, 78, 22, 0, Math.PI * 2); g.fill();
        g.beginPath(); g.arc(178, 78, 22, 0, Math.PI * 2); g.fill();
      }
      const mh = Math.max(8, Math.round(mouth * 34));
      g.fillRect(88, 134 - mh / 2, 80, mh);
    });
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(0.82, 0.64), new THREE.MeshBasicMaterial({ map: botFaceTex }));
    screen.position.z = 0.37;
    headPivot.add(screen);
    const antPole = makeMesh(new THREE.CylinderGeometry(0.024, 0.024, 0.28, 6), toonMat(0x94a3b8), 1.05);
    antPole.position.y = 0.54; headPivot.add(antPole);
    const antBulb = new THREE.Mesh(new THREE.SphereGeometry(0.075, 10, 8), toonMat(0x22d3ee, { emissive: 0x22d3ee, emissiveIntensity: 1.0 }));
    antBulb.position.y = 0.70; headPivot.add(antBulb);
  } else {
    const faceTex = makeFaceTexture(effMood, mouth, blink, spec.accessory || 'none', (opts.lookDir || 0) + eyeDart, effSkinTone, mouthShapeMix, opts.visemeOverride, browLiftFlag);
    const headMat = new THREE.MeshBasicMaterial({ map: faceTex });
    const headMesh = makeMesh(new THREE.SphereGeometry(isBeanOrStick ? 0.49 : 0.56, 36, 28), headMat, isBeanOrStick ? 1.085 : 1.07);
    headMesh.rotation.y = -Math.PI / 2;
    if (isBeanOrStick) headMesh.scale.set(0.94, 0.98, 1.04);
    headPivot.add(headMesh);

    if (isNoir) {
      [-0.17, 0.17].forEach((ex) => {
        const gEye = new THREE.Mesh(new THREE.SphereGeometry(0.062, 10, 8), new THREE.MeshBasicMaterial({ color: 0xf8fafc }));
        gEye.scale.set(1.25, 0.68, 0.5);
        gEye.position.set(ex, 0.04, 0.52);
        headPivot.add(gEye);
      });
    } else if (!isBeanOrStick) {
      [-0.56, 0.56].forEach((ex) => {
        const ear = makeMesh(new THREE.SphereGeometry(0.10, 10, 8), toonMat(litSkinHex), 1.05);
        ear.scale.set(0.65, 1.08, 0.75); ear.position.set(ex, -0.02, 0.0);
        headPivot.add(ear);
      });
    }

    if (spec.hat && spec.hat !== 'none') {
      const hat = buildHatMesh(spec.hat);
      hat.position.set(0, isBeanOrStick ? 0.30 : 0.48, 0);
      if (isBeanOrStick) hat.scale.setScalar(0.84);
      hat.rotation.z = Math.sin((gt - 0.08) * 3.8) * 0.030;
      headPivot.add(hat);
    } else if (!isPureStickman && !isNoir) {
      const hStyle = (spec.hair_style || 'short').toLowerCase();
      if (!(isPillStick && hStyle === 'hoodie')) {
        const hair = buildHairMesh(hStyle, colorInt);
        hair.position.set(0, isPillStick ? 0.28 : 0.36, 0);
        if (isPillStick) hair.scale.set(0.88, 0.84, 0.88);
        hair.rotation.z = Math.sin((gt - 0.08) * 3.2) * 0.016;
        headPivot.add(hair);
      }
    }
  }
  if (fxName === 'nest') {
    const nest = makeMesh(new THREE.TorusGeometry(0.24, 0.06, 6, 12), toonMat(0x78350f), 1.04);
    nest.rotation.x = Math.PI / 2; nest.position.set(0, 0.78, 0);
    headPivot.add(nest);
    const bird = makeMesh(new THREE.SphereGeometry(0.14, 10, 8), toonMat(0x0284c7), 1.06);
    bird.position.set(0, 0.90, 0.03);
    headPivot.add(bird);
  }
  if (opts.mood === 'worried' || action === 'peek') {
    const qDot = makeMesh(new THREE.OctahedronGeometry(0.11), toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.8 }), 1.06);
    qDot.position.set(-0.46, 0.68 + Math.sin(gt * 5.0) * 0.08, 0.1);
    qDot.rotation.y = gt * 3.0;
    headPivot.add(qDot);
  }

  upperPivot.add(headPivot);
  root.add(upperPivot);

  // Procedural Superpower / Sci-Fi Aura (`power_aura`: fire|electric|psychic|shadow|ice|gold|shield)
  const auraType = String(spec.power_aura || '').trim().toLowerCase();
  const AURA_PALETTES = {
    fire: [0xf97316, 0xfef08a],
    electric: [0x38bdf8, 0xfef08a],
    psychic: [0xc084fc, 0xf0abfc],
    shadow: [0x6366f1, 0x312e81],
    ice: [0x22d3ee, 0xe0f2fe],
    gold: [0xf59e0b, 0xfef08a],
    shield: [0x10b981, 0x6ee7b7],
  };
  if (auraType && AURA_PALETTES[auraType]) {
    const [aMain, aGlow] = AURA_PALETTES[auraType];
    const auraGroup = new THREE.Group();
    auraGroup.position.z = -0.38;
    const ringMat = new THREE.MeshBasicMaterial({ color: aMain, transparent: true, opacity: 0.32 });
    const ring1 = new THREE.Mesh(new THREE.TorusGeometry(0.95, 0.024, 8, 32), ringMat);
    ring1.position.set(0, 1.05, 0);
    ring1.rotation.set(Math.PI * 0.44, gt * 2.4, Math.sin(gt * 1.9) * 0.25);
    auraGroup.add(ring1);
    const ring2 = new THREE.Mesh(new THREE.TorusGeometry(0.78, 0.020, 8, 28), new THREE.MeshBasicMaterial({ color: aGlow, transparent: true, opacity: 0.34 }));
    ring2.position.set(0, 1.12, 0);
    ring2.rotation.set(-Math.PI * 0.36, -gt * 3.1, Math.cos(gt * 2.2) * 0.28);
    auraGroup.add(ring2);
    for (let si = 0; si < 4; si++) {
      const ang = gt * 3.6 + (si * Math.PI) / 2;
      const orb = new THREE.Mesh(
        new THREE.OctahedronGeometry(0.11 + Math.sin(gt * 7 + si) * 0.025),
        toonMat(aGlow, { emissive: aMain, emissiveIntensity: 1.15 })
      );
      orb.position.set(Math.cos(ang) * 0.92, 0.75 + Math.sin(gt * 5 + si * 1.7) * 0.45, Math.sin(ang) * 0.85);
      orb.rotation.y = gt * 5.0;
      auraGroup.add(orb);
    }
    if (auraType === 'shield') {
      const dome = new THREE.Mesh(
        new THREE.SphereGeometry(1.22, 18, 14),
        new THREE.MeshBasicMaterial({ color: aMain, transparent: true, opacity: 0.16, wireframe: true })
      );
      dome.position.set(0, 1.15, 0);
      auraGroup.add(dome);
    }
    root.add(auraGroup);
  }

  // Overhead dynamic badge / stat / rule tag (`badge_text`, e.g. 'LVL 1', '3 CM', '0 VOLT')
  const badgeStr = String(spec.badge_text || '').trim().slice(0, 22);
  if (badgeStr && badgeStr.toLowerCase() !== 'none' && badgeStr.toLowerCase() !== 'null') {
    const bTex = makeCanvasTex('badge_' + badgeStr, 320, 96, (g, w, h) => {
      g.clearRect(0, 0, w, h);
      g.fillStyle = 'rgba(15, 23, 42, 0.92)';
      g.beginPath();
      g.roundRect(10, 10, w - 20, h - 20, 24);
      g.fill();
      g.lineWidth = 6;
      g.strokeStyle = '#38bdf8';
      g.stroke();
      g.fillStyle = '#f8fafc';
      g.font = 'bold 40px Inter, Arial, sans-serif';
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillText(badgeStr, w / 2, h / 2 + 2, w - 48);
    });
    const badgeSprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: bTex, transparent: true }));
    badgeSprite.scale.set(1.32, 0.40, 1);
    badgeSprite.position.set(0, hipY + headBaseY + 0.82, 0.35);
    root.add(badgeSprite);
  }

  return { root, disposableTextures: [] };
}

// ---------- Animated Background Crowd NPCs (0 Extra Tokens!) ----------
const NPC_OUTFITS = [0x475569, 0x0f766e, 0x7c2d12, 0x3b82f6, 0xb45309, 0x6b21a8];
const NPC_HATS = ['none', 'bowler', 'beret', 'hard_hat', 'none', 'none'];

function buildNpcActor(idx, gt, setting, beatAction, narText) {
  const g = new THREE.Group();
  const isStoryDancing = beatAction === 'dance' || /danc|plague|disco|party|नाच|डांस/i.test(narText || '');
  const isWalking = !isStoryDancing && idx % 2 === 0;
  const dir = idx % 4 === 0 ? 1 : -1;
  const speed = 0.85 + (idx % 3) * 0.35;
  const span = 12;
  const startX = -5 + idx * 2.1;
  const xPos = isWalking
    ? ((((startX + dir * gt * speed + span / 2) % span) + span) % span) - span / 2
    : (-4.5 + idx * 1.9 + (isStoryDancing ? Math.sin(gt * 3.5 + idx) * 0.25 : 0));
  const zPos = setting === 'office_desk' || setting === 'courtroom' || setting === 'apartment_room'
    ? -4.6 - (idx % 3) * 1.2
    : -5.2 - (idx % 3) * 2.2;

  const col = NPC_OUTFITS[idx % NPC_OUTFITS.length];
  const danceBob = isStoryDancing ? Math.abs(Math.sin(gt * 6.4 + idx * 0.9)) * 0.12 : 0;
  const stride = isWalking ? Math.sin(gt * 5.2 + idx) * 0.32 : (isStoryDancing ? Math.sin(gt * 6.4 + idx) * 0.28 : 0);
  [-0.14, 0.14].forEach((lx, li) => {
    const leg = makeMesh(new THREE.CylinderGeometry(0.054, 0.046, 0.78, 10), inkLimbMat, 0);
    leg.position.set(lx, 0.39 + danceBob * 0.4, 0);
    leg.rotation.x = li === 0 ? stride : -stride;
    g.add(leg);
  });

  const body = makeMesh(new THREE.SphereGeometry(0.44, 14, 12), charToonMat(col), 1.07);
  body.scale.set(0.86, 1.24, 0.64);
  body.position.y = 1.20 + danceBob;
  if (isStoryDancing) body.rotation.z = Math.sin(gt * 6.4 + idx) * 0.14;
  g.add(body);

  // Articulated background NPC arms
  [-0.44, 0.44].forEach((ax, ai) => {
    const arm = makeMesh(new THREE.CylinderGeometry(0.042, 0.036, 0.56, 8), inkLimbMat, 0);
    arm.position.set(ax, 1.26 + danceBob, 0);
    if (isStoryDancing) {
      const wave = Math.sin(gt * 6.4 + idx + ai * Math.PI);
      arm.rotation.z = (ai === 0 ? -2.1 : 2.1) + wave * 0.55;
      arm.position.y += 0.22;
    } else {
      arm.rotation.z = ai === 0 ? -0.18 : 0.18;
      arm.rotation.x = isWalking ? (ai === 0 ? -stride : stride) : 0;
    }
    g.add(arm);
  });

  const NPC_HEAD_COAT = [0x64748b, 0x0d9488, 0x3b82f6, 0xf59e0b, 0x6b7280, 0x7c3aed];
  const coatCol = NPC_HEAD_COAT[idx % NPC_HEAD_COAT.length];
  body.material.color.setHex(coatCol);
  const npcFaceTex = makeCanvasTex('npc_face_v1', 128, 128, (ng, nw, nh) => {
    ng.fillStyle = '#ffffff'; ng.fillRect(0, 0, nw, nh);
    ng.fillStyle = '#090b10';
    ng.beginPath(); ng.arc(nw * 0.42, nh * 0.44, 5.5, 0, Math.PI * 2); ng.fill();
    ng.beginPath(); ng.arc(nw * 0.58, nh * 0.44, 5.5, 0, Math.PI * 2); ng.fill();
    ng.strokeStyle = '#090b10'; ng.lineWidth = 4; ng.lineCap = 'round';
    ng.beginPath(); ng.moveTo(nw * 0.44, nh * 0.58); ng.lineTo(nw * 0.56, nh * 0.58); ng.stroke();
  });
  const head = makeMesh(new THREE.SphereGeometry(0.42, 14, 12), new THREE.MeshBasicMaterial({ map: npcFaceTex }), 1.075);
  head.rotation.y = -Math.PI / 2;
  head.scale.set(1.04, 0.96, 0.92);
  head.position.y = 2.02 + danceBob + (isWalking ? Math.abs(stride) * 0.04 : Math.sin(gt * 3 + idx) * 0.025);
  g.add(head);

  const hatName = NPC_HATS[idx % NPC_HATS.length];
  if (hatName !== 'none') {
    const h = buildHatMesh(hatName);
    h.scale.set(0.68, 0.68, 0.68);
    h.position.set(0, 2.38 + danceBob, 0);
    g.add(h);
  }

  g.position.set(xPos, 0, zPos);
  g.rotation.y = isStoryDancing
    ? Math.sin(gt * 3.2 + idx) * 0.35
    : (isWalking ? (dir > 0 ? Math.PI * 0.35 : -Math.PI * 0.35) : (idx % 2 === 1 ? 0.4 : -0.4));
  const sc = 0.76 - (idx % 3) * 0.05;
  g.scale.set(sc, sc, sc);
  return g;
}

// ---------- 12 Full Living 3D Worlds (Topic-Agnostic + Animation Depth) ----------
const WORLD_ALIASES = {
  paris_street: 'city_avenue',
  luxury_hotel: 'grand_hall',
  bridge_river: 'outback_plains',
  living_room: 'apartment_room',
  home_room: 'apartment_room',
  bedroom: 'apartment_room',
  village: 'village_square',
  park_meadow: 'field_greenery',
  meadow: 'field_greenery',
  forest_clearing: 'field_greenery',
};

const worldCache = {};

function resolveSettingName(raw) {
  const s = (WORLD_ALIASES[raw] || raw || 'city_avenue').toLowerCase();
  const known = ['city_avenue', 'cafe_street', 'village_square', 'field_greenery', 'medieval_bridge', 'blacksmith_shop', 'royal_tent', 'apartment_room', 'office_desk', 'grand_hall', 'courtroom', 'workshop_lab', 'outback_plains', 'ocean_ship', 'vault_bank', 'train_car', 'snowy_rails', 'space_cosmos'];
  if (known.includes(s)) return s;
  if (/field|meadow|greenery|lawn|countryside|pasture|grass/.test(s)) return 'field_greenery';
  if (/blacksmith|forge|anvil|smithy/.test(s)) return 'blacksmith_shop';
  if (/tent|pavilion|camp/.test(s)) return 'royal_tent';
  if (/bridge|medieval|battlefield|kingdom|war/.test(s)) return 'medieval_bridge';
  if (/space|cosmos|planet|orbit|mars|moon/.test(s)) return 'space_cosmos';
  if (/snow|arctic|ice|frozen|tundra|blizzard|mountain|rail/.test(s)) return 'snowy_rails';
  if (/train|tail|engine|corridor|shaft|wagon|carriage/.test(s)) return 'train_car';
  if (/greenhouse|garden|village|forest|farm|park/.test(s)) return 'village_square';
  if (/room|bed|balcony|home|house|kitchen/.test(s)) return 'apartment_room';
  if (/office|desk|work|corp/.test(s)) return 'office_desk';
  if (/lab|workshop|factory|reactor/.test(s)) return 'workshop_lab';
  if (/vault|bank/.test(s)) return 'vault_bank';
  if (/ocean|sea|ship|boat/.test(s)) return 'ocean_ship';
  if (/hall|luxury|palace|hotel|mansion|bar|school/.test(s)) return 'grand_hall';
  return 'city_avenue';
}

function addFluffyCloud(world, x, y, z, scale) {
  const cl = new THREE.Group();
  const s = scale || 1.0;
  const cMat = toonMat(0xfffdf8, { emissive: 0xfde68a, emissiveIntensity: 0.14 });
  [[-1.3, -0.1, 0, 1.15], [0, 0.35, 0.1, 1.55], [1.4, -0.05, 0, 1.2], [0.65, -0.15, 0.2, 1.05]].forEach(([cx, cy, cz, r]) => {
    const puff = makeMesh(new THREE.SphereGeometry(r, 14, 12), cMat, 0, false, false);
    puff.scale.set(1.35, 0.78, 0.72);
    puff.position.set(cx * s, cy * s, cz * s);
    cl.add(puff);
  });
  cl.position.set(x, y, z);
  world.add(cl);
  return cl;
}

const _instObj = new THREE.Object3D();
function addInstancedBatch(parent, geo, mat, entries, castShadow, receiveShadow) {
  if (!entries || !entries.length) return null;
  const im = new THREE.InstancedMesh(geo, mat, entries.length);
  im.castShadow = Boolean(castShadow);
  im.receiveShadow = Boolean(receiveShadow);
  for (let i = 0; i < entries.length; i++) {
    const e = entries[i];
    _instObj.position.set(e.x || 0, e.y || 0, e.z || 0);
    _instObj.rotation.set(e.rx || 0, e.ry || 0, e.rz || 0);
    _instObj.scale.set(e.sx != null ? e.sx : 1, e.sy != null ? e.sy : 1, e.sz != null ? e.sz : 1);
    _instObj.updateMatrix();
    im.setMatrixAt(i, _instObj.matrix);
  }
  im.instanceMatrix.needsUpdate = true;
  parent.add(im);
  return im;
}

function buildVintageCar(bodyCol, isVan, outlineScale) {
  const car = new THREE.Group();
  const ol = outlineScale != null ? outlineScale : 1.02;
  const bodyH = isVan ? 0.92 : 0.68;
  const body = makeMesh(new THREE.BoxGeometry(2.55, bodyH, 1.32), toonMat(bodyCol || 0xef4444), ol);
  body.position.y = 0.56 + (isVan ? 0.08 : 0); car.add(body);
  const cabW = isVan ? 1.95 : 1.38;
  const cab = makeMesh(new THREE.BoxGeometry(cabW, 0.56, 1.14), toonMat(isVan ? 0xf8fafc : 0xe0f2fe), ol);
  cab.position.set(isVan ? -0.15 : -0.08, 1.12 + (isVan ? 0.16 : 0), 0); car.add(cab);
  const roof = makeMesh(new THREE.BoxGeometry(cabW + 0.08, 0.08, 1.18), toonMat(0xf8fafc), 0);
  roof.position.set(isVan ? -0.15 : -0.08, 1.42 + (isVan ? 0.16 : 0), 0); car.add(roof);
  // Chrome bumpers & glowing headlights
  [-1.30, 1.30].forEach((bx) => {
    const bmp = makeMesh(new THREE.BoxGeometry(0.10, 0.14, 1.36), toonMat(0xe2e8f0), 0);
    bmp.position.set(bx, 0.34, 0); car.add(bmp);
  });
  [-0.42, 0.42].forEach((lz) => {
    const hl = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.11, 0.06, 10), toonMat(0xfef08a, { emissive: 0xfde047, emissiveIntensity: 0.75 }));
    hl.rotation.z = Math.PI / 2; hl.position.set(1.29, 0.60, lz); car.add(hl);
  });
  [[-0.78, 0.28, 0.68], [0.78, 0.28, 0.68], [-0.78, 0.28, -0.68], [0.78, 0.28, -0.68]].forEach(([wx, wy, wz]) => {
    const wh = makeMesh(new THREE.CylinderGeometry(0.28, 0.28, 0.16, 12), toonMat(0x1e293b), 0);
    wh.rotation.x = Math.PI / 2; wh.position.set(wx, wy, wz); car.add(wh);
    const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 0.18, 10), toonMat(0xf1f5f9));
    hub.rotation.x = Math.PI / 2; hub.position.set(wx, wy, wz); car.add(hub);
  });
  return car;
}

function addScenicHorizon(world, hillCol, pineCol, rq) {
  // Smooth emerald rolling hills + rounded multi-puff broadleaf trees (no spiky cones!)
  const treeCount = rq === 'fast' ? 16 : (rq === 'rich' ? 28 : 22);
  [[-16, -42, 18, 8.5], [2, -46, 22, 10.0], [19, -40, 17, 8.0]].forEach(([hx, hz, hw, hh]) => {
    const hill = makeMesh(new THREE.SphereGeometry(hw * 0.65, 22, 14, 0, Math.PI * 2, 0, Math.PI * 0.52), toonMat(hillCol || 0x4ade80), 0, false, false);
    hill.scale.set(1.65, hh / (hw * 0.65) * 0.72, 0.36);
    hill.position.set(hx, 0, hz);
    world.add(hill);
  });
  const pineEntries = [];
  const crownEntries = [];
  const step = 48 / Math.max(1, treeCount - 1);
  for (let i = 0; i < treeCount; i++) {
    const px = -24 + i * step;
    const scY = 0.85 + ((i * 7) % 4) * 0.20;
    pineEntries.push({ x: px, y: 0.9 * scY, z: -27 - (i % 3) * 1.6, sx: 0.9, sy: scY, sz: 0.9 });
    crownEntries.push({ x: px, y: 2.3 * scY, z: -27 - (i % 3) * 1.6, sx: 1.25 * scY, sy: 1.15 * scY, sz: 1.15 * scY });
  }
  addInstancedBatch(world, new THREE.CylinderGeometry(0.16, 0.22, 1.8, 12), toonMat(0x78350f), pineEntries, false, false);
  addInstancedBatch(world, new THREE.SphereGeometry(1.12, 18, 14), toonMat(pineCol || 0x22c55e), crownEntries, false, false);
}

function buildWorld(settingRaw, themeRaw, rqRaw) {
  const setting = resolveSettingName(settingRaw);
  const theme = (themeRaw || 'default').toLowerCase();
  const rq = (rqRaw || 'balanced').toLowerCase();
  const wKey = `${setting}|${theme}|${rq}`;
  if (worldCache[wKey]) return worldCache[wKey];
  const world = new THREE.Group();
  world.userData.isPersistentWorld = true;
  const animItems = [];

  if (setting === 'city_avenue' || setting === 'cafe_street') {
    const grassShoulder = makeMesh(new THREE.PlaneGeometry(70, 74), toonMat(0xffffff, { map: getGrassTex() }), 0, false, true);
    grassShoulder.rotation.x = -Math.PI / 2; grassShoulder.position.set(0, -0.02, -16); world.add(grassShoulder);
    const road = makeMesh(new THREE.PlaneGeometry(11.6, 68), toonMat(0xffffff, { map: getAsphaltTex() }), 0, false, true);
    road.rotation.x = -Math.PI / 2; road.position.set(0, 0.0, -14); world.add(road);

    // Instanced dashed yellow centerline & crosswalk stripes (low draw calls!)
    const dashCount = rq === 'fast' ? 8 : (rq === 'rich' ? 12 : 10);
    const dashes = [];
    for (let di = 0; di < dashCount; di++) {
      dashes.push({ x: 0, y: 0.02, z: 2.5 - di * 4.2 });
    }
    addInstancedBatch(world, new THREE.BoxGeometry(0.24, 0.025, 2.0), toonMat(0xfacc15), dashes, false, true);

    const zebra = [];
    for (let cx = -3.2; cx <= 3.2; cx += 1.6) {
      zebra.push({ x: cx, y: 0.02, z: -8.5 });
    }
    addInstancedBatch(world, new THREE.BoxGeometry(0.75, 0.03, 2.2), toonMat(0xf8fafc), zebra, false, true);

    // Sidewalks + instanced streetlights
    [-8.2, 8.2].forEach((sx) => {
      const curb = makeMesh(new THREE.BoxGeometry(5.2, 0.24, 68), toonMat(0xcbd5e1), 0, false, true);
      curb.position.set(sx, 0.12, -14); world.add(curb);
      const curbEdge = makeMesh(new THREE.BoxGeometry(0.32, 0.26, 68), toonMat(0x94a3b8), 0, false, true);
      curbEdge.position.set(sx > 0 ? 5.6 : -5.6, 0.13, -14); world.add(curbEdge);
    });
    const lampPosts = [], lampBulbs = [], benchSeats = [], benchLegs = [], bollards = [];
    for (let z = -3; z >= -27; z -= 8) {
      [-5.3, 5.3].forEach((lx) => {
        lampPosts.push({ x: lx, y: 2.2, z });
        lampBulbs.push({ x: lx, y: 4.5, z });
      });
      bollards.push({ x: -5.4, y: 0.35, z: z - 2.5 }, { x: 5.4, y: 0.35, z: z - 2.5 });
    }
    addInstancedBatch(world, new THREE.CylinderGeometry(0.08, 0.11, 4.4, 8), toonMat(0x334155), lampPosts, true, false);
    addInstancedBatch(world, new THREE.SphereGeometry(0.28, 10, 8), toonMat(0xfef08a, { emissive: 0xfde047, emissiveIntensity: 0.75 }), lampBulbs, false, false);
    addInstancedBatch(world, new THREE.CylinderGeometry(0.11, 0.11, 0.70, 8), toonMat(0x475569), bollards, false, true);

    // Instanced park benches & roadside street signs / red fire hydrants
    [[-6.4, -5.5], [6.4, -13.5], [-6.4, -21.5]].forEach(([bx, bz]) => {
      benchSeats.push({ x: bx, y: 0.62, z: bz });
      benchLegs.push({ x: bx, y: 0.32, z: bz - 0.55 }, { x: bx, y: 0.32, z: bz + 0.55 });
    });
    addInstancedBatch(world, new THREE.BoxGeometry(0.70, 0.12, 1.55), toonMat(0x15803d), benchSeats, true, true);
    addInstancedBatch(world, new THREE.BoxGeometry(0.60, 0.64, 0.12), toonMat(0x1e293b), benchLegs, false, false);

    // Red fire hydrant & octagonal stop sign
    const hyd = makeMesh(new THREE.CylinderGeometry(0.16, 0.20, 0.68, 10), toonMat(0xdc2626), 1.03);
    hyd.position.set(5.9, 0.52, -4.8); world.add(hyd);
    const stopPole = makeMesh(new THREE.CylinderGeometry(0.06, 0.06, 2.7, 8), toonMat(0x64748b), 0);
    stopPole.position.set(-5.8, 1.4, -6.5); world.add(stopPole);
    const stopOct = makeMesh(new THREE.CylinderGeometry(0.42, 0.42, 0.08, 8), toonMat(0xdc2626), 1.03);
    stopOct.rotation.x = Math.PI / 2; stopOct.position.set(-5.8, 2.7, -6.5); world.add(stopOct);

    // 1 animated passing cartoon sedan + 2-3 parked curbside 1950s vintage cars/vans
    const movingCar = buildVintageCar(0xef4444, false, 1.02);
    movingCar.position.set(-8, 0, -14.5);
    world.add(movingCar);
    animItems.push({ mesh: movingCar, type: 'car', speed: 4.0 });

    const parkedSpecs = [
      [-4.1, -6.2, 0.08, 0x0d9488, false],
      [4.1, -11.5, Math.PI - 0.06, 0xf59e0b, true],
      [-4.1, -19.0, 0.05, 0x3b82f6, false],
    ];
    parkedSpecs.slice(0, rq === 'fast' ? 2 : 3).forEach(([cx, cz, ry, col, van]) => {
      const pc = buildVintageCar(col, van, 0);
      pc.position.set(cx, 0, cz); pc.rotation.y = ry;
      world.add(pc);
    });

    // Flanking town houses & storefronts (ZERO dark outline on distant/side buildings so foreground pops!)
    const bCols = [0xfef3c7, 0xfde68a, 0xe2e8f0, 0xfed7aa, 0xbae6fd];
    const wGlow = setting === 'cafe_street' ? '#fde047' : '#e0f2fe';
    const treeTrunks = [], treeCrowns = [], treePuffs = [];
    for (let z = 0; z >= -32; z -= 8) {
      [-10.4, 10.4].forEach((bx, side) => {
        const bh = 8.2 + ((Math.abs(z) + side * 3) % 4) * 1.4;
        const bTex = getBuildingFacadeTex('#' + bCols[(Math.abs(z) + side) % bCols.length].toString(16), wGlow);
        const bld = makeMesh(new THREE.BoxGeometry(6.2, bh, 7.2), toonMat(0xffffff, { map: bTex }), 0, false, true);
        bld.position.set(bx, bh / 2, z - 2);
        world.add(bld);
        const roof = makeMesh(new THREE.ConeGeometry(4.6, 2.2, 4), toonMat(side === 0 ? 0x64748b : 0x7c2d12), 0, false, false);
        roof.rotation.y = Math.PI / 4;
        roof.position.set(bx, bh + 1.0, z - 2);
        world.add(roof);
      });
      // Multi-cluster broadleaf street trees via InstancedMesh (0 outline noise!)
      [-6.5, 6.5].forEach((tx, si) => {
        const tz = z - 1.2;
        treeTrunks.push({ x: tx, y: 1.05, z: tz });
        treeCrowns.push({ x: tx, y: 2.55, z: tz, sx: 1.15, sy: 1.0, sz: 1.15 });
        treePuffs.push({ x: tx + (si === 0 ? 0.55 : -0.55), y: 2.85, z: tz + 0.35, sx: 0.78, sy: 0.78, sz: 0.78 });
      });
    }
    addInstancedBatch(world, new THREE.CylinderGeometry(0.14, 0.21, 2.1, 12), toonMat(0x78350f), treeTrunks, true, false);
    addInstancedBatch(world, new THREE.SphereGeometry(1.06, 18, 14), toonMat(0x16a34a), treeCrowns, false, false);
    addInstancedBatch(world, new THREE.SphereGeometry(0.86, 16, 12), toonMat(0x22c55e), treePuffs, false, false);

    if (setting === 'cafe_street') {
      const awning = makeMesh(new THREE.BoxGeometry(5.5, 0.3, 2.4), toonMat(0xdc2626), 1.03);
      awning.position.set(-4.6, 3.3, 1.2); awning.rotation.x = 0.25; world.add(awning);
      const tbl = makeMesh(new THREE.CylinderGeometry(0.85, 0.85, 0.1, 18), toonMat(0xf8fafc), 1.04);
      tbl.position.set(-2.6, 1.1, 1.8); world.add(tbl);
      const cup = makeMesh(new THREE.CylinderGeometry(0.14, 0.11, 0.24, 10), toonMat(0xfbbf24), 1.06);
      cup.position.set(-2.4, 1.28, 1.85); world.add(cup);
      const leg = makeMesh(new THREE.CylinderGeometry(0.08, 0.14, 1.1, 10), toonMat(0x1e293b), 0);
      leg.position.set(-2.6, 0.55, 1.8); world.add(leg);
    } else {
      const base = makeMesh(new THREE.BoxGeometry(5.5, 16, 5.5), toonMat(0x64748b), 0, false, false);
      base.position.set(0, 8, -38); world.add(base);
      const clock = makeMesh(new THREE.CylinderGeometry(1.4, 1.4, 0.4, 18), toonMat(0xfef08a), 0, false, false);
      clock.rotation.x = Math.PI / 2; clock.position.set(0, 12.5, -35.1); world.add(clock);
      const spire = makeMesh(new THREE.ConeGeometry(4.2, 7.5, 4), toonMat(0x334155), 0, false, false);
      spire.rotation.y = Math.PI / 4; spire.position.set(0, 19.6, -38); world.add(spire);
    }
    addScenicHorizon(world, 0x5c7c66, 0x355c47, rq);
    for (let i = 0; i < 4; i++) {
      const cl = addFluffyCloud(world, -14 + i * 9, 22 + (i % 2) * 2.5, -52 - i * 4, 1.15);
      animItems.push({ mesh: cl, type: 'cloud', baseX: cl.position.x, speed: 0.35 + i * 0.1 });
    }
  } else if (setting === 'train_car') {
    const isLux = theme === 'luxury_gold' || theme === 'royal_palace';
    const isTail = theme === 'gritty_slum' || theme === 'spooky_haunted';
    const isGreen = theme === 'lush_greenhouse';
    const isEng = theme === 'industrial_engine';

    const flCol = isLux ? 0x7f1d1d : (isTail ? 0x1c1917 : (isGreen ? 0x14532d : 0x1e293b));
    const wallCol = isLux ? 0x78350f : (isTail ? 0x292524 : (isGreen ? 0x064e3b : 0x334155));
    const fl = makeMesh(new THREE.PlaneGeometry(11, 34), toonMat(flCol), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -6; world.add(fl);

    if (isLux) {
      // Gold-trimmed crimson runner carpet + ornate wall rails + crystal chandeliers + banquet wine tables
      const carpet = makeMesh(new THREE.BoxGeometry(3.4, 0.04, 30), toonMat(0xdc2626), 1.02);
      carpet.position.set(0, 0.02, -6); world.add(carpet);
      const border = makeMesh(new THREE.BoxGeometry(3.75, 0.03, 30), toonMat(0xfacc15), 0);
      border.position.set(0, 0.015, -6); world.add(border);
      [-3.1, 3.1].forEach((tx) => {
        for (let tz = -3; tz >= -15; tz -= 6.5) {
          const tbl = makeMesh(new THREE.BoxGeometry(2.1, 1.05, 2.2), toonMat(0xfef3c7), 1.03);
          tbl.position.set(tx, 0.52, tz); world.add(tbl);
          const goldRim = makeMesh(new THREE.BoxGeometry(2.2, 0.14, 2.3), toonMat(0xfacc15), 1.04);
          goldRim.position.set(tx, 1.05, tz); world.add(goldRim);
          const bottle = makeMesh(new THREE.CylinderGeometry(0.08, 0.11, 0.55, 8), toonMat(0x15803d), 1.05);
          bottle.position.set(tx, 1.38, tz); world.add(bottle);
          const goblet = new THREE.Mesh(new THREE.ConeGeometry(0.10, 0.24, 8), toonMat(0xfde047, { emissive: 0xfacc15, emissiveIntensity: 0.4 }));
          goblet.rotation.x = Math.PI; goblet.position.set(tx + (tx > 0 ? -0.45 : 0.45), 1.25, tz + 0.35); world.add(goblet);
        }
      });
      [-4, -12].forEach((cz) => {
        const chand = makeMesh(new THREE.TorusGeometry(1.15, 0.14, 10, 18), toonMat(0xfacc15, { emissive: 0xfde047, emissiveIntensity: 0.55 }), 1.05);
        chand.rotation.x = Math.PI / 2; chand.position.set(0, 5.8, cz); world.add(chand);
        animItems.push({ mesh: chand, type: 'sway', baseY: 5.8 });
      });
    } else if (isTail) {
      // Gritty dark rusted tail car: dirty crates, ceiling pipes, flickering cage bulb, chain-link partition bars
      for (let bx = -3.8; bx <= 3.8; bx += 0.95) {
        const bar = makeMesh(new THREE.CylinderGeometry(0.055, 0.055, 6.2, 8), toonMat(0x44403c), 1.03);
        bar.position.set(bx, 3.1, -13.5); world.add(bar);
      }
      const crateL = makeMesh(new THREE.BoxGeometry(1.8, 1.2, 1.8), toonMat(0x57534e), 1.04);
      crateL.position.set(-3.4, 0.6, -4.5); world.add(crateL);
      const crateR = makeMesh(new THREE.BoxGeometry(1.6, 1.5, 1.6), toonMat(0x44403c), 1.04);
      crateR.position.set(3.5, 0.75, -6.2); world.add(crateR);
      const pipe = makeMesh(new THREE.CylinderGeometry(0.18, 0.18, 28, 10), toonMat(0x78350f), 1.03);
      pipe.rotation.x = Math.PI / 2; pipe.position.set(-4.1, 4.9, -6); world.add(pipe);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.24, 10, 8), toonMat(0xf59e0b, { emissive: 0xd97706, emissiveIntensity: 0.8 }));
      bulb.position.set(0, 5.2, -5.5); world.add(bulb);
    } else if (isGreen) {
      // Conservatory greenhouse car: planters + lush trees + skylight ceiling ribs
      [-3.4, 3.4].forEach((gx) => {
        const bed = makeMesh(new THREE.BoxGeometry(2.2, 0.75, 16), toonMat(0x78350f), 1.03);
        bed.position.set(gx, 0.38, -7); world.add(bed);
        for (let gz = -2; gz >= -13; gz -= 3.8) {
          const palm = buildStoryObject('potted_plant', 0, 0);
          palm.position.set(gx, 0.65, gz); world.add(palm);
        }
      });
    } else if (isEng) {
      // Perpetual Engine Core: massive glowing reactor turbine + warning rails
      const pedestal = makeMesh(new THREE.CylinderGeometry(1.8, 2.2, 0.7, 16), toonMat(0x475569), 1.03);
      pedestal.position.set(0, 0.35, -7.5); world.add(pedestal);
      const core = new THREE.Mesh(new THREE.SphereGeometry(1.3, 18, 14), toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.9 }));
      core.position.set(0, 2.7, -7.5); world.add(core);
      const fly = makeMesh(new THREE.TorusGeometry(2.1, 0.22, 10, 22), toonMat(0xf59e0b), 1.05);
      fly.position.set(0, 2.7, -7.5); world.add(fly);
      animItems.push({ mesh: fly, type: 'spin' });
    }

    [-4.8, 4.8].forEach((wx) => {
      const wall = makeMesh(new THREE.BoxGeometry(0.45, 11, 34), toonMat(wallCol), 1.02);
      wall.position.set(wx, 5.5, -6); world.add(wall);
      if (isLux) {
        const trim = makeMesh(new THREE.BoxGeometry(0.54, 0.25, 34), toonMat(0xfacc15), 1.03);
        trim.position.set(wx, 2.5, -6); world.add(trim);
      }
      if (!isTail) {
        for (let wz = -1; wz >= -18; wz -= 5.2) {
          const win = makeMesh(new THREE.BoxGeometry(0.50, 3.0, 3.6), toonMat(isLux ? 0xfef3c7 : 0xbae6fd, { emissive: isLux ? 0xfbbf24 : 0x38bdf8, emissiveIntensity: 0.35 }), 1.04);
          win.position.set(wx, 4.5, wz); world.add(win);
        }
      }
    });
    const back = makeMesh(new THREE.BoxGeometry(11, 11, 0.5), toonMat(wallCol), 1.02);
    back.position.set(0, 5.5, -20); world.add(back);
    const door = makeMesh(new THREE.BoxGeometry(2.8, 6.2, 0.35), toonMat(isLux ? 0xfacc15 : 0x475569), 1.04);
    door.position.set(0, 3.1, -19.6); world.add(door);
    const arch = makeMesh(new THREE.TorusGeometry(4.9, 0.24, 8, 18, Math.PI), toonMat(isLux ? 0xfacc15 : 0x475569), 1.03);
    arch.position.set(0, 5.2, -10); world.add(arch);
  } else if (setting === 'field_greenery') {
    const lawn = makeMesh(new THREE.PlaneGeometry(68, 76), toonMat(0xffffff, { map: getGrassTex() }), 0, false, true);
    lawn.rotation.x = -Math.PI / 2; lawn.position.z = -18; world.add(lawn);
    // Rolling lush green hills + distant trees + wooden pasture fence + wildflowers
    [[-12, -22, 9, 5.2], [11, -24, 10, 5.8], [0, -30, 14, 7.2]].forEach(([hx, hz, hr, hy]) => {
      const hill = makeMesh(new THREE.SphereGeometry(hr, 16, 12), toonMat(0x22c55e), 1.01, false, true);
      hill.scale.set(1.5, hy / hr, 1.0); hill.position.set(hx, 0, hz); world.add(hill);
    });
    for (let fx = -10; fx <= 10; fx += 2.0) {
      const post = makeMesh(new THREE.BoxGeometry(0.14, 0.95, 0.14), toonMat(0x78350f), 1.04);
      post.position.set(fx, 0.48, -4.8); world.add(post);
    }
    const railTop = makeMesh(new THREE.BoxGeometry(20.4, 0.10, 0.08), toonMat(0x92400e), 1.03);
    railTop.position.set(0, 0.78, -4.8); world.add(railTop);
    const railMid = makeMesh(new THREE.BoxGeometry(20.4, 0.10, 0.08), toonMat(0x92400e), 1.03);
    railMid.position.set(0, 0.42, -4.8); world.add(railMid);
    [[-6.5, -7.5, 1.1], [6.8, -8.2, 1.2], [-3.2, -11.5, 1.35], [4.1, -12.8, 1.25], [0.2, -15.0, 1.4]].forEach(([tx, tz, ts]) => {
      const tr = buildStoryObject('tree_broadleaf', 0, 0);
      tr.scale.multiplyScalar(ts); tr.position.set(tx, 0, tz); world.add(tr);
    });
    const flCols = [0xfef08a, 0xf472b6, 0x60a5fa, 0xfb923c];
    for (let fi = 0; fi < 16; fi++) {
      const fl = new THREE.Mesh(new THREE.SphereGeometry(0.085, 6, 6), toonMat(flCols[fi % flCols.length]));
      fl.position.set(-5.5 + (fi * 0.75), 0.09, -1.8 - (fi % 4) * 0.7);
      world.add(fl);
    }
    addScenicHorizon(world, 0x4ade80, 0x16a34a, rq);
  } else if (setting === 'snowy_rails') {
    const snow = makeMesh(new THREE.PlaneGeometry(60, 70), toonMat(0xe2e8f0), 0, false, true);
    snow.rotation.x = -Math.PI / 2; snow.position.z = -18; world.add(snow);
    [[-12, -24, 9, 14], [13, -28, 10, 16], [-3, -38, 12, 18]].forEach(([mx, mz, mr, mh]) => {
      const peak = makeMesh(new THREE.ConeGeometry(mr, mh, 6), toonMat(0xcbd5e1), 1.02);
      peak.position.set(mx, mh / 2, mz); world.add(peak);
    });
    const track = makeMesh(new THREE.BoxGeometry(60, 0.55, 2.2), toonMat(0x334155), 1.02);
    track.position.set(0, 0.28, -9.5); world.add(track);
    const train = new THREE.Group();
    for (let ci = -1; ci <= 1; ci++) {
      const car = makeMesh(new THREE.BoxGeometry(5.6, 2.3, 1.8), toonMat(ci === 1 ? 0xf59e0b : 0x475569), 1.04);
      car.position.set(ci * 6.0, 1.75, 0); train.add(car);
    }
    train.position.set(0, 0, -9.5); world.add(train);
    animItems.push({ mesh: train, type: 'car', speed: 6.5 });
  } else if (setting === 'village_square') {
    const lawn = makeMesh(new THREE.PlaneGeometry(60, 72), toonMat(0xffffff, { map: getGrassTex() }), 0, false, true);
    lawn.rotation.x = -Math.PI / 2; lawn.position.z = -16; world.add(lawn);
    const plaza = makeMesh(new THREE.CircleGeometry(7.8, 32), toonMat(0xffffff, { map: getCobbleTex() }), 0, false, true);
    plaza.rotation.x = -Math.PI / 2; plaza.position.set(0, 0.02, -3.5); world.add(plaza);
    const plazaTrim = makeMesh(new THREE.TorusGeometry(7.8, 0.14, 8, 36), toonMat(0x78716c), 0);
    plazaTrim.rotation.x = Math.PI / 2; plazaTrim.position.set(0, 0.05, -3.5); world.add(plazaTrim);
    const road = makeMesh(new THREE.PlaneGeometry(5.6, 56), toonMat(0xffffff, { map: getAsphaltTex() }), 0, false, true);
    road.rotation.x = -Math.PI / 2; road.position.set(0, 0.015, -20); world.add(road);
    const vDashes = [];
    for (let di = 0; di < (rq === 'fast' ? 6 : 9); di++) vDashes.push({ x: 0, y: 0.03, z: -9.5 - di * 4.2 });
    addInstancedBatch(world, new THREE.BoxGeometry(0.22, 0.02, 1.9), toonMat(0xfacc15), vDashes, false, true);
    addScenicHorizon(world, 0x5c7c66, 0x355c47, rq);

    // Central stone town fountain in midground
    const fBase = makeMesh(new THREE.CylinderGeometry(1.75, 1.95, 0.52, 20), toonMat(0x94a3b8), 1.03, true, true);
    fBase.position.set(0, 0.26, -8.2); world.add(fBase);
    const fWater = makeMesh(new THREE.CylinderGeometry(1.52, 1.52, 0.12, 20), toonMat(0x38bdf8, { emissive: 0x0284c7, emissiveIntensity: 0.35 }), 0);
    fWater.position.set(0, 0.48, -8.2); world.add(fWater);
    const fSpire = makeMesh(new THREE.CylinderGeometry(0.28, 0.42, 1.45, 12), toonMat(0x64748b), 1.03);
    fSpire.position.set(0, 0.98, -8.2); world.add(fSpire);
    const fTopBowl = makeMesh(new THREE.CylinderGeometry(0.75, 0.32, 0.28, 16), toonMat(0x94a3b8), 1.03);
    fTopBowl.position.set(0, 1.68, -8.2); world.add(fTopBowl);

    // Timber-framed village cottages (0 outlines on far cottages so characters read clean)
    [[-7.8, -14.2, 0xfef3c7, 0x993a2b, 0.22], [7.6, -14.6, 0xfde68a, 0x7c2d12, -0.22], [0.0, -21.5, 0xe2e8f0, 0x8b4a3a, 0.0]].forEach(([hx, hz, wCol, rCol, rotY]) => {
      const hg = new THREE.Group();
      const house = makeMesh(new THREE.BoxGeometry(5.6, 4.4, 4.8), toonMat(wCol), 0, true, true);
      house.position.y = 2.2; hg.add(house);
      const beamH = makeMesh(new THREE.BoxGeometry(5.72, 0.24, 4.92), toonMat(0x451a03), 0);
      beamH.position.y = 2.4; hg.add(beamH);
      [-2.5, 0, 2.5].forEach((bx) => {
        const beamV = makeMesh(new THREE.BoxGeometry(0.22, 4.4, 0.14), toonMat(0x451a03), 0);
        beamV.position.set(bx, 2.2, 2.42); hg.add(beamV);
      });
      const roof = makeMesh(new THREE.ConeGeometry(4.4, 3.2, 4), toonMat(rCol), 0);
      roof.rotation.y = Math.PI / 4; roof.position.y = 5.9; hg.add(roof);
      [-1.3, 1.3].forEach((wx) => {
        const winGlow = makeMesh(new THREE.BoxGeometry(0.95, 1.15, 0.18), toonMat(0xfde047, { emissive: 0xf59e0b, emissiveIntensity: 0.65 }), 0);
        winGlow.position.set(wx, 3.25, 2.42); hg.add(winGlow);
      });
      const door = makeMesh(new THREE.BoxGeometry(1.15, 2.0, 0.20), toonMat(0x5c3a21), 0);
      door.position.set(0, 1.0, 2.42); hg.add(door);
      hg.position.set(hx, 0, hz); hg.rotation.y = rotY;
      world.add(hg);
    });

    // Parked vintage delivery van + instanced benches, lantern posts & broadleaf trees
    const townVan = buildVintageCar(0x0d9488, true, 0);
    townVan.position.set(4.5, 0, -11.5); townVan.rotation.y = -0.35; world.add(townVan);

    const vBenches = [
      { x: -4.2, y: 0.55, z: -6.4, ry: 0.4 },
      { x: 4.2, y: 0.55, z: -6.4, ry: -0.4 },
      { x: -4.5, y: 0.55, z: -16.0, ry: 1.57 },
    ];
    addInstancedBatch(world, new THREE.BoxGeometry(1.6, 0.14, 0.65), toonMat(0x78350f), vBenches, true, true);
    [-4.6, 4.6].forEach((lx) => {
      const post = makeMesh(new THREE.CylinderGeometry(0.08, 0.12, 4.4, 8), toonMat(0x27272a), 0);
      post.position.set(lx, 2.2, -5.8); world.add(post);
      const globe = makeMesh(new THREE.SphereGeometry(0.26, 12, 10), toonMat(0xfef08a, { emissive: 0xf59e0b, emissiveIntensity: 0.95 }), 0);
      globe.position.set(lx, 4.45, -5.8); world.add(globe);
      animItems.push({ mesh: globe, type: 'sway', baseY: 4.45 });
    });

    const vTrunks = [], vLeaves = [];
    [[-6.2, -8.5], [6.4, -8.8], [-6.8, -19], [6.8, -19], [-5.2, -25], [5.0, -25]].forEach(([tx, tz]) => {
      vTrunks.push({ x: tx, y: 1.3, z: tz });
      vLeaves.push({ x: tx, y: 3.25, z: tz, sx: 1.15, sy: 1.0, sz: 1.15 });
    });
    addInstancedBatch(world, new THREE.CylinderGeometry(0.20, 0.28, 2.6, 8), toonMat(0x5c3a21), vTrunks, true, false);
    addInstancedBatch(world, new THREE.DodecahedronGeometry(1.42), toonMat(0x16a34a), vLeaves, false, false);
    for (let i = 0; i < 3; i++) {
      const cl = addFluffyCloud(world, -12 + i * 10, 21 + (i % 2) * 2.0, -48, 1.1);
      animItems.push({ mesh: cl, type: 'cloud', baseX: cl.position.x, speed: 0.3 + i * 0.1 });
    }
  } else if (setting === 'apartment_room') {
    const isSpooky = theme === 'spooky_haunted';
    const fl = makeMesh(new THREE.PlaneGeometry(24, 24), toonMat(isSpooky ? 0x334155 : 0xffffff, { map: getWoodTex() }), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -3; world.add(fl);
    const back = makeMesh(new THREE.BoxGeometry(24, 14, 0.5), toonMat(isSpooky ? 0x1e293b : 0xffffff, { map: getProceduralTex(isSpooky ? '#0f172a' : '#334155', 'plaster', 4, 2) }), 0);
    back.position.set(0, 7, -10.5); world.add(back);
    const baseboard = makeMesh(new THREE.BoxGeometry(24, 0.55, 0.6), toonMat(isSpooky ? 0x090d16 : 0x1e293b), 1.02);
    baseboard.position.set(0, 0.28, -10.35); world.add(baseboard);
    // Warm patterned area rug
    const rug = makeMesh(new THREE.BoxGeometry(7.8, 0.05, 5.2), toonMat(isSpooky ? 0x3f0d12 : 0x7f1d1d, { map: getDamaskTex() }), 1.02, false, true);
    rug.position.set(0, 0.025, -2.5); world.add(rug);
    // Curtained night window + framed art
    const win = makeMesh(new THREE.BoxGeometry(4.4, 4.4, 0.2), toonMat(isSpooky ? 0x1e3a8a : 0x38bdf8, { emissive: isSpooky ? 0x0f172a : 0x0284c7, emissiveIntensity: isSpooky ? 0.30 : 0.45 }), 1.04);
    win.position.set(-4.2, 5.8, -10.1); world.add(win);
    [-6.55, -1.85].forEach((cx) => {
      const drape = makeMesh(new THREE.BoxGeometry(0.75, 4.9, 0.28), toonMat(isSpooky ? 0x0f172a : 0x991b1b), 1.03);
      drape.position.set(cx, 5.8, -9.95); world.add(drape);
    });
    const poster = makeMesh(new THREE.BoxGeometry(2.6, 3.4, 0.16), toonMat(isSpooky ? 0x334155 : 0xf59e0b), 1.04);
    poster.position.set(3.8, 5.6, -10.1); world.add(poster);
    // Plush sofa with back cushions & pillows
    const couch = makeMesh(new THREE.BoxGeometry(5.8, 1.15, 2.2), toonMat(isSpooky ? 0x1e293b : 0xbe123c), 1.03, true, true);
    couch.position.set(-0.6, 0.58, -5.8); world.add(couch);
    const couchBack = makeMesh(new THREE.BoxGeometry(5.8, 1.35, 0.45), toonMat(isSpooky ? 0x0f172a : 0x9f1239), 1.03);
    couchBack.position.set(-0.6, 1.35, -6.72); world.add(couchBack);
    [-2.4, 1.2].forEach((px, pi) => {
      const pillow = makeMesh(new THREE.BoxGeometry(0.75, 0.72, 0.28), toonMat(isSpooky ? 0x334155 : (pi === 0 ? 0xfacc15 : 0x38bdf8)), 1.04);
      pillow.position.set(px, 1.35, -6.2); pillow.rotation.z = pi === 0 ? 0.18 : -0.18; world.add(pillow);
    });
    // Coffee table + Smart TV media console
    const coffeeTbl = makeMesh(new THREE.BoxGeometry(2.8, 0.58, 1.35), toonMat(isSpooky ? 0x3f2314 : 0x78350f), 1.03);
    coffeeTbl.position.set(-0.6, 0.29, -3.4); world.add(coffeeTbl);
    const tvStand = makeMesh(new THREE.BoxGeometry(3.8, 1.15, 1.2), toonMat(0x1e293b), 1.03);
    tvStand.position.set(3.9, 0.58, -4.6); world.add(tvStand);
    const tvBezel = makeMesh(new THREE.BoxGeometry(3.2, 1.85, 0.18), toonMat(0x0f172a), 1.04);
    tvBezel.position.set(3.9, 2.25, -4.6); tvBezel.rotation.y = -0.28; world.add(tvBezel);
    const monitor = makeMesh(new THREE.BoxGeometry(2.9, 1.6, 0.08), toonMat(isSpooky ? 0x1e293b : 0x22d3ee, { emissive: isSpooky ? 0x0f172a : 0x0891b2, emissiveIntensity: isSpooky ? 0.22 : 0.65 }), 1.02);
    monitor.position.set(3.86, 2.25, -4.5); monitor.rotation.y = -0.28; world.add(monitor);
  } else if (setting === 'grand_hall') {
    const fl = makeMesh(new THREE.PlaneGeometry(24, 34), toonMat(0xffffff, { map: getMarbleTex() }), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -4; world.add(fl);
    const backWall = makeMesh(new THREE.BoxGeometry(26, 15, 0.5), toonMat(0xffffff, { map: getDamaskTex() }), 0, false, true);
    backWall.position.set(0, 7.5, -13); world.add(backWall);
    [-12, 12].forEach((wx) => {
      const sw = makeMesh(new THREE.BoxGeometry(0.5, 15, 34), toonMat(0xffffff, { map: getDamaskTex() }), 0);
      sw.position.set(wx, 7.5, -4); world.add(sw);
    });
    const wains = makeMesh(new THREE.BoxGeometry(26, 2.8, 0.65), toonMat(0x78350f), 1.01);
    wains.position.set(0, 1.4, -12.8); world.add(wains);
    [-5.5, 5.5].forEach((px) => {
      const pil = makeMesh(new THREE.CylinderGeometry(0.42, 0.48, 13, 14), toonMat(0xfef3c7), 1.04);
      pil.position.set(px, 6.5, -11.5); world.add(pil);
    });
    [-3.2, 3.2].forEach((wx) => {
      const win = makeMesh(new THREE.BoxGeometry(2.5, 5.8, 0.25), toonMat(0xbae6fd, { emissive: 0x38bdf8, emissiveIntensity: 0.28 }), 1.04);
      win.position.set(wx, 6.8, -12.6); world.add(win);
    });
    const tbl = makeMesh(new THREE.BoxGeometry(5.6, 0.22, 2.4), toonMat(0xf8fafc), 1.03, true, true);
    tbl.position.set(0, 1.15, -4.4); world.add(tbl);
    const chand = makeMesh(new THREE.TorusGeometry(1.4, 0.14, 10, 20), toonMat(0xfacc15), 1.06);
    chand.rotation.x = Math.PI / 2; chand.position.set(0, 7.6, -2); world.add(chand);
    animItems.push({ mesh: chand, type: 'sway', baseY: 7.6 });
  } else if (setting === 'courtroom' || setting === 'office_desk') {
    const fl = makeMesh(new THREE.PlaneGeometry(24, 28), toonMat(0xffffff, { map: getWoodTex() }), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -3; world.add(fl);
    const back = makeMesh(new THREE.BoxGeometry(24, 14, 0.6), toonMat(0xffffff, { map: getBrickTex('#78350f', '#451a03') }), 0);
    back.position.set(0, 7, -11); world.add(back);
    const wains = makeMesh(new THREE.BoxGeometry(24, 2.8, 0.75), toonMat(0x5c3a21), 1.02);
    wains.position.set(0, 1.4, -10.8); world.add(wains);
    [-6.2, 6.2].forEach((bx) => {
      const shelf = makeMesh(new THREE.BoxGeometry(3.2, 6.2, 0.9), toonMat(0x451a03), 1.03);
      shelf.position.set(bx, 3.1, -9.8); world.add(shelf);
      [1.8, 3.2, 4.6].forEach((sy, si) => {
        const books = makeMesh(new THREE.BoxGeometry(2.4, 0.72, 0.6), toonMat(si % 2 === 0 ? 0x0f766e : 0xb45309), 1.03);
        books.position.set(bx, sy, -9.45); world.add(books);
      });
    });
    const desk = makeMesh(new THREE.BoxGeometry(setting === 'courtroom' ? 7.2 : 4.8, 1.5, 2.1), toonMat(0x713f12), 1.03, true, true);
    desk.position.set(0, 0.75, -2.6); world.add(desk);
    if (setting === 'courtroom') {
      const rail = makeMesh(new THREE.BoxGeometry(9.5, 1.05, 0.22), toonMat(0x92400e), 1.03);
      rail.position.set(0, 0.52, -0.8); world.add(rail);
    } else {
      const chair = makeMesh(new THREE.BoxGeometry(1.3, 2.2, 0.3), toonMat(0x1e293b), 1.03);
      chair.position.set(0, 1.5, -4.1); world.add(chair);
      const lamp = makeMesh(new THREE.ConeGeometry(0.42, 0.35, 12), toonMat(0x16a34a, { emissive: 0x22c55e, emissiveIntensity: 0.45 }), 1.06);
      lamp.position.set(-1.6, 1.95, -2.5); world.add(lamp);
      const laptop = makeMesh(new THREE.BoxGeometry(1.4, 0.95, 0.1), toonMat(0x38bdf8, { emissive: 0x0284c7, emissiveIntensity: 0.45 }), 1.05);
      laptop.position.set(1.2, 1.95, -2.5); world.add(laptop);
    }
    const win = makeMesh(new THREE.BoxGeometry(4.4, 5.4, 0.22), toonMat(0x7dd3fc, { emissive: 0x0284c7, emissiveIntensity: 0.30 }), 1.04);
    win.position.set(0, 6.2, -10.55); world.add(win);
    const mullionV = makeMesh(new THREE.BoxGeometry(0.16, 5.4, 0.32), toonMat(0xf8fafc), 1.02);
    mullionV.position.set(0, 6.2, -10.48); world.add(mullionV);
    const mullionH = makeMesh(new THREE.BoxGeometry(4.4, 0.16, 0.32), toonMat(0xf8fafc), 1.02);
    mullionH.position.set(0, 6.2, -10.48); world.add(mullionH);
  } else if (setting === 'workshop_lab') {
    const fl = makeMesh(new THREE.PlaneGeometry(24, 28), toonMat(0x334155), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -3; world.add(fl);
    const back = makeMesh(new THREE.BoxGeometry(24, 14, 0.5), toonMat(0xffffff, { map: getBrickTex('#475569', '#1e293b') }), 0);
    back.position.set(0, 7, -11); world.add(back);
    const board = makeMesh(new THREE.BoxGeometry(7.0, 4.2, 0.25), toonMat(0x1d4ed8, { emissive: 0x0284c7, emissiveIntensity: 0.3 }), 1.04);
    board.position.set(0, 4.6, -10.5); world.add(board);
    const gear = makeMesh(new THREE.TorusGeometry(0.85, 0.22, 8, 12), toonMat(0xf59e0b), 1.06);
    gear.position.set(-4.6, 4.6, -9.8); world.add(gear);
    animItems.push({ mesh: gear, type: 'spin' });
    const tank = makeMesh(new THREE.CylinderGeometry(0.55, 0.55, 2.4, 14), toonMat(0x22c55e, { emissive: 0x16a34a, emissiveIntensity: 0.45 }), 1.05);
    tank.position.set(4.5, 2.2, -8.5); world.add(tank);
  } else if (setting === 'outback_plains') {
    const ground = makeMesh(new THREE.PlaneGeometry(54, 70), toonMat(0xffffff, { map: getDirtTex() }), 0, false, true);
    ground.rotation.x = -Math.PI / 2; ground.position.z = -15; world.add(ground);
    const outRoad = makeMesh(new THREE.PlaneGeometry(5.5, 62), toonMat(0xffffff, { map: getCobbleTex() }), 0, false, true);
    outRoad.rotation.x = -Math.PI / 2; outRoad.position.set(0, 0.02, -16); world.add(outRoad);
    addScenicHorizon(world, 0x855e42, 0x4d3f2e, rq);
    // Distant sandstone mesas (zero dark outlines so horizon recedes naturally!)
    [[-11, -20, 7, 8], [11.5, -24, 8, 10], [-4, -32, 9, 12], [6.5, -30, 7, 9]].forEach(([mx, mz, mr, mh]) => {
      const mesa = makeMesh(new THREE.CylinderGeometry(mr * 0.55, mr, mh, 8), toonMat(0xd97706), 0, false, false);
      mesa.position.set(mx, mh / 2, mz); world.add(mesa);
    });
    // Instanced ranch fence posts & horizontal rails + golden wheat clusters + scrub bushes
    const fPosts = [], wheatStalks = [], bushes = [];
    for (let i = -4; i <= 4; i++) {
      if (i === 0) continue;
      fPosts.push({ x: i * 2.1, y: 0.65, z: -4.8 });
    }
    const wheatCount = rq === 'fast' ? 12 : (rq === 'rich' ? 22 : 16);
    for (let wi = 0; wi < wheatCount; wi++) {
      const wx = ((wi % 2 === 0 ? -1 : 1) * (3.2 + (wi % 5) * 1.1));
      const wz = -2.5 - Math.floor(wi / 2) * 2.2;
      wheatStalks.push({ x: wx, y: 0.45, z: wz, rz: (wi % 3 - 1) * 0.12 });
    }
    for (let bi = 0; bi < 8; bi++) {
      bushes.push({ x: (bi % 2 === 0 ? -5.8 : 5.8) + (bi % 3) * 0.6, y: 0.55, z: -6.5 - bi * 2.5, sx: 1.2, sy: 0.85, sz: 1.1 });
    }
    addInstancedBatch(world, new THREE.CylinderGeometry(0.10, 0.12, 1.3, 8), toonMat(0x78350f), fPosts, true, false);
    const railBar = makeMesh(new THREE.BoxGeometry(17.5, 0.10, 0.10), toonMat(0x92400e), 0);
    railBar.position.set(0, 1.0, -4.8); world.add(railBar);
    addInstancedBatch(world, new THREE.ConeGeometry(0.32, 0.95, 6), toonMat(0xfacc15), wheatStalks, false, false);
    addInstancedBatch(world, new THREE.DodecahedronGeometry(0.75), toonMat(0x4d7c0f), bushes, false, false);
    const jeep = buildVintageCar(0xb45309, true, 0);
    jeep.position.set(4.4, 0, -10.5); jeep.rotation.y = 0.28; world.add(jeep);
    for (let i = 0; i < 3; i++) {
      const cl = addFluffyCloud(world, -11 + i * 9, 20 + (i % 2) * 2.0, -46, 1.1);
      animItems.push({ mesh: cl, type: 'cloud', baseX: cl.position.x, speed: 0.25 + i * 0.08 });
    }
  } else if (setting === 'ocean_ship') {
    const sea = makeMesh(new THREE.PlaneGeometry(60, 60), toonMat(0x0284c7), 0, false, true);
    sea.rotation.x = -Math.PI / 2; sea.position.set(0, -0.4, -14); world.add(sea);
    animItems.push({ mesh: sea, type: 'wave' });
    const deck = makeMesh(new THREE.BoxGeometry(10, 0.6, 16), toonMat(0xffffff, { map: getWoodTex() }), 1.02, false, true);
    deck.position.set(0, 0, -2); world.add(deck);
    const mast = makeMesh(new THREE.CylinderGeometry(0.24, 0.3, 12, 12), toonMat(0x78350f), 1.04);
    mast.position.set(0, 6, -6.5); world.add(mast);
    const sail = makeMesh(new THREE.BoxGeometry(6.5, 5.2, 0.25), toonMat(0xfef3c7), 1.04);
    sail.position.set(0, 6.6, -6.0); world.add(sail);
  } else if (setting === 'vault_bank') {
    const fl = makeMesh(new THREE.PlaneGeometry(24, 24), toonMat(0xffffff, { map: getMarbleTex() }), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -3; world.add(fl);
    const wall = makeMesh(new THREE.BoxGeometry(24, 14, 0.6), toonMat(0x334155), 0);
    wall.position.set(0, 7, -10.5); world.add(wall);
    const door = makeMesh(new THREE.CylinderGeometry(3.4, 3.4, 0.8, 28), toonMat(0x94a3b8), 1.03);
    door.rotation.x = Math.PI / 2; door.position.set(0, 4.1, -9.8); world.add(door);
    const wheel = makeMesh(new THREE.TorusGeometry(1.1, 0.14, 10, 18), toonMat(0xfacc15), 1.08);
    wheel.position.set(0, 4.1, -9.2); world.add(wheel);
    animItems.push({ mesh: wheel, type: 'spin' });
    for (let gx = -3.6; gx <= 3.6; gx += 1.2) {
      if (Math.abs(gx) < 1.5) continue;
      const bar = makeMesh(new THREE.BoxGeometry(0.85, 0.5, 0.45), toonMat(0xfacc15), 1.07);
      bar.position.set(gx, 0.25, -4.5); world.add(bar);
    }
  } else if (setting === 'medieval_bridge') {
    // River valley + stone castle bridge + parapet walls + twin kingdom banners & misty castles
    const river = makeMesh(new THREE.PlaneGeometry(54, 72), toonMat(0x60a5fa), 0, false, true);
    river.rotation.x = -Math.PI / 2; river.position.set(0, -1.6, -24); world.add(river);
    [-16, 16].forEach((bx, side) => {
      const bank = makeMesh(new THREE.PlaneGeometry(20, 68), toonMat(0xffffff, { map: getGrassTex() }), 0, false, true);
      bank.rotation.x = -Math.PI / 2; bank.position.set(bx, -0.35, -24); world.add(bank);
      const castle = makeMesh(new THREE.BoxGeometry(5.5, 8.5, 5.5), toonMat(0xe2e8f0), 0, false, false);
      castle.position.set(bx * 0.85, 4.0, -46); world.add(castle);
      const spire = makeMesh(new THREE.ConeGeometry(2.6, 5.2, 6), toonMat(side === 0 ? 0xdc2626 : 0x0d9488), 0, false, false);
      spire.position.set(bx * 0.85, 10.6, -46); world.add(spire);
    });
    const deck = makeMesh(new THREE.BoxGeometry(36, 0.65, 6.2), toonMat(0xffffff, { map: getCobbleTex() }), 1.01, false, true);
    deck.position.set(0, -0.32, 0.2); world.add(deck);
    const parapet = makeMesh(new THREE.BoxGeometry(36, 1.35, 0.55), toonMat(0xb8ab96, { map: getCobbleTex() }), 1.02);
    parapet.position.set(0, 0.65, -2.75); world.add(parapet);
    const coping = makeMesh(new THREE.BoxGeometry(36, 0.18, 0.72), toonMat(0x9ca3af), 1.02);
    coping.position.set(0, 1.38, -2.75); world.add(coping);
    [-3.4, 3.4].forEach((fx, fi) => {
      const pole = makeMesh(new THREE.CylinderGeometry(0.06, 0.06, 5.6, 8), toonMat(0x5c3a21), 1.04);
      pole.position.set(fx, 2.8, -2.2); world.add(pole);
      const flag = makeMesh(new THREE.BoxGeometry(1.4, 2.2, 0.08), toonMat(fi === 0 ? 0xdc2626 : 0x0f766e), 1.04);
      flag.position.set(fx + (fi === 0 ? 0.65 : -0.65), 4.3, -2.18); world.add(flag);
    });
    addScenicHorizon(world, 0x64748b, 0x3b6e52);
    for (let i = 0; i < 3; i++) {
      const cl = addFluffyCloud(world, -10 + i * 9, 19 + (i % 2) * 2.0, -44, 1.05);
      animItems.push({ mesh: cl, type: 'cloud', baseX: cl.position.x, speed: 0.3 + i * 0.08 });
    }
  } else if (setting === 'blacksmith_shop') {
    // Warm timber workshop with glowing orange forge hearth, stump anvil, and left/right counters
    const fl = makeMesh(new THREE.PlaneGeometry(24, 24), toonMat(0xffffff, { map: getWoodTex() }), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -3; world.add(fl);
    const back = makeMesh(new THREE.BoxGeometry(24, 14, 0.5), toonMat(0x3f2e24), 0);
    back.position.set(0, 7, -10.5); world.add(back);
    const hearth = makeMesh(new THREE.BoxGeometry(4.2, 6.5, 1.6), toonMat(0x57534e), 1.02);
    hearth.position.set(0, 3.25, -9.6); world.add(hearth);
    const fire = new THREE.Mesh(
      new THREE.BoxGeometry(2.3, 2.0, 0.25),
      toonMat(0xfb923c, { emissive: 0xea580c, emissiveIntensity: 1.0 })
    );
    fire.position.set(0, 1.5, -8.72); world.add(fire);
    const stump = makeMesh(new THREE.CylinderGeometry(0.68, 0.82, 1.05, 10), toonMat(0x6b4423), 1.03);
    stump.position.set(-2.3, 0.52, -3.0); world.add(stump);
    const anvil = makeMesh(new THREE.BoxGeometry(1.15, 0.52, 0.58), toonMat(0x64748b), 1.05);
    anvil.position.set(-2.3, 1.25, -3.0); world.add(anvil);
    [[-3.8, 0x991b1b], [3.8, 0x0f766e]].forEach(([cx, trimCol]) => {
      const counter = makeMesh(new THREE.BoxGeometry(3.4, 1.45, 1.5), toonMat(0x78350f), 1.03, true, true);
      counter.position.set(cx, 0.72, -5.8); world.add(counter);
      const cloth = makeMesh(new THREE.BoxGeometry(2.6, 0.8, 0.1), toonMat(trimCol), 1.03);
      cloth.position.set(cx, 0.7, -5.0); world.add(cloth);
    });
  } else if (setting === 'royal_tent') {
    // Striped royal campaign tent parted onto a sunlit golden camp doorway
    const rug = makeMesh(new THREE.CircleGeometry(4.8, 28), toonMat(0x991b1b), 0, false, true);
    rug.rotation.x = -Math.PI / 2; rug.position.set(0, 0.02, -1); world.add(rug);
    const rim = makeMesh(new THREE.TorusGeometry(4.8, 0.12, 8, 28), toonMat(0xfacc15), 1.02);
    rim.rotation.x = Math.PI / 2; rim.position.set(0, 0.04, -1); world.add(rim);
    const fl = makeMesh(new THREE.PlaneGeometry(24, 24), toonMat(0x3f2e4d), 0, false, true);
    fl.rotation.x = -Math.PI / 2; fl.position.z = -4; world.add(fl);
    [-4.8, 4.8].forEach((cx) => {
      const drape = makeMesh(new THREE.BoxGeometry(5.6, 12, 0.5), toonMat(0x4c1d95), 0);
      drape.position.set(cx, 6, -8.5); world.add(drape);
      const tie = makeMesh(new THREE.BoxGeometry(4.8, 10, 0.6), toonMat(0x991b1b), 1.02);
      tie.position.set(cx * 0.72, 5.2, -7.8); world.add(tie);
    });
    const portalGlow = new THREE.Mesh(
      new THREE.PlaneGeometry(4.2, 8.2),
      toonMat(0xfde68a, { emissive: 0xf59e0b, emissiveIntensity: 0.7 })
    );
    portalGlow.position.set(0, 4.1, -10.0); world.add(portalGlow);
  } else if (setting === 'space_cosmos') {
    const pad = new THREE.Mesh(
      new THREE.CylinderGeometry(7.2, 8.2, 0.28, 28),
      new THREE.MeshBasicMaterial({ color: 0x0f172a, transparent: true, opacity: 0.42 })
    );
    pad.position.set(0, -0.15, -1); world.add(pad);
    const padRim = new THREE.Mesh(
      new THREE.TorusGeometry(7.25, 0.07, 8, 40),
      new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.35 })
    );
    padRim.rotation.x = Math.PI / 2; padRim.position.set(0, 0.0, -1); world.add(padRim);
    // Deep 3D parallax starfield + glowing additive nebula clouds
    const nebTex = makeCanvasTex('space_nebula_v1', 256, 256, (g, w, h) => {
      const gr = g.createRadialGradient(w / 2, h / 2, 10, w / 2, h / 2, w / 2);
      gr.addColorStop(0.0, 'rgba(168, 85, 247, 0.65)');
      gr.addColorStop(0.45, 'rgba(59, 130, 246, 0.28)');
      gr.addColorStop(1.0, 'rgba(15, 23, 42, 0.0)');
      g.fillStyle = gr; g.fillRect(0, 0, w, h);
    });
    [[-6.5, 8.5, -28, 26, 0xa855f7], [7.5, 5.2, -31, 22, 0xf97316], [0.0, 12.0, -34, 30, 0x38bdf8]].forEach(([nx, ny, nz, ns, ncol]) => {
      const neb = new THREE.Sprite(new THREE.SpriteMaterial({
        map: nebTex, color: ncol, transparent: true, opacity: 0.48, blending: THREE.AdditiveBlending, depthWrite: false, fog: false,
      }));
      neb.position.set(nx, ny, nz); neb.scale.set(ns, ns * 0.72, 1); world.add(neb);
    });
    for (let si = 0; si < 54; si++) {
      const st = new THREE.Mesh(
        new THREE.OctahedronGeometry(0.11 + (si % 3) * 0.07),
        new THREE.MeshBasicMaterial({ color: si % 4 === 0 ? 0xfef08a : (si % 4 === 1 ? 0xbae6fd : 0xf8fafc), fog: false })
      );
      st.position.set(((si * 73) % 44) - 22, ((si * 41) % 24) - 2, -16 - (si % 22));
      world.add(st);
    }
    const planet = makeMesh(new THREE.SphereGeometry(5.2, 24, 20), toonMat(0xf97316, { emissive: 0xc2410c, emissiveIntensity: 0.35 }), 0, false, false);
    planet.position.set(6.2, 7.6, -26); world.add(planet);
    const ring = makeMesh(new THREE.TorusGeometry(7.9, 0.42, 8, 36), toonMat(0xfde047, { emissive: 0xf59e0b, emissiveIntensity: 0.25 }), 0, false, false);
    ring.rotation.set(1.2, 0.3, 0.2); ring.position.copy(planet.position); world.add(ring);
    animItems.push({ mesh: planet, type: 'spin' });
  } else {
    // Neutral clean outdoor plaza fallback (never unexpected space planet!)
    const floor = makeMesh(new THREE.PlaneGeometry(36, 48), toonMat(0xffffff, { map: getCobbleTex() }), 0, false, true);
    floor.rotation.x = -Math.PI / 2; floor.position.z = -12; world.add(floor);
  }

  worldCache[wKey] = { world, animItems };
  return worldCache[wKey];
}

function buildProceduralWorld(ws, themeRaw, rqRaw) {
  const s = ws || {};
  const rType = (s.room_type || 'enclosed_room').toLowerCase();
  const wCol = s.wall_color || '#334155';
  const wPat = s.wall_pattern || 'brick';
  const fCol = s.floor_color || '#475569';
  const fPat = s.floor_pattern || 'concrete';
  const rq = (rqRaw || 'balanced').toLowerCase();
  const gDet = (s.ground_detail || 'none').toLowerCase();
  const sType = (s.scatter_type || 'none').toLowerCase();
  const lMark = (s.landmark_type || 'none').toLowerCase();
  const hColHex = s.hill_color || '#22c55e';
  const fColHex = s.foliage_color || '#16a34a';
  const wKey = `proc|${rType}|${wCol}|${wPat}|${fCol}|${fPat}|${gDet}|${sType}|${lMark}|${hColHex}|${fColHex}|${s.window_bars?1:0}|${s.light_shaft!==false?1:0}|${s.ceiling_fixture||'fluorescent'}|${s.sign_text||''}|${s.inner_door_color||''}|${themeRaw||''}|${rq}`;
  if (worldCache[wKey]) return worldCache[wKey];

  const world = new THREE.Group();
  world.userData.isPersistentWorld = true;
  const animItems = [];

  const floorTex = getProceduralTex(fPat, fCol, 6, 8);
  const floor = makeMesh(new THREE.PlaneGeometry(36, 48), toonMat(0xffffff, { map: floorTex }), 0, false, true);
  floor.rotation.x = -Math.PI / 2; floor.position.z = -8;
  world.add(floor);

  const wallTex = getProceduralTex(wPat, wCol, 3, 2);
  const isOpenWorld = (rType === 'outdoor_street' || rType === 'open_landscape' || rType === 'open_plaza');
  if (!isOpenWorld) {
    const backWall = makeMesh(new THREE.BoxGeometry(24, 10.5, 0.45), toonMat(0xffffff, { map: wallTex }), 1.01, false, true);
    backWall.position.set(0, 5.2, -6.2); world.add(backWall);

    const baseTrim = makeMesh(new THREE.BoxGeometry(23.8, 0.34, 0.18), toonMat(0x0f172a), 1.01);
    baseTrim.position.set(0, 0.17, -5.92); world.add(baseTrim);
    [-6.6, 6.6].forEach((cx) => {
      const colPillar = makeMesh(new THREE.BoxGeometry(0.75, 10.2, 0.75), toonMat(0x1e293b), 1.02, false, true);
      colPillar.position.set(cx, 5.1, -5.85); world.add(colPillar);
    });
    const wallClock = makeMesh(new THREE.CylinderGeometry(0.55, 0.55, 0.10, 18), toonMat(0xf8fafc), 1.04);
    wallClock.rotation.x = Math.PI / 2; wallClock.position.set(3.4, 4.9, -5.92); world.add(wallClock);
    const clockRim = makeMesh(new THREE.TorusGeometry(0.56, 0.06, 8, 18), toonMat(0x0f172a), 1.02);
    clockRim.position.set(3.4, 4.9, -5.88); world.add(clockRim);

    [-7.8, 7.8].forEach((sx) => {
      const sideW = makeMesh(new THREE.BoxGeometry(0.45, 10.5, 18), toonMat(0xffffff, { map: wallTex }), 1.01, false, true);
      sideW.position.set(sx, 5.2, -0.5); world.add(sideW);
    });
    const ceil = makeMesh(new THREE.PlaneGeometry(24, 18), toonMat(0x1e293b), 0, false, false);
    ceil.rotation.x = Math.PI / 2; ceil.position.set(0, 9.8, -1); world.add(ceil);
  } else if (rType === 'open_landscape' || rType === 'open_plaza') {
    const hillInt = parseInt(hColHex.replace('#', ''), 16) || 0x22c55e;
    const folInt = parseInt(fColHex.replace('#', ''), 16) || 0x16a34a;
    const wallInt = parseInt(wCol.replace('#', ''), 16) || 0x475569;
    addScenicHorizon(world, hillInt, folInt, rq);

    if (gDet === 'road_path') {
      const path = makeMesh(new THREE.PlaneGeometry(5.8, 54), toonMat(0xffffff, { map: getAsphaltTex() }), 0, false, true);
      path.rotation.x = -Math.PI / 2; path.position.set(0, 0.02, -12); world.add(path);
    } else if (gDet === 'river_stream') {
      const river = makeMesh(new THREE.PlaneGeometry(6.2, 54), toonMat(0x0ea5e9, { emissive: 0x0284c7, emissiveIntensity: 0.25 }), 0, false, true);
      river.rotation.x = -Math.PI / 2; river.position.set(0, 0.02, -12); world.add(river);
    } else if (gDet === 'runway_strip') {
      const rwy = makeMesh(new THREE.PlaneGeometry(9.0, 56), toonMat(0x475569), 0, false, true);
      rwy.rotation.x = -Math.PI / 2; rwy.position.set(0, 0.02, -12); world.add(rwy);
      const rDashes = [];
      for (let di = 0; di < 9; di++) rDashes.push({ x: 0, y: 0.04, z: 2.0 - di * 4.5 });
      addInstancedBatch(world, new THREE.BoxGeometry(0.32, 0.02, 2.2), toonMat(0xf8fafc), rDashes, false, true);
    } else if (gDet === 'fence_border') {
      const fPosts = [];
      for (let fx = -10; fx <= 10; fx += 2.0) fPosts.push({ x: fx, y: 0.65, z: -5.5 });
      addInstancedBatch(world, new THREE.CylinderGeometry(0.08, 0.09, 1.3, 8), toonMat(0x78350f), fPosts, true, false);
      const rail = makeMesh(new THREE.BoxGeometry(22, 0.12, 0.10), toonMat(0x92400e), 1.02);
      rail.position.set(0, 1.0, -5.5); world.add(rail);
    }

    const scList = [];
    for (let si = 0; si < (rq === 'fast' ? 8 : 12); si++) {
      const side = si % 2 === 0 ? -1 : 1;
      scList.push({ x: side * (4.6 + (si % 3) * 1.9), y: 0, z: -3.5 - Math.floor(si / 2) * 3.8, s: 0.85 + (si % 3) * 0.2 });
    }
    if (sType === 'trees') {
      addInstancedBatch(world, new THREE.CylinderGeometry(0.16, 0.22, 2.0, 10), toonMat(0x78350f), scList.map((e) => ({ x: e.x, y: 1.0 * e.s, z: e.z, sy: e.s })), true, false);
      addInstancedBatch(world, new THREE.SphereGeometry(1.1, 18, 14), toonMat(folInt), scList.map((e) => ({ x: e.x, y: 2.4 * e.s, z: e.z, sx: e.s, sy: e.s, sz: e.s })), false, false);
    } else if (sType === 'rocks') {
      addInstancedBatch(world, new THREE.DodecahedronGeometry(0.85, 1), toonMat(wallInt), scList.map((e) => ({ x: e.x, y: 0.45 * e.s, z: e.z, sx: 1.2 * e.s, sy: 0.75 * e.s, sz: e.s })), true, true);
    } else if (sType === 'pillars') {
      addInstancedBatch(world, new THREE.CylinderGeometry(0.38, 0.44, 4.6, 12), toonMat(wallInt), scList.map((e) => ({ x: e.x, y: 2.3 * e.s, z: e.z, sy: e.s })), true, true);
    } else if (sType === 'crates') {
      addInstancedBatch(world, new THREE.BoxGeometry(1.1, 1.1, 1.1), toonMat(0xb45309), scList.map((e) => ({ x: e.x, y: 0.55 * e.s, z: e.z, sx: e.s, sy: e.s, sz: e.s })), true, true);
    } else if (sType === 'crystals') {
      addInstancedBatch(world, new THREE.OctahedronGeometry(0.75), toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.85 }), scList.map((e) => ({ x: e.x, y: 0.9 * e.s, z: e.z, sx: 0.65 * e.s, sy: 1.5 * e.s, sz: 0.65 * e.s })), false, false);
    } else if (sType === 'lamps') {
      addInstancedBatch(world, new THREE.CylinderGeometry(0.08, 0.11, 4.2, 8), toonMat(0x334155), scList.map((e) => ({ x: e.x, y: 2.1, z: e.z })), true, false);
      addInstancedBatch(world, new THREE.SphereGeometry(0.28, 12, 10), toonMat(0xfef08a, { emissive: 0xfde047, emissiveIntensity: 0.9 }), scList.map((e) => ({ x: e.x, y: 4.3, z: e.z })), false, false);
    }

    if (lMark === 'arch_gate') {
      const arch = makeMesh(new THREE.TorusGeometry(4.0, 0.55, 12, 24, Math.PI), toonMat(wallInt), 1.03, true, true);
      arch.position.set(0, 0.2, -13); world.add(arch);
    } else if (lMark === 'tower' || lMark === 'watchtower') {
      const tw = makeMesh(new THREE.CylinderGeometry(1.4, 1.8, 7.5, 14), toonMat(wallInt), 1.03, true, true);
      tw.position.set(0, 3.75, -14); world.add(tw);
      const cap = makeMesh(new THREE.ConeGeometry(2.1, 2.0, 14), toonMat(0x991b1b), 1.03);
      cap.position.set(0, 8.5, -14); world.add(cap);
    } else if (lMark === 'dome') {
      const dm = makeMesh(new THREE.SphereGeometry(4.2, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.52), toonMat(wallInt), 1.03, true, true);
      dm.position.set(0, 0, -14); world.add(dm);
    } else if (lMark === 'bridge') {
      const deck = makeMesh(new THREE.BoxGeometry(16, 0.55, 3.2), toonMat(wallInt), 1.03, true, true);
      deck.position.set(0, 2.4, -12); world.add(deck);
      [-5.5, 5.5].forEach((px) => {
        const pil = makeMesh(new THREE.BoxGeometry(0.9, 5.4, 0.9), toonMat(wallInt), 1.03);
        pil.position.set(px, 2.7, -12); world.add(pil);
      });
    } else if (lMark === 'monument') {
      const ob = makeMesh(new THREE.ConeGeometry(1.3, 8.2, 4), toonMat(wallInt), 1.03, true, true);
      ob.rotation.y = Math.PI / 4; ob.position.set(0, 4.1, -14); world.add(ob);
    }
  } else {
    floor.material.map = getAsphaltTex();
    // Instanced yellow road center dashes + sidewalks + flanking buildings + trees + parked car + soft scenic horizon
    const pDashes = [];
    for (let di = 0; di < (rq === 'fast' ? 6 : 9); di++) pDashes.push({ x: 0, y: 0.02, z: 2.0 - di * 4.2 });
    addInstancedBatch(world, new THREE.BoxGeometry(0.22, 0.025, 1.9), toonMat(0xfacc15), pDashes, false, true);
    [-6.6, 6.6].forEach((bx) => {
      const curb = makeMesh(new THREE.BoxGeometry(3.8, 0.22, 46), toonMat(0xcbd5e1), 0, false, true);
      curb.position.set(bx, 0.11, -10); world.add(curb);
      const bld = makeMesh(new THREE.BoxGeometry(4.8, 11.5, 6), toonMat(0xffffff, { map: getBuildingFacadeTex(wCol, '#fef08a') }), 0, false, true);
      bld.position.set(bx > 0 ? bx + 1.2 : bx - 1.2, 5.75, -10.5); world.add(bld);
    });
    const pTrunks = [], pCrowns = [], pPoles = [], pBulbs = [];
    [-4.6, 4.6].forEach((lx) => {
      for (let pz = -5.5; pz >= -20; pz -= 8.5) {
        pPoles.push({ x: lx, y: 2.4, z: pz });
        pBulbs.push({ x: lx, y: 4.9, z: pz });
        pTrunks.push({ x: lx > 0 ? lx + 1.1 : lx - 1.1, y: 1.0, z: pz - 3.5 });
        pCrowns.push({ x: lx > 0 ? lx + 1.1 : lx - 1.1, y: 2.45, z: pz - 3.5 });
      }
    });
    addInstancedBatch(world, new THREE.CylinderGeometry(0.08, 0.11, 4.8, 8), toonMat(0x334155), pPoles, true, false);
    addInstancedBatch(world, new THREE.SphereGeometry(0.24, 10, 8), toonMat(0xfef08a, { emissive: 0xfacc15, emissiveIntensity: 0.85 }), pBulbs, false, false);
    addInstancedBatch(world, new THREE.CylinderGeometry(0.14, 0.20, 2.0, 10), toonMat(0x78350f), pTrunks, true, false);
    addInstancedBatch(world, new THREE.SphereGeometry(0.98, 18, 14), toonMat(0x16a34a), pCrowns, false, false);
    const pCar = buildVintageCar(0x3b82f6, false, 0);
    pCar.position.set(-3.8, 0, -9.5); pCar.rotation.y = 0.08; world.add(pCar);
    addScenicHorizon(world, 0x5c7c66, 0x355c47, rq);
  }

  // Optional 2-story hallway catwalk balcony & railing (great for multi-level prisons, malls, labs)
  if (rType === 'hallway_catwalk') {
    const deck = makeMesh(new THREE.BoxGeometry(22, 0.45, 3.2), toonMat(0x334155), 1.02, true, true);
    deck.position.set(0, 4.4, -4.8); world.add(deck);
    const rail = makeMesh(new THREE.BoxGeometry(22, 0.14, 0.14), toonMat(0x0f172a), 1.04);
    rail.position.set(0, 5.45, -3.25); world.add(rail);
    for (let rx = -9; rx <= 9; rx += 1.5) {
      const post = makeMesh(new THREE.CylinderGeometry(0.05, 0.05, 1.0, 6), toonMat(0x0f172a), 1.03);
      post.position.set(rx, 4.95, -3.25); world.add(post);
    }
  }

  // Optional shop workbench / foreground counter
  if (rType === 'shop_counter' || rType === 'lab_stage') {
    const counter = makeMesh(new THREE.BoxGeometry(5.8, 1.08, 1.65), toonMat(rType === 'shop_counter' ? 0x92400e : 0x334155), 1.03, true, true);
    counter.position.set(0, 0.54, -1.65); world.add(counter);
    const top = makeMesh(new THREE.BoxGeometry(6.0, 0.10, 1.80), toonMat(0xf1f5f9), 1.02);
    top.position.set(0, 1.12, -1.65); world.add(top);
  }

  // Indoor sunlit/barred window, light shaft, ceiling fixture & inner doorway ONLY for non-outdoor rooms
  if (!isOpenWorld) {
    if (s.window_bars || s.light_shaft !== false) {
      const wx = -2.2, wy = 4.6, wz = -5.92;
      const wGlow = new THREE.Mesh(
        new THREE.PlaneGeometry(2.6, 1.55),
        toonMat(0xf8fafc, { emissive: 0xe0f2fe, emissiveIntensity: 0.95 })
      );
      wGlow.position.set(wx, wy, wz); world.add(wGlow);
      if (s.window_bars) {
        for (let bi = -1.0; bi <= 1.0; bi += 0.5) {
          const bar = makeMesh(new THREE.CylinderGeometry(0.04, 0.04, 1.6, 8), toonMat(0x1e293b), 1.03);
          bar.position.set(wx + bi, wy, wz + 0.06); world.add(bar);
        }
        const hbar = makeMesh(new THREE.BoxGeometry(2.6, 0.07, 0.08), toonMat(0x1e293b), 1.03);
        hbar.position.set(wx, wy, wz + 0.06); world.add(hbar);
      }
      if (s.light_shaft !== false) {
        const beam = new THREE.Mesh(
          new THREE.ConeGeometry(2.8, 8.6, 4, 1, true),
          new THREE.MeshBasicMaterial({ color: 0xe0f2fe, transparent: true, opacity: 0.14, depthWrite: false, side: THREE.DoubleSide })
        );
        beam.position.set(wx + 1.4, wy - 2.1, wz + 2.4);
        beam.rotation.set(0.75, 0.0, -0.45);
        world.add(beam);
      }
    }

    const fix = (s.ceiling_fixture || 'fluorescent').toLowerCase();
    if (fix === 'fluorescent') {
      const housing = makeMesh(new THREE.BoxGeometry(2.8, 0.16, 0.55), toonMat(0x1e293b), 1.03);
      housing.position.set(0, 6.2, -1.6); world.add(housing);
      const tube = new THREE.Mesh(
        new THREE.BoxGeometry(2.5, 0.10, 0.34),
        toonMat(0xffffff, { emissive: 0xe0f2fe, emissiveIntensity: 1.0 })
      );
      tube.position.set(0, 6.1, -1.6); world.add(tube);
    } else if (fix === 'chandelier') {
      const ring = makeMesh(new THREE.TorusGeometry(0.95, 0.08, 8, 18), toonMat(0xfacc15), 1.04);
      ring.rotation.x = Math.PI / 2; ring.position.set(0, 5.8, -1.6); world.add(ring);
    }

    if (s.inner_door_color) {
      const innerCol = parseInt(String(s.inner_door_color).replace('#', ''), 16) || 0xec4899;
      const doorHole = new THREE.Mesh(
        new THREE.PlaneGeometry(2.3, 3.6),
        toonMat(innerCol, { emissive: innerCol, emissiveIntensity: 0.25 })
      );
      doorHole.position.set(1.2, 1.85, -5.90); world.add(doorHole);
      const doorFrame = makeMesh(new THREE.BoxGeometry(2.55, 3.8, 0.18), toonMat(0x1e293b), 1.03);
      doorFrame.position.set(1.2, 1.9, -5.94); world.add(doorFrame);
      const openDoor = makeMesh(new THREE.BoxGeometry(1.9, 3.55, 0.14), toonMat(0x475569), 1.03);
      openDoor.position.set(-0.6, 1.8, -4.9); openDoor.rotation.y = 1.05; world.add(openDoor);
    }
  }

  // Painted signage: mounted on back wall indoors, or grounded street signpost outdoors (never floating in sky!)
  if (s.sign_text) {
    const sTex = makePropLabelTex(s.sign_text, '#f8fafc', '#0f172a');
    if (rType === 'outdoor_street') {
      const signPost = makeMesh(new THREE.CylinderGeometry(0.08, 0.10, 2.75, 8), toonMat(0x334155), 1.03);
      signPost.position.set(2.45, 1.38, -5.6); world.add(signPost);
      const signBoard = makeMesh(new THREE.BoxGeometry(2.2, 0.72, 0.14), toonMat(0xffffff, { map: sTex }), 1.03);
      signBoard.position.set(2.45, 2.55, -5.52);
      world.add(signBoard);
    } else {
      const signBoard = makeMesh(new THREE.BoxGeometry(3.2, 0.95, 0.14), toonMat(0xffffff, { map: sTex }), 1.03);
      signBoard.position.set(s.inner_door_color ? 1.2 : 0, 4.45, -5.85);
      world.add(signBoard);
    }
  }

  worldCache[wKey] = { world, animItems };
  return worldCache[wKey];
}

// ---------- Bespoke 3D Cutaway Insert Shots (Dynamic Story Text) ----------
function makeCutawayRig(shotType, propText, headline, subtext, localSec) {
  const rig = new THREE.Group();
  const titleText = (propText || headline || 'BREAKING').toUpperCase().slice(0, 34);
  const sub = (subtext || '').slice(0, 48);

  if (shotType === 'cutaway_newspaper') {
    const tex = makeCanvasTex(null, 768, 1024, (g, w, h) => {
      g.fillStyle = '#fefce8'; g.fillRect(0, 0, w, h);
      g.strokeStyle = INK; g.lineWidth = 14; g.strokeRect(20, 20, w - 40, h - 40);
      g.fillStyle = INK; g.font = '900 44px Georgia, serif'; g.textAlign = 'center';
      g.fillText('THE DAILY CHRONICLE', w / 2, 100);
      g.fillRect(48, 122, w - 96, 6);
      g.fillStyle = '#dc2626'; g.font = '900 66px "Arial Black", Impact, sans-serif';
      const words = titleText.split(' ');
      let y = 210, line = '';
      words.forEach((wd) => {
        if ((line + ' ' + wd).trim().length > 13 && line) {
          g.fillText(line.trim(), w / 2, y); y += 78; line = wd;
        } else { line = (line + ' ' + wd).trim(); }
      });
      if (line) g.fillText(line, w / 2, y);
      // Graphic block + news columns
      g.fillStyle = '#e2e8f0'; g.strokeStyle = INK; g.lineWidth = 6;
      g.fillRect(80, 440, w - 160, 250); g.strokeRect(80, 440, w - 160, 250);
      g.fillStyle = '#f59e0b';
      g.beginPath(); g.arc(w / 2, 565, 82, 0, Math.PI * 2); g.fill(); g.stroke();
      g.fillStyle = '#475569';
      for (let ly = 735; ly < 940; ly += 28) {
        g.fillRect(80, ly, 270, 12); g.fillRect(410, ly, 270, 12);
      }
      // Animated red marker highlight sweep under breaking headline
      const hlProg = Math.min(1.0, Math.max(0.0, (localSec - 0.18) / 0.35));
      g.fillStyle = 'rgba(239, 68, 68, 0.32)';
      g.fillRect(76, 230, Math.round((w - 152) * hlProg), 22);
    });
    const spinT = Math.min(1.0, localSec / 0.32);
    const spinEase = easeOutBack(spinT);
    const paper = makeMesh(new THREE.BoxGeometry(2.6, 3.4, 0.08), toonMat(0xffffff, { map: tex }), 1.03);
    paper.position.set(0, 2.25, 0.4);
    paper.rotation.set(-0.18, 0, (1.0 - spinEase) * 1.9);
    paper.scale.setScalar(0.28 + 0.72 * spinEase);
    rig.add(paper);
    return { rig, disposable: [tex] };
  }

  if (shotType === 'cutaway_document') {
    const tex = makeCanvasTex(null, 768, 960, (g, w, h) => {
      g.fillStyle = '#fffbeb'; g.fillRect(0, 0, w, h);
      g.strokeStyle = '#94a3b8'; g.lineWidth = 8; g.strokeRect(24, 24, w - 48, h - 48);
      g.fillStyle = INK; g.font = 'bold 34px Georgia, serif'; g.textAlign = 'left';
      g.fillText('OFFICIAL RECORD', 64, 110);
      g.fillStyle = '#64748b';
      for (let ly = 160; ly < 780; ly += 42) {
        g.fillRect(64, ly, w - 128, 12);
      }
      // Red stamp
      g.save();
      g.translate(w / 2, 480); g.rotate(-0.18);
      g.strokeStyle = '#dc2626'; g.lineWidth = 14;
      g.strokeRect(-240, -76, 480, 152);
      g.fillStyle = '#dc2626'; g.font = '900 54px "Arial Black", Impact, sans-serif';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(titleText.slice(0, 15), 0, 4);
      g.restore();
    });
    const table = makeMesh(new THREE.BoxGeometry(6.5, 0.3, 5.5), toonMat(0xf1f5f9), 1.02, false, true);
    table.position.set(0, 1.05, 0); rig.add(table);
    const doc = makeMesh(new THREE.BoxGeometry(2.4, 0.05, 3.0), toonMat(0xffffff, { map: tex }), 1.03);
    doc.position.set(0, 1.24, 0.2); rig.add(doc);
    // Animated red stamper
    const slam = Math.min(1.0, localSec / 0.22);
    const lift = localSec > 0.30 ? Math.min(1.0, (localSec - 0.30) / 0.20) : 0;
    const stampY = 1.4 + (1.0 - easeOutBack(slam)) * 1.6 + lift * 0.95;
    const stampX = 0.1 + lift * 0.85;
    const stamp = makeMesh(new THREE.BoxGeometry(1.1, 0.24, 0.55), toonMat(0xdc2626), 1.06);
    stamp.position.set(stampX, stampY, 0.25); stamp.rotation.y = -0.18;
    const knob = makeMesh(new THREE.CylinderGeometry(0.18, 0.14, 0.55, 14), toonMat(0x78350f), 1.08);
    knob.position.y = 0.38; stamp.add(knob);
    rig.add(stamp);
    return { rig, disposable: [tex] };
  }

  if (shotType === 'cutaway_tag') {
    const tex = makeCanvasTex(null, 768, 512, (g, w, h) => {
      g.fillStyle = '#fde047'; g.fillRect(0, 0, w, h);
      g.strokeStyle = INK; g.lineWidth = 16; g.strokeRect(18, 18, w - 36, h - 36);
      g.fillStyle = INK;
      g.beginPath(); g.arc(96, h / 2, 28, 0, Math.PI * 2); g.fill();
      g.font = '900 84px "Arial Black", Impact, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(titleText.slice(0, 14), w / 2 + 30, h / 2 - (sub ? 30 : 0), w - 210);
      if (sub) {
        g.font = 'bold 40px Arial, sans-serif';
        g.fillText(sub.slice(0, 22), w / 2 + 30, h / 2 + 64, w - 210);
      }
    });
    const swing = Math.sin(localSec * 5.0) * 0.08;
    const tag = makeMesh(new THREE.BoxGeometry(3.2, 2.1, 0.12), toonMat(0xffffff, { map: tex }), 1.04);
    tag.position.set(0, 2.35, 0.6); tag.rotation.z = swing;
    rig.add(tag);
    return { rig, disposable: [tex] };
  }

  if (shotType === 'cutaway_blueprint') {
    const tex = makeCanvasTex(null, 768, 768, (g, w, h) => {
      g.fillStyle = '#1e3a8a'; g.fillRect(0, 0, w, h);
      g.strokeStyle = 'rgba(186,230,253,0.32)'; g.lineWidth = 3;
      for (let i = 0; i < w; i += 48) {
        g.beginPath(); g.moveTo(i, 0); g.lineTo(i, h); g.stroke();
        g.beginPath(); g.moveTo(0, i); g.lineTo(w, i); g.stroke();
      }
      g.strokeStyle = '#f8fafc'; g.lineWidth = 10;
      g.strokeRect(36, 36, w - 72, h - 72);
      g.beginPath(); g.arc(w / 2 + 120, h / 2 + 40, 125, 0, Math.PI * 2); g.stroke();
      g.beginPath(); g.moveTo(85, h / 2 + 40); g.lineTo(360, h / 2 + 40); g.lineTo(420, h / 2 + 10); g.lineTo(420, h / 2 + 70); g.lineTo(360, h / 2 + 40); g.stroke();
      g.fillStyle = '#facc15'; g.font = '900 54px "Arial Black", Impact, sans-serif'; g.textAlign = 'center';
      g.fillText(titleText.slice(0, 20), w / 2, 130, w - 120);
      if (sub) {
        g.fillStyle = '#e0f2fe'; g.font = 'bold 34px Arial, sans-serif';
        g.fillText(sub.slice(0, 26), w / 2, h - 84, w - 120);
      }
    });
    const bench = makeMesh(new THREE.BoxGeometry(7.2, 0.35, 6.2), toonMat(0x78350f), 1.02, false, true);
    bench.position.set(0, 1.02, 0.2); rig.add(bench);
    const wall = makeMesh(new THREE.BoxGeometry(14, 9, 0.4), toonMat(0x2e231c), 0);
    wall.position.set(0, 5.2, -4.6); rig.add(wall);
    const hearthStone = makeMesh(new THREE.BoxGeometry(3.4, 4.2, 0.7), toonMat(0x44403c), 1.03);
    hearthStone.position.set(0, 3.0, -4.1); rig.add(hearthStone);
    const forgeGlow = new THREE.Mesh(
      new THREE.CircleGeometry(1.15, 18),
      toonMat(0xf97316, { emissive: 0xea580c, emissiveIntensity: 0.9 })
    );
    forgeGlow.position.set(0, 2.3, -3.7); rig.add(forgeGlow);
    const candle = makePropMesh('candle');
    candle.scale.set(1.5, 1.5, 1.5); candle.position.set(-1.35, 1.22, -0.2); rig.add(candle);
    const foldT = Math.min(1.0, localSec / 0.28);
    const panel = makeMesh(new THREE.BoxGeometry(2.15, 0.04, 2.45), toonMat(0xffffff, { map: tex }), 1.03);
    panel.position.set(0.05, 1.24, 0.22);
    panel.scale.x = 0.25 + 0.75 * easeOutBack(foldT);
    rig.add(panel);
    return { rig, disposable: [tex] };
  }

  if (shotType === 'cutaway_diagram') {
    const prog = Math.min(1.0, localSec / 0.65);
    const tex = makeCanvasTex(null, 800, 1000, (g, w, h) => {
      g.fillStyle = '#0f172a'; g.fillRect(0, 0, w, h);
      g.strokeStyle = 'rgba(56, 189, 248, 0.18)'; g.lineWidth = 2;
      for (let i = 0; i < w; i += 48) { g.beginPath(); g.moveTo(i, 0); g.lineTo(i, h); g.stroke(); }
      for (let j = 0; j < h; j += 48) { g.beginPath(); g.moveTo(0, j); g.lineTo(w, j); g.stroke(); }
      g.strokeStyle = '#38bdf8'; g.lineWidth = 10; g.strokeRect(24, 24, w - 48, h - 48);
      g.fillStyle = '#facc15'; g.font = '900 54px "Arial Black", Impact, sans-serif'; g.textAlign = 'center';
      g.fillText(titleText.slice(0, 18), w / 2, 120, w - 96);
      // Animated glowing trajectory arc A -> B
      g.strokeStyle = '#4ade80'; g.lineWidth = 10; g.setLineDash([22, 14]);
      g.beginPath();
      g.moveTo(130, 720);
      g.quadraticCurveTo(w / 2, 260, 130 + (w - 260) * prog, 720 - Math.sin(prog * Math.PI) * 260);
      g.stroke(); g.setLineDash([]);
      g.fillStyle = '#ef4444'; g.beginPath(); g.arc(130, 720, 22, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#22c55e'; g.beginPath(); g.arc(w - 130, 720, 22 * prog + 4, 0, Math.PI * 2); g.fill();
      if (sub) {
        g.fillStyle = '#e2e8f0'; g.font = 'bold 34px Arial, sans-serif';
        g.fillText(sub.slice(0, 30), w / 2, h - 88, w - 96);
      }
    });
    const popS = 0.72 + 0.28 * easeOutBack(Math.min(1.0, localSec / 0.28));
    const board = makeMesh(new THREE.BoxGeometry(2.8, 3.5, 0.10), toonMat(0xffffff, { map: tex }), 1.04);
    board.position.set(0, 2.35, 0.45);
    board.rotation.y = Math.sin(localSec * 1.4) * 0.08;
    board.scale.setScalar(popS);
    rig.add(board);
    return { rig, disposable: [tex] };
  }

  // cutaway_sign
  const tex = makeCanvasTex(null, 800, 420, (g, w, h) => {
    g.fillStyle = '#1d4ed8'; g.fillRect(0, 0, w, h);
    g.strokeStyle = '#ffffff'; g.lineWidth = 16; g.strokeRect(20, 20, w - 40, h - 40);
    g.fillStyle = '#ffffff'; g.font = '900 78px "Arial Black", Impact, sans-serif';
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(titleText.slice(0, 16), w / 2, h / 2, w - 100);
  });
  const sign = makeMesh(new THREE.BoxGeometry(3.5, 1.8, 0.24), toonMat(0xffffff, { map: tex }), 1.04);
  sign.position.set(0, 3.2, 0.2);
  rig.add(sign);
  return { rig, disposable: [tex] };
}

// ---------- 16 Story-Specific Animated 3D Setpieces & Preloaded Cel-Shaded GLBs ----------
const glbCache = {};

window.preloadGlbAssets = async function(glbMap, socketMap) {
  if (!glbMap || typeof glbMap !== 'object' || typeof THREE.GLTFLoader !== 'function') return 0;
  const loader = new THREE.GLTFLoader();
  let loaded = 0;
  for (const [rawKey, b64] of Object.entries(glbMap)) {
    const key = String(rawKey || '').toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '');
    if (!key || !b64 || glbCache[key]) continue;
    try {
      const binStr = atob(b64);
      const bytes = new Uint8Array(binStr.length);
      for (let i = 0; i < binStr.length; i++) bytes[i] = binStr.charCodeAt(i);
      const gltf = await new Promise((resolve) => {
        loader.parse(bytes.buffer, '', (res) => resolve(res), () => resolve(null));
      });
      if (!gltf || !gltf.scene) continue;
      const rawScene = gltf.scene;
      rawScene.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(rawScene);
      const size = new THREE.Vector3();
      box.getSize(size);
      const maxDim = Math.max(size.x, size.y, size.z, 0.01);
      const normScale = 1.85 / maxDim;
      rawScene.scale.multiplyScalar(normScale);
      rawScene.updateMatrixWorld(true);
      const box2 = new THREE.Box3().setFromObject(rawScene);
      const center = new THREE.Vector3();
      box2.getCenter(center);
      rawScene.position.set(-center.x, -box2.min.y, -center.z);

      const container = new THREE.Group();
      container.add(rawScene);
      const rawSockets = (socketMap && (socketMap[key] || socketMap[rawKey])) || null;
      if (rawSockets && typeof rawSockets === 'object') {
        const normSockets = {};
        for (const [sname, arr] of Object.entries(rawSockets)) {
          if (Array.isArray(arr) && arr.length >= 3) {
            normSockets[sname] = [
              arr[0] * normScale - center.x,
              arr[1] * normScale - box2.min.y,
              arr[2] * normScale - center.z,
              arr.length >= 4 ? Number(arr[3]) || 0 : 0,
            ];
          }
        }
        container.userData.sockets = normSockets;
      }
      rawScene.traverse((node) => {
        if (!node.isMesh || (node.userData && node.userData.isOutline)) return;
        node.castShadow = true;
        node.receiveShadow = true;
        const srcMat = Array.isArray(node.material) ? node.material[0] : node.material;
        const hasMap = Boolean(srcMat && srcMat.map);
        if (hasMap) {
          srcMat.map.encoding = THREE.sRGBEncoding;
          srcMat.map.anisotropy = maxAniso;
        }
        const colHex = (srcMat && srcMat.color && !hasMap) ? srcMat.color.getHex() : 0xffffff;
        node.material = charToonMat(colHex, hasMap ? { map: srcMat.map } : {});
        if (!node.userData.hasOutline) {
          node.userData.hasOutline = true;
          const out = new THREE.Mesh(node.geometry, outlineMat);
          out.scale.set(1.04, 1.04, 1.04);
          out.userData = { isOutline: true };
          node.add(out);
        }
      });
      glbCache[key] = container;
      loaded++;
    } catch (e) {
      // Ignore corrupt external GLB cleanly and fall back to procedural setpieces
    }
  }
  return loaded;
};

function buildStoryObject(objName, globalSec, localSec, beatMeta) {
  const canonKey = String(objName || '').toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '');
  if (canonKey && glbCache[canonKey]) {
    const inst = glbCache[canonKey].clone();
    inst.userData = {
      isGlbClone: true,
      sockets: (glbCache[canonKey].userData && glbCache[canonKey].userData.sockets) ? glbCache[canonKey].userData.sockets : null,
    };
    return inst;
  }
  const g = new THREE.Group();
  const o = (objName || '').toLowerCase();
  const bm = beatMeta || {};
  const bLabel = String(bm.propText || '').trim();

  if (o.includes('plant') || o.includes('leaf') || o.includes('leaves') || o.includes('tentacle') || o.includes('vine')) {
    const isCreepy = o.includes('moving') || o.includes('tentacle');
    const pot = makeMesh(new THREE.CylinderGeometry(0.45, 0.30, 0.65, 14), toonMat(0xc2410c), 1.05);
    pot.position.y = 0.32; g.add(pot);
    const rim = makeMesh(new THREE.CylinderGeometry(0.48, 0.48, 0.14, 14), toonMat(0xea580c), 1.05);
    rim.position.y = 0.65; g.add(rim);
    const stem = makeMesh(new THREE.CylinderGeometry(0.05, 0.07, 1.05, 8), toonMat(isCreepy ? 0x065f46 : 0x15803d), 1.06);
    stem.position.y = 1.05; g.add(stem);
    for (let i = 0; i < 6; i++) {
      const ang = i * (Math.PI / 3);
      const leaf = makeMesh(new THREE.SphereGeometry(0.28, 10, 8), toonMat(isCreepy ? 0x10b981 : (i % 2 === 0 ? 0x22c55e : 0x16a34a)), 1.06);
      leaf.scale.set(1.5, 0.32, 0.75);
      leaf.position.set(Math.cos(ang) * 0.38, 1.25 + (i % 2) * 0.25, Math.sin(ang) * 0.38);
      leaf.rotation.y = -ang;
      leaf.rotation.z = 0.35 + Math.sin(globalSec * (isCreepy ? 7.0 : 3.0) + i) * (isCreepy ? 0.28 : 0.08);
      g.add(leaf);
    }
  } else if (o.includes('watering') || o.includes('acid') || o.includes('chem') || o.includes('liquid') || o.includes('bottle')) {
    const isGlow = o.includes('acid') || o.includes('chem') || o.includes('liquid');
    const bodyCol = isGlow ? 0x10b981 : 0x64748b;
    const dropCol = isGlow ? 0x4ade80 : 0x7dd3fc;
    const can = new THREE.Group();
    const tank = makeMesh(new THREE.CylinderGeometry(0.26, 0.30, 0.62, 14), toonMat(bodyCol), 1.06);
    can.add(tank);
    const spout = makeMesh(new THREE.CylinderGeometry(0.04, 0.10, 0.56, 10), toonMat(bodyCol), 1.06);
    spout.rotation.z = -1.05; spout.position.set(0.40, 0.16, 0);
    can.add(spout);
    can.position.set(-0.32, 1.85 + Math.sin(globalSec * 2.5) * 0.08, 0.1);
    can.rotation.z = -0.55 - Math.sin(globalSec * 2.0) * 0.12;
    g.add(can);
    for (let d = 0; d < 6; d++) {
      const dropY = 1.75 - ((globalSec * 2.6 + d * 0.30) % 1.55);
      const drop = new THREE.Mesh(
        new THREE.SphereGeometry(0.075, 8, 8),
        toonMat(dropCol, { emissive: dropCol, emissiveIntensity: 0.8 })
      );
      drop.position.set(0.28 + (d % 2) * 0.06, Math.max(0.25, dropY), 0.1);
      g.add(drop);
    }
  } else if (o === 'glass_pod' || o === 'teleport_pod' || o === 'capsule_pod') {
    const baseRing = makeMesh(new THREE.CylinderGeometry(0.75, 0.85, 0.24, 20), toonMat(0x334155), 1.04, true, true);
    baseRing.position.y = 0.12; g.add(baseRing);
    const topCap = makeMesh(new THREE.CylinderGeometry(0.82, 0.72, 0.28, 20), toonMat(0x334155), 1.04);
    topCap.position.y = 2.48; g.add(topCap);
    const glowRing = new THREE.Mesh(
      new THREE.TorusGeometry(0.70, 0.045, 8, 24),
      toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 1.2 })
    );
    glowRing.rotation.x = Math.PI / 2; glowRing.position.y = 0.26; g.add(glowRing);
    const glass = new THREE.Mesh(
      new THREE.CylinderGeometry(0.68, 0.68, 2.15, 20, 1, true),
      new THREE.MeshBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.28, side: THREE.DoubleSide, depthWrite: false })
    );
    glass.position.y = 1.32; g.add(glass);
  } else if (o === 'led_counter' || o === 'scoreboard') {
    const body = makeMesh(new THREE.BoxGeometry(2.3, 0.95, 0.24), toonMat(0x0f172a), 1.04);
    body.position.y = 1.65; g.add(body);
    const c = document.createElement('canvas'); c.width = 512; c.height = 192;
    const x = c.getContext('2d');
    x.fillStyle = '#090d16'; x.fillRect(0, 0, 512, 192);
    x.fillStyle = '#94a3b8'; x.font = 'bold 26px sans-serif'; x.textAlign = 'center';
    x.fillText((beatMeta && beatMeta.propText ? beatMeta.propText : 'LIVE COUNTER').slice(0, 22), 256, 48);
    x.fillStyle = '#ef4444'; x.font = '900 68px monospace';
    const num = Math.floor(1204500 + (globalSec || 0) * 180).toLocaleString('en-US');
    x.fillText(num, 256, 138);
    const tex = new THREE.CanvasTexture(c); tex.encoding = THREE.sRGBEncoding;
    const face = new THREE.Mesh(new THREE.PlaneGeometry(2.1, 0.78), new THREE.MeshBasicMaterial({ map: tex }));
    face.position.set(0, 1.65, 0.13); g.add(face);
  } else if (o === 'rating_card' || o === 'ui_card') {
    const c = document.createElement('canvas'); c.width = 512; c.height = 280;
    const x = c.getContext('2d');
    x.fillStyle = '#0f172a'; x.beginPath(); x.roundRect(12, 12, 488, 256, 28); x.fill();
    x.strokeStyle = '#38bdf8'; x.lineWidth = 6; x.stroke();
    x.fillStyle = '#f8fafc'; x.font = 'bold 34px sans-serif'; x.textAlign = 'center';
    x.fillText((beatMeta && beatMeta.propText ? beatMeta.propText : 'HOW WAS IT?').slice(0, 20), 256, 95);
    for (let si = 0; si < 5; si++) {
      x.fillStyle = si < 3 ? '#facc15' : '#475569';
      x.font = 'bold 64px sans-serif';
      x.fillText('★', 96 + si * 80, 196);
    }
    const tex = new THREE.CanvasTexture(c); tex.encoding = THREE.sRGBEncoding;
    const card = new THREE.Mesh(new THREE.PlaneGeometry(1.9, 1.05), new THREE.MeshBasicMaterial({ map: tex, transparent: true }));
    card.position.set(0, 1.85 + Math.sin((globalSec || 0) * 2.4) * 0.06, 0); g.add(card);
  } else if (o === 'balcony_railing') {
    const ledge = makeMesh(new THREE.BoxGeometry(4.4, 0.25, 1.2), toonMat(0x475569), 1.03);
    ledge.position.set(0, 0.12, 0.5); g.add(ledge);
    const topBar = makeMesh(new THREE.BoxGeometry(4.4, 0.12, 0.18), toonMat(0x1e293b), 1.04);
    topBar.position.set(0, 1.25, 0.9); g.add(topBar);
    for (let rx = -1.9; rx <= 1.9; rx += 0.63) {
      const post = makeMesh(new THREE.CylinderGeometry(0.045, 0.045, 1.2, 8), toonMat(0x1e293b), 1.04);
      post.position.set(rx, 0.65, 0.9); g.add(post);
    }
  } else if (o === 'drip_pipe' || o === 'ceiling_pipe') {
    const pipe = makeMesh(new THREE.CylinderGeometry(0.14, 0.14, 4.6, 12), toonMat(0x475569), 1.04);
    pipe.rotation.z = Math.PI / 2; pipe.position.set(0, 3.65, 0); g.add(pipe);
    const elbow = makeMesh(new THREE.CylinderGeometry(0.17, 0.14, 0.55, 12), toonMat(0x1e293b), 1.05);
    elbow.position.set(0, 3.40, 0); g.add(elbow);
    for (let d = 0; d < 4; d++) {
      const fall = 3.15 - ((globalSec * 2.8 + d * 0.75) % 2.35);
      const drop = new THREE.Mesh(
        new THREE.SphereGeometry(0.095, 10, 8),
        toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.85 })
      );
      drop.scale.set(0.8, 1.4, 0.8);
      drop.position.set(0, fall, 0);
      g.add(drop);
    }
  } else if (o === 'bed_frame') {
    const base = makeMesh(new THREE.BoxGeometry(2.6, 0.45, 1.8), toonMat(0x78350f), 1.03, true, true);
    base.position.y = 0.28; g.add(base);
    const head = makeMesh(new THREE.BoxGeometry(0.22, 1.35, 1.85), toonMat(0x451a03), 1.04);
    head.position.set(-1.25, 0.68, 0); g.add(head);
    const mattress = makeMesh(new THREE.BoxGeometry(2.45, 0.34, 1.7), toonMat(0xf8fafc), 1.03);
    mattress.position.set(0.05, 0.62, 0); g.add(mattress);
    const blanket = makeMesh(new THREE.BoxGeometry(1.65, 0.38, 1.74), toonMat(0x2563eb), 1.03);
    blanket.position.set(0.45, 0.64, 0); g.add(blanket);
    const pillow = makeMesh(new THREE.BoxGeometry(0.55, 0.22, 1.15), toonMat(0xfef3c7), 1.04);
    pillow.position.set(-0.82, 0.86, 0); g.add(pillow);
  } else if (o === 'money_tree') {
    const trunk = makeMesh(new THREE.CylinderGeometry(0.24, 0.42, 2.4, 10), toonMat(0x78350f), 1.04);
    trunk.position.y = 1.2; g.add(trunk);
    const puffs = [[0, 2.8, 0, 1.35], [-0.95, 2.4, 0.35, 0.95], [0.95, 2.45, 0.25, 1.0], [0, 3.4, 0.2, 0.95]];
    puffs.forEach(([cx, cy, cz, cr]) => {
      const bush = makeMesh(new THREE.DodecahedronGeometry(cr), toonMat(0x16a34a), 1.04);
      bush.position.set(cx, cy, cz); g.add(bush);
    });
    // Fluttering crisp green & gold bills hanging & drifting down
    for (let bi = 0; bi < 10; bi++) {
      const bill = makeMesh(new THREE.BoxGeometry(0.42, 0.22, 0.04), toonMat(bi % 3 === 0 ? 0xfacc15 : 0x4ade80), 1.05);
      const cycle = ((globalSec * 0.7 + bi * 0.23) % 1.0);
      bill.position.set(Math.sin(bi * 2.1 + globalSec * 2) * 1.1, 3.0 - cycle * 2.5, 0.85 + Math.cos(bi) * 0.3);
      bill.rotation.set(globalSec * 1.6 + bi, globalSec * 2.2, Math.sin(globalSec * 3 + bi) * 0.6);
      g.add(bill);
    }
  } else if (o === 'coding_desk' || o === 'dual_monitors') {
    const desk = makeMesh(new THREE.BoxGeometry(3.4, 1.05, 1.4), toonMat(0x1e293b), 1.03, true, true);
    desk.position.y = 0.52; g.add(desk);
    [-0.78, 0.78].forEach((mx, mi) => {
      const scr = makeMesh(
        new THREE.BoxGeometry(1.32, 0.86, 0.08),
        toonMat(0x0f172a, { emissive: mi === 0 ? 0x0284c7 : 0x7c3aed, emissiveIntensity: 0.45 }),
        1.05
      );
      scr.position.set(mx, 1.65, -0.15); scr.rotation.y = mi === 0 ? 0.22 : -0.22;
      g.add(scr);
    });
    const orb = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.28, 1),
      toonMat(0x22d3ee, { emissive: 0x06b6d4, emissiveIntensity: 0.8 })
    );
    orb.position.set(0, 1.55 + Math.sin(globalSec * 3.2) * 0.1, 0.15);
    orb.rotation.y = globalSec * 1.8;
    g.add(orb);
  } else if (o === 'skyscraper_floors') {
    const tower = makeMesh(new THREE.BoxGeometry(2.6, 5.2, 2.2), toonMat(0x38bdf8), 1.03);
    tower.position.y = 2.6; g.add(tower);
    for (let fl = 0; fl < 5; fl++) {
      const band = makeMesh(new THREE.BoxGeometry(2.7, 0.14, 2.3), toonMat(fl === 4 ? 0xfacc15 : 0x0f172a), 1.02);
      band.position.y = 0.8 + fl * 1.0; g.add(band);
    }
    const elev = makeMesh(new THREE.BoxGeometry(0.65, 0.72, 0.35), toonMat(0xfde047), 1.06);
    elev.position.set(0, 0.6 + ((globalSec * 1.4) % 4.0), 1.15);
    g.add(elev);
  } else if ((o.includes('camera') || o.includes('tripod') || o.includes('lens')) && !o.includes('doorbell') && !o.includes('ring_cam')) {
    for (let li = -1; li <= 1; li++) {
      const leg = makeMesh(new THREE.CylinderGeometry(0.04, 0.04, 1.5, 8), toonMat(0x1e293b), 1.05);
      leg.position.set(li * 0.34, 0.72, Math.abs(li) * 0.25);
      leg.rotation.z = -li * 0.28; leg.rotation.x = 0.2;
      g.add(leg);
    }
    const camBody = makeMesh(new THREE.BoxGeometry(0.70, 0.45, 0.50), toonMat(0x0f172a), 1.05);
    camBody.position.set(0, 1.55, 0.1); g.add(camBody);
    const lens = makeMesh(new THREE.CylinderGeometry(0.18, 0.22, 0.85, 14), toonMat(0x334155), 1.06);
    lens.rotation.x = Math.PI / 2; lens.position.set(0, 1.55, 0.65); g.add(lens);
  } else if (o.includes('glass') || o.includes('window')) {
    const frame = makeMesh(new THREE.BoxGeometry(2.6, 2.4, 0.14), toonMat(0x1e293b), 1.04);
    frame.position.set(0, 1.8, -0.4); g.add(frame);
    const pane = makeMesh(new THREE.BoxGeometry(2.3, 2.1, 0.16), toonMat(0x38bdf8, { emissive: 0x0284c7, emissiveIntensity: 0.35 }), 1.02);
    pane.position.set(0, 1.8, -0.4); g.add(pane);
  } else if (o === 'vault_safe' || o === 'treasure_chest' || o.includes('safe') || o.includes('vault')) {
    const safe = makeMesh(new THREE.BoxGeometry(2.1, 2.2, 1.6), toonMat(o.includes('vault') || o.includes('safe') ? 0x64748b : 0x92400e), 1.04);
    safe.position.y = 1.1; g.add(safe);
    const dial = makeMesh(new THREE.TorusGeometry(0.45, 0.08, 8, 16), toonMat(0xfacc15), 1.07);
    dial.position.set(0, 1.25, 0.84); dial.rotation.z = globalSec * 1.6;
    g.add(dial);
  } else if (o.includes('train') || o.includes('track') || o.includes('wreck') || o.includes('rail')) {
    const rail = makeMesh(new THREE.BoxGeometry(4.8, 0.18, 1.3), toonMat(0x334155), 1.03);
    rail.position.y = 0.09; g.add(rail);
    const loco = makeMesh(new THREE.BoxGeometry(2.6, 1.45, 1.15), toonMat(0x475569), 1.04);
    loco.position.set(0, 0.9, 0); if (o.includes('wreck')) loco.rotation.z = -0.25; g.add(loco);
    const nose = makeMesh(new THREE.CylinderGeometry(0.55, 0.72, 1.0, 8), toonMat(0xf59e0b), 1.05);
    nose.rotation.z = Math.PI / 2; nose.position.set(1.55, 0.9, 0); g.add(nose);
  } else if (o.includes('candy') || o.includes('mint') || o.includes('sweet') || o.includes('sugar') || o.includes('lollipop') || o.includes('jar')) {
    const stand = makeMesh(new THREE.CylinderGeometry(0.62, 0.72, 0.88, 16), toonMat(0x78350f), 1.03, true, true);
    stand.position.y = 0.44; g.add(stand);
    const topTray = makeMesh(new THREE.CylinderGeometry(0.76, 0.76, 0.09, 18), toonMat(0xfef3c7), 1.04);
    topTray.position.y = 0.91; g.add(topTray);
    const jarBody = makeMesh(
      new THREE.CylinderGeometry(0.46, 0.44, 0.95, 18),
      toonMat(0xbae6fd, { transparent: true, opacity: 0.48 }),
      1.04
    );
    jarBody.position.y = 1.44; g.add(jarBody);
    const jarRim = makeMesh(new THREE.CylinderGeometry(0.49, 0.49, 0.08, 18), toonMat(0xfacc15), 1.04);
    jarRim.position.y = 1.92; g.add(jarRim);
    const lid = makeMesh(new THREE.CylinderGeometry(0.38, 0.44, 0.16, 18), toonMat(0xdc2626), 1.05);
    lid.position.y = 2.02; g.add(lid);
    const candyCols = [0xf43f5e, 0x22d3ee, 0xfacc15, 0x4ade80, 0xa855f7, 0xf97316];
    for (let ci = 0; ci < 9; ci++) {
      const ang = ci * 1.15;
      const rr = (ci % 3) * 0.11;
      const cBall = makeMesh(new THREE.SphereGeometry(0.115, 10, 10), toonMat(candyCols[ci % candyCols.length]), 1.05);
      cBall.position.set(Math.cos(ang) * rr, 1.08 + Math.floor(ci / 3) * 0.22, Math.sin(ang) * rr);
      g.add(cBall);
    }
    const giantCandy = makeMesh(new THREE.SphereGeometry(0.20, 14, 12), toonMat(0xf43f5e), 1.06);
    giantCandy.scale.set(1.25, 0.9, 0.9); giantCandy.position.set(0.48, 1.08, 0.36); g.add(giantCandy);
    [-0.24, 0.24].forEach((tx) => {
      const wr = makeMesh(new THREE.ConeGeometry(0.12, 0.16, 8), toonMat(0x22d3ee), 1.05);
      wr.rotation.z = tx < 0 ? -Math.PI / 2 : Math.PI / 2;
      wr.position.set(0.48 + tx, 1.08, 0.36); g.add(wr);
    });
  } else if (o.includes('lie_detector') || o.includes('polygraph')) {
    const ped = makeMesh(new THREE.BoxGeometry(1.55, 0.92, 0.95), toonMat(0x334155), 1.03, true, true);
    ped.position.y = 0.46; g.add(ped);
    const consoleBox = makeMesh(new THREE.BoxGeometry(1.15, 0.56, 0.72), toonMat(0x1e293b), 1.04);
    consoleBox.position.set(0, 1.20, -0.05); g.add(consoleBox);
    const paper = makeMesh(new THREE.BoxGeometry(0.54, 0.04, 0.62), toonMat(0xf8fafc), 1.02);
    paper.position.set(-0.20, 1.50, 0.02); g.add(paper);
    const needle = makeMesh(new THREE.BoxGeometry(0.05, 0.04, 0.42), toonMat(0xef4444), 1.03);
    needle.position.set(-0.20, 1.53, -0.04);
    needle.rotation.y = Math.sin(globalSec * 9.0) * 0.48; g.add(needle);
    const alertOn = Math.sin(globalSec * 4.2) > 0;
    const redLed = new THREE.Mesh(
      new THREE.SphereGeometry(0.11, 12, 10),
      toonMat(0xef4444, { emissive: 0xef4444, emissiveIntensity: alertOn ? 1.0 : 0.25 })
    );
    redLed.position.set(0.32, 1.55, 0.15); g.add(redLed);
    const grnLed = new THREE.Mesh(
      new THREE.SphereGeometry(0.11, 12, 10),
      toonMat(0x22c55e, { emissive: 0x22c55e, emissiveIntensity: !alertOn ? 1.0 : 0.25 })
    );
    grnLed.position.set(0.32, 1.55, -0.15); g.add(grnLed);
  } else if (o.includes('coffee_machine') || o.includes('espresso') || o.includes('coffee')) {
    const counter = makeMesh(new THREE.BoxGeometry(1.5, 0.90, 0.95), toonMat(0x475569), 1.03, true, true);
    counter.position.y = 0.45; g.add(counter);
    const body = makeMesh(new THREE.BoxGeometry(0.85, 1.05, 0.65), toonMat(0x1e293b), 1.04);
    body.position.set(0, 1.42, -0.08); g.add(body);
    const head = makeMesh(new THREE.BoxGeometry(0.88, 0.28, 0.80), toonMat(0x94a3b8), 1.04);
    head.position.set(0, 1.92, 0.02); g.add(head);
    const glowBtn = new THREE.Mesh(new THREE.SphereGeometry(0.07, 10, 8), toonMat(0x22d3ee, { emissive: 0x0ea5e9, emissiveIntensity: 0.9 }));
    glowBtn.position.set(0.24, 1.92, 0.43); g.add(glowBtn);
    const mug = makeMesh(new THREE.CylinderGeometry(0.16, 0.13, 0.28, 12), toonMat(0xf8fafc), 1.05);
    mug.position.set(0, 1.05, 0.24); g.add(mug);
    const steam = makeMesh(new THREE.SphereGeometry(0.10, 8, 8), toonMat(0xe2e8f0, { transparent: true, opacity: 0.55 }), 1.02);
    steam.position.set(0, 1.28 + ((globalSec * 0.6) % 0.45), 0.24); g.add(steam);
  } else if (o.includes('fridge') || o.includes('refrigerator') || o.includes('freezer')) {
    const body = makeMesh(new THREE.BoxGeometry(1.45, 2.75, 1.15), toonMat(0xe0f2fe), 1.04, true, true);
    body.position.y = 1.38; g.add(body);
    const seam = makeMesh(new THREE.BoxGeometry(1.48, 0.05, 1.18), toonMat(0x0f172a), 1.02);
    seam.position.y = 1.88; g.add(seam);
    const hTop = makeMesh(new THREE.BoxGeometry(0.08, 0.45, 0.10), toonMat(0x94a3b8), 1.05);
    hTop.position.set(0.48, 2.25, 0.62); g.add(hTop);
    const hBot = makeMesh(new THREE.BoxGeometry(0.08, 0.72, 0.10), toonMat(0x94a3b8), 1.05);
    hBot.position.set(0.48, 1.25, 0.62); g.add(hBot);
    [[ -0.32, 2.35, 0xef4444 ], [ -0.10, 2.18, 0xfacc15 ], [ -0.28, 1.50, 0x22c55e ]].forEach(([mx, my, mc]) => {
      const mag = makeMesh(new THREE.CylinderGeometry(0.07, 0.07, 0.04, 10), toonMat(mc), 1.04);
      mag.rotation.x = Math.PI / 2; mag.position.set(mx, my, 0.59); g.add(mag);
    });
  } else if (o.includes('pizza') || o.includes('burger')) {
    const ped = makeMesh(new THREE.CylinderGeometry(0.55, 0.65, 0.85, 12), toonMat(0x475569), 1.03);
    ped.position.y = 0.42; g.add(ped);
    const board = makeMesh(new THREE.CylinderGeometry(0.68, 0.68, 0.07, 18), toonMat(0x92400e), 1.04);
    board.position.y = 0.88; g.add(board);
    const pie = makeMesh(new THREE.CylinderGeometry(0.54, 0.54, 0.08, 18), toonMat(0xfacc15), 1.05);
    pie.position.y = 0.95; g.add(pie);
    [[0.18, 0.16], [-0.20, 0.12], [0.02, -0.22], [0.22, -0.14]].forEach(([px, pz]) => {
      const pep = makeMesh(new THREE.CylinderGeometry(0.09, 0.09, 0.10, 10), toonMat(0xdc2626), 1.04);
      pep.position.set(px, 0.96, pz); g.add(pep);
    });
  } else if (o.includes('engine') || o.includes('core') || o.includes('gear') || o.includes('machine')) {
    const base = makeMesh(new THREE.CylinderGeometry(0.95, 1.1, 0.45, 16), toonMat(0x334155), 1.04);
    base.position.y = 0.22; g.add(base);
    const ring = makeMesh(new THREE.TorusGeometry(0.75, 0.14, 10, 20), toonMat(0xf59e0b), 1.06);
    ring.position.y = 1.45; ring.rotation.y = globalSec * 1.8; g.add(ring);
    const orb = new THREE.Mesh(new THREE.SphereGeometry(0.45, 16, 14), toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.9 }));
    orb.position.y = 1.45; g.add(orb);
  } else if (o.includes('bar') || o.includes('cage') || o.includes('prison')) {
    for (let bx = -1.2; bx <= 1.2; bx += 0.6) {
      const bar = makeMesh(new THREE.CylinderGeometry(0.06, 0.06, 2.8, 8), toonMat(0x1e293b), 1.04);
      bar.position.set(bx, 1.4, 0); g.add(bar);
    }
  } else if ((o.includes('laptop') || o.includes('computer') || o.includes('screen') || o.includes('monitor')) && !o.includes('tv') && !o.includes('television') && !o.includes('projector')) {
    const desk = makeMesh(new THREE.BoxGeometry(1.7, 0.92, 0.9), toonMat(0x475569), 1.03, true, true);
    desk.position.y = 0.46; g.add(desk);
    const base = makeMesh(new THREE.BoxGeometry(0.95, 0.06, 0.65), toonMat(0x1e293b), 1.04);
    base.position.set(0, 0.96, 0.08); g.add(base);
    const lid = makeMesh(new THREE.BoxGeometry(0.95, 0.64, 0.05), toonMat(0x0f172a), 1.04);
    lid.position.set(0, 1.28, -0.22); lid.rotation.x = 0.16; g.add(lid);
    const scr = new THREE.Mesh(new THREE.BoxGeometry(0.84, 0.54, 0.06), toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.72 }));
    scr.position.set(0, 1.28, -0.21); scr.rotation.x = 0.16; g.add(scr);
  } else if (o.includes('street_lamp') || o.includes('streetlight')) {
    const pole = makeMesh(new THREE.CylinderGeometry(0.07, 0.11, 3.6, 10), toonMat(0x1e293b), 1.04);
    pole.position.y = 1.8; g.add(pole);
    const arm = makeMesh(new THREE.BoxGeometry(0.75, 0.08, 0.08), toonMat(0x1e293b), 1.04);
    arm.position.set(0.35, 3.55, 0); g.add(arm);
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.24, 12, 10), toonMat(0xfef08a, { emissive: 0xfacc15, emissiveIntensity: 0.9 }));
    bulb.position.set(0.68, 3.38, 0); g.add(bulb);
  } else if (o.includes('lamp') || o.includes('light')) {
    const base = makeMesh(new THREE.CylinderGeometry(0.18, 0.24, 0.12, 12), toonMat(0x1e293b), 1.04);
    base.position.y = 0.06; g.add(base);
    const stem = makeMesh(new THREE.CylinderGeometry(0.05, 0.05, 1.25, 10), toonMat(0xf59e0b), 1.04);
    stem.position.y = 0.72; g.add(stem);
    const shade = makeMesh(new THREE.ConeGeometry(0.38, 0.36, 14), toonMat(0xfef08a, { emissive: 0xfacc15, emissiveIntensity: 0.65 }), 1.05);
    shade.position.y = 1.42; g.add(shade);
  } else if (o.includes('bench') || o.includes('chair') || o.includes('seat')) {
    const seatW = o.includes('bench') ? 2.2 : 0.9;
    const seat = makeMesh(new THREE.BoxGeometry(seatW, 0.14, 0.75), toonMat(0x92400e), 1.04);
    seat.position.y = 0.62; g.add(seat);
    const back = makeMesh(new THREE.BoxGeometry(seatW, 0.72, 0.12), toonMat(0x78350f), 1.04);
    back.position.set(0, 1.02, -0.32); g.add(back);
    [-seatW * 0.42, seatW * 0.42].forEach((lx) => {
      const leg = makeMesh(new THREE.CylinderGeometry(0.06, 0.06, 0.62, 8), toonMat(0x1e293b), 1.05);
      leg.position.set(lx, 0.31, 0); g.add(leg);
    });
  } else if (o.includes('mirror')) {
    const frame = makeMesh(new THREE.BoxGeometry(1.5, 2.5, 0.14), toonMat(0xf59e0b), 1.04);
    frame.position.y = 1.35; g.add(frame);
    const surf = makeMesh(new THREE.BoxGeometry(1.22, 2.2, 0.16), toonMat(0xbae6fd, { emissive: 0x38bdf8, emissiveIntensity: 0.45 }), 1.02);
    surf.position.y = 1.35; g.add(surf);
  } else if ((o.includes('door') || o.includes('gate') || o.includes('portal')) && !o.includes('doorbell')) {
    const frame = makeMesh(new THREE.BoxGeometry(1.85, 2.9, 0.22), toonMat(0x475569), 1.03);
    frame.position.y = 1.45; g.add(frame);
    const panel = makeMesh(new THREE.BoxGeometry(1.45, 2.6, 0.24), toonMat(0x78350f), 1.04);
    panel.position.y = 1.35; g.add(panel);
    const knob = makeMesh(new THREE.SphereGeometry(0.11, 10, 8), toonMat(0xfacc15), 1.08);
    knob.position.set(0.52, 1.35, 0.18); g.add(knob);
  } else if (o.includes('desk') || o.includes('table')) {
    const top = makeMesh(new THREE.BoxGeometry(2.1, 0.14, 1.05), toonMat(0x92400e), 1.03);
    top.position.y = 0.95; g.add(top);
    [-0.9, 0.9].forEach((lx) => {
      const leg = makeMesh(new THREE.BoxGeometry(0.14, 0.95, 0.85), toonMat(0x451a03), 1.03);
      leg.position.set(lx, 0.47, 0); g.add(leg);
    });
  } else if (o.includes('box') || o.includes('crate') || o.includes('package')) {
    const c1 = makeMesh(new THREE.BoxGeometry(1.05, 0.95, 1.05), toonMat(0xb45309), 1.04);
    c1.position.y = 0.48; g.add(c1);
    const c2 = makeMesh(new THREE.BoxGeometry(0.75, 0.65, 0.75), toonMat(0x78350f), 1.04);
    c2.position.set(0.25, 1.28, -0.1); c2.rotation.y = 0.3; g.add(c2);
  } else if (o.includes('plate') || o.includes('food') || o.includes('protein')) {
    const ped = makeMesh(new THREE.CylinderGeometry(0.5, 0.6, 0.85, 12), toonMat(0x475569), 1.03);
    ped.position.y = 0.42; g.add(ped);
    const pl = makeMesh(new THREE.CylinderGeometry(0.55, 0.42, 0.08, 16), toonMat(0xf8fafc), 1.05);
    pl.position.y = 0.89; g.add(pl);
    const slab = makeMesh(new THREE.BoxGeometry(0.45, 0.22, 0.30), toonMat(0x44403c), 1.05);
    slab.position.y = 1.04; g.add(slab);
  } else if (o.includes('clock') || o.includes('timer')) {
    const stand = makeMesh(new THREE.BoxGeometry(0.95, 2.2, 0.45), toonMat(0x78350f), 1.04);
    stand.position.y = 1.1; g.add(stand);
    const dial = makeMesh(new THREE.CylinderGeometry(0.36, 0.36, 0.1, 16), toonMat(0xfef3c7), 1.05);
    dial.rotation.x = Math.PI / 2; dial.position.set(0, 1.65, 0.24); g.add(dial);
    const hand = makeMesh(new THREE.BoxGeometry(0.05, 0.26, 0.05), toonMat(0x141824), 1.02);
    hand.position.set(0, 1.65, 0.30); hand.rotation.z = -globalSec * 2.2; g.add(hand);
  } else if (o.includes('tv') || o.includes('television') || o.includes('monitor')) {
    const stand = makeMesh(new THREE.BoxGeometry(1.6, 0.85, 0.75), toonMat(0x1e293b), 1.03);
    stand.position.y = 0.42; g.add(stand);
    const frame = makeMesh(new THREE.BoxGeometry(2.3, 1.45, 0.14), toonMat(0x0f172a), 1.04);
    frame.position.y = 1.65; g.add(frame);
    const scr = makeMesh(new THREE.BoxGeometry(2.05, 1.2, 0.08), toonMat(0x38bdf8, { emissive: 0x0284c7, emissiveIntensity: 0.75 }), 1.02);
    scr.position.set(0, 1.65, 0.06); g.add(scr);
    const bar = makeMesh(new THREE.BoxGeometry(1.4, 0.16, 0.05), toonMat(0xfacc15, { emissive: 0xeab308, emissiveIntensity: 0.8 }), 0);
    bar.position.set(0, 1.35 + Math.sin(globalSec * 3.5) * 0.18, 0.11); g.add(bar);
  } else if (o.includes('doorbell') || o.includes('intercom') || o.includes('ring_cam')) {
    const post = makeMesh(new THREE.BoxGeometry(0.42, 2.2, 0.42), toonMat(0x475569), 1.03);
    post.position.y = 1.1; g.add(post);
    const plate = makeMesh(new THREE.BoxGeometry(0.58, 1.1, 0.14), toonMat(0x0f172a), 1.04);
    plate.position.set(0, 1.65, 0.24); g.add(plate);
    const ring = makeMesh(new THREE.TorusGeometry(0.18, 0.04, 8, 18), toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.95 }), 0);
    ring.position.set(0, 1.88, 0.32); ring.scale.setScalar(1.0 + Math.sin(globalSec * 6.0) * 0.08); g.add(ring);
    const btn = makeMesh(new THREE.CylinderGeometry(0.12, 0.12, 0.08, 14), toonMat(0xfef08a, { emissive: 0xf59e0b, emissiveIntensity: 0.7 }), 1.04);
    btn.rotation.x = Math.PI / 2; btn.position.set(0, 1.42, 0.33); g.add(btn);
  } else if (o.includes('ticket') || o.includes('lottery') || o.includes('voucher')) {
    const ped = makeMesh(new THREE.CylinderGeometry(0.42, 0.55, 0.85, 12), toonMat(0x334155), 1.03);
    ped.position.y = 0.42; g.add(ped);
    const tTex = makePropLabelTex('LUCKY TICKET', '#fef08a', '#991b1b');
    const card = makeMesh(new THREE.BoxGeometry(1.45, 0.85, 0.06), toonMat(0xffffff, { map: tTex }), 1.04);
    card.position.y = 1.38 + Math.sin(globalSec * 2.5) * 0.08;
    card.rotation.z = -0.14 + Math.sin(globalSec * 1.8) * 0.06;
    card.rotation.y = Math.sin(globalSec * 1.4) * 0.22;
    g.add(card);
  } else if (o.includes('projector') || o.includes('presentation') || o.includes('slide')) {
    const stand = makeMesh(new THREE.CylinderGeometry(0.06, 0.25, 1.25, 10), toonMat(0x334155), 1.03);
    stand.position.y = 0.62; g.add(stand);
    const body = makeMesh(new THREE.BoxGeometry(0.85, 0.38, 0.62), toonMat(0xe2e8f0), 1.04);
    body.position.y = 1.35; g.add(body);
    const lens = makeMesh(new THREE.CylinderGeometry(0.15, 0.15, 0.22, 14), toonMat(0x38bdf8, { emissive: 0x0ea5e9, emissiveIntensity: 0.9 }), 1.04);
    lens.rotation.x = Math.PI / 2; lens.position.set(0, 1.35, 0.36); g.add(lens);
    const beam = new THREE.Mesh(
      new THREE.ConeGeometry(0.95, 1.8, 16, 1, true),
      new THREE.MeshBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.28, side: THREE.DoubleSide })
    );
    beam.rotation.x = -Math.PI / 2; beam.position.set(0, 1.35, 1.25); g.add(beam);
  } else if (o.includes('delivery') || o.includes('backpack') || o.includes('parcel')) {
    const bTex = makePropLabelTex('EXPRESS', '#ea580c', '#ffffff');
    const bag = makeMesh(new THREE.BoxGeometry(1.15, 1.35, 0.85), toonMat(0xffffff, { map: bTex }), 1.04);
    bag.position.y = 0.72; g.add(bag);
    const lid = makeMesh(new THREE.BoxGeometry(1.22, 0.28, 0.92), toonMat(0xc2410c), 1.04);
    lid.position.y = 1.45; g.add(lid);
    [-0.32, 0.32].forEach((sx) => {
      const strap = makeMesh(new THREE.BoxGeometry(0.14, 0.95, 0.12), toonMat(0x0f172a), 1.02);
      strap.position.set(sx, 0.78, -0.46); g.add(strap);
    });
  } else if (o.includes('phone') || o.includes('smartphone') || o.includes('mobile')) {
    const ped = makeMesh(new THREE.CylinderGeometry(0.40, 0.52, 0.78, 12), toonMat(0x1e293b), 1.03);
    ped.position.y = 0.39; g.add(ped);
    const body = makeMesh(new THREE.BoxGeometry(0.88, 1.55, 0.12), toonMat(0x0f172a), 1.04);
    body.position.y = 1.62; g.add(body);
    const sTex = makePropLabelTex('LIVE ALERT', '#0284c7', '#ffffff');
    const scr = makeMesh(new THREE.BoxGeometry(0.76, 1.32, 0.06), toonMat(0xffffff, { map: sTex, emissive: 0x38bdf8, emissiveIntensity: 0.35 }), 1.02);
    scr.position.set(0, 1.62, 0.06); g.add(scr);
  } else if (o.includes('fountain') || o.includes('well')) {
    const basin = makeMesh(new THREE.CylinderGeometry(1.4, 1.6, 0.5, 18), toonMat(0x94a3b8), 1.03);
    basin.position.y = 0.25; g.add(basin);
    const water = makeMesh(new THREE.CylinderGeometry(1.2, 1.2, 0.12, 18), toonMat(0x38bdf8, { emissive: 0x0284c7, emissiveIntensity: 0.45 }), 0);
    water.position.y = 0.46; g.add(water);
    const spire = makeMesh(new THREE.CylinderGeometry(0.22, 0.32, 1.1, 10), toonMat(0x64748b), 1.03);
    spire.position.y = 0.78; g.add(spire);
  } else if (o.includes('stage') || o.includes('podium')) {
    const deck = makeMesh(new THREE.BoxGeometry(2.6, 0.42, 1.9), toonMat(0x78350f), 1.03);
    deck.position.y = 0.21; g.add(deck);
    const trim = makeMesh(new THREE.BoxGeometry(2.64, 0.16, 1.94), toonMat(0x991b1b), 1.02);
    trim.position.y = 0.36; g.add(trim);
  } else if (o.includes('emu') || o.includes('bird') || o.includes('ostrich') || o.includes('flock')) {
    // Flock of animated 3D cartoon emus / giant running birds with bobbing necks & beaks
    [[-0.88, 0.0, -0.35, 0.92, 0.28], [0.08, 0.0, 0.28, 1.08, -0.18], [0.98, 0.0, -0.42, 0.88, -0.32]].forEach(([ex, ey, ez, sc, ry], ei) => {
      const bird = new THREE.Group();
      const ph = globalSec * 7.5 + ei * 1.9;
      const bob = Math.abs(Math.sin(ph)) * 0.10;
      [-0.14, 0.14].forEach((lx, li) => {
        const leg = makeMesh(new THREE.CylinderGeometry(0.032, 0.028, 0.72, 8), toonMat(0xf59e0b), 1.03);
        leg.position.set(lx, 0.36, 0);
        leg.rotation.x = Math.sin(ph + li * Math.PI) * 0.42;
        bird.add(leg);
      });
      const torso = makeMesh(new THREE.SphereGeometry(0.42, 14, 12), toonMat(0x57534e), 1.04);
      torso.scale.set(0.88, 0.84, 1.25);
      torso.position.set(0, 0.92 + bob, 0);
      bird.add(torso);
      const tail = makeMesh(new THREE.ConeGeometry(0.28, 0.48, 8), toonMat(0x44403c), 1.03);
      tail.rotation.x = -1.1; tail.position.set(0, 0.96 + bob, -0.46);
      bird.add(tail);
      const neck = makeMesh(new THREE.CylinderGeometry(0.08, 0.12, 0.78, 10), toonMat(0x78716c), 1.03);
      neck.position.set(0, 1.48 + bob, 0.24);
      neck.rotation.x = 0.22 + Math.sin(ph) * 0.12;
      bird.add(neck);
      const head = makeMesh(new THREE.SphereGeometry(0.18, 12, 10), toonMat(0x3b82f6), 1.04);
      head.position.set(0, 1.88 + bob, 0.34);
      bird.add(head);
      const beak = makeMesh(new THREE.ConeGeometry(0.075, 0.26, 8), toonMat(0xf59e0b), 1.04);
      beak.rotation.x = Math.PI / 2; beak.position.set(0, 1.86 + bob, 0.56);
      bird.add(beak);
      [-0.08, 0.08].forEach((exEye) => {
        const eye = makeMesh(new THREE.SphereGeometry(0.045, 8, 8), toonMat(0xfef08a), 0);
        eye.position.set(exEye, 1.92 + bob, 0.47);
        bird.add(eye);
      });
      bird.position.set(ex, ey, ez); bird.rotation.y = ry; bird.scale.setScalar(sc);
      g.add(bird);
    });
  } else if (o.includes('wheat') || o.includes('crop') || o.includes('farm') || o.includes('field')) {
    // Rustic farm fence + swaying golden wheat stalks
    const rail = makeMesh(new THREE.BoxGeometry(2.6, 0.12, 0.10), toonMat(0x78350f), 1.03);
    rail.position.set(0, 0.85, -0.35); g.add(rail);
    [-1.1, 0, 1.1].forEach((px) => {
      const post = makeMesh(new THREE.CylinderGeometry(0.07, 0.09, 1.25, 8), toonMat(0x5c3a21), 1.03);
      post.position.set(px, 0.62, -0.35); g.add(post);
    });
    for (let wi = 0; wi < 9; wi++) {
      const wx = -1.0 + (wi % 5) * 0.48 + (wi > 4 ? 0.22 : 0);
      const wz = wi > 4 ? 0.35 : -0.05;
      const sway = Math.sin(globalSec * 2.8 + wi) * 0.10;
      const stalk = makeMesh(new THREE.CylinderGeometry(0.025, 0.035, 0.95, 6), toonMat(0xca8a04), 1.02);
      stalk.position.set(wx, 0.48, wz); stalk.rotation.z = sway; g.add(stalk);
      const head = makeMesh(new THREE.ConeGeometry(0.085, 0.34, 6), toonMat(0xfacc15), 1.04);
      head.position.set(wx + sway * 0.4, 1.04, wz); head.rotation.z = sway; g.add(head);
    }
  } else if (o.includes('truck') || o.includes('army') || o.includes('military') || o.includes('tank') || o.includes('jeep')) {
    // Olive-drab army truck / military convoy vehicle
    const chassis = makeMesh(new THREE.BoxGeometry(2.4, 0.65, 1.35), toonMat(0x3f6212), 1.04, true, true);
    chassis.position.set(0, 0.62, 0); g.add(chassis);
    const cab = makeMesh(new THREE.BoxGeometry(1.05, 0.72, 1.25), toonMat(0x4d7c0f), 1.04);
    cab.position.set(0.65, 1.22, 0); g.add(cab);
    const wind = makeMesh(new THREE.BoxGeometry(0.08, 0.45, 1.05), toonMat(0xbae6fd, { emissive: 0x38bdf8, emissiveIntensity: 0.35 }), 1.02);
    wind.position.set(1.18, 1.26, 0); g.add(wind);
    [[-0.75, 0.68], [0.75, 0.68], [-0.75, -0.68], [0.75, -0.68]].forEach(([wx, wz]) => {
      const wh = makeMesh(new THREE.CylinderGeometry(0.32, 0.32, 0.24, 14), toonMat(0x18181b), 1.04);
      wh.rotation.x = Math.PI / 2; wh.position.set(wx, 0.32, wz); g.add(wh);
    });
  } else if (o.includes('document') || o.includes('contract') || o.includes('letter') || o.includes('record') || o.includes('clipboard') || o.includes('newspaper') || o.includes('blueprint') || o === 'book' || o.includes('diary')) {
    const stand = makeMesh(new THREE.BoxGeometry(1.15, 0.78, 0.65), toonMat(0x475569), 1.03);
    stand.position.y = 0.39; g.add(stand);
    const kind = o.includes('blueprint') ? 'blueprint' : (o.includes('newspaper') ? 'newspaper' : (o.includes('book') || o.includes('diary') ? 'book' : 'document'));
    const dTex = makeHeldPropDocTex(kind, bLabel || o.replace(/_/g, ' '));
    const board = makeMesh(new THREE.BoxGeometry(1.05, 1.32, 0.08), toonMat(0xffffff, { map: dTex }), 1.04);
    board.position.y = 1.48; board.rotation.x = -0.10;
    g.add(board);
  } else if (o.includes('server') || o.includes('database') || o.includes('firewall') || o === 'briefcase') {
    if (o === 'briefcase') {
      const bc = makeMesh(new THREE.BoxGeometry(1.15, 0.78, 0.36), toonMat(0x78350f), 1.04);
      bc.position.y = 0.52; g.add(bc);
      const clasp = makeMesh(new THREE.BoxGeometry(0.9, 0.14, 0.40), toonMat(0xfacc15), 1.03);
      clasp.position.y = 0.72; g.add(clasp);
    } else {
      const rack = makeMesh(new THREE.BoxGeometry(1.25, 2.25, 0.88), toonMat(0x0f172a), 1.04);
      rack.position.y = 1.12; g.add(rack);
      const sTex = makeHeldPropDocTex('tablet', bLabel || o.toUpperCase());
      const pnl = makeMesh(new THREE.BoxGeometry(1.02, 1.35, 0.08), toonMat(0xffffff, { map: sTex, emissive: 0x0ea5e9, emissiveIntensity: 0.35 }), 1.02);
      pnl.position.set(0, 1.35, 0.45); g.add(pnl);
    }
  } else if (o.includes('frog') || o.includes('toad') || o.includes('mendhak')) {
    const hopPhase = (globalSec * 4.8) % Math.PI;
    const hopY = Math.sin(hopPhase) * 0.85;
    const squash = hopY < 0.08 ? 0.82 : (1.0 + hopY * 0.16);
    const frog = new THREE.Group();
    const fBody = makeMesh(new THREE.SphereGeometry(0.46, 18, 14), charToonMat(0x22c55e), 1.07);
    fBody.scale.set(1.18, 0.78, 1.05); fBody.position.y = 0.34; frog.add(fBody);
    const belly = makeMesh(new THREE.SphereGeometry(0.36, 14, 12), charToonMat(0x86efac), 1.02);
    belly.scale.set(1.05, 0.68, 0.95); belly.position.set(0, 0.24, 0.12); frog.add(belly);
    [-0.22, 0.22].forEach((ex) => {
      const eyeOrb = makeMesh(new THREE.SphereGeometry(0.16, 14, 12), charToonMat(0xffffff), 1.07);
      eyeOrb.position.set(ex, 0.72, 0.24); frog.add(eyeOrb);
      const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.07, 10, 8), inkLimbMat);
      pupil.position.set(ex, 0.73, 0.38); frog.add(pupil);
      const leg = makeMesh(new THREE.SphereGeometry(0.18, 10, 8), charToonMat(0x16a34a), 1.06);
      leg.scale.set(0.85, 0.65, 1.45); leg.position.set(ex * 1.8, 0.16, -0.14); frog.add(leg);
    });
    frog.position.y = hopY;
    frog.scale.set(1 / Math.sqrt(squash), squash, 1 / Math.sqrt(squash));
    g.add(frog);
  } else if (o.includes('ghost') || o.includes('spirit')) {
    const gh = new THREE.Group();
    const sheet = makeMesh(new THREE.CylinderGeometry(0.36, 0.56, 1.35, 18), charToonMat(0xf8fafc), 1.06);
    sheet.position.y = 0.95; gh.add(sheet);
    const hd = makeMesh(new THREE.SphereGeometry(0.38, 16, 14), charToonMat(0xf8fafc), 1.06);
    hd.position.y = 1.62; gh.add(hd);
    [-0.13, 0.13].forEach((ex) => {
      const ey = new THREE.Mesh(new THREE.SphereGeometry(0.065, 10, 8), inkLimbMat);
      ey.position.set(ex, 1.66, 0.35); gh.add(ey);
    });
    gh.position.y = Math.sin(globalSec * 3.2) * 0.28;
    g.add(gh);
  } else if (o.includes('fire') || o.includes('flame') || o.includes('burn')) {
    for (let fi = 0; fi < 3; fi++) {
      const fl = makeMesh(new THREE.ConeGeometry(0.36 - fi * 0.08, 1.15 - fi * 0.22, 10), charToonMat(fi === 0 ? 0xf97316 : (fi === 1 ? 0xfacc15 : 0xfef08a), { emissive: 0xf97316, emissiveIntensity: 0.7 }), 1.04);
      fl.position.set((fi - 1) * 0.16, 0.55 + Math.sin(globalSec * 12 + fi) * 0.12, fi * 0.08);
      fl.rotation.z = Math.sin(globalSec * 9 + fi) * 0.14;
      g.add(fl);
    }
  } else if (o.includes('bomb') || o.includes('tnt')) {
    const orb = makeMesh(new THREE.SphereGeometry(0.48, 18, 14), charToonMat(0x1e293b), 1.07);
    orb.position.y = 0.48; g.add(orb);
    const cap = makeMesh(new THREE.CylinderGeometry(0.14, 0.16, 0.16, 12), charToonMat(0x64748b), 1.06);
    cap.position.y = 0.96; g.add(cap);
    const spk = new THREE.Mesh(new THREE.OctahedronGeometry(0.16 + Math.sin(globalSec * 16) * 0.05), toonMat(0xfef08a, { emissive: 0xf97316, emissiveIntensity: 1.2 }));
    spk.position.set(0.12, 1.18, 0); g.add(spk);
  } else if (o.includes('crown') || o.includes('trophy')) {
    const cr = buildHatMesh('crown');
    cr.position.y = 0.9 + Math.sin(globalSec * 3.0) * 0.12;
    cr.rotation.y = globalSec * 1.4;
    g.add(cr);
  } else if (o.includes('chair') || o.includes('table')) {
    const top = makeMesh(new THREE.BoxGeometry(1.5, 0.14, 0.95), charToonMat(0x92400e), 1.04);
    top.position.y = o.includes('chair') ? 0.58 : 0.92; g.add(top);
    [[-0.6, -0.35], [0.6, -0.35], [-0.6, 0.35], [0.6, 0.35]].forEach(([lx, lz]) => {
      const leg = makeMesh(new THREE.CylinderGeometry(0.05, 0.05, o.includes('chair') ? 0.58 : 0.92, 8), charToonMat(0x451a03), 1.03);
      leg.position.set(lx, (o.includes('chair') ? 0.58 : 0.92) / 2, lz); g.add(leg);
    });
  } else if (o && !(bm.customCount > 0)) {
    // Clean Story Entity Card Standee when no native mesh or custom_props covers this object
    const plinth = makeMesh(new THREE.BoxGeometry(1.15, 0.42, 0.65), toonMat(0x1e293b), 1.03);
    plinth.position.y = 0.21; g.add(plinth);
    const eTex = makeStoryCardTex(bLabel || o.replace(/_/g, ' '), '#2563eb');
    const plaque = makeMesh(new THREE.BoxGeometry(1.48, 1.04, 0.10), toonMat(0xffffff, { map: eTex }), 1.04);
    plaque.position.y = 1.05 + Math.sin(globalSec * 2.2) * 0.05;
    g.add(plaque);
  }
  return g;
}

function drawZoomHud(labelText, globalSec) {
  ctx.save();
  // Dark vignette border of telephoto optical lens
  ctx.strokeStyle = 'rgba(34, 211, 238, 0.85)';
  ctx.lineWidth = 8;
  const cx = 540, cy = 880, r = 340 + Math.sin(globalSec * 4.0) * 6;
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
  // Crosshairs
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.moveTo(cx - 50, cy); ctx.lineTo(cx + 50, cy);
  ctx.moveTo(cx, cy - 50); ctx.lineTo(cx, cy + 50);
  ctx.stroke();
  // Top-right REC + 100X ZOOM pill
  ctx.fillStyle = 'rgba(15, 23, 42, 0.82)';
  ctx.beginPath(); ctx.roundRect(70, 210, 420, 68, 14); ctx.fill();
  ctx.fillStyle = (Math.floor(globalSec * 2) % 2 === 0) ? '#ef4444' : '#991b1b';
  ctx.beginPath(); ctx.arc(112, 244, 14, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#22d3ee'; ctx.font = '900 32px "Nirmala UI", "Segoe UI", "Arial Black", sans-serif';
  ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
  ctx.fillText((labelText || '100X ZOOM • REC').slice(0, 18).toUpperCase(), 142, 246);
  ctx.restore();
}

function drawBadge(headline, subtext) {
  if (!headline) return;
  ctx.save();
  ctx.font = '900 38px "Nirmala UI", "Segoe UI", "Arial Black", Impact, sans-serif';
  const tw = Math.min(920, ctx.measureText(headline.toUpperCase()).width + 70);
  const bx = (1080 - tw) / 2;
  const by = 136;
  ctx.fillStyle = '#fbbf24'; ctx.strokeStyle = INK; ctx.lineWidth = 7;
  ctx.beginPath(); ctx.roundRect(bx, by, tw, 76, 18); ctx.fill(); ctx.stroke();
  ctx.fillStyle = INK; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(headline.toUpperCase(), 540, by + 40, tw - 36);
  ctx.restore();
}

function drawTransitionOverlay(transType, localSec) {
  const dur = 0.14;
  if (!transType || transType === 'cut' || localSec >= dur) return;
  const t = Math.max(0, Math.min(1, localSec / dur));
  const ease = 1 - Math.pow(1 - t, 3);
  ctx.save();
  if (transType === 'whip_left' || transType === 'whip_right') {
    const dir = transType === 'whip_left' ? -1 : 1;
    const x = dir * ease * 1080;
    ctx.fillStyle = '#0f172a';
    ctx.fillRect(x, 0, 1080, 1920);
    ctx.fillStyle = 'rgba(255,255,255,0.28)';
    for (let i = 0; i < 10; i++) {
      ctx.fillRect((x + dir * (110 * i)) % 1200, 140 + i * 175, 480, 14);
    }
  } else if (transType === 'iris_pop') {
    const rad = ease * 1300;
    ctx.beginPath();
    ctx.rect(0, 0, 1080, 1920);
    ctx.arc(540, 960, Math.max(10, rad), 0, Math.PI * 2, true);
    ctx.fillStyle = '#090d16';
    ctx.fill('evenodd');
  } else if (transType === 'zoom_punch') {
    // Fast radial speed-line punch instead of white flash wash
    ctx.strokeStyle = `rgba(255,255,255,${(1 - ease) * 0.42})`;
    ctx.lineWidth = 6;
    for (let i = 0; i < 14; i++) {
      const ang = (i * Math.PI * 2) / 14;
      ctx.beginPath();
      ctx.moveTo(540 + Math.cos(ang) * 320, 960 + Math.sin(ang) * 420);
      ctx.lineTo(540 + Math.cos(ang) * 980, 960 + Math.sin(ang) * 1200);
      ctx.stroke();
    }
  } else if (transType === 'fade_black') {
    // Fast 4-frame smear wipe instead of slow black fade
    const yWipe = ease * 1920;
    ctx.fillStyle = 'rgba(8,12,20,0.88)';
    ctx.fillRect(0, yWipe, 1080, 1920 - yWipe);
  }
  ctx.restore();
}

function drawCueEffectsOverlay(cam, globalFx, globalFxAge, beat, localSec) {
  const stg = (beat && beat.staging) ? beat.staging : '';
  const act = (beat && beat.action) ? beat.action : '';
  const mood = (beat && beat.mood) ? beat.mood : '';
  // Ricks-Clips red pain/stress throb arcs around head
  if (mood === 'strain' || mood === 'pain' || act === 'headache_grip') {
    const pulse = 0.65 + 0.35 * Math.sin((localSec || 0) * 16.0);
    ctx.save();
    ctx.strokeStyle = `rgba(239, 68, 68, ${0.82 * pulse})`;
    ctx.lineWidth = 7;
    ctx.lineCap = 'round';
    for (let ti = 0; ti < 6; ti++) {
      const ang = -Math.PI * 0.85 + ti * (Math.PI * 0.7 / 5);
      const r1 = 230 + (ti % 2) * 18;
      const r2 = r1 + 36;
      ctx.beginPath();
      ctx.moveTo(540 + Math.cos(ang) * r1, 680 + Math.sin(ang) * r1);
      ctx.lineTo(540 + Math.cos(ang) * r2, 680 + Math.sin(ang) * r2);
      ctx.stroke();
    }
    ctx.restore();
  }
  // Ricks-Clips cyan electrical teleport/energy flash
  if (globalFx === 'electric' && (globalFxAge != null ? globalFxAge : localSec) < 0.32) {
    const age = globalFxAge != null ? globalFxAge : localSec;
    const prog = Math.min(1.0, age / 0.32);
    ctx.save();
    ctx.fillStyle = `rgba(103, 232, 249, ${0.42 * (1.0 - prog)})`;
    ctx.fillRect(0, 0, 1080, 1920);
    ctx.strokeStyle = `rgba(224, 242, 254, ${0.9 * (1.0 - prog)})`;
    ctx.lineWidth = 6;
    for (let bi = 0; bi < 4; bi++) {
      ctx.beginPath();
      let bx = 380 + bi * 100, by = 460;
      ctx.moveTo(bx, by);
      for (let s = 1; s <= 5; s++) {
        bx += Math.sin(s * 3.1 + bi * 2.0 + age * 40) * 55;
        by += 180;
        ctx.lineTo(bx, by);
      }
      ctx.stroke();
    }
    ctx.restore();
  }
  // Radial speed lines during dramatic zoom, chases, fast vehicles, or speed_lines cue
  if (cam === 'dramatic_zoom' || globalFx === 'speed_lines' || stg === 'chase' || stg === 'vehicle_move' || act === 'run') {
    ctx.save();
    ctx.strokeStyle = 'rgba(255,255,255,0.16)';
    ctx.lineWidth = 4;
    for (let i = 0; i < 16; i++) {
      const ang = (i * Math.PI * 2) / 16 + (localSec * 0.4);
      ctx.beginPath();
      ctx.moveTo(540 + Math.cos(ang) * 360, 960 + Math.sin(ang) * 520);
      ctx.lineTo(540 + Math.cos(ang) * 980, 960 + Math.sin(ang) * 1220);
      ctx.stroke();
    }
    ctx.restore();
  }
  // Expanding impact shockwave ring on impact_shake / shake cues
  if ((cam === 'impact_shake' || globalFx === 'shake') && (globalFxAge != null ? globalFxAge : localSec) < 0.36) {
    const age = globalFxAge != null ? globalFxAge : localSec;
    const prog = Math.min(1.0, age / 0.36);
    ctx.save();
    ctx.strokeStyle = `rgba(254, 240, 138, ${0.72 * (1.0 - prog)})`;
    ctx.lineWidth = 10 * (1.0 - prog * 0.6);
    ctx.beginPath();
    ctx.arc(540, 900, 90 + prog * 360, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }
  // Comic dust puffs near floor during running / chases / marching crowds
  if (stg === 'chase' || stg === 'crowd_march' || act === 'run' || globalFx === 'dust') {
    ctx.save();
    for (let di = 0; di < 5; di++) {
      const p = ((localSec * 1.8 + di * 0.22) % 1.0);
      const dx = 340 + di * 95 - p * 110;
      const dy = 1360 - p * 48 + Math.sin(di * 2.1) * 18;
      ctx.fillStyle = `rgba(226, 232, 240, ${0.38 * (1.0 - p)})`;
      ctx.beginPath();
      ctx.arc(dx, dy, 16 + p * 26, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }
  // Animated number counter overlay for stat_callout beats (or Beat-0 numeric hook oddity already shown at t=0)
  if (beat && (beat.scene_type === 'stat_callout' || beat.is_beat_zero || beat.beat_id === 'beat_1') && beat.stat_value) {
    const m = String(beat.stat_value).match(/^([^\d]*)(\d+(?:\.\d+)?)(.*)$/);
    if (m && !(m[1] === '' && (m[3] === '' || m[3] === '%') && (m[2] === '0' || m[2] === '1'))) {
      const p = (beat.is_beat_zero || beat.beat_id === 'beat_1') ? 1.0 : Math.min(1.0, localSec / 0.65);
      const target = parseFloat(m[2]);
      const curVal = Number.isInteger(target) ? Math.round(target * p) : (target * p).toFixed(1);
      ctx.save();
      ctx.font = '900 54px "Montserrat", "Nirmala UI", "Arial Black", sans-serif';
      ctx.textAlign = 'center';
      ctx.fillStyle = 'rgba(15,23,42,0.84)';
      ctx.beginPath(); ctx.roundRect(300, 140, 480, 82, 18); ctx.fill();
      ctx.fillStyle = '#facc15';
      ctx.fillText(`${m[1]}${curVal}${m[3]}`, 540, 198);
      ctx.restore();
    }
  }
}

let _bloomCanvas = null;
let _bloomCtx = null;
let _grainTile = null;
let _grainPattern = null;

function drawPostPolish(globalSec, cam, localSec) {
  if (typeof glCanvas === 'undefined' || !glCanvas) return;
  if (!_bloomCanvas) {
    _bloomCanvas = document.createElement('canvas');
    _bloomCanvas.width = 270;
    _bloomCanvas.height = 480;
    _bloomCtx = _bloomCanvas.getContext('2d');
  }
  if (_bloomCtx) {
    _bloomCtx.clearRect(0, 0, 270, 480);
    _bloomCtx.save();
    _bloomCtx.filter = 'blur(6px) brightness(1.18)';
    _bloomCtx.drawImage(glCanvas, 0, 0, 270, 480);
    _bloomCtx.restore();
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    ctx.globalAlpha = 0.09;
    ctx.drawImage(_bloomCanvas, 0, 0, 1080, 1920);
    ctx.restore();
  }
  if (!_grainTile) {
    _grainTile = document.createElement('canvas');
    _grainTile.width = 128;
    _grainTile.height = 128;
    const gctx = _grainTile.getContext('2d');
    const img = gctx.createImageData(128, 128);
    let seed = 1337;
    for (let i = 0; i < img.data.length; i += 4) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      const v = (seed >>> 24) & 255;
      img.data[i] = v;
      img.data[i + 1] = v;
      img.data[i + 2] = v;
      img.data[i + 3] = 255;
    }
    gctx.putImageData(img, 0, 0);
    _grainPattern = ctx.createPattern(_grainTile, 'repeat');
  }
  if (_grainPattern) {
    const fIdx = Math.floor((globalSec || 0) * 15);
    const ox = (fIdx * 37) % 128;
    const oy = (fIdx * 53) % 128;
    ctx.save();
    ctx.globalAlpha = 0.032;
    ctx.translate(ox, oy);
    ctx.fillStyle = _grainPattern;
    ctx.fillRect(-ox, -oy, 1080 + ox, 1920 + oy);
    ctx.restore();
  }
  if (cam === 'impact_shake' && (localSec || 0) < 0.05) {
    ctx.save();
    ctx.fillStyle = 'rgba(255, 255, 255, 0.22)';
    ctx.fillRect(0, 0, 1080, 1920);
    ctx.restore();
  }
  // Subtle cinematic edge vignette (animated-shorts-kit Video.tsx polish)
  ctx.save();
  const vig = ctx.createRadialGradient(540, 960, 420, 540, 960, 1180);
  vig.addColorStop(0.0, 'rgba(0, 0, 0, 0)');
  vig.addColorStop(1.0, 'rgba(6, 10, 20, 0.20)');
  ctx.fillStyle = vig;
  ctx.fillRect(0, 0, 1080, 1920);
  ctx.restore();
}

// ---------- Data-Driven Parametric 3D Prop Builder (Zero Hardcoding!) ----------
function buildCustomProp(spec, globalSec) {
  const g = new THREE.Group();
  const shape = spec.shape || 'box';
  const motion = spec.motion || 'static';
  const col = parseInt((spec.color || '#64748b').replace('#', ''), 16) || 0x64748b;
  const colHex = spec.color || '#64748b';
  const sx = spec.sx || 1.0, sy = spec.sy || 1.0, sz = spec.sz || 1.0;
  const emCol = spec.emissive ? (parseInt(String(spec.emissive).replace('#', ''), 16) || col) : null;
  const matOpts = {};
  if (emCol !== null) {
    matOpts.emissive = emCol;
    matOpts.emissiveIntensity = spec.emissiveIntensity != null ? spec.emissiveIntensity : 0.9;
  }
  if (spec.opacity != null && spec.opacity < 1.0) {
    matOpts.transparent = true;
    matOpts.opacity = spec.opacity;
  }
  const propMat = (cOverride, extra) => toonMat(cOverride != null ? cOverride : col, Object.assign({}, matOpts, extra || {}));

  let mesh;
  if (shape === 'story_card') {
    const scTex = makeStoryCardTex(spec.label || 'CLUE', colHex);
    mesh = new THREE.Group();
    const card = makeMesh(new THREE.BoxGeometry(1.06 * sx, 0.76 * sy, 0.08 * sz), toonMat(0xffffff, { map: scTex }), 1.04);
    mesh.add(card);
  } else if (shape === 'sign_board' || shape === 'swatch_card') {
    const bg = shape === 'swatch_card' ? '#f8fafc' : colHex;
    const lblTex = makePropLabelTex(spec.label || 'SIGN', bg, '#0f172a');
    mesh = new THREE.Group();
    const board = makeMesh(new THREE.BoxGeometry(1.4 * sx, 0.9 * sy, 0.12 * sz), toonMat(0xffffff, { map: lblTex }), 1.04);
    mesh.add(board);
    if (shape === 'swatch_card') {
      const patch = makeMesh(new THREE.BoxGeometry(1.0 * sx, 0.45 * sy, 0.14 * sz), toonMat(col), 1.03);
      patch.position.y = 0.16 * sy; mesh.add(patch);
    }
  } else if (shape === 'shelf_rack') {
    mesh = new THREE.Group();
    const frame = makeMesh(new THREE.BoxGeometry(2.6 * sx, 2.2 * sy, 0.55 * sz), toonMat(0x78350f), 1.03);
    mesh.add(frame);
    const cols = [0xef4444, 0x22c55e, 0x38bdf8, 0xfacc15, 0xec4899];
    [-0.6, 0.1, 0.8].forEach((ry, ri) => {
      for (let ci = 0; ci < 4; ci++) {
        const jar = makeMesh(new THREE.CylinderGeometry(0.16, 0.16, 0.34, 10), toonMat(cols[(ri * 3 + ci) % cols.length]), 1.04);
        jar.position.set(-0.75 + ci * 0.5, ry * sy, 0.12); mesh.add(jar);
      }
    });
  } else if (shape === 'liquid_pour') {
    mesh = new THREE.Group();
    const canTex = spec.label ? makePropLabelTex(spec.label, '#f8fafc', '#0f172a') : null;
    const can = makeMesh(new THREE.CylinderGeometry(0.28, 0.28, 0.56, 14), toonMat(canTex ? 0xffffff : 0xe2e8f0, canTex ? { map: canTex } : {}), 1.04);
    can.position.set(-0.32, 0.85, 0);
    can.rotation.z = -0.82 - Math.sin(globalSec * 2.5) * 0.08;
    mesh.add(can);
    const stream = new THREE.Mesh(
      new THREE.CylinderGeometry(0.06, 0.09, 0.95, 10),
      toonMat(col, { emissive: col, emissiveIntensity: 0.25 })
    );
    stream.position.set(0.05, 0.32, 0); stream.rotation.z = 0.15; mesh.add(stream);
    const vat = makeMesh(new THREE.CylinderGeometry(0.55, 0.48, 0.55, 16), toonMat(0xf8fafc), 1.04);
    vat.position.set(0.12, -0.25, 0); mesh.add(vat);
    const pool = makeMesh(new THREE.CylinderGeometry(0.49, 0.49, 0.10, 16), toonMat(col), 1.02);
    pool.position.set(0.12, -0.02 + Math.sin(globalSec * 6.0) * 0.015, 0); mesh.add(pool);
  } else if (shape === 'paint_roller_wall') {
    mesh = new THREE.Group();
    const h = 3.2 * sy;
    const prog = motion === 'paint_stroke' ? (0.35 + 0.65 * Math.abs(Math.sin(globalSec * 1.4))) : 1.0;
    const stripe = makeMesh(new THREE.BoxGeometry(0.72 * sx, h * prog, 0.08), toonMat(col), 1.02);
    stripe.position.y = (h * prog) * 0.5; mesh.add(stripe);
    const roller = makeMesh(new THREE.CylinderGeometry(0.14, 0.14, 0.78 * sx, 12), toonMat(col), 1.04);
    roller.rotation.z = Math.PI / 2; roller.position.set(0, h * prog, 0.12); mesh.add(roller);
    const pole = makeMesh(new THREE.CylinderGeometry(0.04, 0.04, 1.8, 8), toonMat(0x94a3b8), 1.03);
    pole.position.set(0, h * prog - 0.9, 0.14); mesh.add(pole);
  } else if (shape === 'stopwatch_dial') {
    mesh = new THREE.Group();
    const caseRing = makeMesh(new THREE.CylinderGeometry(0.75 * sx, 0.75 * sx, 0.18, 22), toonMat(0x94a3b8), 1.04);
    caseRing.rotation.x = Math.PI / 2; mesh.add(caseRing);
    const face = makeMesh(new THREE.CylinderGeometry(0.62 * sx, 0.62 * sx, 0.20, 22), toonMat(0xf8fafc), 1.02);
    face.rotation.x = Math.PI / 2; mesh.add(face);
    const needle = makeMesh(new THREE.BoxGeometry(0.06, 0.48 * sy, 0.06), toonMat(0xdc2626), 1.02);
    needle.position.z = 0.12;
    needle.rotation.z = motion === 'tick' ? (-globalSec * 3.8) : -0.7;
    mesh.add(needle);
    const btn = makeMesh(new THREE.CylinderGeometry(0.11, 0.11, 0.22, 10), toonMat(col), 1.04);
    btn.position.y = 0.85 * sy; mesh.add(btn);
  } else if (shape === 'floor_crack') {
    mesh = new THREE.Group();
    for (let ci = 0; ci < 6; ci++) {
      const ray = makeMesh(new THREE.BoxGeometry(1.4 * sx, 0.04, 0.12), toonMat(0x1e293b), 1.02);
      ray.rotation.y = (ci * Math.PI) / 3 + 0.2;
      mesh.add(ray);
      const chip = makeMesh(new THREE.DodecahedronGeometry(0.11), toonMat(col), 1.04);
      const ang = (ci * Math.PI) / 3;
      chip.position.set(Math.cos(ang) * 0.65, 0.12 + Math.abs(Math.sin(globalSec * 6.0 + ci)) * 0.28, Math.sin(ang) * 0.65);
      mesh.add(chip);
    }
  } else if (shape === 'bucket_bowl') {
    mesh = new THREE.Group();
    const vat = makeMesh(new THREE.CylinderGeometry(0.55 * sx, 0.46 * sx, 0.65 * sy, 16), toonMat(0xe2e8f0), 1.04);
    mesh.add(vat);
    const liq = makeMesh(new THREE.CylinderGeometry(0.50 * sx, 0.50 * sx, 0.08, 16), toonMat(col), 1.02);
    liq.position.y = 0.29 * sy; mesh.add(liq);
  } else if (shape === 'table_counter') {
    mesh = new THREE.Group();
    const top = makeMesh(new THREE.BoxGeometry(2.8 * sx, 0.14, 1.35 * sz), toonMat(col), 1.03);
    top.position.y = 0.92 * sy; mesh.add(top);
    [-1.15 * sx, 1.15 * sx].forEach((lx) => {
      const leg = makeMesh(new THREE.BoxGeometry(0.14, 0.92 * sy, 1.15 * sz), toonMat(0x451a03), 1.03);
      leg.position.set(lx, 0.46 * sy, 0); mesh.add(leg);
    });
  } else if (shape === 'cell_bars') {
    mesh = new THREE.Group();
    for (let bx = -1.2 * sx; bx <= 1.2 * sx; bx += 0.42 * sx) {
      const bar = makeMesh(new THREE.CylinderGeometry(0.055, 0.055, 3.2 * sy, 8), toonMat(col), 1.03);
      bar.position.set(bx, 1.6 * sy, 0); mesh.add(bar);
    }
  } else if (shape === 'cylinder') {
    mesh = makeMesh(new THREE.CylinderGeometry(0.45 * sx, 0.45 * sx, 1.0 * sy, 14), toonMat(col), 1.04);
  } else if (shape === 'sphere') {
    mesh = makeMesh(new THREE.SphereGeometry(0.55, 16, 14), propMat(), 1.04);
    mesh.scale.set(sx, sy, sz);
  } else if (shape === 'ring') {
    mesh = makeMesh(new THREE.TorusGeometry(0.55 * sx, 0.08, 10, 28), propMat(), 1.03);
    mesh.rotation.x = Math.PI * 0.42;
  } else if (shape === 'sun_disc') {
    mesh = new THREE.Group();
    const core = new THREE.Mesh(
      new THREE.SphereGeometry(0.72 * sx, 22, 18),
      new THREE.MeshBasicMaterial({ color: emCol || col || 0xfef08a, fog: false })
    );
    mesh.add(core);
    const sunTex = makeCanvasTex('prop_sun_halo_v1', 128, 128, (g2, w2, h2) => {
      const gr = g2.createRadialGradient(w2 / 2, h2 / 2, 4, w2 / 2, h2 / 2, w2 / 2);
      gr.addColorStop(0.0, 'rgba(255,255,255,0.95)');
      gr.addColorStop(0.32, 'rgba(253,224,71,0.58)');
      gr.addColorStop(1.0, 'rgba(249,115,22,0)');
      g2.fillStyle = gr; g2.fillRect(0, 0, w2, h2);
    });
    const corona = new THREE.Sprite(new THREE.SpriteMaterial({
      map: sunTex, color: col || 0xfde047, transparent: true, opacity: 0.92, blending: THREE.AdditiveBlending, depthWrite: false, fog: false,
    }));
    corona.scale.set(3.2 * sx, 3.2 * sy, 1);
    mesh.add(corona);
  } else if (shape === 'light_beam') {
    mesh = new THREE.Group();
    const beamMat = new THREE.MeshBasicMaterial({
      color: emCol || col || 0xfef08a,
      transparent: true,
      opacity: spec.opacity != null ? spec.opacity : 0.22,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    const cone = new THREE.Mesh(new THREE.ConeGeometry(1.15 * sx, 4.2 * sy, 18, 1, true), beamMat);
    cone.rotation.z = 0.34;
    mesh.add(cone);
  } else if (shape === 'glow_halo') {
    const gTex = makeCanvasTex('prop_glow_v1', 128, 128, (g2, w2, h2) => {
      const gr = g2.createRadialGradient(w2 / 2, h2 / 2, 2, w2 / 2, h2 / 2, w2 / 2);
      gr.addColorStop(0, 'rgba(255,255,255,0.9)');
      gr.addColorStop(0.45, 'rgba(255,255,255,0.35)');
      gr.addColorStop(1, 'rgba(255,255,255,0)');
      g2.fillStyle = gr; g2.fillRect(0, 0, w2, h2);
    });
    mesh = new THREE.Sprite(new THREE.SpriteMaterial({
      map: gTex, color: emCol || col || 0xfde047, transparent: true, opacity: spec.opacity != null ? spec.opacity : 0.72, blending: THREE.AdditiveBlending, depthWrite: false,
    }));
    mesh.scale.set(2.4 * sx, 2.4 * sy, 1);
  } else if (shape === 'nebula_cloud') {
    mesh = new THREE.Group();
    const nTex = makeCanvasTex('prop_neb_v1', 128, 128, (g2, w2, h2) => {
      const gr = g2.createRadialGradient(w2 / 2, h2 / 2, 4, w2 / 2, h2 / 2, w2 / 2);
      gr.addColorStop(0, 'rgba(255,255,255,0.75)');
      gr.addColorStop(0.55, 'rgba(255,255,255,0.25)');
      gr.addColorStop(1, 'rgba(255,255,255,0)');
      g2.fillStyle = gr; g2.fillRect(0, 0, w2, h2);
    });
    [[-0.7, 0.1, 2.6], [0.6, -0.2, 2.2], [0.0, 0.35, 2.9]].forEach(([nx, ny, ns]) => {
      const puff = new THREE.Sprite(new THREE.SpriteMaterial({
        map: nTex, color: emCol || col || 0xa855f7, transparent: true, opacity: spec.opacity != null ? spec.opacity : 0.45, blending: THREE.AdditiveBlending, depthWrite: false,
      }));
      puff.position.set(nx * sx, ny * sy, 0);
      puff.scale.set(ns * sx, ns * 0.7 * sy, 1);
      mesh.add(puff);
    });
  } else if (shape === 'planet_ringed') {
    mesh = new THREE.Group();
    const body = makeMesh(new THREE.SphereGeometry(0.62 * sx, 20, 16), propMat(col), 0, false, false);
    mesh.add(body);
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.98 * sx, 0.075, 8, 32),
      propMat(emCol || 0xfde047, { transparent: true, opacity: 0.78 })
    );
    ring.rotation.set(1.22, 0.25, 0.18);
    mesh.add(ring);
  } else if (shape === 'foliage_cluster') {
    mesh = new THREE.Group();
    [[-0.4, 0.2, 0, 0.42], [0.4, 0.22, 0.1, 0.4], [0, 0.45, -0.1, 0.52]].forEach(([fx, fy, fz, fr], fi) => {
      const leaf = makeMesh(new THREE.DodecahedronGeometry(fr), toonMat(fi === 1 ? shadeHex(col, 1.15) : col), 1.03);
      leaf.position.set(fx * sx, fy * sy, fz * sz);
      mesh.add(leaf);
    });
  } else if (shape === 'water_ripples') {
    mesh = new THREE.Group();
    for (let wi = 0; wi < 3; wi++) {
      const rScale = 0.45 + wi * 0.38 + ((globalSec * 0.4 + wi * 0.25) % 0.35);
      const rip = new THREE.Mesh(
        new THREE.TorusGeometry(rScale * sx, 0.035, 6, 28),
        new THREE.MeshBasicMaterial({ color: emCol || col || 0x7dd3fc, transparent: true, opacity: Math.max(0.1, 0.65 - wi * 0.18) })
      );
      rip.rotation.x = Math.PI / 2;
      mesh.add(rip);
    }
  } else if (shape === 'star_cluster') {
    mesh = new THREE.Group();
    for (let si = 0; si < 8; si++) {
      const ang = (si * Math.PI * 2) / 8 + globalSec * 0.4;
      const rad = 0.65 + (si % 3) * 0.45;
      const star = new THREE.Mesh(
        new THREE.OctahedronGeometry(0.11 + (si % 2) * 0.05),
        propMat(0xfef08a, { emissive: emCol || 0xfde047, emissiveIntensity: 1.2 })
      );
      star.position.set(Math.cos(ang) * rad * sx, ((si % 3) - 1) * 0.55 * sy, Math.sin(ang) * rad * 0.5);
      mesh.add(star);
    }
  } else if (shape === 'cone') {
    mesh = makeMesh(new THREE.ConeGeometry(0.55 * sx, 1.2 * sy, 10), toonMat(col), 1.04);
  } else if (shape === 'torus') {
    mesh = makeMesh(new THREE.TorusGeometry(0.55 * sx, 0.14, 10, 20), toonMat(col), 1.05);
  } else if (shape === 'arch') {
    mesh = makeMesh(new THREE.TorusGeometry(0.9 * sx, 0.16, 8, 16, Math.PI), toonMat(col), 1.04);
  } else if (shape === 'screen') {
    const scrTex = spec.label ? makePropLabelTex(spec.label, '#0f172a', colHex) : null;
    mesh = makeMesh(
      new THREE.BoxGeometry(1.5 * sx, 1.0 * sy, 0.12),
      toonMat(scrTex ? 0xffffff : col, scrTex ? { map: scrTex } : { emissive: col, emissiveIntensity: 0.45 }),
      1.04
    );
  } else if (shape === 'plant') {
    mesh = buildStoryObject('potted_plant', globalSec, 0);
    mesh.scale.set(sx, sy, sz);
  } else if (shape === 'tree') {
    mesh = new THREE.Group();
    const tr = makeMesh(new THREE.CylinderGeometry(0.22, 0.38, 2.0, 10), toonMat(0x78350f), 1.04);
    tr.position.y = 1.0; mesh.add(tr);
    [[0, 2.5, 0, 1.25], [-0.65, 2.15, 0.2, 0.85], [0.68, 2.20, -0.15, 0.90]].forEach(([fx, fy, fz, fr]) => {
      const cn = makeMesh(new THREE.DodecahedronGeometry(fr), toonMat(col), 1.04);
      cn.position.set(fx, fy, fz); mesh.add(cn);
    });
    mesh.scale.set(sx, sy, sz);
  } else if (shape === 'vehicle') {
    mesh = new THREE.Group();
    const bd = makeMesh(new THREE.BoxGeometry(2.6, 0.85, 1.3), toonMat(col), 1.04);
    bd.position.y = 0.65; mesh.add(bd);
    const tp = makeMesh(new THREE.BoxGeometry(1.45, 0.62, 1.15), toonMat(0xbae6fd), 1.04);
    tp.position.set(-0.1, 1.32, 0); mesh.add(tp);
    [[-0.85, 0.68], [0.85, 0.68], [-0.85, -0.68], [0.85, -0.68]].forEach(([wx, wz]) => {
      const wh = makeMesh(new THREE.CylinderGeometry(0.32, 0.32, 0.16, 14), toonMat(0x111827), 1.04);
      wh.rotation.x = Math.PI / 2; wh.position.set(wx, 0.32, wz); mesh.add(wh);
      const rim = makeMesh(new THREE.CylinderGeometry(0.16, 0.16, 0.18, 10), toonMat(0xe2e8f0), 1.02);
      rim.rotation.x = Math.PI / 2; rim.position.set(wx, 0.32, wz); mesh.add(rim);
    });
    [0.42, -0.42].forEach((hz) => {
      const hl = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.18, 0.24), toonMat(0xfef08a, { emissive: 0xfacc15, emissiveIntensity: 0.9 }));
      hl.position.set(1.32, 0.68, hz); mesh.add(hl);
    });
    mesh.scale.set(sx, sy, sz);
  } else {
    const bxTex = spec.label ? makePropLabelTex(spec.label, colHex, '#0f172a') : null;
    mesh = new THREE.Group();
    const core = makeMesh(new THREE.BoxGeometry(1.0 * sx, 1.0 * sy, 1.0 * sz), toonMat(bxTex ? 0xffffff : col, bxTex ? { map: bxTex } : {}), 1.04);
    mesh.add(core);
    const lidLip = makeMesh(new THREE.BoxGeometry(1.06 * sx, 0.14 * sy, 1.06 * sz), toonMat(shadeHex(col, 0.78)), 1.03);
    lidLip.position.y = 0.44 * sy; mesh.add(lidLip);
  }
  g.add(mesh);

  let dx = 0, dy = 0, dz = 0;
  if (motion === 'spin') g.rotation.y = globalSec * 1.8;
  else if (motion === 'bob') dy = Math.sin(globalSec * 3.0) * 0.16;
  else if (motion === 'sway') g.rotation.z = Math.sin(globalSec * 2.2) * 0.14;
  else if (motion === 'glide') dx = ((globalSec * 2.2 + 6) % 12) - 6;
  else if (motion === 'travel_x') {
    dx = ((globalSec * 2.8) % 4.6) - 2.3;
    dy = Math.sin(globalSec * 5.0) * 0.10;
  } else if (motion === 'orbit') {
    dx = Math.cos(globalSec * 1.6) * 1.4;
    dz = Math.sin(globalSec * 1.6) * 0.9;
  } else if (motion === 'flicker_fade') {
    const f = Math.max(0.15, 0.5 + 0.5 * Math.sin(globalSec * 9.0) * Math.exp(-(globalSec % 4.0) * 0.6));
    g.scale.set(f, f, f);
  } else if (motion === 'trail') {
    g.rotation.y = globalSec * 0.9;
    dz = (globalSec * 0.6) % 1.8;
  } else if (motion === 'pulse' || motion === 'grow') { const p = 1.0 + Math.sin(globalSec * 5.0) * 0.08; g.scale.set(p, p, p); }
  else if (motion === 'hover') {
    dy = Math.sin(globalSec * 3.6) * 0.22;
    g.rotation.z = Math.sin(globalSec * 2.1) * 0.06;
  } else if (motion === 'rise') {
    dy = Math.min(2.6, (globalSec % 4.0) * 0.65);
  } else if (motion === 'fall') {
    const fT = (globalSec % 3.0) / 3.0;
    dy = 2.2 * (1.0 - fT * fT);
  } else if (motion === 'shake_impact') {
    dx = Math.sin(globalSec * 42.0) * 0.07;
    dy = Math.cos(globalSec * 36.0) * 0.05;
  } else if (motion === 'fly_across') {
    const sweep = ((globalSec * 1.45) % 3.2) / 3.2;
    dx = -4.2 + sweep * 8.4;
    dy = Math.sin(sweep * Math.PI) * 0.75;
    g.rotation.z = -0.14 + Math.sin(globalSec * 3.0) * 0.05;
  }
  else if (motion === 'pour' || motion === 'drip') {
    if (motion === 'pour' && shape !== 'liquid_pour') g.rotation.z = -0.55 - Math.sin(globalSec * 2.0) * 0.1;
    for (let di = 0; di < 4; di++) {
      const drop = new THREE.Mesh(
        new THREE.SphereGeometry(0.08, 8, 8),
        toonMat(shape === 'liquid_pour' ? col : 0x38bdf8, { emissive: shape === 'liquid_pour' ? col : 0x0ea5e9, emissiveIntensity: 0.65 })
      );
      drop.position.set(motion === 'pour' ? 0.12 : 0, -((globalSec * 2.5 + di * 0.4) % 1.4), 0);
      g.add(drop);
    }
  }
  g.position.set((spec.x || 0) + dx, (spec.y != null ? spec.y : 0.6) + dy, (spec.z || 0) + dz);
  return g;
}

function drawAtmosphere(paletteName, globalSec, weather, isOutdoor, particleType) {
  ctx.save();
  const w = (weather || 'auto').toLowerCase();
  if (w === 'none') { ctx.restore(); return; }
  const pt = (particleType || '').toLowerCase();

  const effective = w !== 'auto' ? w : (
    (pt && pt !== 'dust') ? pt
    : (paletteName === 'noir_night' ? 'night_stars'
    : (paletteName === 'tension_red' ? 'embers'
    : (isOutdoor ? 'clear' : 'dust')))
  );

  // Volumetric Sunrays / Moonbeams & Soft Optical Lens Bloom
  if (isOutdoor && paletteName !== 'royal_interior') {
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    const sunX = 835;
    const sunY = 235;
    const isNight = paletteName === 'noir_night' || effective === 'night_stars';
    const rayRgb = isNight
      ? '147, 197, 253'
      : (paletteName === 'tension_red'
          ? '251, 146, 60'
          : (paletteName === 'sunset_gold' ? '253, 186, 116' : '254, 240, 138'));
    // Soft bloom halo around sun/moon corner
    const sunBloom = ctx.createRadialGradient(sunX, sunY, 16, sunX, sunY, isNight ? 340 : 480);
    sunBloom.addColorStop(0, `rgba(${rayRgb}, ${isNight ? 0.18 : 0.32})`);
    sunBloom.addColorStop(0.42, `rgba(${rayRgb}, ${isNight ? 0.07 : 0.12})`);
    sunBloom.addColorStop(1, `rgba(${rayRgb}, 0)`);
    ctx.fillStyle = sunBloom;
    ctx.fillRect(0, 0, 1080, 1200);

    // 5 diagonal volumetric crepuscular god rays
    for (let r = 0; r < 5; r++) {
      const ang = 2.02 + r * 0.19 + Math.sin(globalSec * 0.45 + r * 1.3) * 0.025;
      const len = 1280 + (r % 2) * 240;
      const spread = 0.065 + (r % 3) * 0.022;
      const alpha = (isNight ? 0.045 : 0.075) + 0.025 * Math.sin(globalSec * 1.1 + r * 2.1);
      const x1 = sunX + Math.cos(ang - spread) * len;
      const y1 = sunY + Math.sin(ang - spread) * len;
      const x2 = sunX + Math.cos(ang + spread) * len;
      const y2 = sunY + Math.sin(ang + spread) * len;
      const beamGr = ctx.createLinearGradient(sunX, sunY, (x1 + x2) * 0.5, (y1 + y2) * 0.5);
      beamGr.addColorStop(0, `rgba(${rayRgb}, ${alpha.toFixed(3)})`);
      beamGr.addColorStop(0.55, `rgba(${rayRgb}, ${(alpha * 0.45).toFixed(3)})`);
      beamGr.addColorStop(1, `rgba(${rayRgb}, 0)`);
      ctx.fillStyle = beamGr;
      ctx.beginPath();
      ctx.moveTo(sunX, sunY);
      ctx.lineTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.closePath();
      ctx.fill();
    }

    // Subtle lens flare bokeh discs along optical axis
    if (!isNight) {
      [[640, 440, 26, 0.08], [520, 580, 44, 0.05], [370, 740, 18, 0.07]].forEach(([fx, fy, fr, fa]) => {
        ctx.fillStyle = `rgba(${rayRgb}, ${fa})`;
        ctx.beginPath(); ctx.arc(fx, fy, fr, 0, Math.PI * 2); ctx.fill();
      });
    }
    ctx.restore();
  }

  if (effective === 'snow') {
    for (let i = 0; i < 34; i++) {
      const sx = ((i * 97 + globalSec * (35 + (i % 4) * 14)) % 1080);
      const sy = ((i * 73 + globalSec * (95 + (i % 5) * 28)) % 1920);
      ctx.fillStyle = `rgba(241, 245, 249, ${0.42 + (i % 3) * 0.18})`;
      ctx.beginPath(); ctx.arc(sx, sy, 2.8 + (i % 4) * 1.8, 0, Math.PI * 2); ctx.fill();
    }
  } else if (effective === 'rain') {
    ctx.strokeStyle = 'rgba(186, 230, 253, 0.42)';
    ctx.lineWidth = 2.4;
    for (let i = 0; i < 28; i++) {
      const rx = ((i * 113 + globalSec * 90) % 1080);
      const ry = ((i * 149 + globalSec * 650) % 1920);
      ctx.beginPath(); ctx.moveTo(rx, ry); ctx.lineTo(rx - 14, ry + 52); ctx.stroke();
    }
  } else if (effective === 'night_stars' && isOutdoor) {
    for (let i = 0; i < 42; i++) {
      const sx = (i * 163 + 29) % 1080, sy = 60 + (i * 59) % 680;
      const tw = 0.22 + 0.52 * Math.abs(Math.sin(globalSec * 2.1 + i * 0.9));
      ctx.fillStyle = i % 5 === 0 ? `rgba(191, 219, 254, ${tw})` : `rgba(248, 250, 252, ${tw})`;
      ctx.beginPath(); ctx.arc(sx, sy, 1.8 + (i % 3) * 1.1, 0, Math.PI * 2); ctx.fill();
    }
    // Deep foreground night bokeh glow
    for (let bi = 0; bi < 5; bi++) {
      const bx = ((bi * 241 + globalSec * 14) % 1080);
      const by = ((bi * 331 - globalSec * 12) % 1400 + 1400) % 1400;
      ctx.fillStyle = 'rgba(147, 197, 253, 0.08)';
      ctx.beginPath(); ctx.arc(bx, by, 14 + bi * 5, 0, Math.PI * 2); ctx.fill();
    }
  } else if (effective === 'embers') {
    for (let i = 0; i < 18; i++) {
      const px = ((i * 173 + globalSec * 24) % 1080);
      const py = ((i * 155 - globalSec * 44) % 1600 + 1600) % 1600;
      ctx.fillStyle = i % 3 === 0 ? 'rgba(253, 224, 71, 0.34)' : 'rgba(251, 146, 60, 0.28)';
      ctx.beginPath(); ctx.arc(px, py, 3 + (i % 3) * 2.2, 0, Math.PI * 2); ctx.fill();
    }
  } else if (effective === 'cash') {
    for (let i = 0; i < 14; i++) {
      const cx = ((i * 167 + Math.sin(globalSec * 1.4 + i) * 42) % 1080 + 1080) % 1080;
      const cy = ((i * 181 + globalSec * (85 + (i % 3) * 18)) % 1750);
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(Math.sin(globalSec * 2.2 + i) * 0.45);
      ctx.fillStyle = 'rgba(74, 222, 128, 0.72)';
      ctx.strokeStyle = 'rgba(20, 83, 45, 0.75)';
      ctx.lineWidth = 2;
      ctx.fillRect(-16, -9, 32, 18);
      ctx.strokeRect(-16, -9, 32, 18);
      ctx.fillStyle = 'rgba(20, 83, 45, 0.85)';
      ctx.font = 'bold 13px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText('$', 0, 1);
      ctx.restore();
    }
  } else if (effective === 'code') {
    const glyphs = ['0', '1', '{}', '/>', '[]', ';'];
    ctx.font = 'bold 20px monospace';
    for (let i = 0; i < 20; i++) {
      const gx = (i * 137 + 30) % 1040;
      const gy = ((i * 149 + globalSec * (110 + (i % 4) * 24)) % 1760);
      ctx.fillStyle = i % 3 === 0 ? 'rgba(163, 230, 53, 0.38)' : 'rgba(34, 211, 238, 0.36)';
      ctx.fillText(glyphs[i % glyphs.length], gx, gy);
    }
  } else if (effective === 'petals') {
    for (let i = 0; i < 16; i++) {
      const px = ((i * 143 + globalSec * (32 + (i % 3) * 12) + Math.sin(globalSec * 1.8 + i) * 30) % 1080);
      const py = ((i * 179 + globalSec * (55 + (i % 4) * 14)) % 1780);
      ctx.save();
      ctx.translate(px, py);
      ctx.rotate(globalSec * 1.3 + i);
      ctx.fillStyle = i % 2 === 0 ? 'rgba(249, 168, 212, 0.56)' : 'rgba(253, 224, 71, 0.48)';
      ctx.beginPath(); ctx.ellipse(0, 0, 9, 5, 0, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }
  } else if (effective === 'sparks') {
    for (let i = 0; i < 16; i++) {
      const px = ((i * 173 + globalSec * 28) % 1080);
      const py = ((i * 163 - globalSec * 60) % 1680 + 1680) % 1680;
      ctx.fillStyle = i % 2 === 0 ? 'rgba(250, 204, 21, 0.44)' : 'rgba(56, 189, 248, 0.34)';
      ctx.beginPath(); ctx.arc(px, py, 3.2 + (i % 3) * 1.8, 0, Math.PI * 2); ctx.fill();
    }
  } else {
    // Soft sun-lit golden pollen + depth-blurred foreground lens motes
    for (let i = 0; i < 14; i++) {
      const px = ((i * 173 + globalSec * (16 + (i % 3) * 6)) % 1080);
      const py = ((i * 155 - globalSec * (18 + (i % 4) * 5)) % 1550 + 1550) % 1550;
      const isForeground = i < 4;
      ctx.fillStyle = isForeground ? 'rgba(254, 249, 195, 0.11)' : 'rgba(255, 250, 210, 0.22)';
      ctx.beginPath(); ctx.arc(px, py, isForeground ? 14 + i * 3 : (2.6 + (i % 3) * 1.5), 0, Math.PI * 2); ctx.fill();
    }
  }
  ctx.restore();
}

let activeGroup = new THREE.Group();
scene.add(activeGroup);

function disposeMaterialSafely(mat, seenMats) {
  if (!mat || mat === outlineMat || seenMats.has(mat)) return;
  seenMats.add(mat);
  if (typeof mat.dispose === 'function') mat.dispose();
}

function clearGroupEphemera(group) {
  const seenGeos = new Set();
  const seenMats = new Set();
  while (group.children.length) {
    const child = group.children[0];
    group.remove(child);
    if (child.userData && child.userData.isPersistentWorld) continue;
    child.traverse((node) => {
      if (node.userData && node.userData.isPersistentWorld) return;
      if (node.geometry && !seenGeos.has(node.geometry) && typeof node.geometry.dispose === 'function') {
        seenGeos.add(node.geometry);
        node.geometry.dispose();
      }
      if (Array.isArray(node.material)) {
        node.material.forEach((m) => disposeMaterialSafely(m, seenMats));
      } else if (node.material) {
        disposeMaterialSafely(node.material, seenMats);
      }
    });
  }
}

window.getStageHealth = function() {
  const glCtx = renderer.getContext ? renderer.getContext() : null;
  const lost = Boolean(glContextLost || (glCtx && typeof glCtx.isContextLost === 'function' && glCtx.isContextLost()));
  return {
    lost,
    geometries: renderer.info.memory.geometries,
    textures: renderer.info.memory.textures,
  };
};

function resolveCueState(beat, localSec, castLen) {
  const cues = Array.isArray(beat.cues)
    ? [...beat.cues].sort((a, b) => (a.t_offset_sec || 0) - (b.t_offset_sec || 0))
    : [];
  const baseSpeaker = Math.max(0, Math.min(Math.max(0, castLen - 1), beat.active_speaker || 0));
  const actorStates = {};
  for (let i = 0; i < Math.max(1, castLen); i++) {
    const isFocus = i === baseSpeaker;
    actorStates[i] = {
      action: isFocus ? (beat.action || 'talk') : 'talk',
      prevAction: null,
      mood: isFocus ? (beat.mood || 'deadpan') : (beat.camera === 'reaction_cut' ? (beat.mood || 'shocked') : 'deadpan'),
      prop: isFocus ? (beat.prop || 'none') : 'none',
      propFx: '',
      cueAge: localSec,
      cueBlend: 1.0,
    };
  }
  let cam = beat.camera || 'two_shot';
  let prevCam = cam;
  let camAge = localSec;
  let camBlend = 1.0;
  let speakMode = beat.speak_mode || 'narrator';
  let speakerIdx = baseSpeaker;
  let globalFx = '';
  let globalFxAge = 9.0;

  cues.forEach((c) => {
    const t0 = c.t_offset_sec || 0;
    if (localSec < t0) return;
    const age = localSec - t0;
    const blend = Math.min(1.0, age / 0.24);
    const ease = 1 - Math.pow(1 - blend, 3);
    const aIdx = c.actor != null ? c.actor : baseSpeaker;
    if (aIdx >= 0 && aIdx < Math.max(1, castLen)) {
      const st = actorStates[aIdx];
      if (c.action && c.action !== st.action) {
        st.prevAction = st.action;
        st.action = c.action;
        st.cueAge = age;
        st.cueBlend = ease;
      } else if (c.action) {
        st.cueAge = age;
      }
      if (c.mood) st.mood = c.mood;
      if (c.prop) st.prop = c.prop;
      if (c.prop_fx) st.propFx = c.prop_fx;
      speakerIdx = aIdx;
    }
    if (c.speak_mode) speakMode = c.speak_mode;
    if (c.camera && c.camera !== cam) {
      prevCam = cam;
      cam = c.camera;
      camAge = age;
      camBlend = ease;
    }
    if (c.prop_fx === 'flash' || c.prop_fx === 'shake') {
      globalFx = c.prop_fx;
      globalFxAge = age;
    }
  });
  return { actorStates, cam, prevCam, camAge, camBlend, speakMode, speakerIdx, globalFx, globalFxAge };
}

function sampleSplineCam(pts, t) {
  const curve = new THREE.CatmullRomCurve3(pts.map((p) => new THREE.Vector3(p[0], p[1], p[2])));
  const v = curve.getPoint(Math.max(0, Math.min(1, t)));
  return [v.x, v.y, v.z];
}

const _framingCam = new THREE.PerspectiveCamera(40, 1080 / 1920, 0.1, 200);
const _projVec = new THREE.Vector3();

function getCharacterFrameBox(ch, coordX, coordZ) {
  const ws = Math.max(0.2, Math.min(2.2, Number(ch && ch.scale) || 1.0));
  const st = String((ch && ch.character_style) || 'pill_stickman').toLowerCase();
  const isChibi = st === 'chibi';
  const isBot = st === 'bot';
  const isPillOrStick = st === 'pill_stickman' || st === 'stickman';
  const hipY = isPillOrStick ? 0.86 : 0.90;
  const localHeadY = isPillOrStick ? (st === 'stickman' ? 1.44 : 1.38) : 1.60;
  const headBaseY = hipY + localHeadY;
  const headScale = isChibi ? 1.16 : 1.0;
  const headRad = (isBot ? 0.44 : 0.54) * headScale;
  let extraTop = 0.14;
  const hat = String((ch && ch.hat) || 'none').toLowerCase();
  if (hat === 'top_hat') extraTop = 0.70;
  else if (hat === 'crown') extraTop = 0.48;
  else if (hat && hat !== 'none') extraTop = 0.36;
  else if (isBot) extraTop = 0.38;
  else if (ch && ch.hair_style && ch.hair_style !== 'bald') extraTop = 0.26;
  const badgeStr = String((ch && ch.badge_text) || '').trim();
  const hasBadge = Boolean(badgeStr && badgeStr.toLowerCase() !== 'none' && badgeStr.toLowerCase() !== 'null');
  if (hasBadge) extraTop = Math.max(extraTop, 0.62);
  const floatY = Math.max(0, Math.min(2.5, Number(ch && ch.float_y) || 0));
  const localTop = (headBaseY + headRad + extraTop) * 1.05;
  return {
    x: coordX,
    z: coordZ,
    halfWidth: 0.64 * ws,
    headTopY: floatY + localTop * ws,
    headCenterY: floatY + headBaseY * ws,
    feetY: floatY,
  };
}

function solveCameraFraming(cam, pose, boxes, focusIdx, aspect) {
  const out = {
    fov: pose.fov,
    pos: [pose.pos[0], pose.pos[1], pose.pos[2]],
    look: [pose.look[0], pose.look[1], pose.look[2]],
    rotZ: pose.rotZ,
  };
  if (!boxes || boxes.length === 0 || cam === 'top_down' || cam === 'desk_closeup') {
    return out;
  }
  const tightCams = new Set(['close_up', 'reaction_cut', 'dramatic_zoom', 'prop_zoom', 'impact_shake']);
  const wideCams = new Set(['wide_shot', 'establishing_crane', 'crane_pullback', 'low_angle']);
  const targetBoxes = (tightCams.has(cam) && boxes[focusIdx]) ? [boxes[focusIdx]] : boxes;
  // Tight close-ups guarantee >=5.5% top margin (NDC <= 0.89); medium ~24% sky; wide ~38%+ sky
  const maxNdcY = tightCams.has(cam) ? 0.88 : (wideCams.has(cam) ? 0.26 : 0.54);
  const maxNdcX = tightCams.has(cam) ? 0.84 : 0.86;
  const effAspect = aspect || (1080 / 1920);

  for (let it = 0; it < 6; it++) {
    _framingCam.fov = out.fov;
    _framingCam.aspect = effAspect;
    _framingCam.position.set(out.pos[0], out.pos[1], out.pos[2]);
    _framingCam.lookAt(out.look[0], out.look[1], out.look[2]);
    _framingCam.updateMatrixWorld(true);
    _framingCam.updateProjectionMatrix();

    let worstY = -9;
    let worstAbsX = 0;
    let minNdcX = 9;
    let maxNdcXSeen = -9;
    for (let bi = 0; bi < targetBoxes.length; bi++) {
      const bx = targetBoxes[bi];
      const pts = [
        [bx.x - bx.halfWidth, bx.headTopY, bx.z],
        [bx.x + bx.halfWidth, bx.headTopY, bx.z],
        [bx.x - bx.halfWidth, bx.headCenterY, bx.z],
        [bx.x + bx.halfWidth, bx.headCenterY, bx.z],
      ];
      for (let pi = 0; pi < pts.length; pi++) {
        _projVec.set(pts[pi][0], pts[pi][1], pts[pi][2]).project(_framingCam);
        if (_projVec.y > worstY) worstY = _projVec.y;
        const ax = Math.abs(_projVec.x);
        if (ax > worstAbsX) worstAbsX = ax;
        if (_projVec.x < minNdcX) minNdcX = _projVec.x;
        if (_projVec.x > maxNdcXSeen) maxNdcXSeen = _projVec.x;
      }
    }
    if (worstY <= maxNdcY && worstAbsX <= maxNdcX) break;

    const avgZ = targetBoxes.reduce((acc, b) => acc + b.z, 0) / targetBoxes.length;
    const distZ = Math.max(2.0, out.pos[2] - avgZ);
    if (worstY > maxNdcY) {
      const excessY = worstY - maxNdcY;
      const lift = Math.min(0.40, excessY * distZ * 0.14);
      out.look[1] += lift;
      out.pos[1] += lift * 0.40;
      out.pos[2] += excessY * distZ * 0.62 + 0.18;
    }
    if (worstAbsX > maxNdcX) {
      const midNdcX = (minNdcX + maxNdcXSeen) * 0.5;
      if (Math.abs(midNdcX) > 0.06) {
        const shiftX = midNdcX * distZ * 0.28;
        out.pos[0] += shiftX;
        out.look[0] += shiftX;
      }
      const spanExcess = Math.max(0, worstAbsX - maxNdcX);
      out.pos[2] += spanExcess * distZ * 0.72 + 0.25;
    }
  }
  return out;
}

function computeCameraPose(cam, opts) {
  const { focusX, focusZ, midX, driftX, trainClackY, normT, localSec, globalSec, cast, coords, speakerIdx, focusIdx, frameBoxes, staging, forceWide, camAge, globalFx, globalFxAge, aspect, primaryObjPos } = opts;
  const fBox = (frameBoxes && frameBoxes[focusIdx]) ? frameBoxes[focusIdx] : { x: focusX || 0, z: focusZ || 0, headCenterY: 1.40, headTopY: 2.15 };
  const targetX = fBox.x;
  const targetZ = fBox.z;
  const headY = fBox.headCenterY || 1.40;
  const groupMidX = midX != null ? midX : 0;

  const fastNorm = Math.max(normT, Math.min(1.0, localSec / 2.2));
  const smoothT = fastNorm * fastNorm * (3 - 2 * fastNorm);
  const breatheY = Math.sin(globalSec * 2.6) * 0.035;
  const hhX = Math.sin(globalSec * 19.0) * 0.012;
  const hhY = Math.cos(globalSec * 14.3) * 0.009;
  let fov = 40;
  let rotZ = Math.sin(globalSec * 1.45) * 0.009;
  let pos = [groupMidX + driftX * 0.75 + hhX, 1.85 + trainClackY + breatheY + hhY, (cast.length >= 3 ? 7.8 : 6.7) - smoothT * 0.35];
  let look = [groupMidX, 1.55, -0.4];

  if (staging === 'spy_balcony') {
    fov = 38; pos = sampleSplineCam([[groupMidX + 0.45, 2.35, 6.1], [groupMidX + 0.15, 2.18, 5.4], [groupMidX - 0.10, 2.05, 4.9]], smoothT); look = [groupMidX, 1.52, -0.8];
  } else if (cam === 'crane_pullback') {
    const pull = Math.min(1.0, (camAge != null ? camAge : localSec) / 1.4);
    const ePull = pull * pull * (3 - 2 * pull);
    fov = 44;
    pos = sampleSplineCam([[groupMidX + driftX * 0.3, 1.95, 6.8], [groupMidX + 1.1, 3.8, 10.2], [groupMidX + driftX * 0.5, 5.8, 13.0]], ePull);
    look = [groupMidX, 1.65 - ePull * 0.25, -3.2 * ePull - 0.4];
  } else if (cam === 'desk_closeup') {
    const dcX = (primaryObjPos && Array.isArray(primaryObjPos)) ? primaryObjPos[0] : groupMidX;
    const dcY = (primaryObjPos && Array.isArray(primaryObjPos)) ? primaryObjPos[1] : 1.25;
    const dcZ = (primaryObjPos && Array.isArray(primaryObjPos)) ? primaryObjPos[2] : -0.2;
    fov = 38; pos = sampleSplineCam([[dcX + 0.45, dcY + 2.1, dcZ + 4.1], [dcX + 0.15, dcY + 1.9, dcZ + 3.7], [dcX - 0.25, dcY + 1.8, dcZ + 3.45]], smoothT); look = [dcX, dcY, dcZ];
  } else if (cam === 'impact_shake') {
    const damp = Math.exp(-(camAge != null ? camAge : localSec) * 6.5);
    const sx = Math.sin(globalSec * 52.0) * 0.20 * damp;
    const sy = Math.cos(globalSec * 44.0) * 0.14 * damp;
    fov = 35;
    pos = [targetX + sx, headY + 0.14 + sy + trainClackY, targetZ + 4.35 - smoothT * 0.38];
    look = [targetX, headY - 0.08, targetZ];
    rotZ += sx * 0.08;
  } else if (cam === 'tracking_shot' || cam === 'handheld_shake') {
    const jx = cam === 'handheld_shake' ? Math.sin(globalSec * 28.0) * 0.07 : 0;
    const jy = cam === 'handheld_shake' ? Math.cos(globalSec * 23.0) * 0.05 : 0;
    fov = 38;
    const pCurve = sampleSplineCam([[groupMidX - 0.95, 1.95, 6.5], [groupMidX + 0.05, 1.82, 5.8], [groupMidX + 0.95, 1.92, 6.1]], smoothT);
    pos = [pCurve[0] + jx, pCurve[1] + jy + trainClackY, pCurve[2]];
    look = [groupMidX, 1.52, -0.3];
  } else if (cam === 'close_up' || cam === 'reaction_cut') {
    fov = 37;
    pos = [targetX + driftX * 0.24, headY + 0.08 + trainClackY + breatheY, targetZ + 4.95 - smoothT * 0.35];
    look = [targetX, headY - 0.22, targetZ];
  } else if (cam === 'over_shoulder' && cast.length > 1) {
    const fg = speakerIdx === 0 ? coords[1] : coords[0], bg = coords[speakerIdx];
    fov = 38;
    pos = sampleSplineCam([[fg[0] * 1.25, 2.08, 4.95], [fg[0] * 1.15, 2.02, 4.65], [fg[0] * 1.08, 1.96, 4.45]], smoothT);
    look = [bg[0] * 0.45, 1.55, bg[1]];
  } else if (cam === 'dutch_tilt') {
    fov = 40; pos = [groupMidX + driftX * 0.7, 1.82 + trainClackY, 6.2 - smoothT * 0.45]; look = [groupMidX, 1.52, 0]; rotZ = 0.082;
  } else if (cam === 'orbit_pan') {
    const ang = -0.36 + smoothT * 0.72; fov = 39;
    pos = [groupMidX + Math.sin(ang) * 6.8, 1.95 + Math.sin(smoothT * Math.PI) * 0.30 + trainClackY, Math.cos(ang) * 6.8]; look = [groupMidX, 1.52, -0.4];
  } else if (cam === 'establishing_crane') {
    fov = 44;
    pos = sampleSplineCam([[groupMidX - 1.2 + driftX, 4.4, 10.6], [groupMidX + 0.3, 3.1, 8.4], [groupMidX + driftX * 0.3, 2.05 + trainClackY, 6.9]], smoothT);
    look = [groupMidX, 1.60, -2.0 * (1 - smoothT * 0.55)];
  } else if (cam === 'dramatic_zoom') {
    const zPush = targetZ + 5.55 - 1.05 * smoothT;
    fov = 38 - 2 * smoothT;
    pos = [targetX + driftX * 0.18, headY + 0.06 + trainClackY + breatheY, zPush];
    look = [targetX, headY - 0.22, targetZ];
  } else if (cam === 'top_down') {
    fov = 42; pos = [Math.sin(smoothT * Math.PI) * 0.35, 5.2, 1.70 - smoothT * 0.30]; look = [0.0, 0.85, -0.45];
  } else if (cam === 'prop_zoom') {
    if (primaryObjPos && Array.isArray(primaryObjPos)) {
      fov = 38;
      pos = [primaryObjPos[0] + 0.45, primaryObjPos[1] + 0.55 + breatheY, primaryObjPos[2] + 3.45 - smoothT * 0.35];
      look = [primaryObjPos[0], primaryObjPos[1], primaryObjPos[2]];
    } else {
      fov = 36;
      pos = [targetX + 0.35, headY + 0.08 + breatheY, targetZ + 4.55 - smoothT * 0.35];
      look = [targetX + 0.22, headY - 0.22, targetZ + 0.15];
    }
  } else if (cam === 'low_angle') {
    fov = 44; pos = [groupMidX + 0.30 + driftX * 0.35, 0.95 + trainClackY, 6.8 - smoothT * 0.40]; look = [groupMidX, 2.15, -2.0];
  } else if (cam === 'wide_shot') {
    fov = 46; pos = [groupMidX + Math.sin(localSec * 0.9) * 0.55, 2.15 + trainClackY + breatheY, forceWide ? 9.4 : (8.6 - smoothT * 0.50)]; look = [groupMidX, 1.72, -3.0];
  } else {
    const punch = easeOutBack(Math.min(1.0, localSec / 0.24));
    const baseZ = cast.length >= 3 ? 7.6 : 6.6;
    pos = [groupMidX + driftX * 0.85, 1.84 + trainClackY + breatheY, baseZ - smoothT * 0.45 - (punch - 1.0) * 0.16];
    look = [groupMidX, 1.50, -0.35];
  }
  if (globalFx === 'shake' && globalFxAge != null && globalFxAge < 0.55) {
    const gd = Math.exp(-globalFxAge * 6.5);
    pos[0] += Math.sin(globalSec * 50.0) * 0.16 * gd;
    pos[1] += Math.cos(globalSec * 44.0) * 0.12 * gd;
    rotZ += Math.sin(globalSec * 46.0) * 0.025 * gd;
  }
  return solveCameraFraming(cam, { fov, pos, look, rotZ }, frameBoxes, focusIdx, aspect);
}

function populateStageGroup(group, settingName, themeName, paletteName, weather, beat, localSec, beatDur, mouthOpen, globalSec, castSubset, toDispose, forceWide) {
  clearGroupEphemera(group);
  const ws = beat && beat.world_spec ? beat.world_spec : null;
  const resolvedSetting = resolveSettingName(settingName);
  const isOutdoor = ws
    ? ((ws.room_type || '').toLowerCase() === 'outdoor_street')
    : ['city_avenue', 'cafe_street', 'village_square', 'field_greenery', 'medieval_bridge', 'outback_plains', 'ocean_ship', 'snowy_rails', 'space_cosmos'].includes(resolvedSetting);
  let effWeather = (weather || 'auto').toLowerCase();
  if (effWeather === 'auto' && resolvedSetting === 'snowy_rails') effWeather = 'snow';
  const showDayClouds = isOutdoor && paletteName !== 'noir_night' && paletteName !== 'tension_red' && effWeather !== 'snow' && effWeather !== 'none';

  const sProf = beat && beat.style_profile ? beat.style_profile : null;
  const rqMode = (sProf && sProf.render_quality) ? sProf.render_quality : 'balanced';
  setSkyAndLight(paletteName, sunLight, ambLight, rimLight, stageSpot, sProf);
  const { world, animItems } = ws ? buildProceduralWorld(ws, themeName || 'default', rqMode) : buildWorld(resolvedSetting, themeName || 'default', rqMode);
  animItems.forEach((it) => {
    if (it.type === 'cloud') {
      it.mesh.visible = showDayClouds;
      it.mesh.position.x = ((it.baseX + globalSec * it.speed + 22) % 44) - 22;
    }
    else if (it.type === 'car') it.mesh.position.x = (((globalSec * it.speed + 18) % 36) - 18);
    else if (it.type === 'spin') it.mesh.rotation.z = globalSec * 0.8;
    else if (it.type === 'sway') it.mesh.position.y = it.baseY + Math.sin(globalSec * 2) * 0.12;
    else if (it.type === 'wave') it.mesh.position.y = -0.4 + Math.sin(globalSec * 3) * 0.18;
  });
  group.add(world);

  // Ricks-Clips Atmospheric Depth: volumetric spotlight cones + warm-vs-cool wet floor sheen + skyline silhouettes
  const isMoodyOrNight = (paletteName === 'noir_night' || paletteName === 'tension_red' || effWeather === 'rain');
  if (!isOutdoor || isMoodyOrNight) {
    const beamCol = isMoodyOrNight ? 0x7dd3fc : 0xfef3c7;
    const beamMat = new THREE.MeshBasicMaterial({
      color: beamCol, transparent: true, opacity: isMoodyOrNight ? 0.105 : 0.075,
      blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide,
    });
    const beamCone = new THREE.Mesh(new THREE.ConeGeometry(2.9, 6.4, 16, 1, true), beamMat);
    beamCone.position.set(0, 3.25, -0.35);
    group.add(beamCone);
  }
  if (isMoodyOrNight && isOutdoor) {
    const wetSheen = new THREE.Mesh(
      new THREE.PlaneGeometry(14, 9),
      new THREE.MeshBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.09, blending: THREE.AdditiveBlending, depthWrite: false })
    );
    wetSheen.rotation.x = -Math.PI / 2;
    wetSheen.position.set(-1.6, 0.025, -2.5);
    group.add(wetSheen);
  }
  if (isOutdoor && resolvedSetting !== 'space_cosmos' && !ws) {
    const skySilMat = new THREE.MeshBasicMaterial({ color: isMoodyOrNight ? 0x0f172a : 0x64748b, transparent: true, opacity: 0.42 });
    [[-10, 5.2, -32, 2.8, 10.4], [-4.5, 6.8, -34, 2.2, 13.6], [3.8, 5.8, -33, 2.6, 11.6], [9.5, 4.6, -31, 2.9, 9.2]].forEach(([sx, sy, sz, sw, sh]) => {
      const sil = new THREE.Mesh(new THREE.BoxGeometry(sw, sh, 1.2), skySilMat);
      sil.position.set(sx, sy, sz);
      group.add(sil);
    });
  }

  // Subtle floating dust/spark motes for cinematic 3D depth (obeys fast/balanced/rich quality budget)
  const rqMotes = (sProf && sProf.render_quality === 'fast') ? 10 : ((sProf && sProf.render_quality === 'rich') ? 24 : 18);
  const dustColStr = (sProf && sProf.palette_spec && sProf.palette_spec.rim) ? sProf.palette_spec.rim : null;
  const dustCol = dustColStr || ((paletteName === 'noir_night' || paletteName === 'ocean_breeze') ? 0x93c5fd : 0xfef08a);
  const dustMat = new THREE.MeshBasicMaterial({ color: dustCol, transparent: true, opacity: 0.42 });
  const dustGeo = new THREE.SphereGeometry(0.032, 5, 5);
  for (let di = 0; di < rqMotes; di++) {
    const mote = new THREE.Mesh(dustGeo, dustMat);
    const seed = di * 1.73;
    const mx = Math.sin(seed * 3.1 + globalSec * 0.35) * 4.5;
    const my = 0.6 + ((di * 0.43 + globalSec * (0.28 + (di % 3) * 0.08)) % 4.2);
    const mz = -4.0 + (di % 6) * 1.15;
    mote.position.set(mx, my, mz);
    group.add(mote);
  }

  const crowdCount = Math.max(0, Math.min(6, beat.bg_crowd != null ? beat.bg_crowd : 2));
  if (resolvedSetting !== 'space_cosmos' && crowdCount > 0) {
    for (let ni = 0; ni < crowdCount; ni++) {
      group.add(buildNpcActor(ni, globalSec, resolvedSetting, beat.action, beat.narration));
    }
  }

function inferStoryObjectsFromBeat(beat) {
  const txt = `${beat.caption || ''} ${beat.visual_query || ''} ${beat.headline || ''} ${beat.prop_text || ''} ${beat.narration || ''}`.toLowerCase();
  const out = [];
  if (/(emu|ostrich|flock|bird|ईमू|पक्षी)/.test(txt)) out.push('emu');
  if (/(farm|wheat|crop|harvest|field|खेत|फसल)/.test(txt)) out.push('wheat_crop');
  if (/(army|soldier|gun|military|jeep|truck|convoy|tank|आर्मी|फौज)/.test(txt)) out.push('army_truck');
  if (/(television|\btv\b|broadcast)/.test(txt)) out.push('television');
  if (/(doorbell|intercom|ring cam)/.test(txt)) out.push('doorbell_camera');
  if (/(lottery|ticket|voucher)/.test(txt)) out.push('lottery_ticket');
  if (/(projector|presentation|slides)/.test(txt)) out.push('projector');
  if (/(delivery|backpack|parcel|courier)/.test(txt)) out.push('delivery_bag');
  if (/(phone|smartphone|mobile|call|ringing)/.test(txt)) out.push('smartphone');
  if (/(danc|plague|plaza|square|fountain|नाच|डांस)/.test(txt)) out.push('fountain');
  return out.slice(0, 3);
}

  const rawShotType = forceWide ? 'character_scene' : (beat.shot_type || 'character_scene');
  // Never replace story action with flat yellow/blue poster boxes (cutaway_tag / cutaway_sign)
  const shotType = (rawShotType === 'cutaway_tag' || rawShotType === 'cutaway_sign') ? 'character_scene' : rawShotType;
  const rawObjs = Array.isArray(beat.story_objects) ? beat.story_objects : [];
  const storyObjs = rawObjs.length ? rawObjs : inferStoryObjectsFromBeat(beat);
  const meshObjs = storyObjs.filter((s) => !String(s).toLowerCase().includes('zoom_reticle'));

  if (shotType !== 'character_scene') {
    meshObjs.slice(0, 2).forEach((objName, oi) => {
      const m = buildStoryObject(objName, globalSec, localSec);
      m.position.set(oi === 0 ? -1.4 : 1.4, 0, -1.8);
      group.add(m);
    });
    const cut = makeCutawayRig(shotType, beat.prop_text, beat.headline, beat.subtext, localSec);
    group.add(cut.rig);
    toDispose.push(...cut.disposable);
    const zoom = 1.0 - 0.12 * Math.min(1.0, localSec / Math.max(0.5, beatDur));
    camera.fov = 38; camera.updateProjectionMatrix();
    const shake = (shotType === 'cutaway_document' && localSec >= 0.18 && localSec <= 0.32) ? Math.sin(localSec * 90) * 0.08 : 0;
    if (shotType === 'cutaway_document' || shotType === 'cutaway_blueprint') { camera.position.set(0.2 + shake, 4.35 + shake, 4.45 * zoom); camera.lookAt(0, 1.32, 0.15); }
    else if (shotType === 'cutaway_sign') { camera.position.set(0.4 + Math.sin(localSec * 1.4) * 0.18, 2.2, 7.6 * zoom); camera.lookAt(0, 3.1, 0.2); }
    else { camera.position.set(0.25 + Math.sin(localSec * 1.2) * 0.2, 2.55, 8.2 * zoom); camera.lookAt(0, 2.3, 0.35); }
    return { isOutdoor, effWeather };
  }

  let cast = Array.isArray(castSubset) ? castSubset : [];
  if (cast.length === 0 && (rawShotType === 'cutaway_tag' || rawShotType === 'cutaway_sign')) {
    cast = [{ name: 'Witness', hat: 'none', hair_style: 'short', skin_tone: 'warm', outfit_color: '#1d4ed8', shirt_style: 'casual', accessory: 'none', body_build: 'average' }];
  }
  const staging = forceWide ? 'hero_solo' : (beat.staging || 'dialogue_pair');
  let coords = cast.length <= 1 ? [[0, 0]] : (cast.length === 2 ? [[-0.90, 0.25], [0.90, -0.15]] : [[-1.15, -0.25], [0, 0.4], [1.15, -0.25]]);
  let objCoords = cast.length <= 1 ? [[1.45, -1.15], [-1.45, -1.15], [0, -1.85]] : [[-1.75, -1.65], [1.75, -1.65], [0, -2.05]];

  if (staging === 'spy_balcony') { coords = cast.length >= 2 ? [[-1.55, 0.85], [0.75, -1.65]] : [[0.75, -1.65]]; objCoords = [[0.25, -1.35], [0.95, -0.95], [0.35, -0.95]]; }
  else if (staging === 'bed_danger') { coords = cast.length >= 2 ? [[-1.45, 0.4], [1.55, -0.5]] : [[-1.45, 0.4]]; objCoords = [[0.2, 0.0], [0.2, 0.0], [0.2, 0.3]]; }
  else if (staging === 'desk_work') { coords = cast.length >= 2 ? [[-0.7, -0.35], [1.45, 0.2]] : [[-0.25, -0.45]]; objCoords = [[0.72, 0.38], [-1.55, -0.55], [0, -1.45]]; }
  else if (staging === 'money_harvest') { coords = cast.length >= 2 ? [[-1.15, 0.35], [1.45, 0.35]] : [[-1.05, 0.35]]; objCoords = [[0.45, -0.4], [-0.3, 0.6]]; }
  else if (staging === 'center_object') { coords = cast.length >= 2 ? [[-1.15, 0.1], [1.15, 0.1]] : [[-0.85, 0.25]]; objCoords = [[0.55, 0.15], [0, -0.8]]; }
  else if (staging === 'dramatic_reveal') { coords = cast.length >= 2 ? [[-1.35, 0.25], [1.35, 0.25]] : [[-1.05, 0.35]]; objCoords = [[0.0, -0.35], [-1.3, -1.5], [1.3, -1.5]]; }
  else if (staging === 'sky_flyover') { coords = cast.length >= 2 ? [[-0.95, 0.55], [0.95, 0.55]] : [[0.0, 0.55]]; objCoords = [[0.0, -3.2], [-1.6, -4.4], [1.6, -4.4]]; }
  else if (staging === 'vehicle_move') { coords = cast.length >= 2 ? [[-1.45, 0.65], [1.45, 0.65]] : [[-1.35, 0.65]]; objCoords = [[0.0, -1.45], [-1.8, -2.4], [1.8, -2.4]]; }
  else if (staging === 'crowd_march') { coords = cast.length >= 2 ? [[-1.25, 0.15], [0.45, -0.35]] : [[-0.6, 0.15]]; objCoords = [[1.5, -1.6], [-1.6, -1.8], [0, -2.2]]; }
  else if (staging === 'chase') { coords = cast.length >= 2 ? [[-1.35, 0.2], [0.25, -0.1]] : [[-0.8, 0.2]]; objCoords = [[1.6, -1.5], [-1.6, -1.5], [0, -2.1]]; }

  const normT = Math.min(1.0, localSec / Math.max(0.5, beatDur));

  const placedObjects = [];
  let customPropCount = 0;
  if (!forceWide) {
    const customList = (Array.isArray(beat.custom_props) ? beat.custom_props : []).slice(0, 12);
    customList.forEach((cp) => { group.add(buildCustomProp(cp, globalSec)); customPropCount++; });
    const beatObjMeta = {
      propText: beat.prop_text || beat.headline || beat.stat_value || '',
      customCount: customList.length,
    };
    meshObjs.slice(0, 3).forEach((objName, oi) => {
      const m = buildStoryObject(objName, globalSec, localSec, beatObjMeta);
      const pos = objCoords[oi % objCoords.length];
      let oy = 0, ox = pos[0], oz = pos[1];
      if (staging === 'sky_flyover') {
        oy = 3.1 + oi * 0.65 + Math.sin(globalSec * 3.0 + oi) * 0.18;
        ox = -3.4 + normT * 6.8 + (oi - 1) * 1.1;
        m.rotation.z = -0.10;
      } else if (staging === 'vehicle_move') {
        ox = -2.4 + normT * 4.8 + oi * 1.4;
        oy = Math.abs(Math.sin(globalSec * 9.0 + oi)) * 0.04;
      } else if (staging === 'dramatic_reveal' && oi === 0) {
        const popS = Math.min(1.0, localSec / 0.28);
        const s = 0.72 + 0.28 * easeOutBack(popS);
        m.scale.multiplyScalar(s);
      }
      m.position.set(ox, oy, oz);
      group.add(m);
      placedObjects.push({ name: objName, mesh: m, sockets: (m.userData && m.userData.sockets) || null });
    });
  }

  const cueState = resolveCueState(beat, localSec, cast.length);
  const isDialogue = (cueState.speakMode || 'narrator') === 'dialogue';
  const speakerIdx = cueState.speakerIdx;

  const actorXs = [];
  cast.slice(0, 3).forEach((ch, idx) => {
    const ast = cueState.actorStates[idx] || { action: 'talk', prevAction: null, mood: 'deadpan', prop: 'none', propFx: '', cueAge: localSec, cueBlend: 1.0 };
    const spk = isDialogue && idx === speakerIdx;
    const act = (staging === 'spy_balcony' && idx === 1 && !ast.prevAction)
      ? 'water_plant'
      : ((staging === 'chase' && ast.action === 'talk') ? 'run'
      : ((staging === 'crowd_march' && ast.action === 'talk') ? 'walk' : ast.action));
    const cPos = coords[idx % coords.length] || [0, 0];
    const otherX = cast.length > 1 ? (cPos[0] < 0 ? 1 : -1) : 0;
    const moveX = (act === 'walk' || act === 'run' || act === 'sneak') ? ((normT - 0.5) * (act === 'run' ? 1.6 : 0.9)) : 0;
    const lungeX = act === 'thrust' ? (cPos[0] < 0 ? 0.35 : -0.35) * Math.sin(Math.min(Math.PI, ast.cueAge * 7.5)) : 0;
    const actorX = cPos[0] + moveX + lungeX;
    actorXs[idx] = actorX;
    const actor = buildCharacter(ch, {
      isSpeaking: spk,
      partnerSpeaking: isDialogue && !spk,
      mouthOpen: spk ? mouthOpen : 0.0,
      mood: ast.mood,
      action: act,
      lookUp: staging === 'sky_flyover',
      prevAction: ast.prevAction,
      cueAge: ast.cueAge,
      cueBlend: ast.cueBlend,
      prop: ast.prop,
      propText: (beat.prop_text || beat.headline || beat.stat_value || '').slice(0, 24),
      propFx: ast.propFx,
      lookDir: spk ? (cast.length > 1 ? otherX * 0.35 : 0) : otherX,
      turnY: (act === 'walk' || act === 'run') ? 0.55 : (staging === 'spy_balcony' && idx === 0 ? -2.55 : (cast.length > 1 ? (cPos[0] < 0 ? 0.34 : -0.34) : 0)),
      gt: globalSec + idx * 0.7,
      lt: localSec,
      noEntryPop: Boolean(beat.is_beat_zero || beat.beat_id === 'beat_1'),
      animateOnTwos: beat.animate_on_twos !== false,
      visemeOverride: (spk && beat._viseme != null) ? beat._viseme : -1,
      stressAge: beat._stressAge != null ? beat._stressAge : 9.0,
      seedKey: `${beat.beat_id || 'b'}_${idx}`,
    });
    toDispose.push(...actor.disposableTextures);
    const floatY = Math.max(0, Math.min(2.5, Number(ch.float_y) || 0));
    const hoverOffset = floatY > 0 ? floatY + Math.sin(globalSec * 3.2 + idx * 1.3) * 0.12 : 0;
    let finalX = actorX;
    let finalY = hoverOffset;
    let finalZ = cPos[1];
    const desiredSocket = act === 'drive' ? 'driver_seat' : ((act === 'sit' || act === 'type') ? 'seat' : (act === 'open_door' ? 'door_handle' : null));
    if (desiredSocket && idx === 0 && placedObjects.length) {
      const targetObj = placedObjects.find((po) => po.sockets && Array.isArray(po.sockets[desiredSocket]));
      if (targetObj) {
        const sk = targetObj.sockets[desiredSocket];
        finalX = targetObj.mesh.position.x + sk[0] * targetObj.mesh.scale.x;
        finalY = Math.max(0, targetObj.mesh.position.y + sk[1] * targetObj.mesh.scale.y - 0.55);
        finalZ = targetObj.mesh.position.z + sk[2] * targetObj.mesh.scale.z;
        if (sk[3]) actor.root.rotation.y = sk[3];
      }
    }
    actor.root.position.set(finalX, finalY, finalZ);
    actorXs[idx] = finalX;
    group.add(actor.root);
    const contactShadow = new THREE.Mesh(
      new THREE.CircleGeometry(0.46, 16),
      new THREE.MeshBasicMaterial({ color: 0x090d16, transparent: true, opacity: 0.26, depthWrite: false })
    );
    contactShadow.rotation.x = -Math.PI / 2;
    contactShadow.position.set(finalX, 0.015, finalZ);
    group.add(contactShadow);
  });

  const isBeatZero = Boolean(beat.is_beat_zero || beat.beat_id === 'beat_1');
  if (!isBeatZero && cueState.globalFx === 'flash' && cueState.globalFxAge < 0.067) {
    const flash = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.65 * (1.0 - cueState.globalFxAge * 8.0)),
      toonMat(0xfef08a, { emissive: 0xfacc15, emissiveIntensity: 1.0 })
    );
    flash.position.set(0, 1.55, 0.65); flash.rotation.y = globalSec * 12;
    group.add(flash);
  }

  let cam = forceWide ? 'wide_shot' : cueState.cam;
  let prevCam = forceWide ? 'wide_shot' : cueState.prevCam;
  if (isBeatZero && ['wide_shot', 'establishing_crane', 'crane_pullback', 'top_down'].includes(cam)) {
    cam = 'dramatic_zoom';
    prevCam = 'dramatic_zoom';
  } else if (cam === 'wide_shot' && localSec >= 1.5) {
    cam = 'close_up';
  }
  beat._activeCam = cam;
  beat._globalFx = cueState.globalFx;
  beat._globalFxAge = cueState.globalFxAge;
  const focusIdx = cam === 'reaction_cut' && cast.length > 1 ? (speakerIdx === 0 ? 1 : 0) : speakerIdx;
  const frameBoxes = cast.slice(0, 3).map((ch, idx) => {
    const cPos = coords[idx % coords.length] || [0, 0];
    return getCharacterFrameBox(ch, actorXs[idx] != null ? actorXs[idx] : cPos[0], cPos[1]);
  });
  const focusX = (frameBoxes[focusIdx]) ? frameBoxes[focusIdx].x : 0;
  const focusZ = (frameBoxes[focusIdx]) ? frameBoxes[focusIdx].z : 0;
  const midX = frameBoxes.length ? (frameBoxes.reduce((acc, b) => acc + b.x, 0) / frameBoxes.length) : 0;
  const driftX = Math.sin(localSec * 1.3) * 0.12;
  const trainClackY = resolvedSetting === 'train_car' ? Math.sin(globalSec * 11.0) * 0.015 : 0;
  const primaryObjPos = (placedObjects && placedObjects.length > 0)
    ? [placedObjects[0].mesh.position.x, placedObjects[0].mesh.position.y + 0.72, placedObjects[0].mesh.position.z]
    : null;
  const camCtx = { focusX, focusZ, midX, driftX, trainClackY, normT, localSec, globalSec, cast, coords, speakerIdx, focusIdx, frameBoxes, staging, forceWide, camAge: cueState.camAge, globalFx: cueState.globalFx, globalFxAge: cueState.globalFxAge, aspect: camera.aspect, primaryObjPos };
  const curPose = computeCameraPose(cam, camCtx);
  const prevPose = (cueState.camBlend < 1.0 && prevCam !== cam) ? computeCameraPose(prevCam, camCtx) : curPose;
  const spPreset = SPRING_PRESETS[cam === 'dramatic_zoom' ? 'dramatic' : (cam === 'whip_left' ? 'whip' : (cam === 'impact_shake' ? 'punch' : 'smooth'))];
  const cb = springEase(cueState.camBlend, spPreset.stiffness, spPreset.damping);
  const lrp = (a, b) => a + (b - a) * cb;
  const sAge = beat._stressAge != null ? beat._stressAge : 9.0;
  const stressZoom = sAge < 0.25 ? Math.sin((sAge / 0.25) * Math.PI) * 3.0 : 0;

  const finalPose = solveCameraFraming(cam, {
    fov: Math.max(24, lrp(prevPose.fov, curPose.fov) - stressZoom),
    pos: [lrp(prevPose.pos[0], curPose.pos[0]), lrp(prevPose.pos[1], curPose.pos[1]), lrp(prevPose.pos[2], curPose.pos[2])],
    look: [lrp(prevPose.look[0], curPose.look[0]), lrp(prevPose.look[1], curPose.look[1]), lrp(prevPose.look[2], curPose.look[2])],
    rotZ: lrp(prevPose.rotZ, curPose.rotZ),
  }, frameBoxes, focusIdx, camera.aspect);

  camera.fov = finalPose.fov;
  camera.updateProjectionMatrix();
  camera.position.set(finalPose.pos[0], finalPose.pos[1], finalPose.pos[2]);
  camera.lookAt(finalPose.look[0], finalPose.look[1], finalPose.look[2]);
  camera.rotation.z = finalPose.rotZ;
  camera.updateMatrixWorld(true);
  const projectedActors = frameBoxes.map((bx) => {
    const tv = new THREE.Vector3(bx.x, bx.headTopY, bx.z).project(camera);
    const cv = new THREE.Vector3(bx.x, bx.headCenterY, bx.z).project(camera);
    const dist = Math.hypot(camera.position.x - bx.x, camera.position.y - bx.headCenterY, camera.position.z - bx.z);
    return {
      x: Number(cv.x.toFixed(3)),
      topY: Number(tv.y.toFixed(3)),
      centerY: Number(cv.y.toFixed(3)),
      dist: Number(dist.toFixed(3)),
      worldX: Number(bx.x.toFixed(3)),
      worldZ: Number(bx.z.toFixed(3)),
    };
  });
  return {
    isOutdoor,
    effWeather,
    activeCam: cam,
    camPos: [Number(camera.position.x.toFixed(3)), Number(camera.position.y.toFixed(3)), Number(camera.position.z.toFixed(3))],
    projectedActors,
    frameBoxes: frameBoxes.map((b) => ({ x: Number(b.x.toFixed(3)), z: Number(b.z.toFixed(3)), headTopY: Number(b.headTopY.toFixed(3)) })),
    objectCount: placedObjects.length + customPropCount,
  };
}

window.renderFrame = function(beat, localSec, beatDur, mouthOpen, globalSec, frameMeta) {
  if (frameMeta && typeof frameMeta === 'object') {
    beat._viseme = frameMeta.viseme;
    beat._stressAge = frameMeta.stressAge;
  }
  const toDispose = [];
  const split = beat.split_view;
  const storyObjs = Array.isArray(beat.story_objects) ? beat.story_objects : [];
  const wantsZoomHud = storyObjs.some((s) => String(s).toLowerCase().includes('zoom_reticle'));

  ctx.clearRect(0, 0, 1080, 1920);
  let lastMeta = { isOutdoor: false, effWeather: 'auto' };

  if (split && split.left_setting && split.right_setting) {
    // True Dual-Viewport Split-Screen Contrast Rendering (Left vs Right 3D World!)
    const cast = Array.isArray(beat.cast) ? beat.cast : [];
    const leftCast = cast.length >= 1 ? [cast[0]] : [];
    const rightCast = cast.length >= 2 ? [cast[1]] : [];

    camera.aspect = 540 / 1920;
    camera.updateProjectionMatrix();
    renderer.setScissorTest(true);

    renderer.setViewport(0, 0, 540, 1920);
    renderer.setScissor(0, 0, 540, 1920);
    populateStageGroup(activeGroup, split.left_setting, split.left_theme || 'gritty_slum', 'noir_night', beat.weather, beat, localSec, beatDur, mouthOpen, globalSec, leftCast, toDispose, true);
    renderer.render(scene, camera);

    renderer.setViewport(540, 0, 540, 1920);
    renderer.setScissor(540, 0, 540, 1920);
    lastMeta = populateStageGroup(activeGroup, split.right_setting, split.right_theme || 'luxury_gold', 'sunset_gold', beat.weather, beat, localSec, beatDur, mouthOpen, globalSec, rightCast, toDispose, true);
    renderer.render(scene, camera);

    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, 1080, 1920);
    camera.aspect = 1080 / 1920;
    camera.updateProjectionMatrix();
    ctx.drawImage(glCanvas, 0, 0);

    // Bold comic split divider + side badges
    ctx.save();
    ctx.fillStyle = INK; ctx.fillRect(534, 0, 12, 1920);
    ctx.fillStyle = '#facc15'; ctx.fillRect(538, 0, 4, 1920);
    [
      [split.left_label || 'BEFORE', 270, '#ef4444', '#ffffff'],
      [split.right_label || 'AFTER', 810, '#facc15', '#0f172a'],
    ].forEach(([txt, cxPos, bgCol, fgCol]) => {
      ctx.font = '900 34px "Nirmala UI", "Segoe UI", "Arial Black", Impact, sans-serif';
      const w = Math.min(460, ctx.measureText(String(txt).toUpperCase()).width + 48);
      ctx.fillStyle = bgCol; ctx.strokeStyle = INK; ctx.lineWidth = 6;
      ctx.beginPath(); ctx.roundRect(cxPos - w / 2, 180, w, 64, 14); ctx.fill(); ctx.stroke();
      ctx.fillStyle = fgCol; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(String(txt).toUpperCase(), cxPos, 214, w - 24);
    });
    ctx.restore();
  } else {
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, 1080, 1920);
    camera.aspect = 1080 / 1920;
    camera.updateProjectionMatrix();
    lastMeta = populateStageGroup(activeGroup, beat.setting, beat.arch_theme || 'default', beat.scene_palette || 'warm_day', beat.weather, beat, localSec, beatDur, mouthOpen, globalSec, beat.cast, toDispose, false);
    renderer.render(scene, camera);
    ctx.drawImage(glCanvas, 0, 0);
  }

  if (wantsZoomHud) {
    drawZoomHud(beat.prop_text || '100X ZOOM • REC', globalSec);
  }

  const sProf = beat && beat.style_profile ? beat.style_profile : null;
  drawAtmosphere(beat.scene_palette || 'warm_day', globalSec, lastMeta.effWeather, lastMeta.isOutdoor, sProf ? sProf.particle_type : '');

  // Genre color grade tint + perimeter vignette + bottom caption readability scrim
  const cGrade = (sProf && sProf.color_grade) ? sProf.color_grade : {};
  if (cGrade.tint_rgba) {
    ctx.fillStyle = cGrade.tint_rgba;
    ctx.fillRect(0, 0, 1080, 1920);
  }
  const vigCol = cGrade.vignette_rgba || 'rgba(18,10,24,0.42)';
  const radVig = ctx.createRadialGradient(540, 860, 460, 540, 920, 1220);
  radVig.addColorStop(0, 'rgba(0,0,0,0)');
  radVig.addColorStop(1, vigCol);
  ctx.fillStyle = radVig;
  ctx.fillRect(0, 0, 1080, 1920);
  const scrimCol = cGrade.bottom_scrim_rgba || 'rgba(12,8,18,0.38)';
  const vig = ctx.createLinearGradient(0, 1380, 0, 1920);
  vig.addColorStop(0, 'rgba(0,0,0,0)');
  vig.addColorStop(1, scrimCol);
  ctx.fillStyle = vig;
  ctx.fillRect(0, 1380, 1080, 540);

  // Keep Shorts frame clean like RicksClips3000 (no yellow HUD pill covering top of head)

  const effTrans = (beat.is_beat_zero || beat.beat_id === 'beat_1') ? 'cut' : (beat.transition || 'cut');
  drawCueEffectsOverlay(beat._activeCam || beat.camera, beat._globalFx, beat._globalFxAge, beat, localSec);
  drawPostPolish(globalSec, beat._activeCam || beat.camera, localSec);
  drawTransitionOverlay(effTrans, localSec);

  clearGroupEphemera(activeGroup);
  toDispose.forEach((t) => t.dispose());
  window.__lastStageMetrics = lastMeta;
};

window.captureFrameB64 = function() {
  return stageCanvas.toDataURL('image/jpeg', 0.90).slice(23);
};

window.checkBeatFramingAndPhysics = function(beat, beatDur) {
  const dur = Math.max(0.5, Number(beatDur) || 2.5);
  const fracs = [0.1, 0.5, 0.9];
  const errors = [];
  const sampleMetrics = [];
  for (let si = 0; si < fracs.length; si++) {
    const f = fracs[si];
    window.renderFrame(beat, f * dur, dur, 0.35, f * dur, { viseme: 2, stressAge: 9.0 });
    const m = window.__lastStageMetrics || {};
    sampleMetrics.push(m);
    const actors = Array.isArray(m.projectedActors) ? m.projectedActors : [];
    for (let ai = 0; ai < actors.length; ai++) {
      const a = actors[ai];
      if (Math.abs(a.x) > 0.92) errors.push('actor_clipped_x');
      if (a.topY > 0.93) errors.push('actor_head_clipped_top');
      if (a.centerY < -0.50) errors.push('actor_under_captions');
      if (a.dist < 1.45) errors.push('camera_too_close');
    }
    const boxes = Array.isArray(m.frameBoxes) ? m.frameBoxes : [];
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        const d = Math.hypot(boxes[i].x - boxes[j].x, boxes[i].z - boxes[j].z);
        if (d < 0.42) errors.push('actor_overlap');
      }
    }
  }
  const firstM = sampleMetrics[0] || {};
  const lastM = sampleMetrics[sampleMetrics.length - 1] || {};
  const cp1 = firstM.camPos || [0, 0, 0];
  const cp2 = lastM.camPos || [0, 0, 0];
  const camDelta = Math.hypot(cp2[0] - cp1[0], cp2[1] - cp1[1], cp2[2] - cp1[2]);
  const uniqErrors = Array.from(new Set(errors));
  const isBeatZero = Boolean(beat && (beat.is_beat_zero || beat.beat_id === 'beat_1'));
  let recommendedCamera = '';
  if (uniqErrors.length > 0) {
    const multiActor = Array.isArray(beat.cast) && beat.cast.length > 1;
    recommendedCamera = multiActor ? 'two_shot' : (isBeatZero ? 'dramatic_zoom' : 'wide_shot');
    if (beat.camera === recommendedCamera) {
      recommendedCamera = 'wide_shot';
    }
  }
  return {
    passed: uniqErrors.length === 0,
    errors: uniqErrors,
    recommendedCamera,
    camDelta: Number(camDelta.toFixed(3)),
    hasMotion: camDelta > 0.012 || ((lastM.objectCount || 0) > 0),
    actorCount: (lastM.projectedActors || []).length,
    objectCount: lastM.objectCount || 0,
  };
};
</script>
</body>
</html>
"""

CARTOON_STAGE_HTML = _STAGE_BODY.replace(
    "__THREE_SCRIPT__",
    f"<script>{_THREE_JS_SRC}</script>" if _THREE_JS_SRC else "",
).replace(
    "__GLTF_LOADER_SCRIPT__",
    f"<script>{_GLTF_LOADER_SRC}</script>" if _GLTF_LOADER_SRC else "",
)


class CartoonRenderer:
    """Renders 30fps animated 3D cel-shaded cartoon storytelling clips piped straight to FFmpeg."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ffmpeg = settings.resolve_ffmpeg()

    @staticmethod
    def _launch_browser(playwright_ctx):
        import sys

        gl_args = (
            ["--use-gl=angle", "--use-angle=d3d11", "--enable-webgl", "--ignore-gpu-blocklist"]
            if sys.platform == "win32"
            else ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"]
        )
        try:
            return playwright_ctx.chromium.launch(headless=True, args=gl_args)
        except Exception:
            return playwright_ctx.chromium.launch(headless=True)

    @staticmethod
    def _build_stage_preload(script: VideoScript) -> tuple[dict[str, str], dict[str, dict[str, list[float]]]]:
        from creatoros.asset_library import find_cached_glb, get_model_sockets

        glb_payload: dict[str, str] = {}
        socket_payload: dict[str, dict[str, list[float]]] = {}
        for sb in script.beats:
            for obj_name in getattr(sb, "story_objects", []) or []:
                k = str(obj_name).strip().lower().replace(" ", "_")
                if k and k not in glb_payload:
                    gpath = find_cached_glb(obj_name)
                    if gpath is not None:
                        try:
                            glb_payload[k] = base64.b64encode(gpath.read_bytes()).decode("ascii")
                            sk = get_model_sockets(obj_name)
                            if sk:
                                socket_payload[k] = sk
                        except Exception:
                            pass
        return glb_payload, socket_payload

    def _build_style_profile_payload(self, script: VideoScript) -> dict[str, Any]:
        from creatoros.style_profiles import get_style_profile, select_style_profile

        active_profile = (
            get_style_profile(getattr(script, "style_profile", ""))
            or select_style_profile(script.topic)
        )
        return {
            "profile_id": active_profile.profile_id,
            "palette_spec": active_profile.palette_spec,
            "lighting": active_profile.lighting,
            "color_grade": active_profile.color_grade,
            "particle_type": active_profile.particle_type,
            "weather": active_profile.weather,
            "render_quality": str(getattr(self.settings, "render_quality", "balanced") or "balanced"),
        }

    def _build_beat_payload(
        self,
        sb: Any,
        ab: AlignedBeat,
        b_idx: int,
        profile_payload: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "beat_id": sb.beat_id,
            "is_beat_zero": b_idx == 0,
            "animate_on_twos": bool(getattr(self.settings, "animate_on_twos", True)),
            "scene_type": sb.scene_type.value,
            "headline": sb.headline,
            "subtext": sb.subtext,
            "stat_value": sb.stat_value,
            "stat_label": sb.stat_label,
            "setting": sb.setting,
            "arch_theme": sb.arch_theme,
            "shot_type": sb.shot_type,
            "prop_text": sb.prop_text,
            "scene_palette": sb.scene_palette,
            "weather": sb.weather,
            "style_profile": profile_payload,
            "transition": "cut" if b_idx == 0 else sb.transition,
            "staging": sb.staging,
            "speak_mode": sb.speak_mode,
            "split_view": sb.split_view.model_dump() if sb.split_view else None,
            "story_objects": sb.story_objects,
            "custom_props": [p.model_dump() for p in sb.custom_props],
            "world_spec": sb.world_spec.model_dump() if sb.world_spec else None,
            "bg_crowd": sb.bg_crowd,
            "camera": sb.camera,
            "mood": sb.mood,
            "action": sb.action,
            "prop": sb.prop,
            "active_speaker": sb.active_speaker,
            "cast": [c.model_dump() for c in sb.cast],
            "cues": [c.model_dump(mode="json") for c in (ab.cues or [])],
        }

    def render_keyframes_preview(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        visuals_dir: Path,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> dict[str, Any]:
        """Render 2 still keyframes per beat + run WebGL physics/framing check BEFORE full MP4 encoding."""
        from playwright.sync_api import sync_playwright

        visuals_dir.mkdir(parents=True, exist_ok=True)
        beat_map = {b.beat_id: b for b in script.beats}
        width, height = self.settings.dimensions(aspect_ratio.value)
        glb_payload, socket_payload = self._build_stage_preload(script)
        profile_payload = self._build_style_profile_payload(script)
        physics_reports: list[dict[str, Any]] = []
        auto_repaired_cameras: list[str] = []

        with sync_playwright() as p:
            browser = self._launch_browser(p)
            context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
            page = context.new_page()
            page.set_content(CARTOON_STAGE_HTML, wait_until="load")
            if glb_payload:
                page.evaluate(f"window.preloadGlbAssets({json.dumps(glb_payload)}, {json.dumps(socket_payload)})")
            warm_beat = json.dumps({
                "beat_id": "warmup",
                "setting": "apartment_room",
                "shot_type": "character_scene",
                "scene_palette": "warm_day",
                "camera": "close_up",
                "transition": "cut",
                "action": "talk",
                "mood": "excited",
                "is_beat_zero": True,
                "cast": [{"name": "Warm", "outfit_color": "#2563eb"}],
            })
            for _ in range(2):
                page.evaluate(f"(() => {{ window.renderFrame({warm_beat}, 0.0, 2.0, 0.2, 0.0); return window.captureFrameB64(); }})()")

            try:
                total_beats = len(aligned_beats)
                for b_idx, ab in enumerate(aligned_beats):
                    sb = beat_map[ab.beat_id]
                    if progress_cb:
                        progress_cb(b_idx, max(1, total_beats), f"Pre-render gate & still {b_idx + 1}/{total_beats} ({sb.setting})")
                    beat_payload = self._build_beat_payload(sb, ab, b_idx, profile_payload)
                    beat_json = json.dumps(beat_payload)
                    phys = page.evaluate(f"window.checkBeatFramingAndPhysics({beat_json}, {ab.duration_sec:.4f})")
                    if not phys.get("passed") and phys.get("recommendedCamera"):
                        rec_cam = str(phys["recommendedCamera"])
                        if rec_cam and rec_cam != sb.camera:
                            sb.camera = rec_cam
                            auto_repaired_cameras.append(f"{ab.beat_id}:{rec_cam}")
                            beat_payload = self._build_beat_payload(sb, ab, b_idx, profile_payload)
                            beat_json = json.dumps(beat_payload)
                            phys = page.evaluate(f"window.checkBeatFramingAndPhysics({beat_json}, {ab.duration_sec:.4f})")
                    physics_reports.append({"beat_id": ab.beat_id, **phys})

                    t_early = min(0.25, max(0.05, ab.duration_sec * 0.18))
                    t_mid = max(0.25, ab.duration_sec * 0.50)
                    for suffix, t_sec, mouth in [("_kf_early.jpg", t_early, 0.28), ("_keyframe.jpg", t_mid, 0.48)]:
                        js_expr = (
                            f"(() => {{ window.renderFrame({beat_json}, {t_sec:.4f}, {ab.duration_sec:.4f}, {mouth:.2f}, "
                            f"{(ab.start_sec + t_sec):.4f}, {{viseme: 2, stressAge: 9.0}}); return window.captureFrameB64(); }})()"
                        )
                        b64 = page.evaluate(js_expr)
                        (visuals_dir / f"{ab.beat_id}{suffix}").write_bytes(base64.b64decode(b64))
            finally:
                browser.close()

        return {
            "passed": all(r.get("passed", True) for r in physics_reports),
            "physics_reports": physics_reports,
            "auto_repaired_cameras": auto_repaired_cameras,
        }

    def render_beats(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        visuals_dir: Path,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> list[AlignedBeat]:
        from playwright.sync_api import sync_playwright

        visuals_dir.mkdir(parents=True, exist_ok=True)
        fps = self.settings.default_fps
        total_dur = max(0.5, aligned_beats[-1].end_sec)
        from creatoros.aligner import build_lip_sync_and_stress_track

        rms_frames = compute_frame_rms(
            narration_wav,
            fps=fps,
            total_duration=total_dur,
            aligned_beats=aligned_beats,
        )
        mouth_env, viseme_frames, stress_ages = build_lip_sync_and_stress_track(
            aligned_beats,
            rms_frames,
            fps=fps,
        )

        beat_map = {b.beat_id: b for b in script.beats}
        enc_args = h264_encoder_args(self.ffmpeg, cq=20)
        width, height = self.settings.dimensions(aspect_ratio.value)
        total_frames = sum(max(2, int(round(ab.duration_sec * fps))) for ab in aligned_beats)
        done_frames = 0

        glb_payload, socket_payload = self._build_stage_preload(script)

        with sync_playwright() as p:
            browser = self._launch_browser(p)
            context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)

            def _open_stage_page():
                pg = context.new_page()
                pg.set_content(CARTOON_STAGE_HTML, wait_until="load")
                if glb_payload:
                    pg.evaluate(f"window.preloadGlbAssets({json.dumps(glb_payload)}, {json.dumps(socket_payload)})")
                warm_beat = json.dumps({
                    "beat_id": "warmup",
                    "setting": "apartment_room",
                    "shot_type": "character_scene",
                    "scene_palette": "warm_day",
                    "camera": "close_up",
                    "transition": "cut",
                    "action": "talk",
                    "mood": "excited",
                    "is_beat_zero": True,
                    "cast": [{"name": "Warm", "outfit_color": "#2563eb"}],
                })
                for _ in range(2):
                    pg.evaluate(f"(() => {{ window.renderFrame({warm_beat}, 0.0, 2.0, 0.2, 0.0); return window.captureFrameB64(); }})()")
                return pg

            page = _open_stage_page()

            try:
                profile_payload = self._build_style_profile_payload(script)
                total_beats = len(aligned_beats)
                for b_idx, ab in enumerate(aligned_beats):
                    sb = beat_map[ab.beat_id]
                    if progress_cb:
                        progress_cb(done_frames, total_frames, f"Rendering scene {b_idx + 1}/{total_beats} ({sb.setting})")
                    out_mp4 = visuals_dir / f"{ab.beat_id}.mp4"
                    beat_payload = self._build_beat_payload(sb, ab, b_idx, profile_payload)

                    n_frames = max(2, int(round(ab.duration_sec * fps)))
                    cmd = [
                        str(self.ffmpeg),
                        "-y",
                        "-loglevel",
                        "error",
                        "-f",
                        "image2pipe",
                        "-vcodec",
                        "mjpeg",
                        "-framerate",
                        str(fps),
                        "-i",
                        "-",
                        "-t",
                        f"{ab.duration_sec:.3f}",
                        "-r",
                        str(fps),
                        *enc_args,
                        str(out_mp4),
                    ]
                    err_log = visuals_dir / f".{ab.beat_id}_ffmpeg.log"
                    with err_log.open("w", encoding="utf-8") as err_f:
                        proc = subprocess.Popen(
                            cmd,
                            stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL,
                            stderr=err_f,
                        )
                        assert proc.stdin is not None
                        beat_json = json.dumps(beat_payload)
                        for local_f in range(n_frames):
                            local_sec = local_f / float(fps)
                            global_sec = ab.start_sec + local_sec
                            global_f = min(len(mouth_env) - 1, max(0, int(round(global_sec * fps))))
                            mouth = mouth_env[global_f]
                            vis_i = viseme_frames[global_f]
                            st_age = stress_ages[global_f]
                            js_expr = f"(() => {{ window.renderFrame({beat_json}, {local_sec:.4f}, {ab.duration_sec:.4f}, {mouth:.3f}, {global_sec:.4f}, {{viseme: {vis_i}, stressAge: {st_age:.3f}}}); return {{ b64: window.captureFrameB64(), lost: window.getStageHealth().lost }}; }})()"
                            frame_res = page.evaluate(js_expr)
                            b64 = frame_res["b64"]
                            jpg_bytes = base64.b64decode(b64)
                            if frame_res.get("lost") or len(jpg_bytes) < 2800:
                                logger.warning("WebGL stage recovery triggered on %s frame %d; resetting browser stage.", ab.beat_id, local_f)
                                try:
                                    page.close()
                                except Exception:
                                    pass
                                page = _open_stage_page()
                                frame_res = page.evaluate(js_expr)
                                jpg_bytes = base64.b64decode(frame_res["b64"])
                            proc.stdin.write(jpg_bytes)
                            if local_f == (n_frames // 2):
                                (visuals_dir / f"{ab.beat_id}_keyframe.jpg").write_bytes(jpg_bytes)
                            done_frames += 1
                            if progress_cb and local_f > 0 and local_f % 15 == 0:
                                progress_cb(
                                    done_frames,
                                    total_frames,
                                    f"Rendering scene {b_idx + 1}/{total_beats} ({sb.setting} • frame {local_f + 1}/{n_frames})",
                                )

                        proc.stdin.close()
                        proc.wait(timeout=120)
                    if proc.returncode != 0:
                        err_txt = err_log.read_text(encoding="utf-8", errors="replace")[-600:]
                        raise RuntimeError(f"FFmpeg pipe failed for {ab.beat_id}: {err_txt}")
                    err_log.unlink(missing_ok=True)
                    ab.visual_path = str(out_mp4)
            finally:
                browser.close()
        return aligned_beats

    def render_cartoon_thumbnail(self, script: VideoScript, out_path: Path) -> Path:
        """Render a bright, expressive 3D cartoon thumbnail PNG."""
        from playwright.sync_api import sync_playwright

        out_path.parent.mkdir(parents=True, exist_ok=True)
        from creatoros.style_profiles import get_style_profile, select_style_profile

        thumb_prof = get_style_profile(getattr(script, "style_profile", "")) or select_style_profile(script.topic)
        lead = script.beats[0]
        beat_payload = {
            "beat_id": lead.beat_id,
            "scene_type": "hook_card",
            "headline": script.title_candidates[0][:44],
            "subtext": "",
            "stat_value": "",
            "stat_label": "",
            "setting": lead.setting,
            "arch_theme": lead.arch_theme,
            "shot_type": "character_scene",
            "prop_text": lead.prop_text,
            "scene_palette": lead.scene_palette,
            "weather": lead.weather,
            "style_profile": {
                "profile_id": thumb_prof.profile_id,
                "palette_spec": thumb_prof.palette_spec,
                "lighting": thumb_prof.lighting,
                "color_grade": thumb_prof.color_grade,
                "particle_type": thumb_prof.particle_type,
                "weather": thumb_prof.weather,
                "render_quality": str(getattr(self.settings, "render_quality", "balanced") or "balanced"),
            },
            "transition": "cut",
            "staging": "dialogue_pair" if lead.staging == "spy_balcony" else lead.staging,
            "speak_mode": lead.speak_mode,
            "split_view": lead.split_view.model_dump() if lead.split_view else None,
            "story_objects": lead.story_objects,
            "custom_props": [p.model_dump() for p in lead.custom_props],
            "world_spec": lead.world_spec.model_dump() if lead.world_spec else None,
            "bg_crowd": lead.bg_crowd,
            "camera": "two_shot",
            "mood": "smug",
            "action": "point",
            "prop": lead.prop,
            "active_speaker": 0,
            "cast": [c.model_dump() for c in lead.cast],
        }
        from creatoros.asset_library import find_cached_glb, get_model_sockets

        glb_payload: dict[str, str] = {}
        socket_payload: dict[str, dict[str, list[float]]] = {}
        for sb in script.beats:
            for obj_name in getattr(sb, "story_objects", []) or []:
                k = str(obj_name).strip().lower().replace(" ", "_")
                if k and k not in glb_payload:
                    gpath = find_cached_glb(obj_name)
                    if gpath is not None:
                        try:
                            glb_payload[k] = base64.b64encode(gpath.read_bytes()).decode("ascii")
                            sk = get_model_sockets(obj_name)
                            if sk:
                                socket_payload[k] = sk
                        except Exception:
                            pass

        with sync_playwright() as p:
            browser = self._launch_browser(p)
            page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            page.set_content(CARTOON_STAGE_HTML, wait_until="load")
            page.evaluate(f"window.renderFrame({json.dumps(beat_payload)}, 0.4, 3.0, 0.7, 0.4)")
            page.screenshot(path=str(out_path))
            browser.close()
        return out_path
