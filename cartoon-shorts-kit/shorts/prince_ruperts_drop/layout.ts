// Prince Rupert's Drop · LAYOUT: single source of truth for positions, analytic surfaces, beats, and camera.
// Zero three.js imports so node checkers & browser share identical numbers. Units: metres, y up.
import wordsRaw from "./audio/words_hi.json";

export const FPS = 30;
export const FRAMES = 1727;
export const WIDTH = 1080;
export const HEIGHT = 1920;
export const D_SCALE = 0.5;
export const m2D = (m: number) => m / D_SCALE;

export type WordCue = { w: string; a: number; b: number };
export const WORDS: WordCue[] = wordsRaw as WordCue[];

// ---------- Workshop Stage Marks (metres) ----------
export const ANVIL_AT: [number, number] = [0.0, 0.0];
export const ANVIL_STUMP_H = 0.50;
export const ANVIL_TOP = 0.86;
export const ANVIL_RADIUS_AT_BASE = 0.34;

export const DROP_AT: [number, number, number] = [-0.04, ANVIL_TOP + 0.085, 0.02];
export const DROP_HEAD_R = 0.085;
export const DROP_TAIL_TIP: [number, number, number] = [0.29, ANVIL_TOP + 0.08, 0.02];

export const TWEEZER_REST: [number, number, number] = [-0.18, ANVIL_TOP + 0.014, 0.10];
export const SLEDGE_AT: [number, number] = [1.45, -0.55];
export const HEARTH_AT: [number, number] = [-2.05, -1.85];
export const QUENCH_BARREL = { at: [1.85, -1.45] as [number, number], height: 0.86 };
export const barrelRadius = (y: number, H = QUENCH_BARREL.height) => {
  const u = Math.min(0.5, Math.max(-0.5, y / H - 0.5));
  const R = H * 0.36;
  return R * (1 - 0.48 * u * u);
};

// Cutaway / X-Ray physics stage offset (camera_and_cuts §4: separate offset avoids set bleed)
export const XRAY_OFFSET: [number, number, number] = [200.0, 0.0, 0.0];

// Character standing marks (clear >= 5cm from anvil base, within 1.4D reach of anvil top)
export const TINKER_AT: [number, number] = [-0.62, 0.24];
export const TINKER_PINCH_AT: [number, number] = [-0.10, 0.72];
export const SMITH_START: [number, number] = [1.48, -0.18];
export const SMITH_AT: [number, number] = [0.76, -0.08];
export const APPRENTICE_AT: [number, number] = [-1.42, -0.92];

// ---------- Beat Windows (derived cleanly from pause-synced audio frames) ----------
export const BEATS = {
  b1Hook: [0, 123] as [number, number],          // f16 hammer impact + bounce
  b2Context: [123, 218] as [number, number],     // pullback reveal workshop + tweezers visible
  b3NoScratch: [218, 312] as [number, number],   // macro glass head zero scratch
  b4SmithMock: [312, 457] as [number, number],   // Blacksmith steps in, laughs, talks
  b5SledgeSwing: [457, 576] as [number, number], // f501 sledge impact + rebound + sparks
  b6StillShining: [576, 686] as [number, number],// dust settles, Blacksmith jaw drop
  b7Question: [686, 755] as [number, number],    // Tinker asks "किस बला से बना है?"
  b8SetupMech: [755, 843] as [number, number],   // transition to X-Ray stage
  b9Quench: [843, 984] as [number, number],      // molten drop hits water, outer blue armor freezes
  b10Spring: [984, 1133] as [number, number],    // internal tension coil vs 700 MPa crust
  b11Shield15k: [1133, 1238] as [number, number],// 15,000 N hammer bounce off cutaway
  b12TailWeak: [1238, 1336] as [number, number], // track down to razor-thin tail skin
  b13Tweezers: [1336, 1453] as [number, number], // Tinker picks tweezers, pinches tail f1442
  b14Boom1700: [1453, 1595] as [number, number], // f1456 1700 m/s shatter explosion + cap launch
  b15LoopEnd: [1595, 1727] as [number, number],  // white powder on hammer + new drop = f0 loop
};

export const HAMMER_HIT_F = 16;
export const SLEDGE_HIT_F = 501;
export const TWEEZER_PINCH_F = 1442;
export const SHATTER_F = 1456;

// Dialog word ranges mapped cleanly to spoken Hinglish Blacksmith quote in b4
export const SMITH_WORDS = [
  { t: "HATO,", f0: 378, f1: 392 },
  { t: "YE", f0: 394, f1: 402 },
  { t: "KAAM", f0: 403, f1: 416 },
  { t: "MERE", f0: 417, f1: 429 },
  { t: "GHAN", f0: 430, f1: 442 },
  { t: "KA", f0: 443, f1: 449 },
  { t: "HAI!", f0: 450, f1: 457 },
];

