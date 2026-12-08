// Canvas2D-textured & bespoke hero 3D props in the SegmentZero / RicksClips toon-ink style.
import React, {useMemo} from 'react';
import * as THREE from 'three';
import {LOOK_RAMP as ramp, lookToon} from '../../look/look';
import {type V3} from '../../core/clock';

const INK = '#241726';
const inkMat = new THREE.MeshBasicMaterial({color: INK, side: THREE.BackSide});
const BOX = new THREE.BoxGeometry(1, 1, 1);
const CYL = new THREE.CylinderGeometry(0.5, 0.5, 1, 20);
const SPH = new THREE.SphereGeometry(0.5, 18, 14);
const CONE = new THREE.ConeGeometry(0.5, 1, 20);
const TOR = new THREE.TorusGeometry(0.46, 0.14, 12, 24);

const _texCache = new Map<string, THREE.CanvasTexture>();

export function cachedCanvasTex(key: string, w: number, h: number, draw: (g: CanvasRenderingContext2D, w: number, h: number) => void): THREE.CanvasTexture {
  const hit = _texCache.get(key);
  if (hit) return hit;
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const g = c.getContext('2d')!;
  draw(g, w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  _texCache.set(key, t);
  return t;
}

/** Toon-lit geometric mesh with crisp #241726 inverted-hull ink outline. */
export const ToonPart: React.FC<{
  geo?: THREE.BufferGeometry;
  shape?: 'box' | 'cyl' | 'sph' | 'cone' | 'torus';
  color: string;
  position?: V3;
  rotation?: V3;
  scale?: V3;
  emissive?: string;
  emissiveIntensity?: number;
  inkScale?: number;
  gloss?: number;
}> = ({geo, shape = 'box', color, position = [0, 0, 0], rotation = [0, 0, 0], scale = [1, 1, 1], emissive, emissiveIntensity = 0.65, inkScale = 1.035, gloss = 0.14}) => {
  const g = geo || (shape === 'cyl' ? CYL : shape === 'sph' ? SPH : shape === 'cone' ? CONE : shape === 'torus' ? TOR : BOX);
  const mat = useMemo(() => {
    const opts: any = {color};
    if (emissive) { opts.emissive = emissive; opts.emissiveIntensity = emissiveIntensity; }
    return lookToon(opts, gloss);
  }, [color, emissive, emissiveIntensity]);
  return (
    <group position={position} rotation={rotation} scale={scale}>
      <mesh geometry={g} material={mat} castShadow receiveShadow />
      <mesh geometry={g} material={inkMat} scale={[inkScale, inkScale, inkScale]} />
    </group>
  );
};

/** 3D Framed Newspaper, Whiteboard, Poster, Signboard, or Certificate with Canvas2D typography & diagram. */
export const TexturedBoard: React.FC<{
  id?: string;
  title: string;
  subtitle?: string;
  badge?: string;
  bg?: string;
  fg?: string;
  accent?: string;
  position?: V3;
  rotation?: V3;
  size?: [number, number];
  kind?: 'poster' | 'newspaper' | 'chalkboard' | 'sign';
}> = ({id = 'b', title, subtitle = '', badge = '', bg = '#fbf3e0', fg = '#241726', accent = '#d0532f', position = [0, 1.5, 0], rotation = [0, 0, 0], size = [1.4, 0.95], kind = 'poster'}) => {
  const tex = useMemo(() => {
    const k = `board:${id}:${kind}:${title}:${subtitle}:${badge}:${bg}:${fg}:${accent}`;
    return cachedCanvasTex(k, 512, 360, (g, w, h) => {
      g.fillStyle = bg;
      g.fillRect(0, 0, w, h);
      g.strokeStyle = INK;
      g.lineWidth = 10;
      g.strokeRect(8, 8, w - 16, h - 16);
      if (kind === 'newspaper') {
        g.fillStyle = fg;
        g.fillRect(24, 24, w - 48, 56);
        g.fillStyle = bg;
        g.font = '900 32px Georgia, serif';
        g.textAlign = 'center';
        g.fillText((badge || 'THE DAILY CHRONICLE').slice(0, 24), w / 2, 64);
        g.fillStyle = accent;
        g.fillRect(24, 92, w - 48, 8);
      } else if (badge) {
        g.fillStyle = accent;
        g.fillRect(26, 22, w - 52, 46);
        g.fillStyle = '#ffffff';
        g.font = '900 26px "Archivo Black", sans-serif';
        g.textAlign = 'center';
        g.fillText(badge.slice(0, 22), w / 2, 54);
      }
      g.fillStyle = fg;
      g.font = '900 38px "Archivo Black", sans-serif';
      g.textAlign = 'center';
      const words = title.split(/\s+/);
      const lines: string[] = [];
      let cur = '';
      for (const wd of words) {
        if ((cur + ' ' + wd).trim().length > 18) { if (cur) lines.push(cur); cur = wd; }
        else cur = (cur + ' ' + wd).trim();
      }
      if (cur) lines.push(cur);
      const y0 = badge || kind === 'newspaper' ? 148 : 110;
      lines.slice(0, 3).forEach((ln, i) => g.fillText(ln, w / 2, y0 + i * 48));
      const subY = Math.min(h - 110, y0 + lines.slice(0, 3).length * 48 + 10);
      if (subtitle) {
        g.fillStyle = accent;
        g.font = '700 24px sans-serif';
        g.fillText(subtitle.slice(0, 34), w / 2, subY);
      }
      // Editorial columns / visual graphic rules so bottom half of prop card stays illustrated
      if (kind === 'newspaper') {
        const boxY = Math.max(subY + 18, 226);
        g.fillStyle = accent;
        g.globalAlpha = 0.18;
        g.fillRect(32, boxY, 172, h - boxY - 26);
        g.globalAlpha = 1;
        g.strokeStyle = fg;
        g.lineWidth = 4;
        g.strokeRect(32, boxY, 172, h - boxY - 26);
        g.fillStyle = fg;
        g.globalAlpha = 0.25;
        for (let row = 0; row < 4; row++) {
          const ly = boxY + 14 + row * 22;
          if (ly < h - 30) g.fillRect(226, ly, (row % 2 === 0 ? 248 : 196), 10);
        }
        g.globalAlpha = 1;
      } else if (kind === 'poster' || kind === 'chalkboard') {
        g.fillStyle = accent;
        g.globalAlpha = 0.28;
        g.fillRect(46, h - 72, w - 92, 10);
        g.fillRect(96, h - 48, w - 192, 8);
        g.globalAlpha = 1;
      }
    });
  }, [id, kind, title, subtitle, badge, bg, fg, accent]);

  const faceMat = useMemo(() => new THREE.MeshBasicMaterial({map: tex}), [tex]);
  return (
    <group position={position} rotation={rotation}>
      <ToonPart shape="box" color="#5a3c26" scale={[size[0] + 0.08, size[1] + 0.08, 0.07]} />
      <mesh material={faceMat} position={[0, 0, 0.042]}>
        <planeGeometry args={size} />
      </mesh>
    </group>
  );
};

/** Calibrated circular 3D gauge dial (e.g. '180°C', '80 BAR', 'PUPIL') with animated needle. */
export const DialGauge: React.FC<{
  label: string;
  valueText?: string;
  needleFrac?: number;
  position?: V3;
  rotation?: V3;
  radius?: number;
  rimColor?: string;
}> = ({label, valueText = '', needleFrac = 0.72, position = [0, 1.35, 0], rotation = [0, 0, 0], radius = 0.42, rimColor = '#d97706'}) => {
  const tex = useMemo(() => {
    const k = `dial:${label}:${valueText}`;
    return cachedCanvasTex(k, 384, 384, (g, w, h) => {
      g.fillStyle = '#fbf7ee';
      g.fillRect(0, 0, w, h);
      const cx = w / 2, cy = h / 2, r = w * 0.44;
      g.strokeStyle = INK;
      g.lineWidth = 10;
      g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.stroke();
      for (let i = 0; i <= 10; i++) {
        const a = Math.PI * 0.75 + (i / 10) * Math.PI * 1.5;
        const r1 = r * 0.76, r2 = r * 0.9;
        g.strokeStyle = i >= 8 ? '#dc2626' : INK;
        g.lineWidth = i >= 8 ? 8 : 5;
        g.beginPath();
        g.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
        g.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2);
        g.stroke();
      }
      g.fillStyle = INK;
      g.font = '900 32px "Archivo Black", sans-serif';
      g.textAlign = 'center';
      g.fillText(label.slice(0, 14), cx, cy + 58);
      if (valueText) {
        g.fillStyle = '#dc2626';
        g.font = '900 36px "Archivo Black", sans-serif';
        g.fillText(valueText.slice(0, 12), cx, cy + 102);
      }
    });
  }, [label, valueText]);

  const faceMat = useMemo(() => new THREE.MeshBasicMaterial({map: tex}), [tex]);
  const nRot = Math.PI * 0.75 - Math.max(0, Math.min(1, needleFrac)) * Math.PI * 1.5;
  return (
    <group position={position} rotation={rotation}>
      <ToonPart shape="cyl" color={rimColor} rotation={[Math.PI / 2, 0, 0]} scale={[radius * 2.15, 0.14, radius * 2.15]} />
      <mesh material={faceMat} position={[0, 0, 0.075]}>
        <circleGeometry args={[radius * 0.96, 32]} />
      </mesh>
      <group position={[0, 0, 0.088]} rotation={[0, 0, nRot]}>
        <mesh position={[0, radius * 0.34, 0]}>
          <boxGeometry args={[radius * 0.09, radius * 0.68, 0.02]} />
          <meshBasicMaterial color="#dc2626" />
        </mesh>
      </group>
      <ToonPart shape="sph" color={INK} position={[0, 0, 0.09]} scale={[radius * 0.22, radius * 0.22, 0.06]} inkScale={1.01} />
    </group>
  );
};

