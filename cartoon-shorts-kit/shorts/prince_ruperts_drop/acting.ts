// Prince Rupert's Drop · ACTING: pure pose(F) functions in D (1 D = 0.5 m) so preview & geometry checkers read exact coordinates.
import { local, type Foot, type Pose3, type V3, type Face } from "../../kit/character/skeleton";
import { stepWalk, talk, blinkAt, faceChange, ramp, mix, mix3, type StepPlan } from "../../kit/character/motion";
import { TINKER, SMITH, SMITH_HATLESS, APPRENTICE, FACE_SHOCKED, FACE_WINK_SMUG, FACE_ANNOYED } from "./cast";
import {
  ANVIL_TOP,
  DROP_AT,
  DROP_HEAD_R,
  DROP_TAIL_TIP,
  TINKER_AT,
  TINKER_PINCH_AT,
  SMITH_START,
  SMITH_AT,
  APPRENTICE_AT,
  SMITH_WORDS,
  HAMMER_HIT_F,
  SLEDGE_HIT_F,
  TWEEZER_PINCH_F,
  SHATTER_F,
  TWEEZER_REST,
  forgeCam,
  m2D,
  D_SCALE,
} from "./layout";

export const HAND_R = 0.08 * D_SCALE;
const D2 = (p: [number, number]): [number, number] => [m2D(p[0]), m2D(p[1])];
const dl = (turn: number, right: number, up: number, front: number): V3 => local([0, 0, 0], turn, right, up, front);
const towards = (p: [number, number], q: [number, number]) => Math.atan2(q[0] - p[0], q[1] - p[1]);

const CAM_WORK = forgeCam(80).pos;
const CAM_D: [number, number] = [m2D(CAM_WORK[0]), m2D(CAM_WORK[2])];

type Stance = {
  at: [number, number];
  turn: number;
  weight?: 1 | -1;
  open?: number;
  lean?: [number, number];
  bend?: [number, number];
  head?: Pose3["head"];
  handR: V3;
  handL: V3;
  handRAt?: V3;
  handLAt?: V3;
  face: Face;
};

export function stance(o: Stance): Pose3 {
  const g = o.turn;
  const w = o.weight ?? 1;
  const c = local([o.at[0], 1.21, o.at[1]], g, 0.1 * w, 0, 0);
  const floor: V3 = [o.at[0], 0.034, o.at[1]];
  const support = { p: local(floor, g, 0.3 * w, 0, 0), heading: g - 0.6 * w };
  const free = { p: local(floor, g, -(0.36 + (o.open ?? 0)) * w, 0.08, 0.2), heading: g + 0.55 * w, toe: 0.3 };
  const kneeA = dl(g, 0.9 * w, 0, 0.45);
  const kneeB = dl(g, -0.25 * w, 0, 1);
  return {
    hips: c,
    turn: g,
    lean: o.lean,
    bend: o.bend,
    head: o.head,
    footR: w > 0 ? support : free,
    footL: w > 0 ? free : support,
    kneePoleR: w > 0 ? kneeA : kneeB,
    kneePoleL: w > 0 ? kneeB : kneeA,
    handR: o.handRAt ?? local(c, g, ...o.handR),
    handL: o.handLAt ?? local(c, g, ...o.handL),
    elbowPoleR: dl(g, 1, -0.2, -0.35),
    elbowPoleL: dl(g, -1, -0.2, -0.35),
    face: o.face,
  };
}

const speaking = (base: Face, f: number, words: { t: string; f0: number; f1: number }[]): Face => {
  const s = talk(f, words);
  return s.talking ? { ...base, mouth: "talk", talk: s.mouth } : base;
};

// ---------- TINKER (Hero inventor on left -> steps right for tweezers -> resets for loop) ----------
const TK_BASE = D2(TINKER_AT);
const TK_PINCH = D2(TINKER_PINCH_AT);
const TK_TURN = towards(TK_BASE, [m2D(DROP_AT[0]), m2D(DROP_AT[2])]) * 0.45;
const TK_HD_PINCH = towards(TK_BASE, TK_PINCH);
const TK_STEP_PINCH = (Math.hypot(TK_PINCH[0] - TK_BASE[0], TK_PINCH[1] - TK_BASE[1]) - 0.14) / 2;
const WALK_TO_PINCH: StepPlan = { f0: 1338, origin: TK_BASE, heading: TK_HD_PINCH, L: TK_STEP_PINCH, width: 0.16, steps: 3, height: 1.21, drop: 0.1 };
const TK_BACK_TURN = towards(TK_PINCH, TK_BASE);
const WALK_BACK_HOME: StepPlan = { f0: 1598, origin: TK_PINCH, heading: TK_BACK_TURN, L: TK_STEP_PINCH, width: 0.16, steps: 3, height: 1.21, drop: 0.1 };

