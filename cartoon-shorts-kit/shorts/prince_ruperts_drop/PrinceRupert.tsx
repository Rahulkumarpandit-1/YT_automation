// Prince Rupert's Drop · COMPOSITION: 3D forge workshop + X-ray cutaway + 2D card characters + kinetic Hinglish captions.
import React, { useEffect, useLayoutEffect, useMemo, useState } from "react";
import { AbsoluteFill, continueRender, delayRender, useCurrentFrame } from "remotion";
import { ThreeCanvas } from "@remotion/three";
import { useThree } from "@react-three/fiber";
import * as THREE from "three";
import { buildCharacter, disposeCharacter, type Env } from "../../kit/character/build";
import { solvePose } from "../../kit/character/skeleton";
import { addSkeletonOverlay, skeletonDebugDefault } from "../../kit/character/debug";
import { mountWorkshop } from "./workshop";
import { CAST_POSES, smithPose, tinkerPose } from "./acting";
import {
  ANVIL_TOP,
  D_SCALE,
  DROP_AT,
  FPS,
  HEIGHT,
  SHATTER_F,
  SLEDGE_AT,
  TWEEZER_REST,
  WIDTH,
  WORDS,
  forgeCam,
} from "./layout";

export type PrinceRupertProps = { skeleton?: boolean; captions?: boolean };

const Inner: React.FC<{ skeleton: boolean }> = ({ skeleton }) => {
  const F = useCurrentFrame();
  const { camera, scene, gl, advance, invalidate } = useThree();
  const cam = camera as THREE.PerspectiveCamera;
  const W = useMemo(() => mountWorkshop(scene, gl), [scene, gl]);

  const [handle] = useState(() => delayRender("forge skies and textures"));
  useEffect(() => {
    (async () => {
      try { await W.load(); } catch (e) { console.error(e); }
      advance(performance.now());
      requestAnimationFrame(() => { advance(performance.now()); continueRender(handle); });
    })();
  }, [W, handle, advance]);

  const s = forgeCam(F);
  const cp = new THREE.Vector3(...s.pos);
  const tp = new THREE.Vector3(...s.target);
  const fwd = tp.clone().sub(cp).normalize();
  const up = new THREE.Vector3(0, 1, 0).applyAxisAngle(fwd, THREE.MathUtils.degToRad(s.roll));
  cam.position.copy(cp);
  cam.up.copy(up);
  cam.lookAt(tp);
  cam.fov = s.fov;
  cam.near = 0.05;
  cam.far = 2500;
  cam.updateProjectionMatrix();
  cam.updateMatrixWorld();

  const lightState = W.update(F, cam);

  // Sync handheld tools directly to solved 3D hand coordinates (`0.0 cm` floating gap!)
  const camLocal = W.chars.worldToLocal(cam.position.clone());
  const tinkerP = tinkerPose(F);
  const tJoints = solvePose(tinkerP, camLocal.clone().sub(new THREE.Vector3(...tinkerP.hips)).normalize());
  const smithP = smithPose(F);
  const sJoints = solvePose(smithP, camLocal.clone().sub(new THREE.Vector3(...smithP.hips)).normalize());

  // Small hammer: in Tinker's right hand on Hook (`f0..f65`) & Loop (`f1595+`), else resting flat atop left anvil edge
  const tinkerHoldsHammer = F < 65 || F >= 1595;
  if (tinkerHoldsHammer) {
    const hR = tJoints.handR.clone().multiplyScalar(D_SCALE);
    W.hammer.group.position.copy(hR);
    const swingAng = F < 22 ? -0.3 - (F / 16) * 1.1 : -1.1 + Math.min(1, (F - 22) / 30) * 0.7;
    W.hammer.group.rotation.set(0.1, 0.2, swingAng);
  } else {
    W.hammer.group.position.set(-0.34, ANVIL_TOP + 0.036, -0.06);
    W.hammer.group.rotation.set(Math.PI / 2, 0.25, Math.PI / 2);
  }

  // Giant Sledgehammer: leaning at SLEDGE_AT until Smith grips it (`f356`), then glued to Smith's handR->handL!
  if (F < 356) {
    W.sledge.position.set(SLEDGE_AT[0], 0.05, SLEDGE_AT[1]);
    W.sledge.rotation.set(0.15, -0.4, 0.28);
  } else {
    const sR = sJoints.handR.clone().multiplyScalar(D_SCALE);
    const sL = sJoints.handL.clone().multiplyScalar(D_SCALE);
    W.sledge.position.copy(sR);
    const dir = sL.clone().sub(sR);
    if (dir.lengthSq() > 0.001) {
      W.sledge.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
    }
  }

  // Tiny Brass Tweezers: planted on anvil edge (`f0..1372`), gripped by Tinker (`f1372..1490`) pointing toward tail!
  if (F < 1372 || F >= 1490) {
    W.tweezers.position.set(...TWEEZER_REST);
    W.tweezers.rotation.set(0, 0.35, 0);
    W.tweezers.visible = F < SHATTER_F;
  } else {
    const hR = tJoints.handR.clone().multiplyScalar(D_SCALE);
    W.tweezers.visible = true;
    W.tweezers.position.copy(hR);
    W.tweezers.rotation.set(0, 0.15, -0.1);
  }

  const keyDir = new THREE.Vector3(...W.lights.light.sunDir);
  const env: Env = {
    cam: [camLocal.x, camLocal.y, camLocal.z],
    light: [keyDir.x, keyDir.y, keyDir.z],
    shadow: lightState.character.shadow,
    shadowStrength: lightState.character.shadowStrength,
    shadowLength: lightState.character.shadowLength,
  };

  useLayoutEffect(() => {
    const inXray = F >= 755 && F < 1336;
    const gs = inXray
      ? []
      : CAST_POSES(F).map((c) => {
          const g = buildCharacter(c.pose, c.style, env);
          if (skeleton) addSkeletonOverlay(g);
          return g;
        });
    gs.forEach((g) => W.chars.add(g));
    if (gs.length) W.siteLight(W.chars, lightState);
    invalidate();
    return () => {
      gs.forEach((g) => {
        W.chars.remove(g);
        disposeCharacter(g);
      });
    };
  });

  // 1-frame bright white impact flash on tail explosion f1456
  void DROP_AT;
  return null;
};

