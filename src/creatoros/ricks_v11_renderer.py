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
            film_dict, set_modules, words_list = build_v11_film_package(
                script,
                aligned_beats,
                settings=None if set_overrides else self.settings,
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
            if chk.returncode != 0:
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

    def run_frame_checks(self, ep_dir: Path) -> dict[str, Any]:
        """Run V1.1 `tools/frame_checks/check.mjs` to catch `body_in_mesh`, `face_covered`, `head_cut`, `body_side`."""
        chk_script = self.kit_dir / "tools" / "frame_checks" / "check.mjs"
        film_json = ep_dir / "film.json"
        if not chk_script.exists() or not film_json.exists():
            return {"summary": {"fail": 0, "warn": 0, "pass": 0}, "rows": [], "available": False}
        node = _node_bin()
        res = subprocess.run(
            [
                node,
                str(chk_script.resolve()),
                str(film_json.resolve()),
                "--no-crops",
                "--scale",
                "0.25",
            ],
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
                # Shift actor acts near the collision toward the open foreground corridor
                for act in (film_dict.get("acts") or []):
                    if act.get("who") != who or not act.get("visible", True) or not isinstance(act.get("pos"), list):
                        continue
                    if abs(_at_sec(act.get("at")) - fail_s) <= 2.2:
                        old_y = float(act["pos"][1])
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
                for tk in (film_dict.get("takes") or []):
                    for st in (tk.get("stations") or []):
                        if abs(_at_sec(st.get("at")) - fail_s) <= 2.2 and isinstance(st.get("pos"), list):
                            st["pos"][1] = round(float(st["pos"][1]) - 0.48, 3)
                            st["lens"] = max(21, int(round(float(st.get("lens") or 24))) - 3)
                            heals += 1
        if heals:
            film_path.write_text(json.dumps(film_dict, ensure_ascii=False, indent=1), encoding="utf-8")
            self.run_plan_gates(ep_dir)
        return heals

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
        n_beats = len(aligned_beats)
        for idx, ab in enumerate(aligned_beats):
            mid_f = min(max_frame, max(0, int(round((ab.start_sec + ab.duration_sec * 0.5) * 30))))
            frame_map.append((mid_f, f"{ab.beat_id}_keyframe.jpg", True))
            frame_nums.append(mid_f)
            if idx == 0 or idx == 1 or idx == n_beats - 1:
                early_f = min(max_frame, max(0, int(round((ab.start_sec + min(0.28, ab.duration_sec * 0.14)) * 30))))
                end_f = min(max_frame, max(early_f + 4, int(round((ab.start_sec + ab.duration_sec * 0.85) * 30))))
                frame_map.append((early_f, f"{ab.beat_id}_kf_early.jpg", False))
                frame_map.append((end_f, f"{ab.beat_id}_kf_end.jpg", False))
                frame_nums.extend([early_f, end_f])

        uniq_frames = sorted(set(frame_nums))
        stills_tmp = ep_dir / "out" / "stills_qa"
        stills_tmp.mkdir(parents=True, exist_ok=True)
        node = _node_bin()
        res = subprocess.run(
            [
                node,
                str((self.three_dir / "render.mjs").resolve()),
                str((ep_dir / "film.json").resolve()),
                "--frames",
                ",".join(str(x) for x in uniq_frames),
                "--scale",
                "0.5",
                "--no-captions",
                "--stills-dir",
                str(stills_tmp.resolve()),
            ],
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
        return {
            "gates": gate_info,
            "rendered_keyframes": rendered,
            "render_stderr": (res.stderr or "")[-600:],
        }

    def repair_sets_from_critique(
        self,
        script: VideoScript,
        aligned_beats: list[AlignedBeat],
        vis_crit: dict[str, Any],
        *,
        job_name: str = "auto_v11",
    ) -> dict[str, str]:
        """Re-author flagged V1.1 `sets/*.js` with Gemini Vision critique before full MP4 encode."""
        from creatoros.ricks_v11_architect import generate_v11_set_js

        ep_dir = self.kit_dir / "episodes" / job_name
        flagged = vis_crit.get("flagged_beats") or []
        crit_txt = f"Critique: {vis_crit.get('critique', '')}\n" + "\n".join(
            f"- {fb.get('beat_id')}: {fb.get('issue')} (objects={fb.get('recommended_objects')})"
            for fb in flagged
            if isinstance(fb, dict)
        )
        repaired_sets: dict[str, str] = {}
        beat_map = {b.beat_id: b for b in script.beats}
        timings = [
            {"beat_id": ab.beat_id, "start_sec": ab.start_sec, "end_sec": ab.end_sec}
            for ab in aligned_beats
        ]
        for p_js in (ep_dir / "sets").glob("*.js"):
            repaired_sets[p_js.stem] = p_js.read_text(encoding="utf-8")

        for fb in flagged[:2]:
            if not isinstance(fb, dict):
                continue
            sb = beat_map.get(str(fb.get("beat_id", "")))
            if sb is None:
                continue
            pspec = classify_v11_place(sb, script.topic)
            pkey = f"{pspec['kind']}_{pspec['light']}"
            if pkey not in repaired_sets and repaired_sets:
                pkey = next(iter(repaired_sets.keys()))
            prev = repaired_sets.get(pkey, "")
            repaired_sets[pkey] = generate_v11_set_js(
                pkey,
                pspec,
                script,
                list(script.beats),
                settings=self.settings,
                prev_js=prev,
                error_feedback=crit_txt,
                beat_timings=timings,
            )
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
        shutil.rmtree(tmp_root, ignore_errors=True)
        tmp_root.mkdir(parents=True, exist_ok=True)
        cmd = [
            node,
            str((self.three_dir / "render.mjs").resolve()),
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
        tail_lines: list[str] = []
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
                tail_lines.append(line)
                if len(tail_lines) > 40:
                    tail_lines.pop(0)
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
        rc = proc.wait()
        animatic_mp4 = ep_dir / "out" / "animatic.mp4"
        if rc != 0 or not animatic_mp4.exists():
            raise RuntimeError(
                f"RicksV11 render failed (rc={rc}): " + "\n".join(tail_lines)[-1000:]
            )
        shutil.rmtree(tmp_root, ignore_errors=True)
        shutil.copy2(animatic_mp4, out_mp4)
        return out_mp4
