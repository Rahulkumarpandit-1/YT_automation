// ENGINE kit "streetcar" (video 2, Mary Anderson): a 1902 open-platform electric streetcar (outside + inside), rails and
// trolley wire, falling snow / rain, snow on the ground, a windshield wiper that fits the downtown Car, and story papers
// (the wiper sketch, the patent, the rejection letter, a wall calendar). Same style as the other kits: flat toon materials,
// dark ink outlines (automatic), canvas-painted textures, all a pure function of the frame.
import React, {useMemo} from 'react';
import * as THREE from 'three';
import {lookToon} from '../../look/look';
import type {CarP} from '../downtown/street';
export type V3 = [number, number, number];

const INK = '#241726';
const FONT = '"Archivo Black", Impact, sans-serif';
const toon = lookToon;
const cv = (w: number, h: number) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };
const tex = (c: HTMLCanvasElement) => { const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4; return t; };
const hash = (n: number) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
const cl = (x: number, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const sm = (t: number) => { t = cl(t); return t * t * (3 - 2 * t); };

// ---------- geometry ----------
const box = new THREE.BoxGeometry(1, 1, 1), cyl = new THREE.CylinderGeometry(1, 1, 1, 20), sph = new THREE.SphereGeometry(1, 16, 12), plane = new THREE.PlaneGeometry(1, 1), circ = new THREE.CircleGeometry(1, 20);

// ---------- painted textures ----------
/** route board along the side of the car */
const boardTex = (t: string, bg: string, fg: string) => { const c = cv(1024, 96), g = c.getContext('2d')!;
  g.fillStyle = bg; g.fillRect(0, 0, 1024, 96); g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle';
  let fs = 64; g.font = `900 ${fs}px ${FONT}`; while (g.measureText(t).width > 960) { fs -= 4; g.font = `900 ${fs}px ${FONT}`; } g.fillText(t, 512, 52);
  g.lineWidth = 8; g.strokeStyle = INK; g.strokeRect(4, 4, 1016, 88); return tex(c); };
/** wet snow stuck on glass: soft white blobs, transparent */
const snowGlassTex = () => { const c = cv(256, 256), g = c.getContext('2d')!;
  for (let i = 0; i < 260; i++) { const x = hash(i) * 256, y = 256 - Math.pow(hash(i + 50), 0.6) * 256, r = 4 + hash(i + 9) * 16;
    const gr = g.createRadialGradient(x, y, 0, x, y, r); gr.addColorStop(0, 'rgba(255,255,255,0.95)'); gr.addColorStop(1, 'rgba(240,246,255,0)'); g.fillStyle = gr; g.fillRect(x - r, y - r, 2 * r, 2 * r); }
  g.fillStyle = 'rgba(250,252,255,0.85)'; g.fillRect(0, 226, 256, 30); return tex(c); };
/** rain drops on glass */
const rainGlassTex = () => { const c = cv(256, 256), g = c.getContext('2d')!; g.fillStyle = 'rgba(160,196,224,0.35)'; g.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 140; i++) { const x = hash(i * 3) * 256, y = hash(i * 7) * 256, r = 2 + hash(i) * 5; g.fillStyle = 'rgba(255,255,255,0.55)'; g.beginPath(); g.ellipse(x, y, r * 0.8, r, 0, 0, 7); g.fill();
    if (hash(i + 3) > 0.6) { g.fillRect(x - 1, y, 2, 10 + hash(i + 5) * 22); } } return tex(c); };
