// Prince Rupert's Drop · PROPS: painted anvil, Prince Rupert's drop, hammers, brass tweezers, quench barrel, forge hearth, X-ray rig, emissive signs.
import * as THREE from "three";
import { Builder } from "../../kit/builder";
import { worldMat } from "../../kit/light";
import { paintedWood, paintedMetal } from "../../kit/painted_wood";
import { ANVIL_STUMP_H, ANVIL_TOP, DROP_HEAD_R, QUENCH_BARREL, barrelRadius } from "./layout";

export const matFlat = (color: string, shine = 0.08, trans?: number) => {
  const m = worldMat(color, { shine });
  if (trans !== undefined && trans < 1) {
    m.transparent = true;
    m.opacity = trans;
    m.depthWrite = false;
  }
  return m;
};

/** Heavy oak stump bound with forged hoops + tapered iron anvil (`ANVIL_TOP = 0.86m`). */
export function buildAnvil(): THREE.Group {
  const g = new THREE.Group();
  const oak = paintedWood({ base: "#9C6B3F", metres: 0.7, box: false, width: 0.14, grain: 1.4, edge: 0.22, seamWidth: 0.01 });
  const iron = paintedMetal("#464F5E", { rough: 0.34, metal: 0.35 });
  const hoop = paintedMetal("#2E3542", { rough: 0.38, metal: 0.3 });

  const stump = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.34, ANVIL_STUMP_H, 24), oak);
  stump.position.y = ANVIL_STUMP_H / 2;
  g.add(stump);

  for (const hy of [0.1, 0.42]) {
    const band = new THREE.Mesh(new THREE.CylinderGeometry(0.32 - hy * 0.1, 0.33 - hy * 0.1, 0.05, 24, 1, true), hoop);
    band.position.y = hy;
    g.add(band);
  }

  const B = new Builder();
  const y0 = ANVIL_STUMP_H;
  // Base foot plate -> narrow waist -> heavy work body -> horn
  B.box(0.46, 0.08, 0.30, iron, 0.0, y0 + 0.04, 0, 0.02);
  B.box(0.26, 0.14, 0.20, iron, -0.02, y0 + 0.14, 0, 0.025);
  B.box(0.54, 0.15, 0.26, iron, 0.0, y0 + 0.285, 0, 0.022);
  // Horn pointing left (-x)
  B.cyl(0.095, 0.24, iron, -0.36, y0 + 0.28, 0, [0, 0, Math.PI / 2], 14, 0.022);
  // Heel step on right (+x)
  B.box(0.14, 0.08, 0.22, iron, 0.28, y0 + 0.30, 0, 0.015);
  g.add(B.done(true));

  g.traverse((o) => {
    if ((o as THREE.Mesh).isMesh) {
      o.castShadow = true;
      o.receiveShadow = true;
    }
  });
  return g;
}

export type DropRig = {
  group: THREE.Group;
  headMesh: THREE.Mesh;
  tailMesh: THREE.Mesh;
  shatterGroup: THREE.Group;
  dustMound: THREE.Mesh;
  glintSprite: THREE.Sprite;
  update: (opts: { intact: boolean; crackFrac: number; dustFrac: number; glintScale: number }) => void;
};