export function tinkerPose(F: number): Pose3 {
  let hips: V3;
  let turn = TK_TURN;
  let footR: Foot;
  let footL: Foot;
  let walking = false;

  // Keep Tinker's feet rock-solid 0.0 mm/f slide using continuous stepWalk: walk out to pinch on f1338..1368,
  // then cleanly trace reverse steps back home to the exact f0 loop stance across f1598..1628 without swapping L/R!
  const walkF = F < 1336 ? 1338 : (F < 1595 ? F : Math.round(1368 - 30 * ramp(F, 1598, 1628)));
  const wk = stepWalk(WALK_TO_PINCH, walkF);
  hips = wk.hips; footR = wk.footR; footL = wk.footL;
  if (F >= 1336 && F < 1595) {
    turn = mix(TK_TURN, towards(TK_PINCH, CAM_D) * 0.4, ramp(F, 1352, 1372));
    walking = F >= 1338 && F < 1370;
  } else if (F >= 1595) {
    turn = mix(towards(TK_PINCH, CAM_D) * 0.4, TK_TURN, ramp(F, 1615, 1632));
    walking = F >= 1598 && F < 1630;
  }

  // Hand choreography anchored strictly to anvil drop coordinates
  const dropHandD: V3 = [m2D(DROP_AT[0]) - 0.18, m2D(ANVIL_TOP + DROP_HEAD_R + 0.26), m2D(DROP_AT[2])];
  const windupD: V3 = [m2D(DROP_AT[0]) - 0.55, m2D(ANVIL_TOP + 0.62), m2D(DROP_AT[2]) + 0.08];
  const bounceD: V3 = [m2D(DROP_AT[0]) - 0.46, m2D(ANVIL_TOP + 0.55), m2D(DROP_AT[2]) + 0.16];

  let handR: V3 = local(hips, turn, 0.48, 0.35, 0.14);
  let handL: V3 = local(hips, turn, -0.45, 0.28, 0.10);
  let lean: [number, number] = [0.02, 0.0];
  let head: Pose3["head"] = { turn: 0.06, tilt: 0.02 };

  if (F < 55) {
    // Beat 1 Hook: f0 already swinging down -> hits f16 -> hard bounce f16..26 -> settle
    const strike = ramp(F, 0, HAMMER_HIT_F);
    const bounce = ramp(F, HAMMER_HIT_F, HAMMER_HIT_F + 9);
    const settle = ramp(F, 34, 52);
    handR = mix3(mix3(mix3(windupD, dropHandD, strike), bounceD, bounce), local(hips, turn, 0.52, 0.4, 0.16), settle);
    lean = [mix(-0.08, 0.14, strike) * (1 - bounce * 0.7), 0];
    head = { turn: 0.08, tilt: -0.04 + 0.12 * bounce };
  } else if (F < 218) {
    // Presents glistening drop on anvil cleanly
    const present = ramp(F, 124, 146) * (1 - ramp(F, 200, 218));
    handR = mix3(handR, local(hips, turn, 0.72, 0.78, 0.36), present);
    handL = mix3(handL, local(hips, turn, -0.42, 0.32, 0.05), 0.7);
    head = { turn: mix(0.05, 0.12, present), tilt: 0.04 * present };
  } else if (F < 576) {
    // Watch Blacksmith laugh & duck when giant sledge slams f501
    const duck = ramp(F, 492, 502) * (1 - ramp(F, 520, 545));
    handL = mix3(handL, local(hips, turn, -0.55, 0.85, 0.22), duck);
    handR = mix3(handR, local(hips, turn, 0.50, 0.80, 0.20), duck);
    lean = [-0.08 * duck, -0.14 * duck];
    head = { turn: 0.22, tilt: -0.12 * duck };
  } else if (F < 755) {
    // Beat 7: asks viewer question with questioning finger raise
    const ask = ramp(F, 688, 706);
    handR = mix3(handR, local(hips, turn, 0.42, 1.15, 0.28), ask);
    head = { turn: 0.04, tilt: 0.09 * ask };
  } else if (F >= 1370 && F < 1465) {
    // Beat 13: pick tweezers from bench corner -> reach DROP_TAIL_TIP -> pinch f1442
    const pick = ramp(F, 1372, 1392);
    const reach = ramp(F, 1396, 1422);
    const twzGripRest: V3 = [m2D(TWEEZER_REST[0]), m2D(TWEEZER_REST[1]) + 0.05, m2D(TWEEZER_REST[2])];
    const pinchGrip: V3 = [m2D(DROP_TAIL_TIP[0]) - 0.20, m2D(DROP_TAIL_TIP[1]) + 0.05, m2D(DROP_TAIL_TIP[2]) + 0.06];
    handR = mix3(mix3(handR, twzGripRest, pick), pinchGrip, reach);
    lean = [0.06 * reach, 0.10 * reach];
  } else if (F >= 1465 && F < 1595) {
    // Beat 14: shield eyes / smirk cleanly during 1,700 m/s explosion
    const jump = ramp(F, 1456, 1468) * (1 - ramp(F, 1510, 1545));
    handL = mix3(handL, local(hips, turn, -0.45, 0.65, 0.16), jump);
    handR = mix3(handR, local(hips, turn, 0.62, 0.55, 0.18), jump);
  } else if (F >= 1660) {
    // Beat 15 Loop end returns smoothly to Beat 1 windup pose!
    const loopK = ramp(F, 1660, 1726);
    handR = mix3(handR, windupD, loopK);
    lean = [-0.08 * loopK, 0];
  }

  if (walking) {
    handR = local(hips, turn, 0.45, 0.35, 0.12);
    handL = local(hips, turn, -0.45, 0.35, 0.12);
  }

  let face: Face = TINKER.face;
  if (F >= 17 && F < 115) face = faceChange(TINKER.face, FACE_SHOCKED, ramp(F, 16, 24));
  else if (F >= 115 && F < 312) face = faceChange(FACE_SHOCKED, FACE_WINK_SMUG, ramp(F, 118, 128));
  else if (F >= 312 && F < 576) face = faceChange(FACE_WINK_SMUG, FACE_ANNOYED, ramp(F, 330, 340));
  else if (F >= 576 && F < 1336) face = FACE_WINK_SMUG;
  else face = FACE_WINK_SMUG;
  face = { ...face, blink: Math.max(face.blink ?? 0, blinkAt(F, [62, 195, 410, 710, 1390, 1630])) };

  return {
    hips,
    turn,
    lean,
    head,
    footR,
    footL,
    handR,
    handL,
    elbowPoleR: dl(turn, 1, -0.2, -0.35),
    elbowPoleL: dl(turn, -1, -0.2, -0.35),
    kneePoleR: dl(turn, 0.25, 0, 1),
    kneePoleL: dl(turn, -0.25, 0, 1),
    face,
  };
}

