"""Bridge to the isolated D:\\AIStudio GPU worker (SDXL-Lightning + Depth Anything V2)."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

GPU_PYTHON = Path(r"D:\AIStudio\venv\Scripts\python.exe")
GPU_WORKER = Path(r"D:\AIStudio\gpu_worker.py")


def is_local_gpu_worker_ready() -> bool:
    """Return True if the isolated D:\\AIStudio CUDA venv and worker script exist."""
    return GPU_PYTHON.exists() and GPU_WORKER.exists()


def _run_worker_chunk(tasks: list[dict[str, Any]], skip_existing: bool, timeout_sec: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="creatoros_gpu_") as tmp_str:
        manifest = Path(tmp_str) / "tasks.json"
        manifest.write_text(
            json.dumps({"tasks": tasks, "skip_existing": skip_existing}, indent=2),
            encoding="utf-8",
        )
        res = subprocess.run(
            [str(GPU_PYTHON), str(GPU_WORKER), "--manifest", str(manifest)],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        if res.returncode != 0:
            comb = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
            raise RuntimeError(f"GPU worker failed (rc={res.returncode}): {comb[-900:]}")
        lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip().startswith("{")]
        if not lines:
            raise RuntimeError(f"GPU worker returned no JSON telemetry: {res.stdout[-400:]}")
        return json.loads(lines[-1])


def generate_ai_scenes_and_depths(
    tasks: list[dict[str, Any]],
    *,
    skip_existing: bool = True,
    timeout_sec: int = 900,
    batch_size: int = 2,
) -> dict[str, Any]:
    """Run sequential SDXL-Lightning + Depth Anything V2 in isolated 2-item GPU chunks (6GB VRAM safe)."""
    if not is_local_gpu_worker_ready():
        raise FileNotFoundError(f"Local GPU worker not ready: {GPU_PYTHON} / {GPU_WORKER}")
    if not tasks:
        return {"ok": True, "images_generated": 0, "depths_generated": 0}

    step = max(1, int(batch_size))
    agg = {
        "ok": True,
        "gpu": "",
        "images_generated": 0,
        "depths_generated": 0,
        "image_sec": 0.0,
        "depth_sec": 0.0,
        "peak_vram_image_gb": 0.0,
        "peak_vram_depth_gb": 0.0,
    }
    for i in range(0, len(tasks), step):
        chunk = tasks[i : i + step]
        try:
            rep = _run_worker_chunk(chunk, skip_existing=skip_existing, timeout_sec=timeout_sec)
            reports = [rep]
        except RuntimeError:
            if len(chunk) <= 1:
                import gc
                import time

                gc.collect()
                time.sleep(2.5)
                rep = _run_worker_chunk(chunk, skip_existing=skip_existing, timeout_sec=timeout_sec)
                reports = [rep]
            else:
                # Isolated single-item retry if a 2-image batch hit Windows WDDM heap reset
                import gc
                import time

                reports = []
                for single in chunk:
                    gc.collect()
                    time.sleep(1.0)
                    reports.append(_run_worker_chunk([single], skip_existing=skip_existing, timeout_sec=timeout_sec))
        for rep in reports:
            agg["gpu"] = rep.get("gpu") or agg["gpu"]
            agg["images_generated"] += int(rep.get("images_generated", 0))
            agg["depths_generated"] += int(rep.get("depths_generated", 0))
            agg["image_sec"] = round(agg["image_sec"] + float(rep.get("image_sec", 0.0)), 2)
            agg["depth_sec"] = round(agg["depth_sec"] + float(rep.get("depth_sec", 0.0)), 2)
            agg["peak_vram_image_gb"] = max(agg["peak_vram_image_gb"], float(rep.get("peak_vram_image_gb", 0.0)))
            agg["peak_vram_depth_gb"] = max(agg["peak_vram_depth_gb"], float(rep.get("peak_vram_depth_gb", 0.0)))
    return agg