/** Glowing translucent aqua-teal Prince Rupert's Drop + curved tail + shatter debris + white powder heap. */
export function buildDrop(): DropRig {
  const group = new THREE.Group();
  group.userData.noInk = true;

  // Bulbous teardrop profile via LatheGeometry rotated sideways along +x
  const prof: THREE.Vector2[] = [];
  const N = 22;
  for (let i = 0; i <= N; i++) {
    const t = i / N;
    const x = t * 0.24 - 0.06;
    const r =
      t < 0.38
        ? DROP_HEAD_R * Math.sin((t / 0.38) * (Math.PI / 2))
        : DROP_HEAD_R * Math.pow(Math.max(0.08, 1 - (t - 0.38) / 0.62), 1.65);
    prof.push(new THREE.Vector2(Math.max(0.002, r), x));
  }
  const glassMat = new THREE.MeshStandardMaterial({
    color: "#72F0F7",
    emissive: new THREE.Color("#0D7B88"),
    emissiveIntensity: 0.42,
    roughness: 0.14,
    metalness: 0.05,
    transparent: true,
    opacity: 0.88,
  });
  const headGeo = new THREE.LatheGeometry(prof, 28);
  headGeo.rotateZ(-Math.PI / 2);
  const headMesh = new THREE.Mesh(headGeo, glassMat);
  headMesh.castShadow = true;
  group.add(headMesh);

  // Curved glass tail neck extending to x = +0.33
  const curve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0.16, 0.0, 0.0),
    new THREE.Vector3(0.24, 0.014, 0.008),
    new THREE.Vector3(0.32, -0.004, 0.002),
  ]);
  const tailGeo = new THREE.TubeGeometry(curve, 16, 0.009, 10, false);
  const tailMesh = new THREE.Mesh(tailGeo, glassMat);
  tailMesh.castShadow = true;
  group.add(tailMesh);

  // Bright star glint sprite on the drop shoulder
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const ctx = c.getContext("2d")!;
  const gr = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  gr.addColorStop(0, "rgba(255,255,255,1)");
  gr.addColorStop(0.22, "rgba(200,255,255,0.85)");
  gr.addColorStop(0.6, "rgba(120,245,255,0.22)");
  gr.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = gr;
  ctx.fillRect(0, 0, 128, 128);
  const glintTex = new THREE.CanvasTexture(c);
  glintTex.colorSpace = THREE.SRGBColorSpace;
  const glintSprite = new THREE.Sprite(
    new THREE.SpriteMaterial({
      map: glintTex,
      color: "#ffffff",
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      transparent: true,
      toneMapped: false,
    })
  );
  glintSprite.position.set(-0.02, 0.055, 0.055);
  group.add(glintSprite);

  // Flying glass shard & powder ring for Beat 14 1,700 m/s explosion
  const shatterGroup = new THREE.Group();
  const shardMat = new THREE.MeshStandardMaterial({
    color: "#E8FEFF",
    emissive: new THREE.Color("#7BEFF5"),
    emissiveIntensity: 0.7,
    roughness: 0.25,
  });
  const shardDirs: [number, number, number, number][] = [];
  for (let i = 0; i < 24; i++) {
    const phi = (i / 24) * Math.PI * 2;
    const elev = ((i % 5) / 5) * 0.9 + 0.15;
    const m = new THREE.Mesh(new THREE.OctahedronGeometry(0.022 + (i % 3) * 0.01, 0), shardMat);
    shatterGroup.add(m);
    shardDirs.push([Math.cos(phi), Math.sin(elev), Math.sin(phi), 0.7 + (i % 4) * 0.35]);
  }
  shatterGroup.visible = false;
  group.add(shatterGroup);

  // Settled white powder puff on anvil
  const dustMat = matFlat("#F4F8FA", 0.02);
  const dustMound = new THREE.Mesh(new THREE.SphereGeometry(0.11, 16, 10), dustMat);
  dustMound.scale.set(1.25, 0.22, 1.0);
  dustMound.position.set(-0.02, -0.072, 0.0);
  dustMound.visible = false;
  group.add(dustMound);

  return {
    group,
    headMesh,
    tailMesh,
    shatterGroup,
    dustMound,
    glintSprite,
    update: ({ intact, crackFrac, dustFrac, glintScale }) => {
      headMesh.visible = intact;
      tailMesh.visible = intact;
      glintSprite.visible = intact && glintScale > 0.01;
      glintSprite.scale.setScalar(0.15 * glintScale);
      if (crackFrac > 0 && crackFrac < 1) {
        shatterGroup.visible = true;
        shatterGroup.children.forEach((ch, idx) => {
          const [dx, dy, dz, spd] = shardDirs[idx];
          const d = crackFrac * 1.6 * spd;
          ch.position.set(dx * d, dy * d - 0.35 * crackFrac * crackFrac, dz * d);
          ch.rotation.set(crackFrac * 8 + idx, crackFrac * 11, idx);
          ch.scale.setScalar(Math.max(0.05, 1 - crackFrac * 0.85));
        });
      } else {
        shatterGroup.visible = false;
      }
      dustMound.visible = dustFrac > 0.01;
      dustMound.scale.set(1.25 * Math.min(1, dustFrac), 0.24 * Math.min(1, dustFrac), 1.0 * Math.min(1, dustFrac));
    },
  };
}