/** Open 3D Hardcover Book showing Canvas2D readable text/diagram pages. */
export const OpenBookProp: React.FC<{
  leftTitle: string;
  rightHeadline: string;
  position?: V3;
  rotation?: V3;
  scale?: number;
  glowColor?: string;
}> = ({leftTitle, rightHeadline, position = [0, 1.0, 0], rotation = [0.35, 0, 0], scale = 1, glowColor = ''}) => {
  const tex = useMemo(() => {
    return cachedCanvasTex(`book:${leftTitle}:${rightHeadline}`, 512, 320, (g, w, h) => {
      g.fillStyle = '#fbf4df';
      g.fillRect(0, 0, w, h);
      g.strokeStyle = INK;
      g.lineWidth = 8;
      g.strokeRect(6, 6, w - 12, h - 12);
      g.beginPath(); g.moveTo(w / 2, 8); g.lineTo(w / 2, h - 8); g.stroke();
      g.fillStyle = '#475569';
      g.font = '700 22px Georgia, serif';
      g.textAlign = 'center';
      g.fillText(leftTitle.slice(0, 18), w * 0.25, 68);
      for (let y = 104; y < 260; y += 28) {
        g.fillStyle = '#94a3b8';
        g.fillRect(36, y, w * 0.36, 8);
      }
      g.fillStyle = '#dc2626';
      g.fillRect(w * 0.56, 36, w * 0.38, 44);
      g.fillStyle = '#ffffff';
      g.font = '900 24px "Archivo Black", sans-serif';
      g.fillText('NEWS ALERT', w * 0.75, 66);
      g.fillStyle = INK;
      g.font = '900 28px "Archivo Black", sans-serif';
      g.fillText(rightHeadline.slice(0, 18), w * 0.75, 136);
      g.fillText(rightHeadline.slice(18, 36), w * 0.75, 176);
    });
  }, [leftTitle, rightHeadline]);
  const faceMat = useMemo(() => new THREE.MeshBasicMaterial({map: tex}), [tex]);
  return (
    <group position={position} rotation={rotation} scale={[scale, scale, scale]}>
      <ToonPart shape="box" color="#5c2d16" position={[0, -0.04, 0]} scale={[1.18, 0.08, 0.78]} />
      <mesh material={faceMat} position={[0, 0.015, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[1.08, 0.7]} />
      </mesh>
      {glowColor && <ToonPart shape="box" color={glowColor} emissive={glowColor} emissiveIntensity={1.1} position={[0, 0.03, 0]} scale={[0.96, 0.02, 0.62]} inkScale={1.01} />}
    </group>
  );
};

/** Rich Library / Archive wooden bookshelf filled with variably colored books. */
export const BookshelfWall: React.FC<{position?: V3; rotation?: V3; width?: number; height?: number; shelves?: number}> = ({
  position = [0, 0, -2.5],
  rotation = [0, 0, 0],
  width = 3.2,
  height = 3.4,
  shelves = 4,
}) => {
  const bookCols = ['#b91c1c', '#1d4ed8', '#15803d', '#b45309', '#6d28d9', '#0f766e', '#be185d'];
  const items = useMemo(() => {
    const out: {x: number; y: number; h: number; w: number; col: string}[] = [];
    for (let r = 0; r < shelves; r++) {
      const sy = (r + 0.5) * (height / shelves) - 0.12;
      let cx = -width * 0.44;
      let k = 0;
      while (cx < width * 0.42) {
        const bw = 0.14 + ((k * 7 + r * 3) % 3) * 0.03;
        const bh = 0.42 + ((k * 13 + r * 5) % 4) * 0.05;
        out.push({x: cx + bw / 2, y: sy + bh / 2, h: bh, w: bw, col: bookCols[(k + r * 2) % bookCols.length]});
        cx += bw + 0.02;
        k++;
      }
    }
    return out;
  }, [width, height, shelves]);

  return (
    <group position={position} rotation={rotation}>
      <ToonPart shape="box" color="#4a2b18" position={[0, height / 2, -0.18]} scale={[width, height, 0.16]} />
      {Array.from({length: shelves + 1}).map((_, i) => (
        <ToonPart key={i} shape="box" color="#6b3e22" position={[0, (i * height) / shelves + 0.06, 0.02]} scale={[width, 0.1, 0.44]} />
      ))}
      <ToonPart shape="box" color="#6b3e22" position={[-width / 2 + 0.08, height / 2, 0.02]} scale={[0.14, height, 0.44]} />
      <ToonPart shape="box" color="#6b3e22" position={[width / 2 - 0.08, height / 2, 0.02]} scale={[0.14, height, 0.44]} />
      {items.map((b, idx) => (
        <ToonPart key={idx} shape="box" color={b.col} position={[b.x, b.y, 0.04]} scale={[b.w, b.h, 0.28]} inkScale={1.02} />
      ))}
    </group>
  );
};

/** 3D Digital Phone / Control Monitor displaying a Canvas2D status readout. */
export const ScreenProp: React.FC<{
  title: string;
  metric: string;
  accent?: string;
  bg?: string;
  position?: V3;
  rotation?: V3;
  size?: [number, number];
}> = ({title, metric, accent = '#38bdf8', bg = '#0f172a', position = [0, 1.25, 0], rotation = [0, 0, 0], size = [0.75, 1.25]}) => {
  const tex = useMemo(() => {
    return cachedCanvasTex(`scr:${title}:${metric}:${accent}:${bg}`, 320, 480, (g, w, h) => {
      g.fillStyle = bg;
      g.fillRect(0, 0, w, h);
      g.fillStyle = accent;
      g.fillRect(24, 34, w - 48, 12);
      g.fillStyle = '#e2e8f0';
      g.font = '800 28px sans-serif';
      g.textAlign = 'center';
      g.fillText(title.slice(0, 18), w / 2, 92, w - 44);
      g.fillStyle = accent;
      g.font = '900 54px "Archivo Black", sans-serif';
      g.fillText(metric.slice(0, 12), w / 2, h * 0.5, w - 44);
      // mini signal bars
      for (let i = 0; i < 6; i++) {
        g.fillStyle = i < 4 ? accent : '#334155';
        g.fillRect(42 + i * 40, h - 120 - (i % 3) * 24, 28, 70 + (i % 3) * 24);
      }
    });
  }, [title, metric, accent, bg]);
  const faceMat = useMemo(() => new THREE.MeshBasicMaterial({map: tex}), [tex]);
  return (
    <group position={position} rotation={rotation}>
      <ToonPart shape="box" color="#1e293b" scale={[size[0] + 0.08, size[1] + 0.08, 0.08]} />
      <mesh material={faceMat} position={[0, 0, 0.045]}>
        <planeGeometry args={size} />
      </mesh>
    </group>
  );
};

/** Interactive Animated Tree: supports cutting (`cutProgress` 0->1 tilts & fells trunk off stump) or sprouting (`growProgress` 0.05->1.0). */
export const AnimTreeProp: React.FC<{
  position?: V3;
  scale?: number;
  cutProgress?: number;
  growProgress?: number;
  leafColor?: string;
}> = ({position = [0, 0, 0], scale = 1, cutProgress = 0, growProgress = 1, leafColor = '#16a34a'}) => {
  const cut = Math.max(0, Math.min(1, cutProgress));
  const gr = Math.max(0.05, Math.min(1, growProgress));
  const fallAngle = cut > 0 ? Math.pow(cut, 1.4) * (-Math.PI * 0.48) : 0;
  const isGreen = leafColor.toLowerCase() === '#16a34a' || leafColor.toLowerCase() === '#22c55e';
  const darkLeaf = isGreen ? '#14532d' : '#334155';
  const midLeaf = isGreen ? '#15803d' : leafColor;
  const brightLeaf = isGreen ? '#22c55e' : leafColor;
  const tipLeaf = isGreen ? '#4ade80' : '#f8fafc';
  return (
    <group position={position} scale={[scale, scale, scale]}>
      {/* Mossy root bed + flared buttress roots + heartwood stump */}
      <ToonPart shape="cyl" color="#1e5c2e" position={[0, 0.03, 0]} scale={[0.92, 0.06, 0.92]} gloss={0} />
      <ToonPart shape="cone" color="#3b2b1e" position={[-0.2, 0.12, 0.12]} rotation={[0.16, 0, 0.45]} scale={[0.14, 0.26, 0.14]} gloss={0} />
      <ToonPart shape="cone" color="#3b2b1e" position={[0.21, 0.12, -0.09]} rotation={[-0.12, 0, -0.45]} scale={[0.14, 0.26, 0.14]} gloss={0} />
      <ToonPart shape="cone" color="#2f2116" position={[0.02, 0.11, 0.21]} rotation={[-0.4, 0, 0]} scale={[0.13, 0.24, 0.13]} gloss={0} />
      <ToonPart shape="cyl" color="#4a3728" position={[0, 0.25, 0]} scale={[0.42, 0.5, 0.42]} gloss={0} />
      <ToonPart shape="cyl" color="#d97706" position={[0, 0.495, 0]} scale={[0.37, 0.03, 0.37]} inkScale={1.01} gloss={0} />
      <ToonPart shape="cyl" color="#fde68a" position={[0, 0.505, 0]} scale={[0.26, 0.025, 0.26]} inkScale={1.01} gloss={0} />
      {/* Upper tapered trunk + bark ribs + forked limbs + matte multi-layered canopy */}
      <group position={[0, 0.49, 0]} rotation={[0, 0, fallAngle]} scale={[gr, gr, gr]}>
        <ToonPart shape="cyl" color="#4a3728" position={[0, 0.72, 0]} scale={[0.32, 1.44, 0.32]} gloss={0} />
        <ToonPart shape="box" color="#2f2116" position={[-0.13, 0.65, 0.09]} scale={[0.06, 1.15, 0.07]} gloss={0} />
        <ToonPart shape="box" color="#3b2b1e" position={[0.12, 0.78, -0.08]} scale={[0.06, 1.1, 0.07]} gloss={0} />
        <ToonPart shape="cyl" color="#4a3728" position={[-0.24, 1.24, 0.06]} rotation={[0.1, 0, 0.48]} scale={[0.15, 0.65, 0.15]} gloss={0} />
        <ToonPart shape="cyl" color="#4a3728" position={[0.24, 1.3, -0.05]} rotation={[-0.08, 0, -0.46]} scale={[0.15, 0.68, 0.15]} gloss={0} />
        {/* 9 asymmetric matte canopy puffs (no plastic white glare) */}
        <ToonPart shape="sph" color={darkLeaf} position={[-0.48, 1.56, -0.14]} scale={[0.92, 0.76, 0.88]} gloss={0} />
        <ToonPart shape="sph" color={darkLeaf} position={[0.46, 1.58, 0.1]} scale={[0.9, 0.74, 0.86]} gloss={0} />
        <ToonPart shape="sph" color={midLeaf} position={[0, 1.72, -0.26]} scale={[1.15, 0.92, 1.0]} gloss={0} />
        <ToonPart shape="sph" color={leafColor} position={[0, 1.88, 0.08]} scale={[1.28, 1.05, 1.16]} gloss={0} />
        <ToonPart shape="sph" color={midLeaf} position={[-0.56, 1.72, 0.18]} scale={[0.82, 0.74, 0.78]} gloss={0} />
        <ToonPart shape="sph" color={brightLeaf} position={[0.52, 1.82, -0.12]} scale={[0.8, 0.74, 0.78]} gloss={0} />
        <ToonPart shape="sph" color={brightLeaf} position={[-0.18, 2.24, 0.12]} scale={[0.86, 0.72, 0.82]} gloss={0} />
        <ToonPart shape="sph" color={tipLeaf} position={[0.24, 2.28, -0.04]} scale={[0.68, 0.58, 0.66]} gloss={0} />
        <ToonPart shape="sph" color={tipLeaf} position={[0.02, 2.46, 0.04]} scale={[0.56, 0.44, 0.54]} gloss={0} />
      </group>
    </group>
  );
};

/** Interactive Lever Console: handle rotates `pullProgress` 0->1 and switches beacon green -> red/amber. */
export const AnimLeverProp: React.FC<{
  position?: V3;
  pullProgress?: number;
  labelColor?: string;
}> = ({position = [0, 0, 0], pullProgress = 0, labelColor = '#ef4444'}) => {
  const p = Math.max(0, Math.min(1, pullProgress));
  const armTilt = -0.55 + p * 1.15;
  const activeCol = p > 0.5 ? labelColor : '#22c55e';
  return (
    <group position={position}>
      <ToonPart shape="box" color="#334155" position={[0, 0.48, 0]} scale={[0.64, 0.96, 0.48]} />
      <ToonPart shape="cyl" color={activeCol} emissive={activeCol} emissiveIntensity={0.85} position={[0.18, 1.05, 0.06]} scale={[0.14, 0.16, 0.14]} />
      <group position={[0, 0.94, 0]} rotation={[armTilt, 0, 0]}>
        <ToonPart shape="cyl" color="#94a3b8" position={[0, 0.28, 0]} scale={[0.07, 0.56, 0.07]} />
        <ToonPart shape="sph" color="#dc2626" position={[0, 0.58, 0]} scale={[0.18, 0.18, 0.18]} />
      </group>
    </group>
  );
};

/** Dynamic Burst Particles (sawdust, dirt clods, steam, sparks, or water droplets) driven by local beat time `progress` 0..1. */
export const BurstParticles: React.FC<{
  position?: V3;
  progress: number;
  color?: string;
  emissive?: string;
  count?: number;
  spread?: number;
}> = ({position = [0, 0.8, 0], progress, color = '#fbbf24', emissive = '', count = 6, spread = 0.75}) => {
  const u = Math.max(0, Math.min(1, progress));
  if (u <= 0.01 || u >= 0.99) return null;
  const sScale = Math.sin(u * Math.PI) * 0.11;
  return (
    <group position={position}>
      {Array.from({length: count}).map((_, i) => {
        const a = (i / Math.max(1, count)) * Math.PI * 2 + 0.4;
        const r = u * spread * (0.65 + (i % 3) * 0.25);
        const py = Math.sin(u * Math.PI) * (0.42 + (i % 2) * 0.25);
        const useChip = !emissive;
        return (
          <ToonPart
            key={i}
            shape={useChip ? 'box' : 'sph'}
            color={useChip && i % 2 === 1 ? '#fde68a' : color}
            emissive={emissive || undefined}
            emissiveIntensity={emissive ? 0.9 : 0}
            position={[Math.cos(a) * r, py, Math.sin(a) * r * 0.4]}
            rotation={[u * 4 + i, i * 1.1, u * 3]}
            scale={useChip ? [sScale * 1.25, sScale * 0.45, sScale * 0.65] : [sScale * 0.75, sScale * 0.75, sScale * 0.75]}
            gloss={0}
          />
        );
      })}
    </group>
  );
};
