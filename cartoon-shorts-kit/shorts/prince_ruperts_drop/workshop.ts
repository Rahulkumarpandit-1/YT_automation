// Prince Rupert's Drop · WORLD: sunlit cobblestone smithy porch + rolling hills + forge hearth + quench barrel + hero anvil + X-ray stage.
import * as THREE from "three";
import { staticFile } from "remotion";
import { inkOutline, INK } from "../../kit/ink";
import { paintedWood, paintedMetal } from "../../kit/painted_wood";
import { applySiteLight } from "../../kit/character/paint";
import {
  ANVIL_AT,
  ANVIL_TOP,
  DROP_AT,
  HEARTH_AT,
  QUENCH_BARREL,
  XRAY_OFFSET,
  D_SCALE,
  SHATTER_F,
  TWEEZER_REST,
} from "./layout";
import { mountWorkshopLights, type Lights } from "./lights";
import {
  buildAnvil,
  buildCutawayRig,
  buildDrop,
  buildForgeHearth,
  buildQuenchBarrel,
  buildSign,
  buildSledgehammer,
  buildSmallHammer,
  buildTweezers,
  matFlat,
} from "./props";

function cobbleTex(): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 1024;
  const g = c.getContext("2d")!;
  g.fillStyle = "#5B6472";
  g.fillRect(0, 0, 1024, 1024);
  const cols = ["#8E96A4", "#7C8492", "#9AA2AF", "#868E9C", "#747D8B"];
  const rows = 8;
  const rh = 1024 / rows;
  for (let r = 0; r < rows; r++) {
    const colsN = 6;
    const cw = 1024 / colsN;
    const shift = (r % 2) * (cw * 0.5);
    for (let k = -1; k <= colsN; k++) {
      const x = k * cw + shift + 5;
      const y = r * rh + 5;
      g.fillStyle = cols[(r * 7 + k + 12) % cols.length];
      g.fillRect(x, y, cw - 10, rh - 10);
      g.fillStyle = "rgba(255,255,255,0.14)";
      g.fillRect(x, y, cw - 10, 6);
    }
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(6, 6);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export type WorkshopWorld = ReturnType<typeof mountWorkshop>;

export const mountWorkshop = (scene: THREE.Scene, gl: THREE.WebGLRenderer) => {
  gl.toneMapping = THREE.NeutralToneMapping;
  gl.toneMappingExposure = 1.0;

  const lights: Lights = mountWorkshopLights(scene, gl);
  const root = new THREE.Group();

  // Floor terrace + painted green rolling hillside backdrop (4-5 painted depth layers)
  const floorMat = new THREE.MeshStandardMaterial({ map: cobbleTex(), roughness: 0.88, metalness: 0.02 });
  const patio = new THREE.Mesh(new THREE.BoxGeometry(10.5, 0.3, 8.8), floorMat);
  patio.position.set(0, -0.15, -0.2);
  patio.receiveShadow = true;
  root.add(patio);

  // Outer hillside meadow & distant hills cleanly behind rear stone wall (radius*scaleZ = 39.2m & 50.4m)
  const hillNear = new THREE.Mesh(new THREE.SphereGeometry(28, 32, 16), matFlat("#5BA150", 0.02));
  hillNear.scale.set(2.2, 0.28, 1.4);
  hillNear.position.set(-4, -3.2, -56);
  const hillFar = new THREE.Mesh(new THREE.SphereGeometry(36, 32, 16), matFlat("#4A8F6B", 0.02));
  hillFar.scale.set(2.8, 0.38, 1.4);
  hillFar.position.set(8, -2.5, -88);
  root.add(hillNear, hillFar);

  // Open timber porch canopy beams & stone dwarf wall along rear perimeter (never blocks camera, shows sky!)
  const timber = paintedWood({ base: "#7A4C2B", metres: 1.5, width: 0.24, grain: 1.3 });
  const stoneWall = matFlat("#9AA3B0", 0.05);
  const rearWall = new THREE.Mesh(new THREE.BoxGeometry(9.2, 0.72, 0.38), stoneWall);
  rearWall.position.set(0, 0.36, -3.6);
  for (const px of [-3.6, -1.2, 1.4, 3.6]) {
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.24, 3.4, 0.24), timber);
    post.position.set(px, 1.7, -3.55);
    root.add(post);
  }
  const topBeam = new THREE.Mesh(new THREE.BoxGeometry(9.6, 0.28, 0.32), timber);
  topBeam.position.set(0, 3.4, -3.55);
  root.add(rearWall, topBeam);

  // Readable English signs (`look_and_light.md` §6: bold, emissive)
  const signForge = buildSign("FORGE LAB", "PRESSURE TEST", "#1E293B", "#F59E0B");
  signForge.position.set(0.05, 2.38, -3.35);
  const signWarn = buildSign("DO NOT TOUCH TAIL", "15,000 N HEAD", "#3F1414", "#F87171");
  signWarn.position.set(1.95, 1.78, -3.32);
  root.add(signForge, signWarn);

  // Hero anvil at [0,0,0]
  const anvil = buildAnvil();
  anvil.position.set(ANVIL_AT[0], 0, ANVIL_AT[1]);
  root.add(anvil);

  // Hero Prince Rupert's Drop sitting cleanly atop the anvil
  const dropRig = buildDrop();
  dropRig.group.position.set(...DROP_AT);
  root.add(dropRig.group);

  // Forge Hearth + Quench Barrel
  const hearth = buildForgeHearth();
  hearth.group.position.set(HEARTH_AT[0], 0, HEARTH_AT[1]);
  hearth.group.rotation.y = 0.55;
  root.add(hearth.group);

  const quench = buildQuenchBarrel();
  quench.group.position.set(QUENCH_BARREL.at[0], 0, QUENCH_BARREL.at[1]);
  root.add(quench.group);

  // Tools controlled dynamically by acting.ts
  const hammer = buildSmallHammer();
  const sledge = buildSledgehammer();
  const tweezers = buildTweezers();
  tweezers.position.set(...TWEEZER_REST);
  root.add(hammer.group, sledge, tweezers);

  // Flying cap prop for Beat 14 explosion blow-off (`acting_and_poses.md` §4: "hat goes up and rolls")
  const capGroup = new THREE.Group();
  const capDome = new THREE.Mesh(new THREE.SphereGeometry(0.18, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.52), matFlat("#8B5A2B", 0.08));
  const capBrim = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.34, 0.025, 20), matFlat("#8B5A2B", 0.08));
  const capBand = new THREE.Mesh(new THREE.CylinderGeometry(0.185, 0.19, 0.05, 18), matFlat("#C63628", 0.08));
  capBand.position.y = 0.03;
  capGroup.add(capDome, capBrim, capBand);
  capGroup.visible = false;
  root.add(capGroup);

  // Sparks & shockwave ring on impacts (`f16`, `f501`, `f1456`)
  const fxGrp = new THREE.Group();
  fxGrp.userData.noInk = true;
  const sparkMat = new THREE.MeshStandardMaterial({ color: "#FFE885", emissive: new THREE.Color("#FF8C1A"), emissiveIntensity: 2.5 });
  const sparks: THREE.Mesh[] = [];
  for (let i = 0; i < 12; i++) {
    const s = new THREE.Mesh(new THREE.OctahedronGeometry(0.026, 0), sparkMat);
    fxGrp.add(s);
    sparks.push(s);
  }
  const shockRing = new THREE.Mesh(
    new THREE.RingGeometry(0.25, 0.36, 32).rotateX(-Math.PI / 2),
    new THREE.MeshBasicMaterial({ color: "#FFFFFF", transparent: true, opacity: 0.75, side: THREE.DoubleSide })
  );
  shockRing.position.set(0, ANVIL_TOP + 0.02, 0);
  shockRing.visible = false;
  fxGrp.add(shockRing);
  fxGrp.visible = false;
  root.add(fxGrp);

  // Cutaway X-Ray stage at XRAY_OFFSET
  const xray = buildCutawayRig();
  xray.group.position.set(...XRAY_OFFSET);
  root.add(xray.group);

  // Ink outlines on solid workshop sets (not translucent glass or particles)
  inkOutline(anvil, { width: 0.012, min: 1.3, max: 4.5 });
  inkOutline(hearth.group, { width: 0.014, min: 1.3, max: 4.5 });
  inkOutline(quench.group, { width: 0.012, min: 1.3, max: 4.5 });
  inkOutline(sledge, { width: 0.010, min: 1.2, max: 4.0 });
  inkOutline(hammer.group, { width: 0.008, min: 1.2, max: 4.0 });
  inkOutline(capGroup, { width: 0.010, min: 1.2, max: 4.0 });

  scene.add(root);

  // Character group scaled cleanly by D_SCALE (`0.5m` per head width)
  const chars = new THREE.Group();
  chars.scale.setScalar(D_SCALE);
  root.add(chars);

  return {
    root,
    lights,
    chars,
    hammer,
    sledge,
    tweezers,
    capGroup,
    xray,
    load: async () => {
      await lights.load(staticFile);
    },
    update: (F: number, cam: THREE.PerspectiveCamera) => {
      const t = F / 30;
      const inXray = F >= 755 && F < 1336;
      const lightState = lights.update(inXray ? "xray" : "workshop", cam);
      hearth.update(t);
      quench.update(t);
      xray.update(F);
      INK.color.set("#281612");

      // Hero Drop intact vs shattered (`f1456`) vs fresh loop drop (`f1605+`)
      const cracked = F >= SHATTER_F && F < 1608;
      const crackFrac = F >= SHATTER_F && F < 1515 ? (F - SHATTER_F) / 55 : 0;
      const dustFrac = F >= 1490 && F < 1620 ? Math.min(1, (F - 1490) / 30) : 0;
      const glintScale = F >= 218 && F < 312 ? 0.9 + 0.5 * Math.sin(t * 7) : (cracked ? 0 : 0.45 + 0.25 * Math.sin(t * 4));
      dropRig.update({ intact: !cracked, crackFrac, dustFrac, glintScale });
      hammer.dustCap.visible = F >= 1510 && F < 1645;

      // Impact sparks at `f16` (small bounce) and `f501` (giant sledge sparks)
      const hitAge = F >= 501 && F < 528 ? F - 501 : (F >= 16 && F < 32 ? F - 16 : -1);
      fxGrp.visible = hitAge >= 0 || (F >= SHATTER_F && F < SHATTER_F + 24);
      if (hitAge >= 0) {
        const u = hitAge / (F >= 501 ? 26 : 16);
        sparks.forEach((s, i) => {
          s.visible = true;
          const a = (i / 12) * Math.PI * 2;
          const spd = (F >= 501 ? 1.1 : 0.45) * (0.7 + (i % 3) * 0.25);
          s.position.set(Math.cos(a) * u * spd, ANVIL_TOP + 0.1 + Math.sin(u * Math.PI) * 0.45 - u * 0.2, Math.sin(a) * u * spd);
          s.scale.setScalar(Math.max(0.05, 1 - u));
        });
      } else {
        sparks.forEach((s) => { s.visible = false; });
      }
      if (F >= SHATTER_F && F < SHATTER_F + 24) {
        const u = (F - SHATTER_F) / 24;
        shockRing.visible = true;
        shockRing.scale.setScalar(1 + u * 6.5);
        (shockRing.material as THREE.MeshBasicMaterial).opacity = 0.85 * (1 - u);
      } else {
        shockRing.visible = false;
      }

      // Flying hat prop trajectory at Beat 14 (`f1462..f1585`)
      if (F >= 1462 && F < 1595) {
        const dt = (F - 1462) / 30;
        capGroup.visible = true;
        if (dt < 2.2) {
          // Soar up high, arc right, drop onto cobble floor
          const y = Math.max(0.03, 1.95 + 4.4 * dt - 4.8 * dt * dt);
          capGroup.position.set(0.76 + dt * 0.52, y, -0.08 + dt * 0.22);
          capGroup.rotation.set(dt * 5.2, dt * 3.1, dt * 6.8);
        } else {
          // Roll gently to rest on stone floor
          const r = Math.min(1, (dt - 2.2) / 1.5);
          capGroup.position.set(1.90 + r * 0.45, 0.03, 0.40 + r * 0.15);
          capGroup.rotation.set(Math.PI, r * 2.4, 0.15);
        }
      } else {
        capGroup.visible = false;
      }

      return lightState;
    },
    siteLight: (group: THREE.Object3D, lightState: { character: { color: string; ambient: string } }) => {
      applySiteLight(group, { color: lightState.character.color, ambient: lightState.character.ambient, lamps: [] });
    },
  };
};