/** Small hand steel hammer: origin = grip point `[0,0,0]`, handle extends upward/head sits cleanly at `[0, 0.28, 0]`. */
export function buildSmallHammer(): { group: THREE.Group; dustCap: THREE.Mesh } {
  const B = new Builder();
  const ash = paintedWood({ base: "#C48E54", metres: 0.4, width: 0.08, grain: 1.3 });
  const steel = paintedMetal("#7D8899", { rough: 0.28, metal: 0.42 });
  B.cyl(0.017, 0.32, ash, 0, 0.14, 0, [0, 0, 0], 12, 0.015);
  B.box(0.15, 0.068, 0.068, steel, 0, 0.30, 0, 0.012);
  const group = B.done(true);

  const dustMat = matFlat("#F5F9FC", 0.02);
  const dustCap = new THREE.Mesh(new THREE.SphereGeometry(0.055, 12, 8), dustMat);
  dustCap.scale.set(1.15, 0.25, 0.85);
  dustCap.position.set(0, 0.338, 0);
  dustCap.visible = false;
  group.add(dustCap);
  return { group, dustCap };
}

/** Heavy 10kg Blacksmith Sledgehammer: origin = grip point, long 0.72m ash handle + massive iron head. */
export function buildSledgehammer(): THREE.Group {
  const B = new Builder();
  const hickory = paintedWood({ base: "#A96E3B", metres: 0.7, width: 0.08, grain: 1.5 });
  const iron = paintedMetal("#3A424E", { rough: 0.36, metal: 0.4 });
  const trim = paintedMetal("#768194", { rough: 0.25, metal: 0.45 });
  B.cyl(0.022, 0.74, hickory, 0, 0.32, 0, [0, 0, 0], 12, 0.020);
  B.box(0.24, 0.115, 0.115, iron, 0, 0.70, 0, 0.018);
  B.box(0.26, 0.095, 0.095, trim, 0, 0.70, 0, 0.012);
  return B.done(true);
}

/** Precision brass tweezers: origin = center pinch grip, blades taper smoothly to +x tip (`+0.12m`). */
export function buildTweezers(): THREE.Group {
  const B = new Builder();
  const brass = paintedMetal("#E3B13B", { rough: 0.24, metal: 0.55 });
  B.box(0.16, 0.012, 0.008, brass, 0.04, 0.009, 0, 0.003, [0, 0, -0.07]);
  B.box(0.16, 0.012, 0.008, brass, 0.04, -0.009, 0, 0.003, [0, 0, 0.07]);
  B.box(0.025, 0.024, 0.014, brass, -0.045, 0, 0, 0.004);
  return B.done(true);
}

/** Oak stave quenching barrel with cobalt water disc and rising steam puffs. */
export function buildQuenchBarrel(): { group: THREE.Group; update: (t: number) => void } {
  const g = new THREE.Group();
  const H = QUENCH_BARREL.height;
  const prof: THREE.Vector2[] = [];
  for (let i = 0; i <= 14; i++) {
    const y = (i / 14) * H;
    prof.push(new THREE.Vector2(barrelRadius(y, H), y));
  }
  const geo = new THREE.LatheGeometry(prof, 32);
  const uv = geo.attributes.uv;
  const R = barrelRadius(H / 2, H);
  for (let i = 0; i < uv.count; i++) uv.setXY(i, (uv.getX(i) * 2 * Math.PI * R) / 0.9, (uv.getY(i) * H) / 0.9);
  const staves = paintedWood({ base: "#B87A40", metres: 0.9, box: false, width: 0.1, grain: 1.4, edge: 0.2, seamWidth: 0.01 });
  g.add(new THREE.Mesh(geo, staves));

  const hoopMat = paintedMetal("#434C5C", { rough: 0.35, metal: 0.35 });
  for (const u of [0.1, 0.32, 0.72, 0.92]) {
    const y0 = u * H - 0.022;
    const y1 = u * H + 0.022;
    const hMesh = new THREE.Mesh(new THREE.CylinderGeometry(barrelRadius(y1, H) + 0.006, barrelRadius(y0, H) + 0.006, 0.044, 32, 1, true), hoopMat);
    hMesh.position.y = u * H;
    g.add(hMesh);
  }
  const water = new THREE.Mesh(
    new THREE.CircleGeometry(barrelRadius(H - 0.08, H) * 0.92, 24).rotateX(-Math.PI / 2),
    matFlat("#1C8BE0", 0.65)
  );
  water.position.y = H - 0.08;
  g.add(water);

  const steamGrp = new THREE.Group();
  steamGrp.userData.noInk = true;
  const puffMat = matFlat("#F5FAFF", 0, 0.52);
  const puffs: THREE.Mesh[] = [];
  for (let i = 0; i < 4; i++) {
    const p = new THREE.Mesh(new THREE.SphereGeometry(0.065, 10, 8), puffMat);
    steamGrp.add(p);
    puffs.push(p);
  }
  g.add(steamGrp);
  g.traverse((o) => {
    if ((o as THREE.Mesh).isMesh && !o.userData.noInk) { o.castShadow = true; o.receiveShadow = true; }
  });

  return {
    group: g,
    update: (t) => {
      puffs.forEach((p, idx) => {
        const ph = (t * 0.45 + idx * 0.25) % 1;
        p.position.set(Math.sin(t * 1.3 + idx) * 0.06, H + 0.04 + ph * 0.45, Math.cos(t * 1.1 + idx) * 0.06);
        p.scale.setScalar((0.6 + ph * 0.7) * (1 - ph * 0.5));
      });
    },
  };
}

