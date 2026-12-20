"""RicksClips V1.1 Three.js Renderer (`threejs_film` + `look3d` + `vector2d_characters` + `film_plan.py`)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from creatoros.config import Settings
from creatoros.fallbacks import MINOR, record_fallback
from creatoros.models import AlignedBeat, AspectRatio, VideoScript
from creatoros.ricks_v11_architect import (
    build_deterministic_set_js,
    build_v11_film_package,
    classify_v11_place,
    generate_v11_set_js,
)

V11_KIT_DIR = Path(__file__).resolve().parents[2] / "ricksclips-v11-kit"


def _node_bin() -> str:
    return shutil.which("node") or "node"


def _playwright_chrome_exe() -> str:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        return p.chromium.executable_path


class RicksV11Renderer:
    """Orchestrates CreatorOS Storyboard + Whisper Timings -> RicksClips V1.1 3D Film & QA."""

    def __init__(self, kit_dir: Path | None = None, settings: Settings | None = None) -> None:
        self.kit_dir = kit_dir or V11_KIT_DIR
        self.settings = settings
        self.three_dir = self.kit_dir / "templates" / "threejs_film"
        self.plan_script = self.kit_dir / "tools" / "film_plan.py"

    def prepare_project(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        *,
        job_name: str = "auto_v11",
        wide_overrides: set[str] | None = None,
        set_overrides: dict[str, str] | None = None,
        reuse_film_plan: bool = False,
    ) -> Path:
        """Build `episodes/<job_name>/` (`film.json`, `voice/words.json`, `sets/*.js`) and syntax-check sets."""
        ep_dir = self.kit_dir / "episodes" / job_name
        (ep_dir / "voice").mkdir(parents=True, exist_ok=True)
        (ep_dir / "sets").mkdir(parents=True, exist_ok=True)

        film_path = ep_dir / "film.json"
        words_path = ep_dir / "voice" / "words.json"
        if reuse_film_plan and film_path.exists() and words_path.exists() and set_overrides:
            film_dict = json.loads(film_path.read_text(encoding="utf-8"))
            words_list = json.loads(words_path.read_text(encoding="utf-8"))
            set_modules = dict(set_overrides)
        else:
            for old_js in (ep_dir / "sets").glob("*.js"):
                old_js.unlink(missing_ok=True)
            film_dict, set_modules, words_list = build_v11_film_package(
                script,
                aligned_beats,
                settings=self.settings,
                camera_wide_overrides=wide_overrides,
            )
            if set_overrides:
                for k, v in set_overrides.items():
                    if k in set_modules and v.strip():
                        set_modules[k] = v

        node = _node_bin()
        beat_map = {b.beat_id: b for b in script.beats}

        def _check_esm_syntax(code_str: str, base_path: Path) -> subprocess.CompletedProcess[str]:
            tmp_mjs = base_path.with_suffix(".check.mjs")
            try:
                tmp_mjs.write_text(code_str, encoding="utf-8")
                return subprocess.run([node, "--check", str(tmp_mjs)], capture_output=True, text=True, check=False)
            finally:
                tmp_mjs.unlink(missing_ok=True)

        for pkey, js_code in set_modules.items():
            js_path = ep_dir / "sets" / f"{pkey}.js"
            js_path.write_text(js_code, encoding="utf-8")
            chk = _check_esm_syntax(js_code, js_path)
            if chk.returncode != 0 and self.settings:
                # One LLM syntax repair pass with exact Node error trace before deterministic fallback
                matching_beats = [beat_map[ab.beat_id] for ab in aligned_beats if ab.beat_id in beat_map]
                pspec = film_dict["places"].get(pkey, {"kind": "street", "sky_kind": "clear-day"})
                repaired = generate_v11_set_js(
                    pkey,
                    pspec,
                    script,
                    matching_beats,
                    settings=self.settings,
                    prev_js=js_code,
                    error_feedback=(chk.stderr or chk.stdout or "JavaScript syntax error")[-800:],
                )
                js_path.write_text(repaired, encoding="utf-8")
                chk = _check_esm_syntax(repaired, js_path)
                if chk.returncode == 0:
                    record_fallback("set_js", f"syntax_error_repaired_by_llm ({pkey})", severity=MINOR)
            if chk.returncode != 0:
                record_fallback("set_js", f"syntax_error_deterministic_fallback ({pkey})", detail=(chk.stderr or chk.stdout or "")[-300:])
                # Deterministic syntax safety fallback using textured look3d builders
                matching_beats = [beat_map[ab.beat_id] for ab in aligned_beats if ab.beat_id in beat_map]
                pspec = film_dict["places"].get(pkey, {"kind": "forest", "sky_kind": "clear-day"})
                fallback_js = build_deterministic_set_js(pkey, pspec, script, matching_beats)
                js_path.write_text(fallback_js, encoding="utf-8")

        words_path.write_text(json.dumps(words_list, ensure_ascii=False, indent=1), encoding="utf-8")
        film_path.write_text(json.dumps(film_dict, ensure_ascii=False, indent=1), encoding="utf-8")
        return ep_dir

    def run_plan_gates(self, ep_dir: Path) -> dict[str, Any]:
        """Run V1.1 `film_plan.py check` (bakes camera/performance per-frame JSONs & evaluates gates)."""
        film_json = ep_dir / "film.json"
        res = subprocess.run(
            [sys.executable, str(self.plan_script), "check", str(film_json)],
            cwd=str(self.kit_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        plan_dir = ep_dir / "out" / "plan"
        if not (plan_dir / "camera_baked.json").exists():
            subprocess.run(
                [sys.executable, str(self.plan_script), "bake", str(film_json)],
                cwd=str(self.kit_dir),
                capture_output=True,
                text=True,
                check=True,
            )
        report_json = plan_dir / "plan_report.json"
        gates: list[dict[str, Any]] = []
        if report_json.exists():
            try:
                gates = json.loads(report_json.read_text(encoding="utf-8")).get("gates", [])
            except Exception:
                gates = []
        fails = [g for g in gates if g.get("status") == "FAIL"]
        warns = [g for g in gates if g.get("status") == "WARN"]
        return {
            "passed": res.returncode == 0,
            "fails": len(fails),
            "warns": len(warns),
            "total_gates": len(gates),
            "failed_items": fails[:8],
            "output": ((res.stdout or "") + "\n" + (res.stderr or ""))[-1000:],
        }

    def run_frame_checks(self, ep_dir: Path, *, fast: bool = False) -> dict[str, Any]:
        """Run V1.1 `tools/frame_checks/check.mjs` to catch `body_in_mesh`, `face_covered`, `head_cut`, `body_side`."""
        chk_script = self.kit_dir / "tools" / "frame_checks" / "check.mjs"
        film_json = ep_dir / "film.json"
        if not chk_script.exists() or not film_json.exists():
            return {"summary": {"fail": 0, "warn": 0, "pass": 0}, "rows": [], "available": False}
        node = _node_bin()
        cmd = [
            node,
            str(chk_script.resolve()),
            str(film_json.resolve()),
            "--no-crops",
            "--scale",
            "0.25",
        ]
        if fast:
            cmd.extend(["--body-step", "8", "--rest-min", "15"])
        res = subprocess.run(
            cmd,
            cwd=str(self.kit_dir),
            env=self._chromium_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        fc_json = ep_dir / "out" / "frame_checks.json"
        if fc_json.exists():
            try:
                data = json.loads(fc_json.read_text(encoding="utf-8"))
                data["available"] = True
                data["returncode"] = res.returncode
                return data
            except Exception:
                pass
        return {
            "summary": {"fail": 0, "warn": 0, "pass": 0},
            "rows": [],
            "available": False,
            "error": ((res.stderr or "") + (res.stdout or ""))[-600:],
        }

    def heal_collisions_from_frame_checks(self, ep_dir: Path, fc_report: dict[str, Any]) -> int:
        """Adjust colliding actor/camera marks in `film.json` and re-bake when `frame_checks` reports FAILs."""
        fails = [r for r in (fc_report.get("rows") or []) if r.get("status") == "FAIL"]
        if not fails:
            return 0
        film_path = ep_dir / "film.json"
        if not film_path.exists():
            return 0
        film_dict = json.loads(film_path.read_text(encoding="utf-8"))
        fps = float(film_dict.get("fps") or 30.0)

        def _at_sec(at_val: Any) -> float:
            if isinstance(at_val, dict):
                return float(at_val.get("s") or 0.0)
            if isinstance(at_val, (int, float)):
                return float(at_val) / fps
            return 0.0

        heals = 0
        for row in fails:
            who = str(row.get("who") or "")
            chk = str(row.get("check") or "")
            fail_s = float(row.get("frame") or 0) / fps
            if chk in ("body_in_mesh", "face_covered") and who:
                detail_low = str(row.get("detail") or "").lower()
                # If a held prop intersects the card plane, offset that hold_tool verb clear in front/side
                for vb in (film_dict.get("verbs") or []):
                    if vb.get("kind") == "hold_tool" and vb.get("who") == who and str(vb.get("obj") or "").lower() in detail_low:
                        cur_off = list(vb.get("offset") or [0.0, 0.0, 0.0])
                        vb["offset"] = [round(float(cur_off[0]) + 0.14, 3), round(float(cur_off[1]) + 0.05, 3), round(float(cur_off[2]) + 0.16, 3)]
                        heals += 1
                # Shift actor acts near the collision toward the open foreground corridor (keep seated actors cleanly in front of chair backrest!)
                for act in (film_dict.get("acts") or []):
                    if act.get("who") != who or not act.get("visible", True) or not isinstance(act.get("pos"), list):
                        continue
                    act_pose = str(act.get("pose") or "")
                    if abs(_at_sec(act.get("at")) - fail_s) <= 2.2:
                        old_y = float(act["pos"][1])
                        if act_pose in ("sit_chair", "sit") and old_y <= 0.85:
                            continue
                        new_y = round(max(0.20, old_y - 0.55), 3)
                        if abs(new_y - old_y) > 0.05:
                            act["pos"][1] = new_y
                            heals += 1
                if chk == "face_covered":
                    # Raise & step camera slightly back around covered shot so intervening geometry clears face rays
                    for tk in (film_dict.get("takes") or []):
                        for st in (tk.get("stations") or []):
                            if abs(_at_sec(st.get("at")) - fail_s) <= 2.2 and isinstance(st.get("pos"), list):
                                st["pos"][1] = round(float(st["pos"][1]) - 0.45, 3)
                                st["pos"][2] = round(min(1.58, float(st["pos"][2]) + 0.16), 3)
                                heals += 1
            elif chk in ("head_cut", "body_side"):
                if who and str(who).startswith("extra_"):
                    for act in (film_dict.get("acts") or []):
                        if act.get("who") == who and abs(_at_sec(act.get("at")) - fail_s) <= 2.5:
                            act["visible"] = False
                            heals += 1
                else:
                    for tk in (film_dict.get("takes") or []):
                        for st in (tk.get("stations") or []):
                            if abs(_at_sec(st.get("at")) - fail_s) <= 2.2 and isinstance(st.get("pos"), list):
                                st["pos"][1] = round(float(st["pos"][1]) - 0.55, 3)
                                st["lens"] = max(20, int(round(float(st.get("lens") or 24))) - 4)
                                heals += 1
            elif chk == "feet" and who:
                for act in (film_dict.get("acts") or []):
                    if act.get("who") != who or not act.get("visible", True) or not isinstance(act.get("pos"), list):
                        continue
                    if abs(_at_sec(act.get("at")) - fail_s) <= 3.0 and abs(float(act["pos"][2] or 0.0)) > 0.04:
                        act["pos"][2] = 0.0
                        heals += 1
        if heals:
            film_path.write_text(json.dumps(film_dict, ensure_ascii=False, indent=1), encoding="utf-8")
            self.run_plan_gates(ep_dir)
        return heals

    def _llm_surgical_scene_patch(
        self,
        sb: Any,
        active_place: str,
        film_dict: dict[str, Any],
        instruction: str,
        t0: float,
        t1: float,
    ) -> dict[str, Any] | None:
        """Use LLMRouter (when keys exist) to compute a surgical JSON patch for a single beat window [t0, t1]."""
        if not (
            self.settings
            and (self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key)
        ):
            return None
        from creatoros.llm import LLMRouter

        fps = float(film_dict.get("fps") or 30.0)

        def _at_s(v: Any) -> float:
            if isinstance(v, dict):
                return float(v.get("s") or 0.0)
            if isinstance(v, (int, float)):
                return float(v) / fps
            return 0.0

        beat_acts = [
            {k: a.get(k) for k in ("who", "at", "pos", "pose", "face", "view", "dir", "visible") if k in a}
            for a in (film_dict.get("acts") or [])
            if t0 - 0.45 <= _at_s(a.get("at")) <= t1 + 0.35
        ]
        place_info = (film_dict.get("places") or {}).get(active_place) or {}
        prompt = (
            f"USER EDIT INSTRUCTION FOR {sb.beat_id} ({t0:.2f}s..{t1:.2f}s): {instruction}\n\n"
            f"CURRENT BEAT:\n"
            f"- narration: {sb.narration}\n"
            f"- action: {sb.action}, setting: {sb.setting}, camera: {sb.camera}, mood: {sb.mood}\n"
            f"- story_objects: {list(sb.story_objects or [])}\n"
            f"ACTIVE PLACE '{active_place}': light={place_info.get('light')}, sky_kind={place_info.get('sky_kind')}\n"
            f"ACTORS IN BEAT WINDOW: {json.dumps(beat_acts, ensure_ascii=False)}\n\n"
            "Plan coordinates: Z=0 ground, X left(-)/right(+), Y+ deeper away from camera (so LOWER Y brings actor closer/in front of objects!).\n"
            "Return STRICT COMPACT JSON (omit keys you do not change):\n"
            "{\n"
            '  "action": "optional verb (sit|stand|walk|run|point|cheer|panic|chop|dig|operate|read|phone)",\n'
            '  "mood": "optional face mood (happy|shocked|angry|sad|worried|deadpan|smug)",\n'
            '  "camera": "optional camera style",\n'
            '  "add_objects": ["optional concrete prop name"],\n'
            '  "remove_objects": ["optional unwanted prop name"],\n'
            '  "actor_updates": [{"who": "actor_0", "pos": [x, y, 0.0], "pose": "sit_chair|stand|point_out|cheer|walk", "face": "k:happy|k:shock|k:angry|k:neutral", "visible": true}],\n'
            '  "camera_adjust": {"pos_delta": [dx, dy, dz], "aim_delta": [dx, dy, dz], "lens": 24},\n'
            '  "lighting": {"light": "day|golden|sunrise|night|interior", "sky_kind": "clear-day|golden-sunset|sunrise|night", "si": 2.75, "ai": 1.65},\n'
            '  "hud_event": {"kind": "meter|clock_compare", "label": "..."},\n'
            '  "needs_set_rebuild": true\n'
            "}"
        )
        router = LLMRouter(self.settings)
        try:
            out = router.complete_json(
                "You are a surgical 3D animation frame fixer. Patch ONLY the targeted beat precisely to satisfy the user's visual fix request.",
                prompt,
            )
            return out if isinstance(out, dict) else None
        except Exception as exc:
            record_fallback("scene_edit", "llm_surgical_patch_failed", severity=MINOR, detail=f"{type(exc).__name__}: {exc}")
            return None
        finally:
            router.close()

    def apply_scene_prompt_edit(
        self,
        ep_dir: Path,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        beat_id: str,
        instruction: str,
    ) -> dict[str, Any]:
        """Patch ONLY the targeted beat/scene in `script`, `film.json` & active `sets/*.js` from user prompt."""
        sb = next((b for b in (script.beats or []) if b.beat_id == beat_id), None)
        ab = next((a for a in (aligned_beats or []) if a.beat_id == beat_id), None)
        if sb is None or ab is None:
            raise KeyError(f"Unknown beat_id: {beat_id}")

        inst_l = (instruction or "").strip().lower()
        t0 = float(ab.start_sec)
        t1 = float(ab.end_sec)
        summary_changes: list[str] = []

        film_path = ep_dir / "film.json"
        if not film_path.exists():
            self.prepare_project(script, aligned_beats, job_name=ep_dir.name)
        film_dict = json.loads(film_path.read_text(encoding="utf-8")) if film_path.exists() else {}
        fps = float(film_dict.get("fps") or 30.0)

        def _at_s(v: Any) -> float:
            if isinstance(v, dict):
                return float(v.get("s") or 0.0)
            if isinstance(v, (int, float)):
                return float(v) / fps
            return 0.0

        # Identify active place during this beat
        active_place = ""
        for tk in (film_dict.get("takes") or []):
            for st in (tk.get("stations") or []):
                st_s = _at_s(st.get("at"))
                if t0 - 0.5 <= st_s <= t1 + 0.5:
                    active_place = str(tk.get("place") or "")
                    break
            if active_place:
                break
        if not active_place and (film_dict.get("places") or {}):
            active_place = next(iter(film_dict["places"].keys()))

        # 0. AI Surgical Patch (when LLM key is present) for open-ended user scene instructions
        llm_patch = self._llm_surgical_scene_patch(sb, active_place, film_dict, instruction, t0, t1)
        if llm_patch:
            if llm_patch.get("action") and isinstance(llm_patch["action"], str):
                sb.action = str(llm_patch["action"]).strip()[:32]
            if llm_patch.get("mood") and isinstance(llm_patch["mood"], str):
                sb.mood = str(llm_patch["mood"]).strip()[:32]
            if llm_patch.get("camera") and isinstance(llm_patch["camera"], str):
                sb.camera = str(llm_patch["camera"]).strip()[:32]
            cur_objs = list(sb.story_objects or [])
            rem_set = {str(x).lower() for x in (llm_patch.get("remove_objects") or [])}
            cur_objs = [o for o in cur_objs if o.lower() not in rem_set]
            for ao in (llm_patch.get("add_objects") or []):
                s_ao = str(ao).strip()
                if s_ao and s_ao.lower() not in {x.lower() for x in cur_objs}:
                    cur_objs.insert(0, s_ao)
            sb.story_objects = cur_objs[:5]
            upd_by_who = {
                str(u.get("who")): u
                for u in (llm_patch.get("actor_updates") or [])
                if isinstance(u, dict) and u.get("who")
            }
            if upd_by_who:
                for act in (film_dict.get("acts") or []):
                    a_s = _at_s(act.get("at"))
                    if t0 - 0.45 <= a_s <= t1 + 0.35 and act.get("who") in upd_by_who:
                        u = upd_by_who[act["who"]]
                        if "visible" in u:
                            act["visible"] = bool(u["visible"])
                        if isinstance(u.get("pos"), list) and len(u["pos"]) >= 2:
                            act["pos"] = [round(float(u["pos"][0]), 3), round(float(u["pos"][1]), 3), 0.0]
                        if u.get("pose"):
                            act["pose"] = str(u["pose"])
                        if u.get("face"):
                            act["face"] = str(u["face"])
                summary_changes.append("applied AI surgical actor/pose patch")
            cam_adj = llm_patch.get("camera_adjust") if isinstance(llm_patch.get("camera_adjust"), dict) else None
            if cam_adj:
                pd = cam_adj.get("pos_delta") or [0.0, 0.0, 0.0]
                ad = cam_adj.get("aim_delta") or [0.0, 0.0, 0.0]
                for tk in (film_dict.get("takes") or []):
                    for st in (tk.get("stations") or []):
                        st_s = _at_s(st.get("at"))
                        if t0 - 0.5 <= st_s <= t1 + 0.5:
                            if isinstance(st.get("pos"), list) and len(pd) >= 3:
                                st["pos"] = [round(float(st["pos"][i]) + float(pd[i]), 3) for i in range(3)]
                            if isinstance(st.get("aim"), list) and len(ad) >= 3:
                                st["aim"] = [round(float(st["aim"][i]) + float(ad[i]), 3) for i in range(3)]
                            if cam_adj.get("lens"):
                                st["lens"] = max(18, min(65, int(round(float(cam_adj["lens"])))))
                summary_changes.append("adjusted camera station per AI prompt")
            lt = llm_patch.get("lighting") if isinstance(llm_patch.get("lighting"), dict) else None
            if lt and active_place and active_place in (film_dict.get("places") or {}):
                pl_d = film_dict["places"][active_place]
                if lt.get("light"):
                    pl_d["light"] = str(lt["light"])
                if lt.get("sky_kind"):
                    pl_d["sky_kind"] = str(lt["sky_kind"])
                if lt.get("si") is not None or lt.get("ai") is not None:
                    pl_d["light_over"] = {
                        **(pl_d.get("light_over") or {}),
                        **({"si": float(lt["si"])} if lt.get("si") is not None else {}),
                        **({"ai": float(lt["ai"])} if lt.get("ai") is not None else {}),
                    }
                summary_changes.append("updated lighting & sky per AI prompt")
            if isinstance(llm_patch.get("hud_event"), dict) and llm_patch["hud_event"].get("kind"):
                he = dict(llm_patch["hud_event"])
                he.setdefault("s", round(t0, 2))
                he.setdefault("until", round(max(t0 + 1.0, t1), 2))
                huds = list(film_dict.get("hud_events") or [])
                huds.append(he)
                film_dict["hud_events"] = huds[:8]
                summary_changes.append("added synced HUD element per AI prompt")

        # 1. Deterministic immediate spatial, sitting, brightness, sky, outfit, prop & HUD fixes
        bring_front = any(k in inst_l for k in ("bring front", "bring it front", "in front", "collapsing behind", "behind object", "hidden", "overlap", "foreground"))
        push_back = any(k in inst_l for k in ("push back", "move back", "step back", "background"))
        move_left = "move left" in inst_l or "to left" in inst_l or "left side" in inst_l
        move_right = "move right" in inst_l or "to right" in inst_l or "right side" in inst_l
        want_sit = any(k in inst_l for k in ("sit", "chair", "laptop", "code", "coding", "gaming", "desk", "sofa", "couch"))
        want_point = any(k in inst_l for k in ("point at camera", "pointing", "point out", "point up", "remove magnifying", "no magnifying"))
        want_clean_cast = any(k in inst_l for k in ("mom", "soccermom", "megaphone", "change outfit", "lady outfit", "remove mom"))
        want_center = any(k in inst_l for k in ("center", "clipped", "cut off", "bring crowd", "inside frame", "edge", "zoom out"))
        want_brain_hud = any(k in inst_l for k in ("brain", "mind", "neuro", "dopamine", "dimaag", "brain meter"))
        want_clock_hud = any(k in inst_l for k in ("clock", "clocks", "watch", "time"))
        want_cart = any(k in inst_l for k in ("shopping cart", "cart", "trolley"))
        want_bright = any(k in inst_l for k in ("bright", "brighter", "too dark", "light up", "lighten"))
        want_sunrise = "sunrise" in inst_l
        want_sunset = "sunset" in inst_l or "golden" in inst_l

        if want_clean_cast:
            for c_who, c_spec in (film_dict.get("cast") or {}).items():
                if isinstance(c_spec, dict) and str(c_spec.get("puppet") or "").endswith("soccermom"):
                    c_spec["puppet"] = "form:lady"
            summary_changes.append("replaced out-of-context soccermom cast badge with clean form:lady outfit")

        for act in (film_dict.get("acts") or []):
            a_s = _at_s(act.get("at"))
            if t0 - 0.45 <= a_s <= t1 + 0.35:
                act["visible"] = True
                if isinstance(act.get("pos"), list) and len(act["pos"]) >= 3:
                    px, py, pz = float(act["pos"][0]), float(act["pos"][1]), 0.0
                    if bring_front:
                        py = round(max(0.18, py - 0.60), 3)
                    elif push_back:
                        py = round(min(1.45, py + 0.55), 3)
                    if move_left:
                        px = round(max(-1.15, px - 0.45), 3)
                    elif move_right:
                        px = round(min(1.05, px + 0.45), 3)
                    if want_center:
                        px = round(max(-0.78, min(0.78, px * 0.72)), 3)
                    act["pos"] = [px, py, pz]
                if want_sit:
                    act["pose"] = "sit_chair"
                elif want_point:
                    act["pose"] = "point_out"
                elif str(act.get("pose") or "").startswith("m:inspect"):
                    act["pose"] = "point_out"

        if want_center:
            for tk in (film_dict.get("takes") or []):
                for st in (tk.get("stations") or []):
                    st_s = _at_s(st.get("at"))
                    if t0 - 0.5 <= st_s <= t1 + 0.5 and isinstance(st.get("pos"), list) and len(st["pos"]) >= 3:
                        st["pos"][1] = round(min(-2.85, float(st["pos"][1]) - 0.48), 3)
            summary_changes.append("centered frame actors and pulled camera back cleanly")

        if bring_front:
            summary_changes.append("moved actor to unobstructed foreground & ensured visible=true")
        if move_left or move_right:
            summary_changes.append("shifted character lateral stage position")
        if want_point:
            summary_changes.append("updated character pose to point_out (removed magnifier)")
        if want_sit:
            sb.action = "sit"
            if "laptop" in inst_l and "laptop" not in " ".join(sb.story_objects).lower():
                sb.story_objects = list(dict.fromkeys(["laptop", "desk", "chair"] + list(sb.story_objects or [])))[:4]
            summary_changes.append("updated character pose to sit_chair with desk/laptop setup")
        if want_cart and "shopping cart" not in " ".join(sb.story_objects).lower():
            sb.story_objects = list(dict.fromkeys(["shopping cart"] + list(sb.story_objects or [])))[:4]
            summary_changes.append("added shopping cart story prop")
        if want_brain_hud or want_clock_hud:
            huds = list(film_dict.get("hud_events") or [])
            if want_brain_hud:
                huds.append({"kind": "meter", "s": round(t0, 2), "until": round(max(t0 + 1.0, t1), 2), "label": "BRAIN FOCUS & CONTROL", "from": 0.25, "to": 0.94, "color": "#38bdf8"})
                if "brain" not in " ".join(sb.story_objects).lower():
                    sb.story_objects = list(dict.fromkeys(["brain"] + list(sb.story_objects or [])))[:4]
            elif want_clock_hud:
                huds.append({"kind": "clock_compare", "s": round(t0, 2), "until": round(max(t0 + 1.0, t1), 2), "left_label": "FUN TIME", "right_label": "WAITING", "left_speed": 7.5, "right_speed": 0.35})
            film_dict["hud_events"] = huds[:8]
            summary_changes.append("added story-synced HUD overlay for beat")

        if active_place and active_place in (film_dict.get("places") or {}):
            pl_d = film_dict["places"][active_place]
            if want_bright:
                pl_d["light_over"] = {**(pl_d.get("light_over") or {}), "si": 2.85, "ai": 1.90, "tint": "#ffffff"}
                summary_changes.append(f"brightened lighting in '{active_place}'")
            if want_sunrise:
                pl_d["light"] = "sunrise"
                pl_d["sky_kind"] = "sunrise"
                summary_changes.append(f"set sky in '{active_place}' to sunrise")
            elif want_sunset:
                pl_d["light"] = "golden"
                pl_d["sky_kind"] = "golden-sunset"
                summary_changes.append(f"set sky in '{active_place}' to golden-sunset")

        # 2. If instruction also calls for new objects/props/set geometry or custom changes, patch that place's JS
        set_name = str(((film_dict.get("places") or {}).get(active_place) or {}).get("set") or active_place)
        set_js_path = ep_dir / "sets" / f"{set_name}.js"
        wants_rebuild_flag = True if llm_patch is None else bool(llm_patch.get("needs_set_rebuild", False))
        needs_set_rebuild = bool(
            set_js_path.exists()
            and self.settings
            and (self.settings.gemini_api_key or self.settings.groq_api_key or self.settings.openrouter_api_key)
            and wants_rebuild_flag
            and not (set(summary_changes) and len(instruction.split()) <= 8 and (bring_front or want_bright or move_left or move_right))
        )
        if needs_set_rebuild:
            pspec = classify_v11_place(sb, script.topic)
            if want_sunrise:
                pspec["light"] = "sunrise"
                pspec["sky_kind"] = "sunrise"
            elif want_sunset:
                pspec["light"] = "golden"
                pspec["sky_kind"] = "golden-sunset"
            prev_js = set_js_path.read_text(encoding="utf-8")
            beat_map = {b.beat_id: b for b in script.beats}
            timings = [
                {
                    "beat_id": item.beat_id,
                    "start_sec": item.start_sec,
                    "end_sec": item.end_sec,
                    "narration": beat_map[item.beat_id].narration if item.beat_id in beat_map else "",
                }
                for item in aligned_beats
            ]
            rebuilt_js = generate_v11_set_js(
                set_name,
                pspec,
                script,
                [sb],
                settings=self.settings,
                prev_js=prev_js,
                error_feedback=f"TARGETED SCENE FIX FOR {beat_id} (t={t0:.2f}..{t1:.2f}s): {instruction}. Keep existing working scene parts and specifically fulfill this prompt.",
                beat_timings=timings,
            )
            set_js_path.write_text(rebuilt_js, encoding="utf-8")
            summary_changes.append(f"rebuilt 3D set '{set_name}.js' for prompt")

        film_path.write_text(json.dumps(film_dict, ensure_ascii=False, indent=1), encoding="utf-8")
        self.run_plan_gates(ep_dir)
        fc = self.run_frame_checks(ep_dir)
        if fc.get("summary", {}).get("fail", 0) > 0:
            self.heal_collisions_from_frame_checks(ep_dir, fc)
        return {
            "beat_id": beat_id,
            "place": active_place,
            "set": set_name,
            "changes": summary_changes or [f"applied prompt '{instruction[:60]}' to {beat_id}"],
        }

    def _render_script(self, *, software: bool = False) -> Path:
        """`render_gpu.mjs` when GPU rendering is enabled (CREATOROS_GPU_RENDER=1), else software `render.mjs`."""
        gpu = self.three_dir / "render_gpu.mjs"
        if not software and getattr(self.settings, "gpu_render", False) and gpu.exists():
            return gpu.resolve()
        return (self.three_dir / "render.mjs").resolve()

    def _chromium_env(self) -> dict[str, str]:
        env = dict(os.environ)
        try:
            env["CHROME_PATH"] = _playwright_chrome_exe()
        except Exception:
            pass
        return env

    def render_keyframes_preview(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        visuals_dir: Path,
        *,
        job_name: str = "auto_v11",
        reuse_sets: bool = False,
    ) -> dict[str, Any]:
        """Render start/mid/end V1.1 Three.js stills & storyboard contact sheet for Vision Judge QA."""
        visuals_dir.mkdir(parents=True, exist_ok=True)
        existing_sets: dict[str, str] | None = None
        ep_dir = self.kit_dir / "episodes" / job_name
        if reuse_sets and (ep_dir / "sets").exists():
            existing_sets = {p.stem: p.read_text(encoding="utf-8") for p in (ep_dir / "sets").glob("*.js")}

        ep_dir = self.prepare_project(
            script,
            aligned_beats,
            job_name=job_name,
            set_overrides=existing_sets,
            reuse_film_plan=bool(existing_sets),
        )
        gate_info = self.run_plan_gates(ep_dir)

        cam_baked = json.loads((ep_dir / "out" / "plan" / "camera_baked.json").read_text(encoding="utf-8"))
        max_frame = max(0, len(cam_baked.get("frames", [])) - 1)

        frame_map: list[tuple[int, str, bool]] = []
        frame_nums: list[int] = []
        beat_triplets: dict[str, tuple[int, int, int]] = {}
        for idx, ab in enumerate(aligned_beats):
            early_f = min(max_frame, max(0, int(round((ab.start_sec + min(0.28, ab.duration_sec * 0.15)) * 30))))
            mid_f = min(max_frame, max(early_f + 2, int(round((ab.start_sec + ab.duration_sec * 0.5) * 30))))
            end_f = min(max_frame, max(mid_f + 2, int(round((ab.start_sec + ab.duration_sec * 0.85) * 30))))
            frame_map.append((mid_f, f"{ab.beat_id}_keyframe.jpg", True))
            frame_map.append((early_f, f"{ab.beat_id}_kf_early.jpg", False))
            frame_map.append((end_f, f"{ab.beat_id}_kf_end.jpg", False))
            beat_triplets[ab.beat_id] = (early_f, mid_f, end_f)
            frame_nums.extend([early_f, mid_f, end_f])

        uniq_frames = sorted(set(frame_nums))
        stills_tmp = ep_dir / "out" / "stills_qa"
        shutil.rmtree(stills_tmp, ignore_errors=True)
        stills_tmp.mkdir(parents=True, exist_ok=True)
        node = _node_bin()
        still_cmd = [
            node,
            str(self._render_script()),
            str((ep_dir / "film.json").resolve()),
            "--frames",
            ",".join(str(x) for x in uniq_frames),
            "--scale",
            "0.5",
            "--no-captions",
            "--stills-dir",
            str(stills_tmp.resolve()),
        ]
        res = subprocess.run(
            still_cmd,
            cwd=str(self.three_dir),
            env=self._chromium_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0 and still_cmd[1].endswith("render_gpu.mjs"):
            record_fallback("render", "gpu_unavailable_keyframes_on_software", severity=MINOR, detail=(res.stderr or "")[-200:])
            still_cmd[1] = str(self._render_script(software=True))
            res = subprocess.run(
                still_cmd,
                cwd=str(self.three_dir),
                env=self._chromium_env(),
                capture_output=True,
                text=True,
                check=False,
            )
        if res.returncode != 0:
            err_blob = (res.stderr or "") + "\n" + (res.stdout or "")
            bad_sets = sorted(set(re.findall(r"/sets/([A-Za-z0-9_]+)\.js", err_blob)))
            film_places = {}
            film_takes = []
            try:
                _fj = json.loads((ep_dir / "film.json").read_text(encoding="utf-8"))
                film_places = _fj.get("places") or {}
                film_takes = _fj.get("takes") or []
            except Exception:
                pass
            beat_map = {b.beat_id: b for b in script.beats}
            targets_to_fix = bad_sets or sorted(p.stem for p in (ep_dir / "sets").glob("*.js"))
            for bad_k in targets_to_fix:
                record_fallback("set_js", f"runtime_error_in_browser ({bad_k})", detail=err_blob[:600])
                pspec = dict(film_places.get(bad_k, {"kind": "town_street", "sky_kind": "clear-day"}))
                # Match beats belonging to this set's time window so outdoor sets don't ingest indoor beats
                matching_beats: list[StoryboardBeat] = []
                bad_times: list[float] = []
                for tk in film_takes:
                    pl_nm = str(tk.get("place") or "")
                    set_nm = str((film_places.get(pl_nm) or {}).get("set") or pl_nm)
                    if set_nm == bad_k or pl_nm == bad_k:
                        for st in (tk.get("stations") or []):
                            at_v = st.get("at")
                            t_s = 0.0 if at_v == 0 else float((at_v or {}).get("s") or 0.0)
                            bad_times.append(t_s)
                if bad_times:
                    for ab in aligned_beats:
                        mid_s = ab.start_sec + ab.duration_sec * 0.5
                        if any(abs(mid_s - bt) <= 3.5 for bt in bad_times) and ab.beat_id in beat_map:
                            matching_beats.append(beat_map[ab.beat_id])
                fallback_js = build_deterministic_set_js(bad_k, pspec, script, matching_beats or list(script.beats))
                (ep_dir / "sets" / f"{bad_k}.js").write_text(fallback_js, encoding="utf-8")
            shutil.rmtree(stills_tmp, ignore_errors=True)
            stills_tmp.mkdir(parents=True, exist_ok=True)
            res = subprocess.run(
                still_cmd,
                cwd=str(self.three_dir),
                env=self._chromium_env(),
                capture_output=True,
                text=True,
                check=False,
            )
        rendered: list[str] = []
        for f_idx, jpg_name, is_primary in frame_map:
            png_src = stills_tmp / f"f_{f_idx:05d}.png"
            if png_src.exists():
                dst = visuals_dir / jpg_name
                with Image.open(png_src) as im:
                    im.convert("RGB").save(dst, format="JPEG", quality=92)
                if is_primary:
                    rendered.append(jpg_name.replace("_keyframe.jpg", ""))
        strips: list[str] = []
        for bid, (ef, mf, xf) in beat_triplets.items():
            srcs = [stills_tmp / f"f_{fn:05d}.png" for fn in (ef, mf, xf)]
            if all(p.exists() for p in srcs):
                strip_im = Image.new("RGB", (270 * 3, 480), (15, 23, 42))
                for col_i, p_src in enumerate(srcs):
                    with Image.open(p_src) as tile:
                        strip_im.paste(tile.convert("RGB").resize((270, 480), Image.Resampling.BILINEAR), (col_i * 270, 0))
                strip_im.save(visuals_dir / f"{bid}_strip.jpg", format="JPEG", quality=90)
                strips.append(bid)
        return {
            "gates": gate_info,
            "rendered_keyframes": rendered,
            "motion_strips": strips,
            "render_stderr": (res.stderr or "")[-600:],
        }

    def apply_critique_fixes_to_film_json(
        self,
        ep_dir: Path,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        vis_crit: dict[str, Any],
    ) -> list[str]:
        """Synchronize Vision/Audit critique fixes directly into `film.json` poses, cast, HUDs & lighting."""
        film_path = ep_dir / "film.json"
        if not film_path.exists():
            return []
        try:
            film_dict = json.loads(film_path.read_text(encoding="utf-8"))
        except Exception:
            return []
        fps = float(film_dict.get("fps") or 30.0)
        ab_by_id = {ab.beat_id: ab for ab in aligned_beats}
        beat_by_id = {b.beat_id: b for b in script.beats}
        flagged = [fb for fb in (vis_crit.get("flagged_beats") or []) if isinstance(fb, dict)]
        changes: list[str] = []

        def _at_s(v: Any) -> float:
            if isinstance(v, dict):
                return float(v.get("s") or 0.0)
            if isinstance(v, (int, float)):
                return float(v) / fps
            return 0.0

        # Strip unwanted out-of-context soccermom cast if flagged or if story isn't sports-related
        topic_l = (script.topic or "").lower()
        for c_who, c_spec in (film_dict.get("cast") or {}).items():
            if isinstance(c_spec, dict) and str(c_spec.get("puppet") or "").endswith("soccermom"):
                if not any(k in topic_l for k in ("soccer", "football", "match", "sports mom")):
                    c_spec["puppet"] = "form:lady"
                    changes.append(f"swapped {c_who} soccermom->form:lady")

        huds = list(film_dict.get("hud_events") or [])
        for fb in flagged[:8]:
            bid = str(fb.get("beat_id") or "")
            issue_l = f"{fb.get('issue') or ''} {fb.get('physics_fix') or ''} {fb.get('recommended_setting') or ''} {fb.get('recommended_verb') or ''} {' '.join(fb.get('recommended_objects') or [])}".lower()
            ab = ab_by_id.get(bid)
            sb = beat_by_id.get(bid)
            t0 = float(ab.start_sec) if ab else 0.0
            t1 = float(ab.end_sec) if ab else t0 + 3.0
            nar_l = (sb.narration or "").lower() if sb else ""

            wants_point = "point" in issue_l or "not pointing" in issue_l
            bad_magnifier = ("magnifying" in issue_l or "unwanted prop" in issue_l or "mom" in issue_l) and not any(
                k in nar_l for k in ("inspect", "clue", "detective", "magnif", "examine")
            )
            wants_sit = any(k in issue_l for k in ("sit", "chair", "laptop", "desk"))
            wants_edge_fix = any(k in issue_l for k in ("edge", "clip", "cut off", "off-screen", "partially", "overlap", "collision"))
            wants_ground_fix = any(k in issue_l for k in ("float", "floating", "ground", "floor", "feet"))
            wants_dark_fix = any(k in issue_l for k in ("dark", "dim", "black"))
            wants_cutaway_clear = any(k in issue_l for k in ("cutaway", "x-ray", "cross section", "in front of mechanism", "blocking mechanism", "blocking the diagram"))

            for act in (film_dict.get("acts") or []):
                a_s = _at_s(act.get("at"))
                if t0 - 0.45 <= a_s <= t1 + 0.35:
                    if wants_cutaway_clear:
                        act["visible"] = False
                        changes.append(f"{bid}:cleared_actor_for_cutaway")
                        continue
                    if wants_sit:
                        act["pose"] = "sit_chair"
                        changes.append(f"{bid}:pose->sit_chair")
                    elif wants_point:
                        act["pose"] = "point_out"
                        changes.append(f"{bid}:pose->point_out")
                    elif bad_magnifier and str(act.get("pose") or "").startswith("m:inspect"):
                        act["pose"] = "m:board/A"
                        changes.append(f"{bid}:removed_magnifier")
                    if wants_ground_fix and isinstance(act.get("pos"), list) and len(act["pos"]) >= 3:
                        act["pos"][2] = 0.0
                        changes.append(f"{bid}:grounded_z0")
                    if wants_edge_fix and isinstance(act.get("pos"), list) and len(act["pos"]) >= 3:
                        act["pos"][0] = round(max(-0.78, min(0.78, float(act["pos"][0]) * 0.72)), 3)
                        changes.append(f"{bid}:centered_actor")

            if (
                any(k in issue_l for k in ("brain missing", "missing brain", "add brain", "dopamine", "neuro"))
                and "instead of" not in issue_l
                and not any(h.get("kind") == "meter" and abs(float(h.get("s") or 0.0) - t0) < 1.5 for h in huds)
            ):
                huds.append({
                    "kind": "meter",
                    "s": round(t0, 2),
                    "until": round(max(t0 + 1.0, t1), 2),
                    "label": "BRAIN FOCUS & CONTROL",
                    "from": 0.25,
                    "to": 0.94,
                    "color": "#38bdf8",
                })
                changes.append(f"{bid}:added_brain_hud")
            elif (
                any(k in issue_l for k in ("missing two clocks", "dual clocks", "add two clocks", "fun time"))
                and "instead of" not in issue_l
                and "not a " not in issue_l
                and not any(h.get("kind") == "clock_compare" and abs(float(h.get("s") or 0.0) - t0) < 1.5 for h in huds)
            ):
                huds.append({
                    "kind": "clock_compare",
                    "s": round(t0, 2),
                    "until": round(max(t0 + 1.0, t1), 2),
                    "left_label": "FUN TIME",
                    "right_label": "WAITING",
                    "left_speed": 7.5,
                    "right_speed": 0.35,
                })
                changes.append(f"{bid}:added_clock_hud")

            # Strip irrelevant clock_compare HUDs if critique flagged wrong clock fallback
            if any(k in issue_l for k in ("instead of a clock", "instead of clock", "to a clock", "traffic light", "not a clock")):
                before_n = len(huds)
                huds = [h for h in huds if h.get("kind") != "clock_compare"]
                if len(huds) != before_n:
                    film_dict["hud_events"] = huds
                    changes.append(f"{bid}:removed_wrong_clock_hud")

            if wants_cutaway_clear:
                for tk in (film_dict.get("takes") or []):
                    for st in (tk.get("stations") or []):
                        s_t = _at_s(st.get("at"))
                        if t0 - 0.25 <= s_t <= t1 + 0.2:
                            st["framing"] = "O"
                            st["shows"] = []
                changes.append(f"{bid}:station_framing_O_cutaway")
            if wants_dark_fix:
                for pspec in (film_dict.get("places") or {}).values():
                    if isinstance(pspec, dict):
                        pspec["light_over"] = {**(pspec.get("light_over") or {}), "si": 2.65, "ai": 1.80, "tint": "#ffffff"}
                changes.append(f"{bid}:boosted_light")

        if "hud_events" in film_dict or huds:
            film_dict["hud_events"] = huds[:8]
        if changes:
            film_path.write_text(json.dumps(film_dict, ensure_ascii=False, indent=1), encoding="utf-8")
            self.run_plan_gates(ep_dir)
            import inspect

            _fc_sig = inspect.signature(self.run_frame_checks)
            _supports_fast = "fast" in _fc_sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in _fc_sig.parameters.values()
            )
            fc = self.run_frame_checks(ep_dir, fast=True) if _supports_fast else self.run_frame_checks(ep_dir)
            if fc.get("summary", {}).get("fail", 0) > 0:
                self.heal_collisions_from_frame_checks(ep_dir, fc)
        return list(dict.fromkeys(changes))

    def repair_sets_from_critique(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        vis_crit: dict[str, Any],
        *,
        job_name: str = "auto_v11",
        visuals_dir: Path | None = None,
    ) -> dict[str, str]:
        """Re-author flagged V1.1 `sets/*.js` + patch `film.json` with Gemini Vision critique before full MP4 encode."""
        from creatoros.ricks_v11_architect import _preload_glbs_for_story, classify_v11_place, generate_v11_set_js

        ep_dir = self.kit_dir / "episodes" / job_name
        self.apply_critique_fixes_to_film_json(ep_dir, script, aligned_beats, vis_crit)
        flagged = vis_crit.get("flagged_beats") or []
        crit_txt = f"Critique: {vis_crit.get('critique', '')}\n" + "\n".join(
            f"- {fb.get('beat_id')}: {fb.get('issue')} (verb={fb.get('recommended_verb')}, target={fb.get('recommended_target')}, objects={fb.get('recommended_objects')})"
            for fb in flagged
            if isinstance(fb, dict)
        )
        repaired_sets: dict[str, str] = {}
        beat_map = {b.beat_id: b for b in script.beats}
        timings = [
            {
                "beat_id": ab.beat_id,
                "start_sec": ab.start_sec,
                "end_sec": ab.end_sec,
                "narration": (beat_map[ab.beat_id].narration if ab.beat_id in beat_map else ab.subtitle_text),
            }
            for ab in aligned_beats
        ]
        for p_js in (ep_dir / "sets").glob("*.js"):
            repaired_sets[p_js.stem] = p_js.read_text(encoding="utf-8")

        rebuilt_keys: set[str] = set()
        ab_by_id = {ab.beat_id: ab for ab in aligned_beats}
        film_data: dict[str, Any] = {}
        try:
            film_data = json.loads((ep_dir / "film.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        takes_list = film_data.get("takes") or []
        places_dict = film_data.get("places") or {}
        added_missing_objs = False
        for fb in flagged[:6]:
            if not isinstance(fb, dict):
                continue
            bid_str = str(fb.get("beat_id", ""))
            sb = beat_map.get(bid_str)
            if sb is None:
                continue
            issue_txt = str(fb.get("issue") or "").lower()
            cur_objs = list(sb.story_objects or [])
            # Remove hallucinated/wrong substitute props flagged by Vision AI (e.g., "react to a clock instead of traffic light")
            m_wrong = re.search(r"\b(?:to|show(?:ing)?|has)\s+a?\s*([a-z_]+)\s+instead\s+of\b", issue_txt)
            if m_wrong:
                wrong_tok = m_wrong.group(1).strip().lower()
                cur_objs = [o for o in cur_objs if wrong_tok not in o.lower()]
                if sb.custom_props:
                    sb.custom_props = [cp for cp in sb.custom_props if wrong_tok not in str(getattr(cp, "label", "") or "").lower()]
                added_missing_objs = True
            rec_objs = [str(o).strip() for o in (fb.get("recommended_objects") or []) if str(o).strip()]
            if rec_objs:
                for ro in rec_objs[:3]:
                    if ro not in cur_objs:
                        cur_objs.append(ro)
                        added_missing_objs = True
                sb.story_objects = cur_objs[:5]
        if added_missing_objs:
            try:
                updated_glbs = _preload_glbs_for_story(script, places_dict, places_dict)
                if updated_glbs and film_data:
                    merged_glbs = list(dict.fromkeys(list(film_data.get("preload_glbs") or []) + updated_glbs))[:8]
                    film_data["preload_glbs"] = merged_glbs
                    (ep_dir / "film.json").write_text(json.dumps(film_data, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception:
                pass
            try:
                from creatoros.asset_library import resolve_and_cache_missing_assets
                from creatoros.models import PropPrimitive

                payload_tmp = script.model_dump()
                resolve_and_cache_missing_assets(payload_tmp, self.settings, allow_remote=False)
                for idx, sb in enumerate(script.beats):
                    if idx < len(payload_tmp.get("beats", [])):
                        raw_cps = payload_tmp["beats"][idx].get("custom_props") or []
                        if raw_cps:
                            seen_s = {(c.shape, round(c.x, 2), round(c.y, 2), c.label) for c in (sb.custom_props or [])}
                            merged_cps = list(sb.custom_props or [])
                            for rc in raw_cps:
                                try:
                                    p_obj = PropPrimitive.model_validate(rc)
                                except Exception:
                                    continue
                                sig = (p_obj.shape, round(p_obj.x, 2), round(p_obj.y, 2), p_obj.label)
                                if sig not in seen_s:
                                    merged_cps.append(p_obj)
                                    seen_s.add(sig)
                            sb.custom_props = merged_cps[:10]
            except Exception:
                pass

        for fb in flagged[:6]:
            if not isinstance(fb, dict):
                continue
            bid_str = str(fb.get("beat_id", ""))
            sb = beat_map.get(bid_str)
            if sb is None:
                continue
            pspec = classify_v11_place(sb, script.topic)
            pkey = f"{pspec['kind']}_{pspec['light']}"
            # Prefer exact set key active in film.json during that beat's time window
            ab_row = ab_by_id.get(bid_str)
            if ab_row and takes_list:
                mid_s = ab_row.start_sec + ab_row.duration_sec * 0.5
                for tk in takes_list:
                    sts = tk.get("stations") or []
                    if sts:
                        at0 = sts[0].get("at")
                        t0_tk = 0.0 if at0 == 0 else float((at0 or {}).get("s", 0.0))
                        if t0_tk <= mid_s:
                            pl_nm = str(tk.get("place") or "")
                            set_nm = str((places_dict.get(pl_nm) or {}).get("set") or pl_nm)
                            if set_nm in repaired_sets:
                                pkey = set_nm
            if pkey not in repaired_sets and repaired_sets:
                pkey = next(iter(repaired_sets.keys()))
            if pkey in rebuilt_keys:
                continue
            rebuilt_keys.add(pkey)
            prev = repaired_sets.get(pkey, "")
            crit_imgs: list[Path] = []
            if visuals_dir and visuals_dir.exists():
                for cand_nm in (f"{bid_str}_strip.jpg", f"{bid_str}_keyframe.jpg"):
                    cp = visuals_dir / cand_nm
                    if cp.is_file():
                        crit_imgs.append(cp)
                        break
            cand_js = generate_v11_set_js(
                pkey,
                pspec,
                script,
                list(script.beats),
                settings=self.settings,
                prev_js=prev,
                error_feedback=crit_txt,
                beat_timings=timings,
                critique_image_paths=crit_imgs or None,
            )
            _tmp_chk = ep_dir / "sets" / f".__chk_{pkey}.mjs"
            _tmp_chk.parent.mkdir(parents=True, exist_ok=True)
            _tmp_chk.write_text(cand_js, encoding="utf-8")
            try:
                chk_rc = subprocess.run([_node_bin(), "--check", str(_tmp_chk)], capture_output=True, text=True, check=False).returncode
            finally:
                _tmp_chk.unlink(missing_ok=True)
            if chk_rc == 0:
                repaired_sets[pkey] = cand_js
            else:
                from creatoros.ricks_v11_architect import build_deterministic_set_js

                repaired_sets[pkey] = build_deterministic_set_js(pkey, pspec, script, list(script.beats), beat_timings=timings)
        return repaired_sets

    def render_video(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        narration_wav: Path,
        out_mp4: Path,
        *,
        aspect_ratio: AspectRatio = AspectRatio.SHORTS,
        raw_only: bool = True,
        job_name: str = "auto_v11",
        reuse_prepared: bool = False,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> Path:
        """Render full 1080x1920 30fps RicksClips V1.1 Three.js video into `out_mp4`."""
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        ep_dir = self.kit_dir / "episodes" / job_name
        if not reuse_prepared or not (ep_dir / "out" / "plan" / "camera_baked.json").exists():
            ep_dir = self.prepare_project(script, aligned_beats, job_name=job_name)
            self.run_plan_gates(ep_dir)

        scale = "1"
        node = _node_bin()
        env = self._chromium_env()
        # Use dedicated temp frame folder cleanly inside out/tmp_frames
        tmp_root = ep_dir / "out" / "tmp_frames"

        def _run_render(render_script: Path) -> tuple[int, list[str]]:
            shutil.rmtree(tmp_root, ignore_errors=True)
            tmp_root.mkdir(parents=True, exist_ok=True)
            cmd = [
                node,
                str(render_script),
                str((ep_dir / "film.json").resolve()),
                "--animatic",
                "--scale",
                scale,
                "--no-captions",
                "--step",
                "1",
                "--fast-encode",
                "--tmp",
                str(tmp_root.resolve()),
            ]
            tail_lines_local: list[str] = []
            proc = subprocess.Popen(
                cmd,
                cwd=str(self.three_dir),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if line:
                    tail_lines_local.append(line)
                    if len(tail_lines_local) > 40:
                        tail_lines_local.pop(0)
                m = re.search(r"(?:ANIMATIC_PROGRESS\s+)?(\d+)\s*/\s*(\d+)(?:\s+(\d+\s*ms/frame))?", line)
                if m and progress_cb is not None:
                    done_f = int(m.group(1))
                    tot_f = max(1, int(m.group(2)))
                    rate = f" ({m.group(3)})" if m.group(3) else ""
                    progress_cb(
                        done_f,
                        tot_f,
                        f"Rendering 1080x1920 V1.1 3D animation frame {done_f}/{tot_f}{rate}...",
                    )
            return proc.wait(), tail_lines_local

        chosen_script = self._render_script()
        rc, tail_lines = _run_render(chosen_script)
        if rc != 0 and chosen_script.name == "render_gpu.mjs":
            record_fallback("render", "gpu_unavailable_full_render_on_software", severity=MINOR, detail="\n".join(tail_lines)[-300:])
            rc, tail_lines = _run_render(self._render_script(software=True))
        animatic_mp4 = ep_dir / "out" / "animatic.mp4"
        if rc != 0 or not animatic_mp4.exists():
            raise RuntimeError(
                f"RicksV11 render failed (rc={rc}): " + "\n".join(tail_lines)[-1000:]
            )
        shutil.rmtree(tmp_root, ignore_errors=True)
        shutil.copy2(animatic_mp4, out_mp4)
        return out_mp4
