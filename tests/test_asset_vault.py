"""Tests for Phase 1 Asset Vault validation and poisoned-GLB quarantine."""
from __future__ import annotations

import json
import struct
from pathlib import Path

from creatoros import blender_bridge
from creatoros.asset_vault import build_and_sync_vault, inspect_glb_header, validate_manifest_entry


def _write_minimal_glb(path: Path, node_name: str, bbox_max: tuple[float, float, float] = (1.0, 2.0, 1.0)) -> None:
    gltf = {
        "asset": {"version": "2.0"},
        "nodes": [{"name": node_name, "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "accessors": [{"type": "VEC3", "min": [0.0, 0.0, 0.0], "max": list(bbox_max)}],
    }
    js = json.dumps(gltf).encode("utf-8")
    while len(js) % 4:
        js += b" "
    total_len = 12 + 8 + len(js)
    hdr = struct.pack("<III", 0x46546C67, 2, total_len)
    chunk = struct.pack("<II", len(js), 0x4E4F534A) + js
    path.write_bytes(hdr + chunk)


def test_asset_vault_quarantines_poisoned_glbs_and_keeps_valid(tmp_path: Path) -> None:
    models_dir = tmp_path / "assets" / "models"
    models_dir.mkdir(parents=True)
    _write_minimal_glb(models_dir / "dark_abyss.glb", "food_avocado_01")
    _write_minimal_glb(models_dir / "street_traffic_light.glb", "street_traffic_light", (0.55, 3.3, 0.6))
    (models_dir / "manifest.json").write_text(
        json.dumps(
            {
                "models": {
                    "dark_abyss": {"file": "dark_abyss.glb", "aliases": ["dark abyss", "food avocado 01"]},
                    "street_traffic_light": {"file": "street_traffic_light.glb", "aliases": ["traffic signal"]},
                }
            }
        ),
        encoding="utf-8",
    )

    vault_doc = build_and_sync_vault(repo_root=tmp_path, vault_dir=tmp_path / "vault")
    assert vault_doc["summary"]["glb_validated"] == 1
    assert vault_doc["summary"]["glb_quarantined"] == 1
    by_slug = {a["slug"]: a for a in vault_doc["assets"]}
    assert by_slug["dark_abyss"]["validated"] is False
    assert "avocado" in by_slug["dark_abyss"]["validation_note"]
    assert by_slug["street_traffic_light"]["validated"] is True
    assert by_slug["street_traffic_light"]["dims_m"] == [0.55, 3.3, 0.6]

    # blender_bridge skips quarantined dark_abyss.glb but resolves verified traffic light
    assert blender_bridge.find_matching_local_3d_asset("dark abyss ocean", models_dir=models_dir) is None
    matched = blender_bridge.find_matching_local_3d_asset("traffic signal", models_dir=models_dir)
    assert matched is not None and matched.name == "street_traffic_light.glb"
    hdr = inspect_glb_header(matched)
    assert hdr["ok"] is True
    ok, _ = validate_manifest_entry("street_traffic_light", {}, hdr)
    assert ok is True