/** Warm brick blacksmith hearth with animated glowing ember flame. */
export function buildForgeHearth(): { group: THREE.Group; update: (t: number) => void } {
  const g = new THREE.Group();
  const stone = matFlat("#68707D", 0.06);
  const brick = matFlat("#B24938", 0.05);
  const hood = paintedMetal("#3A414E", { rough: 0.4, metal: 0.35 });
  const B = new Builder();
  B.box(1.15, 0.82, 0.85, stone, 0, 0.41, 0, 0.025);
  B.box(0.88, 0.14, 0.68, brick, 0, 0.89, 0, 0.02);
  B.box(0.92, 0.56, 0.72, hood, 0, 1.48, -0.05, 0.03);
  B.cyl(0.24, 1.35, hood, 0, 2.38, -0.08, [0, 0, 0], 10, 0.18);
  g.add(B.done(true));

  const fireGrp = new THREE.Group();
  fireGrp.userData.noInk = true;
  const fMat = new THREE.MeshStandardMaterial({
    color: "#FFB938",
    emissive: new THREE.Color("#FF6818"),
    emissiveIntensity: 2.3,
    roughness: 0.4,
  });
  const cones: THREE.Mesh[] = [];
  for (let i = 0; i < 3; i++) {
    const cone = new THREE.Mesh(new THREE.ConeGeometry(0.14 - i * 0.03, 0.34 - i * 0.05, 8), fMat);
    cone.position.set((i - 1) * 0.14, 1.06, 0.04);
    fireGrp.add(cone);
    cones.push(cone);
  }
  const coalBed = new THREE.Mesh(
    new THREE.CylinderGeometry(0.32, 0.35, 0.08, 12),
    new THREE.MeshStandardMaterial({ color: "#FF4D15", emissive: new THREE.Color("#FF3B08"), emissiveIntensity: 1.6 })
  );
  coalBed.position.set(0, 0.96, 0.04);
  fireGrp.add(coalBed);
  const hearthLight = new THREE.PointLight("#FF8A2B", 2.2, 5.2, 2);
  hearthLight.position.set(0, 1.25, 0.35);
  fireGrp.add(hearthLight);
  g.add(fireGrp);

  return {
    group: g,
    update: (t) => {
      const f = 1 + 0.04 * Math.sin(t * 9.5);
      hearthLight.intensity = 2.2 * f;
      cones.forEach((c, i) => {
        c.scale.set(1, 0.92 + 0.14 * Math.sin(t * 11 + i * 2.1), 1);
      });
    },
  };
}