// ---------- SMITH (Big Mocker Blacksmith: walks in f312..348 -> swings 10kg sledge f462..512 -> cap flies f1462) ----------
const SM_START = D2(SMITH_START);
const SM_AT = D2(SMITH_AT);
const SM_HD = towards(SM_START, SM_AT);
const SM_STEPS = 4;
const SM_STRIDE = (Math.hypot(SM_AT[0] - SM_START[0], SM_AT[1] - SM_START[1]) - 0.14) / (SM_STEPS - 1);
const WALK_SMITH: StepPlan = { f0: 312, origin: SM_START, heading: SM_HD, L: SM_STRIDE, width: 0.2, steps: SM_STEPS, height: 1.21, drop: 0.14 };
const SM_TURN = towards(SM_AT, [m2D(DROP_AT[0]), m2D(DROP_AT[2])]) * 0.42;

export function smithPose(F: number): Pose3 {
  const w = stepWalk(WALK_SMITH, F);
  const hips: V3 = w.hips;
  const footR: Foot = w.footR;
  const footL: Foot = w.footL;
  const turn = F < 312 ? SM_HD : mix(SM_HD, SM_TURN, ramp(F, 344, 358));

  let handR: V3 = local(hips, turn, 0.56, 0.35, 0.18);
  let handL: V3 = local(hips, turn, -0.52, 0.38, 0.20);
  let lean: [number, number] = [0, 0];
  let head: Pose3["head"] = { turn: -0.08, tilt: 0.02 };

  if (F >= 457 && F < 576) {
    // Beat 5: Big windup high overhead (f460..488) -> hold (488..497) -> smash onto anvil f501 -> heavy recoil up f502..525
    const up = ramp(F, 460, 488);
    const down = ramp(F, 495, SLEDGE_HIT_F);
    const rebound = ramp(F, SLEDGE_HIT_F, SLEDGE_HIT_F + 16);
    const settle = ramp(F, 535, 565);

    const restR = local(hips, turn, 0.52, 0.28, 0.22);
    const restL = local(hips, turn, -0.35, 0.46, 0.35);
    const highR = local(hips, turn, 0.45, 1.55, 0.05);
    const highL = local(hips, turn, -0.25, 1.62, 0.12);
    const hitR: V3 = [m2D(DROP_AT[0]) + 0.58, m2D(ANVIL_TOP + 0.72), m2D(DROP_AT[2]) + 0.18];
    const hitL: V3 = [m2D(DROP_AT[0]) + 0.32, m2D(ANVIL_TOP + 0.72), m2D(DROP_AT[2]) + 0.24];
    const recR = local(hips, turn, 0.55, 1.25, 0.12);
    const recL = local(hips, turn, -0.32, 1.32, 0.18);

    handR = mix3(mix3(mix3(mix3(restR, highR, up), hitR, down), recR, rebound), restR, settle);
    handL = mix3(mix3(mix3(mix3(restL, highL, up), hitL, down), recL, rebound), restL, settle);
    lean = [mix(0.06, -0.18, up) * (1 - down) + 0.16 * down * (1 - rebound), 0];
  } else if (F >= 356 && F < 457) {
    // Grips giant sledgehandle confidently while talking
    const g = ramp(F, 356, 376);
    handR = mix3(handR, local(hips, turn, 0.48, 0.22, 0.28), g);
    handL = mix3(handL, local(hips, turn, -0.22, 0.46, 0.32), g);
    head = { turn: -0.15, tilt: 0.04 * Math.sin(F * 0.2) };
  } else if (F >= 1456 && F < 1630) {
    // Shock throw back when drop explodes at 1,700 m/s!
    const shockK = ramp(F, 1456, 1468) * (1 - ramp(F, 1550, 1595));
    handR = mix3(handR, local(hips, turn, 0.75, 1.15, 0.25), shockK);
    handL = mix3(handL, local(hips, turn, -0.75, 1.15, 0.25), shockK);
    lean = [0.22 * shockK, -0.12 * shockK];
  }

  let face: Face = SMITH.face;
  if (F >= 505 && F < 1336) face = faceChange(SMITH.face, FACE_SHOCKED, ramp(F, 580, 592));
  else if (F >= 1336 && F < 1456) face = FACE_ANNOYED;
  else if (F >= 1456) face = SMITH_HATLESS.face;
  face = speaking(face, F, SMITH_WORDS);
  face = { ...face, blink: Math.max(face.blink ?? 0, blinkAt(F, [360, 650, 1380, 1660])) };

  return {
    hips,
    turn,
    lean,
    head,
    footR,
    footL,
    handR,
    handL,
    elbowPoleR: dl(turn, 1, -0.2, -0.35),
    elbowPoleL: dl(turn, -1, -0.2, -0.35),
    kneePoleR: dl(turn, 0.25, 0, 1),
    kneePoleL: dl(turn, -0.25, 0, 1),
    face,
  };
}

