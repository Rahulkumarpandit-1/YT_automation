// Prince Rupert's Drop · CHECKS WITHOUT RENDERING: verifies camera continuity, cuts, planted feet, clearances, and loop!
import * as THREE from "three";
import { checkCamera } from "../../checkers/camera_check";
import { checkContacts, capsuleAir, type P3 } from "../../checkers/contacts";
import { solvePose, type Pose3, type V3 } from "../../kit/character/skeleton";
import {
  ANVIL_AT,
  ANVIL_RADIUS_AT_BASE,
  APPRENTICE_AT,
  CAM_CUTS,
  D_SCALE,
  FRAMES,
  HEIGHT,
  QUENCH_BARREL,
  barrelRadius,
  forgeCam,
} from "./layout";
import { tinkerPose, smithPose, apprenticePose } from "./acting";
import { TINKER, SMITH, APPRENTICE } from "./cast";

const m = (p: V3 | THREE.Vector3): P3 =>
  Array.isArray(p) ? [p[0] * D_SCALE, p[1] * D_SCALE, p[2] * D_SCALE] : [p.x * D_SCALE, p.y * D_SCALE, p.z * D_SCALE];

const joints = (pose: Pose3, F: number) => {
  const c = forgeCam(F).pos.map((v) => v / D_SCALE);
  return solvePose(pose, new THREE.Vector3(c[0] - pose.hips[0], c[1] - pose.hips[1] - 1.5, c[2] - pose.hips[2]).normalize());
};
void joints;

const body = (pose: Pose3, width = 1) => ({
  x: pose.hips[0] * D_SCALE,
  z: pose.hips[2] * D_SCALE,
  y0: pose.hips[1] * D_SCALE,
  y1: (pose.hips[1] + 2.2) * D_SCALE,
  r: 0.365 * width * D_SCALE,
});

const anvilBody = { x: ANVIL_AT[0], z: ANVIL_AT[1], y0: 0, y1: 0.9, r: ANVIL_RADIUS_AT_BASE };
const barrelBody = { x: QUENCH_BARREL.at[0], z: QUENCH_BARREL.at[1], y0: 0, y1: QUENCH_BARREL.height, r: barrelRadius(QUENCH_BARREL.height / 2) };
const ANKLE = 0.034 * D_SCALE;

const cam = checkCamera({
  frames: FRAMES,
  height: HEIGHT,
  shot: forgeCam,
  cuts: CAM_CUTS,
  limits: { maxCuts: 15, stillPx: 0.35, maxStillPct: 8, maxFov: 112, loop: true },
});

const con = checkContacts({
  frames: FRAMES,
  feet: [
    { name: "tinker right foot", foot: (F) => m(tinkerPose(F).footR.p), ground: ANKLE },
    { name: "tinker left foot", foot: (F) => m(tinkerPose(F).footL.p), ground: ANKLE },
    { name: "smith right foot", foot: (F) => m(smithPose(F).footR.p), ground: ANKLE },
    { name: "smith left foot", foot: (F) => m(smithPose(F).footL.p), ground: ANKLE },
    { name: "apprentice right foot", foot: (F) => m(apprenticePose(F).footR.p), ground: ANKLE },
  ],
  clear: [
    { name: "tinker ↔ anvil", air: (F) => capsuleAir(body(tinkerPose(F), TINKER.style.width), anvilBody) },
    { name: "smith ↔ anvil", air: (F) => capsuleAir(body(smithPose(F), SMITH.style.width), anvilBody) },
    { name: "tinker ↔ smith", air: (F) => capsuleAir(body(tinkerPose(F), TINKER.style.width), body(smithPose(F), SMITH.style.width)), minAir: 0.08 },
    { name: "smith ↔ barrel", air: (F) => capsuleAir(body(smithPose(F), SMITH.style.width), barrelBody) },
    { name: "apprentice ↔ tinker", air: (F) => capsuleAir(body(apprenticePose(F), APPRENTICE.style.width), body(tinkerPose(F), TINKER.style.width)), minAir: 0.1 },
  ],
});

void APPRENTICE_AT;
console.log(["CAMERA", ...cam.lines, "", "CONTACTS", ...con.lines, "", `RESULT: ${cam.pass && con.pass ? "PASS" : "FAIL"}`].join("\n"));
process.exit(cam.pass && con.pass ? 0 : 1);