/** Emissive painted sign board (`look_and_light.md` §6: bold text, emissive so light never washes it out). */
export function buildSign(text: string, sub = "", bg = "#1E293B", border = "#F59E0B"): THREE.Mesh {
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 192;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, 512, 192);
  ctx.strokeStyle = border;
  ctx.lineWidth = 14;
  ctx.strokeRect(10, 10, 492, 172);
  ctx.fillStyle = "#FFFFFF";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.font = sub ? "900 54px Arial Black, Arial, sans-serif" : "900 62px Arial Black, Arial, sans-serif";
  ctx.fillText(text.toUpperCase(), 256, sub ? 72 : 96);
  if (sub) {
    ctx.fillStyle = "#FCD34D";
    ctx.font = "800 34px Arial, sans-serif";
    ctx.fillText(sub.toUpperCase(), 256, 134);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.MeshStandardMaterial({
    map: tex,
    emissive: new THREE.Color("#ffffff"),
    emissiveMap: tex,
    emissiveIntensity: 0.72,
    roughness: 0.65,
  });
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.36, 0.04), mat);
  mesh.castShadow = true;
  return mesh;
}

/** X-Ray cutaway physics rig at `XRAY_OFFSET` (`[200,0,0]`): molten quench drop, 700 MPa shell, tension coil, 15,000 N hammer! */
export function buildCutawayRig(): {
  group: THREE.Group;
  update: (F: number) => void;
} {
  const group = new THREE.Group();
  group.userData.noInk = true;

  // Slate-blue cyclorama dome enclosing X-Ray stage (prevents grey sky void)
  const room = new THREE.Mesh(
    new THREE.CylinderGeometry(8.5, 8.5, 6.8, 32, 1, true),
    new THREE.MeshBasicMaterial({ color: "#192A4C", side: THREE.BackSide })
  );
  room.position.y = 2.6;
  group.add(room);
  const floor = new THREE.Mesh(new THREE.CircleGeometry(8.5, 32).rotateX(-Math.PI / 2), matFlat("#21355C", 0.1));
  group.add(floor);

  // Pedestal base
  const ped = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.65, 0.65, 24), matFlat("#314973", 0.2));
  ped.position.y = 0.325;
  group.add(ped);

  // Quench bucket for Beat 9 (`f843..984`)
  const qBucket = buildQuenchBarrel();
  qBucket.group.scale.setScalar(0.85);
  qBucket.group.position.set(0, 0.0, 0);
  group.add(qBucket.group);

  // Molten orange drop falling into water (`Beat 9`)
  const moltenMat = new THREE.MeshStandardMaterial({
    color: "#FF8A2B",
    emissive: new THREE.Color("#FF5010"),
    emissiveIntensity: 2.2,
    roughness: 0.2,
  });
  const moltenDrop = new THREE.Mesh(new THREE.SphereGeometry(0.16, 20, 16), moltenMat);
  moltenDrop.scale.set(1.35, 1.0, 1.0);
  group.add(moltenDrop);

  // Giant X-Ray transparent teardrop shell (`2.5x scale`, center `[0, 0.95, 0]`)
  const xrayDropGrp = new THREE.Group();
  xrayDropGrp.position.set(0, 0.95, 0);
  const prof: THREE.Vector2[] = [];
  for (let i = 0; i <= 20; i++) {
    const t = i / 20;
    const x = t * 0.72 - 0.22;
    const r = t < 0.38 ? 0.22 * Math.sin((t / 0.38) * (Math.PI / 2)) : 0.22 * Math.pow(Math.max(0.08, 1 - (t - 0.38) / 0.62), 1.65);
    prof.push(new THREE.Vector2(Math.max(0.008, r), x));
  }
  const shellGeo = new THREE.LatheGeometry(prof, 28);
  shellGeo.rotateZ(-Math.PI / 2);
  const shellMat = new THREE.MeshStandardMaterial({
    color: "#38BDF8",
    emissive: new THREE.Color("#0284C7"),
    emissiveIntensity: 0.9,
    transparent: true,
    opacity: 0.36,
    depthWrite: false,
  });
  xrayDropGrp.add(new THREE.Mesh(shellGeo, shellMat));

  // Coiled internal tension spring (`Beat 10`: orange stretched spring pulling inward)
  const springPts: THREE.Vector3[] = [];
  for (let i = 0; i <= 72; i++) {
    const u = i / 72;
    const ang = u * Math.PI * 10;
    const rad = 0.085 * (1 - u * 0.65);
    springPts.push(new THREE.Vector3(-0.14 + u * 0.56, Math.cos(ang) * rad, Math.sin(ang) * rad));
  }
  const springMat = new THREE.MeshStandardMaterial({
    color: "#FB923C",
    emissive: new THREE.Color("#F97316"),
    emissiveIntensity: 1.9,
  });
  const springMesh = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(springPts), 72, 0.015, 8, false), springMat);
  xrayDropGrp.add(springMesh);

  // Inward blue compression arrow cones around outer armor crust
  const arrowGrp = new THREE.Group();
  const arrMat = new THREE.MeshStandardMaterial({ color: "#60A5FA", emissive: new THREE.Color("#2563EB"), emissiveIntensity: 1.5 });
  for (let i = 0; i < 6; i++) {
    const ang = (i / 6) * Math.PI * 2;
    const cone = new THREE.Mesh(new THREE.ConeGeometry(0.036, 0.11, 10), arrMat);
    cone.position.set(-0.04, Math.cos(ang) * 0.31, Math.sin(ang) * 0.31);
    cone.rotation.x = ang - Math.PI;
    arrowGrp.add(cone);
  }
  xrayDropGrp.add(arrowGrp);

  // Glowing red danger ring on thin tail tip (`Beat 12`)
  const tailWarn = new THREE.Mesh(
    new THREE.TorusGeometry(0.075, 0.014, 10, 24),
    new THREE.MeshStandardMaterial({ color: "#EF4444", emissive: new THREE.Color("#DC2626"), emissiveIntensity: 2.2 })
  );
  tailWarn.position.set(0.46, -0.02, 0.0);
  tailWarn.rotation.y = Math.PI / 2;
  xrayDropGrp.add(tailWarn);

  group.add(xrayDropGrp);

  // Virtual strike hammer + "15,000 N" sign (`Beat 11`)
  const virtHammer = buildSledgehammer();
  virtHammer.position.set(-0.08, 1.15, 0);
  group.add(virtHammer);

  const signArmor = buildSign("700 MPa ARMOR", "15,000 N MAX", "#0F172A", "#38BDF8");
  signArmor.position.set(0, 1.58, -0.55);
  group.add(signArmor);

  const signTail = buildSign("THIN TAIL SKIN", "DO NOT PINCH", "#450A0A", "#EF4444");
  signTail.position.set(0.42, 1.48, -0.52);
  group.add(signTail);

  return {
    group,
    update: (F) => {
      const t = F / 30;
      const inQuench = F >= 843 && F < 984;
      qBucket.group.visible = inQuench;
      qBucket.update(t);
      moltenDrop.visible = inQuench;
      if (inQuench) {
        const k = Math.min(1, (F - 843) / 60);
        moltenDrop.position.set(0, 1.55 - k * 0.92, 0);
        moltenMat.color.lerpColors(new THREE.Color("#FF7A18"), new THREE.Color("#38BDF8"), Math.max(0, (k - 0.55) / 0.45));
        moltenMat.emissive.lerpColors(new THREE.Color("#FF4500"), new THREE.Color("#0284C7"), Math.max(0, (k - 0.55) / 0.45));
      }

      xrayDropGrp.visible = F >= 755 && !inQuench && F < 1336;
      ped.visible = xrayDropGrp.visible;
      springMesh.visible = F >= 984 || F < 843;
      const springPulse = 1 + 0.08 * Math.sin(t * 7.5);
      springMesh.scale.set(1, springPulse, springPulse);
      arrowGrp.visible = F >= 984 || F < 843;
      const arrShift = 0.03 * Math.sin(t * 6.0);
      arrowGrp.scale.setScalar(1 - arrShift);

      // Beat 11 virtual hammer bounce at f1165
      const inStrike = F >= 1133 && F < 1238;
      virtHammer.visible = inStrike;
      if (inStrike) {
        const dt = F - 1165;
        const swing = dt < 0 ? -0.9 + Math.min(1, (F - 1133) / 32) * 0.95 : -Math.abs(Math.sin(Math.min(Math.PI, dt * 0.14))) * 1.1;
        virtHammer.position.set(-0.08, 1.24, 0.35);
        virtHammer.rotation.set(0, 0, swing - 1.45);
      }

      tailWarn.visible = F >= 1238 && F < 1336;
      tailWarn.scale.setScalar(1 + 0.18 * Math.sin(t * 10));
      signArmor.visible = F >= 984 && F < 1238;
      signTail.visible = F >= 1238 && F < 1336;
    },
  };
}