/** patchy snow on the ground (tiles) */
const snowGroundTex = () => { const c = cv(512, 512), g = c.getContext('2d')!;
  for (let i = 0; i < 420; i++) { const x = hash(i * 1.3) * 512, y = hash(i * 2.9) * 512, r = 10 + hash(i + 4) * 46;
    const gr = g.createRadialGradient(x, y, 0, x, y, r); gr.addColorStop(0, 'rgba(250,250,255,0.75)'); gr.addColorStop(0.6, 'rgba(244,246,252,0.45)'); gr.addColorStop(1, 'rgba(240,244,252,0)');
    g.fillStyle = gr; for (const dx of [-512, 0, 512]) for (const dy of [-512, 0, 512]) { g.save(); g.translate(dx, dy); g.fillRect(x - r, y - r, 2 * r, 2 * r); g.restore(); } }
  const t = tex(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; return t; };
/** paper base: cream sheet with a deckle edge and ink border */
const sheet = (w: number, h: number, col = '#f4ecd6') => { const c = cv(w, h), g = c.getContext('2d')!; g.fillStyle = col; g.fillRect(0, 0, w, h);
  for (let i = 0; i < 600; i++) { g.fillStyle = `rgba(120,90,50,${0.02 + hash(i) * 0.03})`; g.fillRect(hash(i * 3) * w, hash(i * 5) * h, 2, 2); }
  g.lineWidth = 10; g.strokeStyle = INK; g.strokeRect(5, 5, w - 10, h - 10); return {c, g}; };
const lines = (g: CanvasRenderingContext2D, x: number, y: number, w: number, n: number, gap = 26) => { g.fillStyle = '#9a917c'; for (let r = 0; r < n; r++) g.fillRect(x, y + r * gap, w - (r % 3) * w * 0.12, 9); };
/** pencil sketch of a streetcar window with a blade on an arm (the blade itself is a separate mesh so it can sweep) */
const sketchTex = () => { const {c, g} = sheet(640, 512, '#f6efdc'); g.lineCap = g.lineJoin = 'round'; g.strokeStyle = '#3a3448';
  g.lineWidth = 12; g.strokeRect(110, 70, 420, 300); g.lineWidth = 4; g.beginPath(); g.moveTo(320, 70); g.lineTo(320, 60); g.stroke();
  g.strokeStyle = 'rgba(58,52,72,0.35)'; for (let i = 0; i < 16; i++) { g.beginPath(); g.moveTo(130 + i * 25, 95 + (i % 3) * 30); g.lineTo(140 + i * 25, 110 + (i % 3) * 30); g.stroke(); }   // sleet marks
  g.strokeStyle = '#3a3448'; g.lineWidth = 10; g.beginPath(); g.moveTo(320, 370); g.lineTo(320, 440); g.lineTo(380, 470); g.stroke();   // lever down into the car
  g.beginPath(); g.arc(380, 470, 12, 0, 7); g.stroke(); g.font = `900 40px ${FONT}`; g.fillStyle = '#3a3448'; g.textAlign = 'left'; g.fillText('LEVER', 404, 486);
  g.fillText('RUBBER BLADE', 120, 426); g.beginPath(); g.moveTo(250, 400); g.lineTo(290, 360); g.lineWidth = 3; g.stroke();
  g.beginPath(); g.arc(320, 370, 9, 0, 7); g.fillStyle = '#3a3448'; g.fill(); return tex(c); };
const patentTex = () => { const {c, g} = sheet(512, 680); g.textAlign = 'center'; g.fillStyle = INK;
  g.font = `900 30px ${FONT}`; g.fillText('UNITED STATES', 256, 70); g.fillText('PATENT OFFICE', 256, 106); g.fillRect(40, 124, 432, 5);
  g.font = `900 78px ${FONT}`; g.fillStyle = '#b2391f'; g.fillText('No. 743,801', 256, 220);
  g.font = `900 34px ${FONT}`; g.fillStyle = INK; g.fillText('WINDOW-CLEANING', 256, 288); g.fillText('DEVICE', 256, 326);
  g.font = `900 26px ${FONT}`; g.fillText('MARY ANDERSON', 256, 376); g.fillText('NOV. 10, 1903', 256, 410);
  g.strokeStyle = INK; g.lineWidth = 5; g.strokeRect(150, 440, 212, 140); g.beginPath(); g.moveTo(256, 580); g.lineTo(200, 470); g.stroke();
  g.beginPath(); g.arc(470, 620, 34, 0, 7); g.fillStyle = '#c8432a'; g.fill(); g.stroke(); return tex(c); };
const letterTex = () => { const {c, g} = sheet(512, 680); g.textAlign = 'left'; g.fillStyle = INK;
  g.font = `900 30px ${FONT}`; g.textAlign = 'center'; g.fillText('DINNING & ECKENSTEIN', 256, 66); g.font = `900 22px ${FONT}`; g.fillText('MONTREAL  ·  1905', 256, 98); g.fillRect(40, 114, 432, 4);
  g.textAlign = 'left'; g.font = `900 30px ${FONT}`; g.fillText('Dear Madam,', 48, 170); lines(g, 48, 200, 416, 3);
  g.font = `900 40px ${FONT}`; g.fillStyle = '#b2391f'; g.fillText('not of such', 48, 330); g.fillText('COMMERCIAL', 48, 384); g.fillText('VALUE', 48, 438);
  lines(g, 48, 478, 416, 3); g.fillStyle = INK; g.font = `900 26px ${FONT}`; g.fillText('We regret...', 48, 600); return tex(c); };
const calTex = (year: number) => { const {c, g} = sheet(384, 512, '#fbf3e0'); g.fillStyle = '#b2391f'; g.fillRect(10, 10, 364, 110);
  g.fillStyle = '#fbf3e0'; g.textAlign = 'center'; g.font = `900 40px ${FONT}`; g.fillText('JANUARY', 192, 82);
  g.fillStyle = INK; g.font = `900 120px ${FONT}`; g.fillText(String(year), 192, 270);
  g.fillStyle = '#9a917c'; for (let r = 0; r < 4; r++) for (let k = 0; k < 7; k++) g.fillRect(40 + k * 44, 330 + r * 40, 28, 22); return tex(c); };

// ---------- materials (built once) ----------
const MAT = (() => { if (typeof document === 'undefined') return null as any; return {
  red: toon({color: '#b8402c'}, 0.8), redD: toon({color: '#8a2e22'}, 0.6), cream: toon({color: '#f2e3c0'}), roof: toon({color: '#3d4a66'}), roofD: toon({color: '#2c3449'}),
  iron: toon({color: '#2b2a33'}), brass: toon({color: '#d8a040', emissive: '#3a2a10'}, 1.2), wood: toon({color: '#8a5a32'}), rattan: toon({color: '#d8ae6a'}), floor: toon({color: '#6b5240'}),
  wheel: toon({color: '#26222a'}), rail: toon({color: '#8a8a92'}, 1.0), lamp: new THREE.MeshBasicMaterial({color: new THREE.Color(1.8, 1.55, 1.1)}),
  glass: new THREE.MeshBasicMaterial({color: '#bcd6ea', transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide}),
  snowGlass: new THREE.MeshBasicMaterial({map: snowGlassTex(), transparent: true, depthWrite: false, side: THREE.DoubleSide}),
  snowGlass2: new THREE.MeshBasicMaterial({map: snowGlassTex(), transparent: true, depthWrite: false, side: THREE.DoubleSide}),
  rainGlass: new THREE.MeshBasicMaterial({map: rainGlassTex(), transparent: true, depthWrite: false, side: THREE.DoubleSide}),
  snowGround: new THREE.MeshBasicMaterial({map: snowGroundTex(), transparent: true, depthWrite: false, opacity: 1}),
  side: toon({map: boardTex('BROADWAY  ·  42ND ST', '#f2e3c0', '#8a2e22')}), dest: toon({map: boardTex('BROADWAY', '#241726', '#f2c23a')}),
  rubber: toon({color: '#1e1a22'}), arm: toon({color: '#3a3644'}, 1.0),
  flake: new THREE.MeshBasicMaterial({color: '#ffffff', transparent: true, opacity: 0.9, depthWrite: false, fog: false, side: THREE.DoubleSide}),
  drop: new THREE.MeshBasicMaterial({color: '#dbe8f6', transparent: true, opacity: 0.55, depthWrite: false, fog: false, side: THREE.DoubleSide}),
  sketch: new THREE.MeshToonMaterial({map: sketchTex(), color: '#cfc5b0', side: THREE.DoubleSide}), patent: new THREE.MeshToonMaterial({map: patentTex(), color: '#cfc5b0', side: THREE.DoubleSide}),
  letter: new THREE.MeshToonMaterial({map: letterTex(), color: '#cfc5b0', side: THREE.DoubleSide}), pencil: new THREE.MeshBasicMaterial({color: '#3a3448'}),
  cal: new Map<number, THREE.Material>(),
}; })();
const calMat = (y: number) => { if (!MAT.cal.has(y)) MAT.cal.set(y, new THREE.MeshToonMaterial({map: calTex(y), color: '#e6dccb'})); return MAT.cal.get(y)!; };

const M: React.FC<{m: THREE.Material; p: V3; s: V3; r?: V3; g?: THREE.BufferGeometry; sh?: boolean; rc?: boolean}> = ({m, p, s, r = [0, 0, 0], g = box, sh = true, rc = true}) =>
  <mesh geometry={g} material={m} position={p} scale={s} rotation={r} castShadow={sh} receiveShadow={rc} />;

// ---------- streetcar ----------
/** streetcar pose. Local frame: x = length (front at +x), z = width, floor at FLOOR. snowL / snowR = wet snow on the two halves of
 *  the middle windscreen pane (0..1). */
export type TramP = {p: V3; ry?: number; snowL?: number; snowR?: number; spin?: number; cut?: -1 | 0 | 1};   // cut = hide the side wall at local z<0 / z>0 (cutaway view inside)
export const TRAM_FLOOR = 0.38;
export const TRAM_HALF: [number, number] = [4.5, 1.27];   // half length, half width
/** local -> world (yaw only) */
export const tramToWorld = (t: TramP, l: V3): V3 => { const r = t.ry ?? 0, c = Math.cos(r), s = Math.sin(r); return [t.p[0] + l[0] * c + l[2] * s, t.p[1] + l[1], t.p[2] - l[0] * s + l[2] * c]; };
const FL = TRAM_FLOOR, BL = 3.6, HL = 4.5, HW = 1.22, SILL = 1.25, TOP = 2.25, EAVE = 2.55;

export const Streetcar: React.FC<{t: TramP}> = ({t}) => {
  const m = MAT, sp = t.spin ?? 0, posts = Array.from({length: 9}, (_, i) => -BL + i * 0.9);
  return (
    <group position={t.p} rotation={[0, t.ry ?? 0, 0]}>
      {/* running gear */}
      <M m={m.iron} p={[0, 0.24, 0]} s={[6.6, 0.18, 2.0]} />
      {[-2.6, -1.8, 1.8, 2.6].map((x) => [-0.72, 0.72].map((z) => <group key={x + '_' + z} position={[x, 0.3, z * 1.06]} rotation={[Math.PI / 2, sp, 0]}>
        <mesh geometry={cyl} material={m.wheel} scale={[0.32, 0.1, 0.32]} castShadow /><mesh geometry={cyl} material={m.rail} scale={[0.12, 0.12, 0.12]} /><mesh geometry={box} material={m.rail} scale={[0.04, 0.125, 0.5]} /></group>))}
      <M m={m.wood} p={[0, FL - 0.04, 0]} s={[2 * HL, 0.08, 2 * HW + 0.06]} />
      {/* floor + benches + ceiling (inside) */}
      <M m={m.floor} p={[0, FL + 0.005, 0]} s={[2 * BL, 0.01, 2 * HW - 0.1]} sh={false} />
      {[-1, 1].map((sd) => <group key={'b' + sd}>
        <M m={m.rattan} p={[0, FL + 0.43, sd * 0.94]} s={[2 * BL - 0.4, 0.07, 0.46]} /><M m={m.wood} p={[0, FL + 0.2, sd * 1.0]} s={[2 * BL - 0.4, 0.4, 0.3]} />
        {sd !== (t.cut ?? 0) && <M m={m.rattan} p={[0, FL + 0.72, sd * 1.15]} s={[2 * BL - 0.4, 0.5, 0.06]} r={[sd * 0.12, 0, 0]} />}</group>)}
      <M m={m.cream} g={plane} p={[0, EAVE - 0.02, 0]} s={[2 * BL, 2 * HW, 1]} r={[Math.PI / 2, 0, 0]} sh={false} />
      {[-2.4, 0, 2.4].map((x) => <mesh key={'l' + x} geometry={sph} material={m.lamp} position={[x, EAVE - 0.1, 0]} scale={0.07} />)}
      {/* body sides */}
      {[-1, 1].filter((sd) => sd !== (t.cut ?? 0)).map((sd) => <group key={'s' + sd}>
        <M m={m.red} p={[0, (FL + SILL) / 2, sd * HW]} s={[2 * BL, SILL - FL, 0.08]} />
        <M m={m.redD} p={[0, FL + 0.12, sd * (HW + 0.045)]} s={[2 * BL + 0.02, 0.1, 0.02]} sh={false} />
        <M m={m.cream} p={[0, SILL + 0.03, sd * HW]} s={[2 * BL + 0.04, 0.08, 0.14]} />
        {posts.map((x) => <M key={x} m={m.cream} p={[x, (SILL + TOP) / 2, sd * HW]} s={[0.1, TOP - SILL, 0.09]} />)}
        {posts.slice(0, -1).map((x) => <mesh key={'g' + x} geometry={plane} material={m.glass} position={[x + 0.45, (SILL + TOP) / 2 + 0.15, sd * HW]} scale={[0.8, 0.62, 1]} />)}
        <M m={m.cream} p={[0, (TOP + EAVE) / 2, sd * HW]} s={[2 * BL + 0.04, EAVE - TOP, 0.09]} />
        <mesh geometry={plane} material={m.side} position={[0, (TOP + EAVE) / 2, sd * (HW + 0.05)]} rotation={[0, sd > 0 ? 0 : Math.PI, 0]} scale={[4.6, 0.24, 1]} />
      </group>)}
      {/* bulkheads with doorways */}
      {[-1, 1].map((e) => <group key={'k' + e}>{[-1, 1].map((sd) => <M key={sd} m={m.red} p={[e * BL, (FL + EAVE) / 2, sd * 0.86]} s={[0.08, EAVE - FL, 0.72]} />)}
        <M m={m.red} p={[e * BL, (2.1 + EAVE) / 2, 0]} s={[0.08, EAVE - 2.1, 1.0]} /></group>)}
      {/* platforms: dash, windscreen, controller, headlamp */}
      {[-1, 1].map((e) => <group key={'p' + e}>
        <M m={m.red} p={[e * (HL - 0.04), (FL + SILL) / 2, 0]} s={[0.08, SILL - FL, 2.0]} />
        {[-1, 1].map((sd) => <M key={sd} m={m.red} p={[e * (HL - 0.2), (FL + SILL) / 2, sd * 1.02]} s={[0.4, SILL - FL, 0.08]} r={[0, sd * e * 0.5, 0]} />)}
        <M m={m.cream} p={[e * (HL - 0.04), SILL + 0.03, 0]} s={[0.12, 0.08, 2.04]} />
        {[-1.0, -0.42, 0.42, 1.0].map((z) => <M key={z} m={m.cream} p={[e * (HL - 0.04), (SILL + TOP) / 2, z]} s={[0.09, TOP - SILL, 0.08]} />)}
        <M m={m.cream} p={[e * (HL - 0.04), TOP + 0.04, 0]} s={[0.1, 0.08, 2.04]} />
        {[-0.71, 0.71].map((z) => <mesh key={z} geometry={plane} material={m.glass} position={[e * (HL - 0.04), (SILL + TOP) / 2, z]} rotation={[0, Math.PI / 2, 0]} scale={[0.5, 0.92, 1]} />)}
        <mesh geometry={plane} material={m.glass} position={[e * (HL - 0.04), (SILL + TOP) / 2, 0]} rotation={[0, Math.PI / 2, 0]} scale={[0.8, 0.92, 1]} />
        <mesh geometry={plane} material={m.dest} position={[e * (HL + 0.03), (TOP + EAVE) / 2 + 0.02, 0]} rotation={[0, e * Math.PI / 2, 0]} scale={[1.6, 0.22, 1]} />
        <M m={m.cream} p={[e * (HL - 0.04), (TOP + EAVE) / 2, 0]} s={[0.08, EAVE - TOP, 2.04]} />
        <mesh geometry={sph} material={m.lamp} position={[e * (HL + 0.05), 0.95, 0]} scale={0.1} /><M m={m.brass} g={cyl} p={[e * (HL + 0.02), 0.95, 0]} s={[0.14, 0.08, 0.14]} r={[0, 0, Math.PI / 2]} sh={false} />
        <M m={m.iron} p={[e * (HL - 0.35), FL + 0.5, -0.45]} s={[0.22, 1.0, 0.26]} /><M m={m.brass} g={cyl} p={[e * (HL - 0.35), FL + 1.04, -0.45]} s={[0.1, 0.06, 0.1]} sh={false} />
        <M m={m.iron} p={[e * (HL + 0.12), 0.42, 0]} s={[0.24, 0.12, 1.6]} />
      </group>)}
      {/* wet snow on the front windscreen (two halves of the middle pane) */}
      {(t.snowL ?? 0) > 0.01 && <mesh geometry={plane} material={(m.snowGlass.opacity = t.snowL!, m.snowGlass)} position={[HL + 0.005, (SILL + TOP) / 2, -0.2]} rotation={[0, Math.PI / 2, 0]} scale={[0.4, 0.92, 1]} renderOrder={2} />}
      {(t.snowR ?? 0) > 0.01 && <mesh geometry={plane} material={(m.snowGlass2.opacity = t.snowR!, m.snowGlass2)} position={[HL + 0.005, (SILL + TOP) / 2, 0.2]} rotation={[0, Math.PI / 2, 0]} scale={[0.4, 0.92, 1]} renderOrder={2} />}
      {/* roof: deck + monitor + trolley pole */}
      <M m={m.roof} p={[0, EAVE + 0.05, 0]} s={[2 * HL + 0.2, 0.1, 2 * HW + 0.24]} sh={false} />
      <M m={m.roofD} p={[0, EAVE + 0.2, 0]} s={[2 * BL - 0.4, 0.22, 1.2]} sh={false} />
      <M m={m.cream} p={[0, EAVE + 0.2, 0]} s={[2 * BL - 0.6, 0.12, 1.22]} sh={false} />
      <M m={m.iron} p={[-1.0, EAVE + 0.38, 0]} s={[0.3, 0.14, 0.3]} sh={false} />
      <mesh geometry={cyl} material={m.iron} position={[-2.3, EAVE + 1.62, 0]} rotation={[0, 0, Math.atan2(2.6, 2.5)]} scale={[0.025, 3.6, 0.025]} />
      <mesh geometry={sph} material={m.brass} position={[-3.6, EAVE + 2.86, 0]} scale={0.06} />
    </group>
  );
};

/** rails along the street (x) at the tram's centre line and the trolley wire overhead */
export const Rails: React.FC<{z: number; wireY?: number}> = ({z, wireY = 5.45}) => (<>
  {[-0.72, 0.72].map((d) => <mesh key={d} geometry={box} material={MAT.rail} position={[0, -0.022, z + d]} scale={[180, 0.03, 0.09]} receiveShadow />)}
  <mesh geometry={cyl} material={MAT.iron} position={[0, wireY, z]} rotation={[0, 0, Math.PI / 2]} scale={[0.012, 180, 0.012]} />
  {Array.from({length: 9}, (_, i) => -40 + i * 10).map((x) => <group key={x}>
    <mesh geometry={cyl} material={MAT.iron} position={[x, wireY + 0.02, (z + 18.6) / 2]} rotation={[Math.PI / 2, 0, 0]} scale={[0.008, 18.6 - z, 0.008]} />
  </group>)}
</>);

/** patchy snow over the street and sidewalks (k = 0..1) */
export const SnowGround: React.FC<{k: number}> = ({k}) => {
  if (k <= 0.01) return null;
  const mt = MAT.snowGround as THREE.MeshBasicMaterial; mt.opacity = k; mt.map!.repeat.set(14, 2.4);
  return <mesh geometry={plane} material={mt} position={[0, 0.006, 13.2]} rotation={[-Math.PI / 2, 0, 0]} scale={[120, 20, 1]} renderOrder={1} />;
};

// ---------- weather ----------
/** falling snow / rain around a centre point. Deterministic per frame. `skip` = boxes (x0,x1,z0,z1,ytop) the particles stay out of
 *  (inside a streetcar). Particles are depthWrite-off cards, so the ink pass leaves them alone. */
export type WeatherP = {kind: 'snow' | 'rain'; amt: number; c: V3; skip?: [number, number, number, number, number][]};
const N_WEATHER = 1400;
export const Weather: React.FC<{w: WeatherP | null; f: number; cam: THREE.Vector3}> = ({w, f, cam}) => {
  const mesh = useMemo(() => { const g = new THREE.InstancedMesh(plane, MAT.flake, N_WEATHER); g.frustumCulled = false; g.renderOrder = 5; return g; }, []);
  const flakes = useMemo(() => { const g = new THREE.InstancedMesh(circ, MAT.flake, N_WEATHER); g.frustumCulled = false; g.renderOrder = 5; return g; }, []);
  if (!w || w.amt <= 0.01) return null;
  const snow = w.kind === 'snow', t = f / 30, H = 9, R = snow ? 7 : 8, o = new THREE.Object3D(), n = Math.floor(N_WEATHER * cl(w.amt));
  const im = snow ? flakes : mesh; im.material = snow ? MAT.flake : MAT.drop; im.count = n;
  const yaw = Math.atan2(cam.x - w.c[0], cam.z - w.c[2]);
  for (let i = 0; i < n; i++) {
    const hx = hash(i * 1.17), hz = hash(i * 2.31), hy = hash(i * 3.77), sp = snow ? 0.9 + hash(i * 5.1) * 0.6 : 9 + hash(i * 5.1) * 3;
    let x = w.c[0] + (hx - 0.5) * 2 * R, z = w.c[2] + (hz - 0.5) * 2 * R;
    const y = H - ((t * sp + hy * H) % H);
    if (snow) { x += Math.sin(t * 1.3 + i) * 0.25 + t * 0.35; z += Math.cos(t * 0.9 + i * 0.7) * 0.2; x = w.c[0] - R + ((x - (w.c[0] - R)) % (2 * R) + 2 * R) % (2 * R); }
    let hide = Math.hypot(x - cam.x, y - cam.y, z - cam.z) < (snow ? 1.6 : 0.8); for (const b of w.skip ?? []) if (x > b[0] && x < b[1] && z > b[2] && z < b[3] && y < b[4]) { hide = true; break; }
    o.position.set(x, y, z); o.rotation.set(0, Math.atan2(cam.x - x, cam.z - z), snow ? t * 2 + i : -0.12);
    const s = hide ? 0 : snow ? 0.035 + hash(i * 7.3) * 0.03 : 1;
    o.scale.set(snow ? s * 0.5 : 0.014 * s, snow ? s * 0.5 : 0.34 * s, 1); o.updateMatrix(); im.setMatrixAt(i, o.matrix);
  }
  im.instanceMatrix.needsUpdate = true; void yaw;
  return <primitive object={im} />;
};

// ---------- the hero: a windscreen wiper for the downtown Car ----------
/** windscreen glass + one wiper arm on a downtown Car. a = sweep 0..1 (0 = parked flat), wet = rain on the glass. */
export type WiperP = {c: CarP; a: number; wiper: boolean; wet?: number};
const PHI = Math.atan2(0.38, 0.48);   // windscreen rake (car local): up-the-glass direction u = (-sin PHI, cos PHI)
export const CarGlass: React.FC<{w: WiperP}> = ({w}) => {
  const c = w.c, th = 0.12 + w.a * 1.75;
  return (
    <group position={c.p} rotation={[0, c.ry ?? 0, 0]}>
      <group position={[0.68, 1.3, 0]} rotation={[0, 0, PHI]}>
        {(w.wet ?? 0) > 0.01 && <mesh geometry={plane} material={MAT.rainGlass} position={[0.075, 0.05, 0]} rotation={[0, Math.PI / 2, 0]} scale={[1.3, 0.56, 1]} />}
        {w.wiper && [-0.45, 0.12].map((z) => <group key={z} position={[0.085, -0.22, z]} rotation={[-th, 0, 0]}>
          <mesh geometry={box} material={MAT.arm} position={[0, 0, 0.2]} scale={[0.025, 0.025, 0.42]} castShadow />
          <mesh geometry={box} material={MAT.rubber} position={[0.012, 0, 0.26]} scale={[0.03, 0.05, 0.36]} />
          <mesh geometry={sph} material={MAT.iron} scale={0.035} />
        </group>)}
      </group>
    </group>
  );
};

// ---------- story papers ----------
/** a sheet held up / on a desk: kind picks the page; s = size (m, height); k = pop-in 0..1; sweep = sketch blade 0..1 */
export type PaperP = {kind: 'sketch' | 'patent' | 'letter'; p: V3; ry: number; rx?: number; s?: number; k?: number; sweep?: number};
export const Paper: React.FC<{q: PaperP}> = ({q}) => {
  const h = (q.s ?? 0.3) * sm(q.k ?? 1), sk = q.kind === 'sketch', w = sk ? h * 1.25 : h * 0.753, mt = sk ? MAT.sketch : q.kind === 'patent' ? MAT.patent : MAT.letter;
  if (h < 0.005) return null;
  const sw = q.sweep ?? 0, ang = Math.PI * 0.08 + sw * Math.PI * 0.84;   // blade pivot at the bottom middle of the drawn window
  return (
    <group position={q.p} rotation={[q.rx ?? 0, q.ry, 0]}>
      <mesh geometry={plane} material={mt} scale={[w, h, 1]} castShadow />
      {sk && <group position={[0, h * (0.5 - 370 / 512), 0.004]} rotation={[0, 0, ang]}>
        <mesh geometry={box} material={MAT.pencil} position={[w * 0.18, 0, 0]} scale={[w * 0.36, h * 0.012, 0.002]} />
        <mesh geometry={box} material={MAT.rubber} position={[w * 0.3, 0, 0.001]} scale={[w * 0.22, h * 0.03, 0.002]} />
      </group>}
    </group>
  );
};
/** wall calendar showing a year; flip 0..1 = the old page tearing away */
export const Calendar: React.FC<{p: V3; ry: number; year: number; prev?: number; flip?: number; s?: number}> = ({p, ry, year, prev, flip = 1, s = 0.6}) => (
  <group position={p} rotation={[0, ry, 0]}>
    <M m={MAT.iron} p={[0, s * 0.68, -0.01]} s={[s * 0.1, s * 0.06, 0.02]} sh={false} />
    <mesh geometry={plane} material={calMat(year)} scale={[s * 0.75, s, 1]} position={[0, 0, 0.002]} />
    {prev !== undefined && flip < 1 && <group position={[0, s * 0.5, 0.006]} rotation={[-sm(flip) * 1.9, 0, sm(flip) * 0.5]}>
      <mesh geometry={plane} material={calMat(prev)} position={[0, -s * 0.5, 0]} scale={[s * 0.75, s, 1]} /></group>}
  </group>
);
export {MAT as STREETCAR_MATS};
void circ;
