// Reusable KK-Explains-style 3D explainer toolkit for CreatorOS (Three.js r165).
// Provides:
//   - projectToScreen(THREE, worldVec, camera, width, height)
//   - drawLeaderCallout(ctx, pt, opts)   -> sleek thin hairline + dark pill tag + optional live meter bar
//   - drawFocusWipe(ctx, width, height, amt, color) -> silky soft-focus atmospheric wipe between worlds
//   - makeIrisTexture(size, hue)         -> detailed photoreal radial iris fibers + limbal ring + pupil
//   - makeScleraTexture(size)            -> subtle warm-ivory eye sclera with fine outer capillaries
//   - makeSkinPoreTexture(size, baseHex) -> warm subtle organic skin texture (avoids flat plastic)
//   - makeWoodDeskTexture(size)          -> natural warm walnut wood grain
//   - makeWallPlasterTexture(size, hex)  -> subtle matte architectural plaster wall texture

export function projectToScreen(THREE, worldVec, camera, width, height) {
  const v = worldVec.clone().project(camera);
  if (v.z < -1 || v.z > 1) return null;
  return {
    x: (v.x * 0.5 + 0.5) * width,
    y: (-v.y * 0.5 + 0.5) * height,
  };
}

function roundRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.arcTo(x + w, y, x + w, y + h, rad);
  ctx.arcTo(x + w, y + h, x, y + h, rad);
  ctx.arcTo(x, y + h, x, y, rad);
  ctx.arcTo(x, y, x + w, y, rad);
  ctx.closePath();
}

/**
 * KK-style minimal leader-line callout anchored to a projected 3D point.
 */