// ---------- APPRENTICE (Witness behind workbench, reacts in chain +4f!) ----------
const APP_BASE = D2(APPRENTICE_AT);
const APP_TURN = towards(APP_BASE, CAM_D) * 0.35;

export function apprenticePose(F: number): Pose3 {
  const clap = F >= 18 && F < 110 ? ramp(F, 20, 30) : (F >= 505 && F < 660 ? ramp(F, 505, 515) : (F >= 1460 ? 1 : 0));
  const face: Face = clap > 0.3 ? FACE_SHOCKED : { ...APPRENTICE.face, blink: blinkAt(F, [95, 380, 690, 1520]) };
  return stance({
    at: APP_BASE,
    turn: APP_TURN,
    weight: 1,
    handR: [0.46, 0.36 + 0.55 * clap, 0.16],
    handL: [-0.46, 0.36 + 0.55 * clap, 0.16],
    head: { turn: 0.12, tilt: 0.08 * clap },
    face,
  });
}

export const CAST_POSES = (F: number) => [
  { id: "tinker", pose: tinkerPose(F), style: TINKER.style },
  { id: "smith", pose: smithPose(F), style: F >= 1462 && F < 1595 ? SMITH_HATLESS.style : SMITH.style },
  { id: "apprentice", pose: apprenticePose(F), style: APPRENTICE.style },
];
