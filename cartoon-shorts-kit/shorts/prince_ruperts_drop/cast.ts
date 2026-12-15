// Prince Rupert's Drop · CAST: TINKER (inventive hero), SMITH (stout laughing blacksmith), APPRENTICE (witness).
import type { Style3 } from "../../kit/character/build";
import type { Face } from "../../kit/character/skeleton";

const SKIN = "#FFF6ED";
const BASE = {
  stripeA: "#2E5FA8",
  stripeB: "#F8EFE6",
  bandana: "#D97724",
  dots: "#FFF5DF",
  skin: SKIN,
  skinShade: [0.88, 0.85, 0.94] as [number, number, number],
};

export interface CastMember { id: string; style: Style3; face: Face }

/** TINKER: cobalt denim workshop apron over warm cream shirt, brass buttons, spiky chestnut hair, inquisitive smirk */
export const TINKER: CastMember = {
  id: "tinker",
  style: {
    ...BASE,
    width: 0.96,
    hat: null,
    hair: { color: "#4C2E24", theta: 0.72, spikes: 6, amp: 0.14, tufts: 4, vol: 0.1 },
    clothes: [
      { t: "plain", color: "#F6EDE2" },
      { t: "panel", s0: 0.05, s1: 1.02, a: 1.05, color: "#1F5EA8" },
      { t: "band", s0: 0.42, s1: 0.52, color: "#6E4226" },
      { t: "buttons", ang: 0.0, s0: 0.56, s1: 0.88, n: 2, r: 0.036, color: "#E6B438" },
    ],
  },
  face: { eyes: "O", mouth: "smirk", mouthScale: 0.95, brows: { ang: 0.08, height: 0.03 }, eyesY: 0.02 },
};

/** SMITH: wide stout blacksmith in rust-red leather forge apron, striped shirt, big handlebar mustache, cocky straw forge cap */
export const SMITH: CastMember = {
  id: "smith",
  style: {
    ...BASE,
    width: 1.24,
    size: 1.07,
    hat: { t: "straw", color: "#8B5A2B", band: "#C63628" },
    hair: { color: "#2D2220", theta: 0.85 },
    mark: { t: "mustache" },
    clothes: [
      { t: "stripes", a: "#5E6978", b: "#EDE6DC" },
      { t: "panel", s0: 0.04, s1: 1.08, a: 1.18, color: "#A93822" },
      { t: "band", s0: 0.36, s1: 0.48, color: "#36241C" },
      { t: "buttons", ang: 0.0, s0: 0.58, s1: 0.96, n: 2, r: 0.042, color: "#D4A338" },
    ],
  },
  face: { eyes: "moon", lid: 0.35, mouth: "laugh", mouthOpen: 0.65, brows: { ang: 0.12, height: 0.02 }, eyesY: 0.03 },
};

/** SMITH after explosion blows his hat into the sky: hatless, stunned wide eyes, soot look */
export const SMITH_HATLESS: CastMember = {
  id: "smith",
  style: {
    ...SMITH.style,
    hat: null,
    hair: { color: "#2D2220", theta: 0.78, spikes: 8, amp: 0.16 },
  },
  face: { eyes: "O", mouth: "o", mouthOpen: 1.0, mouthScale: 1.2, brows: { ang: -0.22, height: 0.14 }, eyesY: 0.03 },
};

/** APPRENTICE: emerald vest over warm shirt, yellow workshop bandana, reacts behind workbench */
export const APPRENTICE: CastMember = {
  id: "apprentice",
  style: {
    ...BASE,
    width: 0.92,
    size: 0.95,
    bandana: "#E6A92E",
    dots: "#FFF8E4",
    clothes: [
      { t: "plain", color: "#EFE6DA" },
      { t: "open", s0: 0.25, s1: 1.08, a0: 0.22, a1: 0.42, inner: "#EFE6DA" },
      { t: "panel", s0: 0.05, s1: 0.88, a: 0.9, color: "#2B7D58" },
      { t: "band", s0: 0.26, s1: 0.36, color: "#543B2C" },
    ],
  },
  face: { eyes: "O", mouth: "smile", eyesY: 0.02 },
};

export const FACE_SHOCKED: Face = {
  eyes: "O",
  mouth: "o",
  mouthOpen: 1.0,
  mouthScale: 1.15,
  brows: { ang: -0.18, height: 0.12 },
  eyesY: 0.02,
};

export const FACE_WINK_SMUG: Face = {
  eyes: "arc",
  mouth: "smirk",
  mouthScale: 1.05,
  brows: { ang: 0.16, height: 0.06 },
  eyesY: 0.02,
};

export const FACE_ANNOYED: Face = {
  eyes: "moon",
  lid: 0.5,
  mouth: "line",
  brows: { ang: -0.15, height: -0.02 },
  eyesY: 0.03,
};

export const FACE_SQUINT: Face = {
  eyes: "line",
  mouth: "line",
  brows: { ang: -0.08, height: 0.0 },
  eyesY: 0.02,
};