/** Crisp word-by-word captions at y = 70% (`sound_and_subtitles.md`: white bold, black outline, zero overlaps). */
const Captions: React.FC = () => {
  const F = useCurrentFrame();
  const t = F / FPS;
  const idx = WORDS.findIndex((w, i) => {
    const nextA = i + 1 < WORDS.length ? WORDS[i + 1].a : w.b + 0.35;
    return t >= w.a - 0.04 && t < Math.min(nextA - 0.01, w.b + 0.35);
  });
  if (idx < 0) return null;
  const cur = WORDS[idx];
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", paddingBottom: 510, pointerEvents: "none" }}>
      <div
        style={{
          maxWidth: 920,
          textAlign: "center",
          fontFamily: "Arial Black, Arial, sans-serif",
          fontSize: 82,
          lineHeight: 1.1,
          fontWeight: 900,
          textTransform: "uppercase",
          color: "#FFFFFF",
          WebkitTextStroke: "11px #14080C",
          paintOrder: "stroke",
        }}
      >
        {cur.w}
      </div>
    </AbsoluteFill>
  );
};

export const PrinceRupert: React.FC<PrinceRupertProps> = ({ skeleton, captions = true }) => {
  const F = useCurrentFrame();
  const flash = F === SHATTER_F || F === SHATTER_F + 1 ? 0.85 : 0;
  return (
    <AbsoluteFill style={{ backgroundColor: "#cfe3f2" }}>
      <ThreeCanvas
        width={WIDTH}
        height={HEIGHT}
        shadows
        gl={{ antialias: true, stencil: false, powerPreference: "high-performance" }}
        camera={{ fov: 88, near: 0.05, far: 2500 }}
      >
        <Inner skeleton={skeleton ?? skeletonDebugDefault()} />
      </ThreeCanvas>
      <AbsoluteFill
        style={{
          background: "radial-gradient(ellipse 84% 74% at 50% 48%, rgba(0,0,0,0) 64%, rgba(25,18,16,0.22) 100%)",
          pointerEvents: "none",
        }}
      />
      {flash > 0 && <AbsoluteFill style={{ backgroundColor: `rgba(255,255,255,${flash})`, pointerEvents: "none" }} />}
      {captions && <Captions />}
    </AbsoluteFill>
  );
};