export function drawLeaderCallout(ctx, anchorPt, opts = {}) {
  if (!anchorPt) return;
  const alpha = Math.max(0, Math.min(1, opts.alpha ?? 1));
  if (alpha <= 0.02) return;

  const label = String(opts.label ?? '');
  const fontSize = Math.max(24, Number(opts.fontSize ?? 32));
  const sub = opts.mobileCompact ? '' : (opts.sub ? String(opts.sub) : '');
  const accent = opts.accent ?? '#ff9638';
  const lineH = opts.lineH ?? 130;
  const side = opts.side ?? 'center'; // 'left' | 'right' | 'center'
  const offsetX = opts.offsetX ?? (side === 'left' ? -110 : side === 'right' ? 110 : 0);
  const barPct = typeof opts.barPct === 'number' ? Math.max(0, Math.min(1, opts.barPct)) : null;
  const widthLimit = opts.canvasW ?? 1080;

  ctx.save();
  ctx.globalAlpha = alpha;

  const ax = Math.max(24, Math.min(widthLimit - 24, anchorPt.x));
  const ay = Math.max(120, Math.min(1650, anchorPt.y));

  // Target anchor ring + crisp center dot
  ctx.strokeStyle = 'rgba(255,255,255,0.92)';
  ctx.lineWidth = 3.2;
  ctx.beginPath(); ctx.arc(ax, ay, 13, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = accent;
  ctx.beginPath(); ctx.arc(ax, ay, 6.5, 0, Math.PI * 2); ctx.fill();

  // Crisp leader line going up (with gentle elbow if offsetX != 0)
  const bx = Math.max(180, Math.min(widthLimit - 180, ax + offsetX));
  const by = Math.max(180, ay - lineH);
  ctx.strokeStyle = 'rgba(255,255,255,0.94)';
  ctx.lineWidth = 3.5;
  ctx.beginPath();
  ctx.moveTo(ax, ay - 13);
  if (Math.abs(offsetX) > 6) {
    ctx.lineTo(ax, by + 36);
    ctx.lineTo(bx, by + 36);
  }
  ctx.lineTo(bx, by);
  ctx.stroke();

  // Phone-readable dark capsule tag
  const mainFont = `900 ${fontSize}px "Segoe UI", system-ui, sans-serif`;
  const subSize = Math.max(20, Math.round(fontSize * 0.62));
  ctx.font = mainFont;
  const mainW = ctx.measureText(label).width;
  let subW = 0;
  if (sub) {
    ctx.font = `600 ${subSize}px "Segoe UI", system-ui, sans-serif`;
    subW = ctx.measureText(sub).width;
  }
  const padX = Math.round(fontSize * 0.72);
  const pillW = Math.max(mainW, subW, barPct !== null ? 260 : 0) + padX * 2 + 24;
  const rowH = Math.round(fontSize * 1.48);
  const pillH = rowH + (sub ? Math.round(subSize * 1.35) : 0) + (barPct !== null ? 28 : 0);
  const px = Math.max(24, Math.min(widthLimit - 24 - pillW, bx - pillW / 2));
  const py = by - pillH - 6;

  roundRectPath(ctx, px, py, pillW, pillH, 18);
  ctx.fillStyle = 'rgba(10, 14, 22, 0.86)';
  ctx.fill();
  ctx.lineWidth = 2.4;
  ctx.strokeStyle = 'rgba(255,255,255,0.28)';
  ctx.stroke();

  // Accent status dot inside left of pill
  const dotR = Math.max(7, Math.round(fontSize * 0.21));
  const topMidY = py + Math.round(rowH * 0.54);
  ctx.fillStyle = accent;
  ctx.beginPath();
  ctx.arc(px + padX * 0.72, topMidY, dotR, 0, Math.PI * 2);
  ctx.fill();

  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = '#ffffff';
  ctx.font = mainFont;
  ctx.fillText(label, px + padX * 0.72 + dotR + 14, topMidY);

  if (sub) {
    ctx.fillStyle = 'rgba(226,236,248,0.92)';
    ctx.font = `600 ${subSize}px "Segoe UI", system-ui, sans-serif`;
    ctx.fillText(sub, px + padX * 0.72 + dotR + 14, py + rowH + Math.round(subSize * 0.48));
  }

  if (barPct !== null) {
    const byBar = py + pillH - 22;
    const bw = pillW - padX * 1.6;
    roundRectPath(ctx, px + padX * 0.8, byBar, bw, 12, 6);
    ctx.fillStyle = 'rgba(255,255,255,0.20)';
    ctx.fill();
    roundRectPath(ctx, px + padX * 0.8, byBar, Math.max(8, bw * barPct), 12, 6);
    ctx.fillStyle = accent;
    ctx.fill();
  }

  ctx.restore();
}

/**
 * Sleek compact top-left series identity badge (e.g. "BODY SECRETS #1") for subscriber recall.
 */
export function drawSeriesBadge(ctx, text = 'BODY SECRETS #1', opts = {}) {
  const x = opts.x ?? 42;
  const y = opts.y ?? 74;
  const accent = opts.accent ?? '#ff9c3a';
  const alpha = Math.max(0, Math.min(1, opts.alpha ?? 0.92));
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.font = '900 26px "Segoe UI", system-ui, sans-serif';
  const tw = ctx.measureText(text).width;
  const pw = tw + 56, ph = 52;
  roundRectPath(ctx, x, y, pw, ph, 14);
  ctx.fillStyle = 'rgba(10, 14, 22, 0.78)';
  ctx.fill();
  ctx.lineWidth = 2.0;
  ctx.strokeStyle = 'rgba(255,255,255,0.24)';
  ctx.stroke();
  ctx.fillStyle = accent;
  ctx.beginPath(); ctx.arc(x + 22, y + ph / 2, 7, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#ffffff';
  ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  ctx.fillText(text, x + 38, y + ph / 2 + 1);
  ctx.restore();
}

export function drawFocusWipe(ctx, w, h, amt, tint = '235,244,252') {
  if (amt <= 0.01) return;
  ctx.save();
  const a = Math.min(0.88, Math.max(0, amt));
  const g = ctx.createRadialGradient(w / 2, h / 2, 40, w / 2, h / 2, h * 0.72);
  g.addColorStop(0.0, `rgba(${tint},${a})`);
  g.addColorStop(1.0, `rgba(${tint},${a * 0.75})`);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, w, h);
  ctx.restore();
}

export function makeIrisTexture(THREE, size = 512, opts = {}) {
  const c = document.createElement('canvas'); c.width = size; c.height = size;
  const ctx = c.getContext('2d');
  const cx = size / 2, cy = size / 2, r = size * 0.48;
  // Base rich warm hazel-brown iris (relatable Indian eye tone!)
  const bg = ctx.createRadialGradient(cx, cy, r * 0.25, cx, cy, r);
  bg.addColorStop(0.0, opts.inner ?? '#6a3e1f');
  bg.addColorStop(0.55, opts.mid ?? '#462613');
  bg.addColorStop(0.88, opts.outer ?? '#24130a');
  bg.addColorStop(1.0, '#120905');
  ctx.fillStyle = bg; ctx.fillRect(0, 0, size, size);

  // Fine radial stroma fibers
  for (let i = 0; i < 320; i++) {
    const ang = (i / 320) * Math.PI * 2 + (Math.sin(i * 12.9898) * 0.02);
    const len = r * (0.62 + 0.30 * Math.abs(Math.sin(i * 7.13)));
    ctx.strokeStyle = i % 3 === 0 ? 'rgba(182,126,64,0.34)' : 'rgba(98,54,26,0.28)';
    ctx.lineWidth = 1.2 + (i % 2) * 0.9;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(ang) * r * 0.28, cy + Math.sin(ang) * r * 0.28);
    ctx.lineTo(cx + Math.cos(ang) * len, cy + Math.sin(ang) * len);
    ctx.stroke();
  }
  // Golden collarette ring near pupil
  ctx.strokeStyle = 'rgba(205,142,72,0.42)';
  ctx.lineWidth = size * 0.022;
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.42, 0, Math.PI * 2); ctx.stroke();

  // Sharp dark limbal ring + deep black pupil
  ctx.strokeStyle = 'rgba(15,10,8,0.88)';
  ctx.lineWidth = size * 0.045;
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.96, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = '#060607';
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.30, 0, Math.PI * 2); ctx.stroke(); ctx.fill();

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function makeScleraTexture(THREE, size = 512) {
  const c = document.createElement('canvas'); c.width = size; c.height = size;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#f2ede8'; ctx.fillRect(0, 0, size, size);
  // Subtle pinkish tint near outer edges
  const rg = ctx.createRadialGradient(size / 2, size / 2, size * 0.14, size / 2, size / 2, size * 0.56);
  rg.addColorStop(0.0, 'rgba(255,252,248,0)');
  rg.addColorStop(1.0, 'rgba(218,162,154,0.46)');
  ctx.fillStyle = rg; ctx.fillRect(0, 0, size, size);
  // Delicate branched outer red capillaries
  for (let i = 0; i < 26; i++) {
    const side = i % 2 === 0 ? 0 : size;
    const dir = i % 2 === 0 ? 1 : -1;
    let x = side, y = size * (0.16 + ((i * 37) % 68) / 100);
    ctx.strokeStyle = `rgba(186,58,58,${0.18 + (i % 4) * 0.08})`;
    ctx.lineWidth = 1.2 + (i % 2) * 0.6;
    ctx.beginPath(); ctx.moveTo(x, y);
    for (let s = 0; s < 5; s++) {
      x += dir * (size * 0.05 + (s % 2) * 14);
      y += Math.sin(i * 2.1 + s * 1.4) * 16;
      ctx.lineTo(x, y);
    }
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function makeSkinPoreTexture(THREE, size = 512, baseHex = '#c99371') {
  const c = document.createElement('canvas'); c.width = size; c.height = size;
  const ctx = c.getContext('2d');
  ctx.fillStyle = baseHex; ctx.fillRect(0, 0, size, size);
  let seed = 1337;
  const rand = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
  for (let i = 0; i < 1600; i++) {
    const x = rand() * size, y = rand() * size;
    const dark = rand() > 0.45;
    ctx.fillStyle = dark ? 'rgba(110,64,40,0.08)' : 'rgba(245,212,188,0.08)';
    ctx.beginPath(); ctx.arc(x, y, 1.0 + rand() * 2.8, 0, Math.PI * 2); ctx.fill();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  return tex;
}

export function makeWoodDeskTexture(THREE, size = 512) {
  const c = document.createElement('canvas'); c.width = size; c.height = size;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#5f3d26'; ctx.fillRect(0, 0, size, size);
  for (let y = 0; y < size; y += 3) {
    const v = Math.sin(y * 0.08) * 12 + Math.sin(y * 0.31) * 6;
    ctx.fillStyle = `rgba(${78 + v}, ${48 + v * 0.7}, ${28 + v * 0.5}, 0.45)`;
    ctx.fillRect(0, y, size, 3);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  return tex;
}

export function makeWallPlasterTexture(THREE, size = 512, baseHex = '#3a4a58') {
  const c = document.createElement('canvas'); c.width = size; c.height = size;
  const ctx = c.getContext('2d');
  ctx.fillStyle = baseHex; ctx.fillRect(0, 0, size, size);
  let seed = 4242;
  const rand = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
  // Ultra-soft feathered radial mottling (ZERO blocky rectangles!)
  for (let i = 0; i < 42; i++) {
    const cx = rand() * size, cy = rand() * size;
    const rad = 45 + rand() * 95;
    const light = rand() > 0.5;
    const g = ctx.createRadialGradient(cx, cy, 4, cx, cy, rad);
    g.addColorStop(0, light ? 'rgba(255,255,255,0.022)' : 'rgba(0,0,0,0.028)');
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(cx, cy, rad, 0, Math.PI * 2); ctx.fill();
  }
  // Fine organic matte plaster micro-grain
  for (let i = 0; i < 2400; i++) {
    const x = rand() * size, y = rand() * size;
    const r = 0.8 + rand() * 1.4;
    ctx.fillStyle = rand() > 0.5 ? 'rgba(255,255,255,0.018)' : 'rgba(0,0,0,0.022)';
    ctx.fillRect(x, y, r, r);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  return tex;
}