export type Shot = { pos: [number, number, number]; target: [number, number, number]; fov: number; roll: number };

const clamp = (x: number, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const smooth = (t: number) => { const u = clamp(t); return u * u * (3 - 2 * u); };
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const lerp3 = (a: [number, number, number], b: [number, number, number], t: number): [number, number, number] => [
  lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t),
];

/** Declared hard cuts where position/aim jumps between distinct setups or X-Ray world */
export const CAM_CUTS = [755, 843, 984, 1336];

/** Continuous rectilinear wide-angle camera (never still <= 8%, fov 74-102 deg, loops seamlessly f1727 -> f0). */
export const forgeCam = (F: number): Shot => {
  // Base f0 / loop end framing: medium anvil + Tinker facing right at drop, chest height 1.08m
  const f0Pos: [number, number, number] = [-0.22, 1.08, 1.56];
  const f0Tgt: [number, number, number] = [-0.14, 0.92, -0.05];

  if (F < 218) {
    // Beat 1 & Beat 2: push sharply toward drop on strike f16, then pull back smoothly to reveal forge + hearth
    if (F < 62) {
      const k = smooth(F / 24);
      const out = smooth((F - 30) / 32);
      const pos = lerp3(f0Pos, [-0.12, 1.02, 1.24], k * (1 - 0.65 * out));
      const tgt = lerp3(f0Tgt, [0.02, 0.91, 0.0], k * (1 - 0.5 * out));
      return { pos, target: tgt, fov: 88 - 4 * k * (1 - out), roll: 0.4 * Math.sin(F * 0.05) };
    }
    const k = smooth((F - 62) / 155);
    return {
      pos: lerp3([-0.18, 1.05, 1.38], [-0.45, 1.18, 2.38], k),
      target: lerp3([-0.10, 0.91, -0.02], [-0.32, 0.98, -0.45], k),
      fov: lerp(87, 88.5, k),
      roll: 0.5 * Math.sin(k * Math.PI),
    };
  }
  if (F < 312) {
    // Beat 3: macro anvil close-up on glistening drop head (0 scratches)
    const k = (F - 218) / 94;
    return {
      pos: lerp3([0.16, 1.06, 0.72], [-0.08, 1.01, 0.60], smooth(k)),
      target: lerp3([-0.02, 0.94, 0.02], [-0.04, 0.94, 0.02], k),
      fov: lerp(78, 74, k),
      roll: -0.6 * Math.sin(k * Math.PI),
    };
  }
  if (F < 457) {
    // Beat 4: slightly low two-shot as Blacksmith walks in mocking & boasts
    const k = (F - 312) / 145;
    return {
      pos: lerp3([0.28, 0.92, 1.98], [0.42, 0.88, 1.68], smooth(k)),
      target: lerp3([0.15, 0.98, -0.05], [0.48, 1.04, -0.08], smooth(k)),
      fov: lerp(87.7, 85, k),
      roll: 0.8 * Math.sin(k * Math.PI),
    };
  }
  if (F < 576) {
    // Beat 5: low action shot catching Blacksmith full swing + physical shake at f501..f513
    const k = (F - 457) / 119;
    const hitAge = F - SLEDGE_HIT_F;
    const shakeY = hitAge >= 0 && hitAge < 12 ? Math.sin(hitAge * 2.1) * 0.055 * (1 - hitAge / 12) : 0;
    return {
      pos: lerp3([0.52, 0.84, 2.05], [0.22, 0.96, 1.72], smooth(k)),
      target: [lerp(0.32, 0.08, smooth(k)), 0.95 + shakeY, 0.0],
      fov: 90 - 4 * smooth(clamp((F - 492) / 16)),
      roll: 1.4 * Math.sin(k * Math.PI),
    };
  }
  if (F < 686) {
    // Beat 6: medium two-shot across anvil as dust clears and Smith freezes stunned
    const k = (F - 576) / 110;
    return {
      pos: lerp3([-0.05, 1.06, 1.95], [0.18, 1.02, 1.62], smooth(k)),
      target: lerp3([0.12, 0.96, -0.02], [0.34, 1.00, -0.04], k),
      fov: lerp(86, 83, k),
      roll: -0.4 * Math.sin(k * Math.PI),
    };
  }
  if (F < 755) {
    // Beat 7: tight chest close-up on Tinker asking viewer question
    const k = (F - 686) / 69;
    return {
      pos: lerp3([-0.72, 1.06, 1.48], [-0.70, 1.08, 1.24], smooth(k)),
      target: lerp3([-0.72, 1.08, 0.18], [-0.71, 1.12, 0.18], k),
      fov: lerp(78, 74, k),
      roll: 0.3 * Math.sin(k * Math.PI),
    };
  }
  // Cutaway X-Ray world at XRAY_OFFSET = [200, 0, 0]
  if (F < 843) {
    const k = (F - 755) / 88;
    return {
      pos: lerp3([200 - 0.55, 1.10, 2.20], [200 + 0.05, 1.08, 1.78], smooth(k)),
      target: [200.0, 1.00, 0.0],
      fov: 88,
      roll: 0.4 * Math.sin(k * Math.PI),
    };
  }
  if (F < 984) {
    // Beat 9: molten drop plunges into icy quench barrel (orbit macro)
    const k = (F - 843) / 141;
    const ang = lerp(-0.35, 0.35, k);
    return {
      pos: [200 + Math.sin(ang) * 1.45, lerp(1.38, 1.12, smooth(k)), Math.cos(ang) * 1.45],
      target: [200.0, 0.88, 0.0],
      fov: lerp(92, 86, k),
      roll: 0.8 * Math.sin(k * Math.PI),
    };
  }
  if (F < 1133) {
    // Beat 10: X-ray cross-section of inward armor & coiled internal spring
    const k = (F - 984) / 149;
    return {
      pos: lerp3([200 - 0.42, 1.04, 1.48], [200 + 0.32, 1.00, 1.32], smooth(k)),
      target: [200.05, 0.96, 0.0],
      fov: lerp(85, 82, k),
      roll: -0.5 * Math.sin(k * Math.PI),
    };
  }
  if (F < 1238) {
    // Beat 11: 15,000 N hammer strike bounces off armored X-ray drop shield
    const k = (F - 1133) / 105;
    const kick = F >= 1165 && F < 1176 ? Math.sin((F - 1165) * 1.8) * 0.04 : 0;
    return {
      pos: lerp3([200 + 0.15, 1.12, 1.56], [200 - 0.15, 1.04, 1.38], smooth(k)),
      target: [200.0, 0.98 + kick, 0.0],
      fov: 86,
      roll: 0.7 * Math.sin(k * Math.PI),
    };
  }
  if (F < 1336) {
    // Beat 12: slide along drop neck cleanly onto hair-thin glowing red tail tip
    const k = (F - 1238) / 98;
    return {
      pos: lerp3([200 + 0.10, 1.02, 1.15], [200 + 0.56, 0.98, 0.88], smooth(k)),
      target: lerp3([200.12, 0.94, 0.0], [200.46, 0.92, 0.0], smooth(k)),
      fov: lerp(88, 94, k),
      roll: 1.2 * Math.sin(k * Math.PI),
    };
  }
  if (F < 1453) {
    // Beat 13: back in workshop — Tinker calmly grabs tweezers and pinches the tail (push in!)
    const k = (F - 1336) / 117;
    return {
      pos: lerp3([-0.38, 1.10, 1.72], [0.18, 1.02, 1.08], smooth(k)),
      target: lerp3([-0.15, 0.94, 0.06], [0.18, 0.94, 0.02], smooth(k)),
      fov: lerp(86, 80, k),
      roll: -0.4 * Math.sin(k * Math.PI),
    };
  }
  if (F < 1595) {
    // Beat 14: BIG EXAGGERATION 1,700 m/s explosion + cap launch + continuous pullback fisheye 102 deg
    const age = F - SHATTER_F;
    const k = clamp(age / 138);
    const drift = clamp((F - 1453) / 142);
    const shake = age >= 0 && age < 14 ? Math.sin(age * 2.4) * 0.08 * (1 - age / 14) : 0;
    return {
      pos: lerp3([0.12, 1.02, 1.18], [0.05, 1.15, 2.38], smooth(Math.max(k * 0.85, drift * 0.35 + k * 0.65))),
      target: [lerp(0.08, 0.0, smooth(drift)), 0.98 + shake, 0.0],
      fov: lerp(86, 102, smooth(Math.max(k, drift * 0.4))),
      roll: 2.2 * Math.sin(drift * Math.PI),
    };
  }
  // Beat 15: Loop ending returns smoothly to EXACT f0 position/target/fov
  const k = smooth((F - 1595) / (FRAMES - 1 - 1595));
  return {
    pos: lerp3([0.05, 1.12, 2.18], f0Pos, k),
    target: lerp3([0.02, 0.95, 0.0], f0Tgt, k),
    fov: lerp(94, 88, k),
    roll: lerp(0.8, 0, k),
  };
};
