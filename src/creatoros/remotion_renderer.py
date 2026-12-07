"""Bridge CreatorOS scripts & aligned beats into animated-shorts-kit (Remotion + Three.js)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from creatoros.models import AlignedBeat, AspectRatio, VideoScript

KIT_CODE_DIR = Path(__file__).resolve().parents[2] / "animated-shorts-kit" / "code"


def _map_expr(mood: str) -> str:
    m = (mood or "").strip().lower()
    if m in ("happy", "excited", "laughing"):
        return "grin" if m == "excited" else "happy"
    if m in ("smug", "smirk", "scheming"):
        return "smug"
    if m in ("proud", "confident"):
        return "proud"
    return "smug"


def _map_act(action: str) -> str:
    a = (action or "").strip().lower()
    if a in ("walk", "run", "sneak"):
        return "walk"
    if a in ("celebrate", "dance"):
        return "cheer"
    if a in ("wave",):
        return "wave"
    if a in ("point", "hold_card", "recoil", "lean_in", "talk"):
        return "present"
    return "idle"


class RemotionKitRenderer:
    """Renders a CreatorOS VideoScript using animated-shorts-kit (Remotion + REMOTION_LOOK=full)."""

    def __init__(self, kit_dir: Path | None = None) -> None:
        self.kit_dir = kit_dir or KIT_CODE_DIR

    def render_video(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        out_mp4: Path,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
    ) -> Path:
        from playwright.sync_api import sync_playwright

        job_name = "auto_job"
        vid_dir = self.kit_dir / "src" / "videos" / job_name
        pub_dir = self.kit_dir / "public" / job_name
        vid_dir.mkdir(parents=True, exist_ok=True)
        pub_dir.mkdir(parents=True, exist_ok=True)

        # Copy template config files if missing
        tpl_dir = self.kit_dir / "src" / "videos" / "_template"
        for fname in ("ENGINE", "VERSION", "tsconfig.json", "set.tsx", "solids.ts"):
            src_f = tpl_dir / fname
            dst_f = vid_dir / fname
            if src_f.exists() and not dst_f.exists():
                dst_f.write_bytes(src_f.read_bytes())

        # Build timeline.ts
        words_all: list[list[object]] = []
        caps: list[list[int]] = []
        shot_start: dict[str, int] = {}
        shot_real: dict[str, float] = {}
        beat_map = {b.beat_id: b for b in script.beats}
        end_t = 0.0
        for ab in aligned_beats:
            shot_start[ab.beat_id] = int(round(ab.start_sec * 30))
            shot_real[ab.beat_id] = round(ab.start_sec, 3)
            end_t = max(end_t, ab.end_sec)
            sb = beat_map.get(ab.beat_id)
            toks = (sb.narration if sb else "").split()
            if not toks:
                continue
            step = ab.duration_sec / len(toks)
            s_idx = len(words_all)
            for wi, w in enumerate(toks):
                words_all.append([w, round(ab.start_sec + wi * step, 3), round(ab.start_sec + (wi + 1) * step, 3)])
            for ci in range(s_idx, len(words_all), 3):
                caps.append([ci, min(ci + 2, len(words_all) - 1)])

        total_f = max(30, int(round(end_t * 30)))
        (vid_dir / "timeline.ts").write_text(
            f"export const FPS = 30;\n"
            f"export const OLD_TOTAL = {total_f};\n"
            f"export const WORDS: [string, number, number][] = {json.dumps(words_all)};\n"
            f"export const CAPS: [number, number][] = {json.dumps(caps)};\n"
            f"export const SHOT_START: Record<string, number> = {json.dumps(shot_start)};\n"
            f"export const SHOT_REAL: Record<string, number> = {json.dumps(shot_real)};\n"
            f"export const WORDS_REAL = WORDS;\n"
            f"export const END_REAL = {round(end_t, 3)};\n"
            f"export const VOICE_END = {round(end_t, 3)};\n"
            f"export const WARP: [number, number][] = [[0, 0], [{round(end_t, 3)}, {round(end_t, 3)}]];\n"
            f"export const warp = (t: number) => t;\n",
            encoding="utf-8",
        )

        # Build stage.ts & takes.ts
        stage_cases = []
        takes_items = []
        sizes = ["MS", "FS", "MCU", "CU"]
        tod_entries = []
        night_scores = []
        for idx, ab in enumerate(aligned_beats):
            sb = beat_map.get(ab.beat_id)
            act = _map_act(sb.action if sb else "talk")
            expr = _map_expr(sb.mood if sb else "smug")
            pal = (sb.scene_palette if sb else "warm_day").lower()
            tod = "workshop" if pal in ("noir_night", "tension_red") else ("golden" if pal == "sunset_gold" else "day")
            tod_entries.append([round(ab.start_sec, 3), tod])
            night_scores.append(0.7 if pal == "noir_night" else (0.35 if pal in ("sunset_gold", "tension_red") else 0.0))
            has_partner = bool(sb and len(sb.cast) > 1)
            txt_low = f"{sb.narration if sb else ''} {' '.join(sb.story_objects) if sb else ''}".lower()
            has_cart = any(k in txt_low for k in ("store", "grocery", "shop", "cart", "bag", "bread", "market", "dukaan"))
            cart_cmd = " C.push({p: [0.45, 0, 7.2], ry: -0.35});" if has_cart else ""
            p2 = " P.push({who: 'grandma', p: [0.9, 0, 6.6], act: 'idle', expr: 'smug'});" if has_partner else ""
            stage_cases.append(
                f"    case {json.dumps(ab.beat_id)}: "
                f"P.push({{who: 'youngman', p: [-0.45, 0, 7.2], act: {json.dumps(act)}, expr: {json.dumps(expr)}, gaze: 'cam'}});{p2}{cart_cmd} break;"
            )
            sz = sizes[idx % len(sizes)]
            ang = 16 if idx % 2 == 0 else -16
            subj = "['youngman', 'grandma']" if has_partner else "'youngman'"
            takes_items.append(
                f"  {{name: {json.dumps(ab.beat_id)}, why: 'auto beat', keys: [K(R[{json.dumps(ab.beat_id)}], {subj}, {json.dumps(sz)}, {ang}, 4, 40, {{push: 1.06}})]}},"
            )

        (vid_dir / "stage.ts").write_text(
            "import {TOTAL, shotAt} from '../../engine/core/clock';\n"
            "import {autoGaze} from '../../engine/core/staging';\n"
            "import {PersonP} from '../../engine/chars/rig';\n"
            "import type {CarP, MeterP, Things} from '../../engine/kits/downtown/street';\n"
            "import type {CartP} from '../../engine/kits/grocery/store';\n"
            "export {TOTAL, shotAt};\n"
            "export type Stage = {people: PersonP[]; carts: CartP[]; extra: string[]; cars: CarP[]; meters: MeterP[]; things: Things; clock: number; nStoryCars: number};\n"
            "export function stage(f: number): Stage {\n"
            "  const s = shotAt(f), P: PersonP[] = [], C: CartP[] = [], K: CarP[] = [], Mt: MeterP[] = [];\n"
            "  K.push({p: [6.75, 0, 9.45], ry: Math.PI, col: '#1e3a5f'}, {p: [-6.75, 0, 9.45], ry: Math.PI, col: '#7f1d1d'});\n"
            "  switch (s.name) {\n" + "\n".join(stage_cases) + "\n  }\n"
            "  autoGaze(P, Mt);\n"
            "  return {people: P, carts: C, extra: [], cars: K, meters: Mt, things: {}, clock: 9 + f / 30 / 120, nStoryCars: K.length};\n"
            "}\n",
            encoding="utf-8",
        )

        (vid_dir / "takes.ts").write_text(
            "import {K, type Take, type Kick, type Whip, type Flash, type Props} from '../../engine/camera/takes_api';\n"
            "import {SHOT_REAL as R} from './timeline';\n"
            "export const PROPS: Props = {};\n"
            "export const TAKES: Take[] = [\n" + "\n".join(takes_items) + "\n];\n"
            "export const KICKS: Kick[] = [];\nexport const WHIPS: Whip[] = [];\nexport const FLASHES: Flash[] = [];\n",
            encoding="utf-8",
        )

        avg_mood = round(sum(night_scores) / max(1, len(night_scores)), 2)
        (vid_dir / "look.ts").write_text(
            "import type {Tod} from '../../engine/look/look';\n"
            f"export const TOD: [number, Tod][] = {json.dumps(tod_entries or [[0, 'golden']])};\n"
            "export const INTERIOR = {shots: [] as string[], centre: [0, 0] as [number, number], pool: [0, 0, 0] as [number, number, number], lamp: [0, 2.3, 0] as [number, number, number], lampPt: [0, 2.25, 0] as [number, number, number], cool: [0, 2.2, 0] as [number, number, number], warm: [0, 2.7, 0] as [number, number, number]};\n"
            f"export const MOOD = (_f: number) => {avg_mood};\n",
            encoding="utf-8",
        )

        with sync_playwright() as p:
            exe = p.chromium.executable_path

        comp = "Video" if aspect_ratio == AspectRatio.SHORTS else "Video"
        raw_mp4 = out_mp4.with_name(f"{out_mp4.stem}_raw.mp4")
        env = dict(os.environ)
        env["VIDEO"] = job_name
        env["REMOTION_LOOK"] = "full"
        subprocess.run(
            ["npx", "remotion", "render", "src/index.ts", comp, str(raw_mp4.resolve()), f"--browser-executable={exe}"],
            cwd=str(self.kit_dir),
            env=env,
            check=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_mp4), "-i", str(narration_wav), "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_mp4)],
            check=True,
        )
        return out_mp4
