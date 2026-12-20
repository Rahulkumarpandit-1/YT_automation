"""Build curated CC0 stylized multi-part .glb models and assets/models/manifest.json.

Zero external dependencies: pure-Python glTF 2.0 binary (.glb) encoder.
Run: uv run python scripts/build_cc0_models.py
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "assets" / "models"


def _hex_rgba(hx: str, alpha: float = 1.0) -> list[float]:
    h = hx.lstrip("#")
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    # Convert sRGB to linear for glTF 2.0 baseColorFactor
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return [round(lin(r), 4), round(lin(g), 4), round(lin(b), 4), alpha]


def _make_box(sx: float, sy: float, sz: float) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[int]]:
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    faces = [
        ((0, 0, 1), [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]),
        ((0, 0, -1), [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz)]),
        ((1, 0, 0), [(hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz)]),
        ((-1, 0, 0), [(-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz)]),
        ((0, 1, 0), [(-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz)]),
        ((0, -1, 0), [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)]),
    ]
    verts, norms, idx = [], [], []
    for n, quad in faces:
        base = len(verts)
        for v in quad:
            verts.append(v)
            norms.append(n)
        idx.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return verts, norms, idx


def _make_cylinder(r_top: float, r_bot: float, h: float, segs: int = 12) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[int]]:
    hy = h * 0.5
    verts: list[tuple[float, float, float]] = []
    norms: list[tuple[float, float, float]] = []
    idx: list[int] = []
    # Side ring
    for i in range(segs + 1):
        th = (i / segs) * math.tau
        ct, st = math.cos(th), math.sin(th)
        verts.append((r_bot * ct, -hy, r_bot * st))
        norms.append((ct, 0.0, st))
        verts.append((r_top * ct, hy, r_top * st))
        norms.append((ct, 0.0, st))
    for i in range(segs):
        a = i * 2
        b = a + 1
        c = a + 2
        d = a + 3
        idx.extend([a, c, b, b, c, d])
    # Top cap
    if r_top > 1e-4:
        tc = len(verts)
        verts.append((0.0, hy, 0.0))
        norms.append((0.0, 1.0, 0.0))
        for i in range(segs + 1):
            th = (i / segs) * math.tau
            verts.append((r_top * math.cos(th), hy, r_top * math.sin(th)))
            norms.append((0.0, 1.0, 0.0))
        for i in range(segs):
            idx.extend([tc, tc + 1 + i + 1, tc + 1 + i])
    # Bottom cap
    if r_bot > 1e-4:
        bc = len(verts)
        verts.append((0.0, -hy, 0.0))
        norms.append((0.0, -1.0, 0.0))
        for i in range(segs + 1):
            th = (i / segs) * math.tau
            verts.append((r_bot * math.cos(th), -hy, r_bot * math.sin(th)))
            norms.append((0.0, -1.0, 0.0))
        for i in range(segs):
            idx.extend([bc, bc + 1 + i, bc + 1 + i + 1])
    return verts, norms, idx


def _make_sphere(r: float, rings: int = 8, segs: int = 12) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[int]]:
    verts: list[tuple[float, float, float]] = []
    norms: list[tuple[float, float, float]] = []
    idx: list[int] = []
    for ri in range(rings + 1):
        phi = (ri / rings) * math.pi
        sp, cp = math.sin(phi), math.cos(phi)
        for si in range(segs + 1):
            th = (si / segs) * math.tau
            nx, ny, nz = sp * math.cos(th), cp, sp * math.sin(th)
            verts.append((r * nx, r * ny, r * nz))
            norms.append((nx, ny, nz))
    stride = segs + 1
    for ri in range(rings):
        for si in range(segs):
            a = ri * stride + si
            b = a + stride
            idx.extend([a, b, a + 1, a + 1, b, b + 1])
    return verts, norms, idx


def _xform(
    verts: list[tuple[float, float, float]],
    norms: list[tuple[float, float, float]],
    pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    rx, ry, rz = rot
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    def _rot_pt(x: float, y: float, z: float) -> tuple[float, float, float]:
        # X -> Y -> Z Euler
        y1, z1 = y * cx - z * sx, y * sx + z * cx
        x2, z2 = x * cy + z1 * sy, -x * sy + z1 * cy
        x3, y3 = x2 * cz - y1 * sz, x2 * sz + y1 * cz
        return x3, y3, z2

    ox, oy, oz = pos
    scx, scy, scz = scale
    out_v = []
    for vx, vy, vz in verts:
        rxv, ryv, rzv = _rot_pt(vx * scx, vy * scy, vz * scz)
        out_v.append((rxv + ox, ryv + oy, rzv + oz))
    out_n = []
    for nx, ny, nz in norms:
        rnx, rny, rnz = _rot_pt(nx, ny, nz)
        ln = math.sqrt(rnx * rnx + rny * rny + rnz * rnz) or 1.0
        out_n.append((rnx / ln, rny / ln, rnz / ln))
    return out_v, out_n


def _encode_glb(parts: list[dict[str, Any]], out_path: Path) -> None:
    """Encode multi-part mesh list into a valid glTF 2.0 .glb file."""
    bin_buf = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    mat_map: dict[tuple[str, float, float], int] = {}
    primitives: list[dict[str, Any]] = []

    def _pad4(b: bytearray) -> None:
        while len(b) % 4 != 0:
            b.append(0)

    for p in parts:
        kind = p["kind"]
        if kind == "box":
            v, n, idx = _make_box(*p["size"])
        elif kind == "cyl":
            v, n, idx = _make_cylinder(p["rt"], p["rb"], p["h"], p.get("segs", 12))
        elif kind == "sphere":
            v, n, idx = _make_sphere(p["r"], p.get("rings", 8), p.get("segs", 12))
        else:
            raise ValueError(kind)

        v, n = _xform(
            v,
            n,
            pos=p.get("pos", (0.0, 0.0, 0.0)),
            rot=p.get("rot", (0.0, 0.0, 0.0)),
            scale=p.get("scale", (1.0, 1.0, 1.0)),
        )
        mkey = (p["color"], float(p.get("metal", 0.1)), float(p.get("rough", 0.75)))
        if mkey not in mat_map:
            mat_map[mkey] = len(materials)
            mat_def: dict[str, Any] = {
                "pbrMetallicRoughness": {
                    "baseColorFactor": _hex_rgba(mkey[0]),
                    "metallicFactor": mkey[1],
                    "roughnessFactor": mkey[2],
                }
            }
            if p.get("emissive"):
                mat_def["emissiveFactor"] = _hex_rgba(p["emissive"])[:3]
            materials.append(mat_def)
        mat_idx = mat_map[mkey]

        # Positions
        pos_off = len(bin_buf)
        vmin = [min(pt[i] for pt in v) for i in range(3)]
        vmax = [max(pt[i] for pt in v) for i in range(3)]
        for pt in v:
            bin_buf.extend(struct.pack("<3f", *pt))
        pos_len = len(bin_buf) - pos_off
        _pad4(bin_buf)
        bv_pos = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": pos_off, "byteLength": pos_len, "target": 34962})
        acc_pos = len(accessors)
        accessors.append({
            "bufferView": bv_pos,
            "componentType": 5126,
            "count": len(v),
            "type": "VEC3",
            "min": [round(x, 5) for x in vmin],
            "max": [round(x, 5) for x in vmax],
        })

        # Normals
        norm_off = len(bin_buf)
        for nm in n:
            bin_buf.extend(struct.pack("<3f", *nm))
        norm_len = len(bin_buf) - norm_off
        _pad4(bin_buf)
        bv_norm = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": norm_off, "byteLength": norm_len, "target": 34962})
        acc_norm = len(accessors)
        accessors.append({"bufferView": bv_norm, "componentType": 5126, "count": len(n), "type": "VEC3"})

        # Indices (uint16)
        idx_off = len(bin_buf)
        for ii in idx:
            bin_buf.extend(struct.pack("<H", ii))
        idx_len = len(bin_buf) - idx_off
        _pad4(bin_buf)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": idx_off, "byteLength": idx_len, "target": 34963})
        acc_idx = len(accessors)
        accessors.append({"bufferView": bv_idx, "componentType": 5123, "count": len(idx), "type": "SCALAR"})

        primitives.append({
            "attributes": {"POSITION": acc_pos, "NORMAL": acc_norm},
            "indices": acc_idx,
            "material": mat_idx,
        })

    gltf = {
        "asset": {"version": "2.0", "generator": "CreatorOS CC0 Builder"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": out_path.stem}],
        "meshes": [{"primitives": primitives, "name": out_path.stem}],
        "materials": materials,
        "bufferViews": buffer_views,
        "accessors": accessors,
        "buffers": [{"byteLength": len(bin_buf)}],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    header = struct.pack("<3I", 0x46546C67, 2, total_len)
    c0 = struct.pack("<2I", len(json_bytes), 0x4E4F534A) + json_bytes
    c1 = struct.pack("<2I", len(bin_buf), 0x004E4942) + bytes(bin_buf)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + c0 + c1)


def _box(size: tuple[float, float, float], pos: tuple[float, float, float], color: str, rot: tuple[float, float, float] = (0, 0, 0), metal: float = 0.1, emissive: str | None = None) -> dict[str, Any]:
    return {"kind": "box", "size": size, "pos": pos, "rot": rot, "color": color, "metal": metal, "emissive": emissive}


def _cyl(rt: float, rb: float, h: float, pos: tuple[float, float, float], color: str, rot: tuple[float, float, float] = (0, 0, 0), metal: float = 0.1, segs: int = 12, emissive: str | None = None) -> dict[str, Any]:
    return {"kind": "cyl", "rt": rt, "rb": rb, "h": h, "pos": pos, "rot": rot, "color": color, "metal": metal, "segs": segs, "emissive": emissive}


def _sph(r: float, pos: tuple[float, float, float], color: str, scale: tuple[float, float, float] = (1, 1, 1), metal: float = 0.05, emissive: str | None = None) -> dict[str, Any]:
    return {"kind": "sphere", "r": r, "pos": pos, "scale": scale, "color": color, "metal": metal, "emissive": emissive}


def build_all() -> dict[str, Any]:
    models: dict[str, dict[str, Any]] = {
        "chair": {
            "aliases": ["armchair", "stool", "seat"],
            "tags": ["furniture", "indoor", "sit"],
            "sockets": {"seat": [0.0, 0.56, 0.04, 0.0]},
            "parts": [
                _box((0.68, 0.10, 0.66), (0, 0.54, 0), "#b45309"),
                _box((0.68, 0.68, 0.10), (0, 0.92, -0.28), "#92400e"),
                _cyl(0.045, 0.04, 0.50, (-0.28, 0.25, 0.26), "#451a03"),
                _cyl(0.045, 0.04, 0.50, (0.28, 0.25, 0.26), "#451a03"),
                _cyl(0.045, 0.04, 0.50, (-0.28, 0.25, -0.26), "#451a03"),
                _cyl(0.045, 0.04, 0.50, (0.28, 0.25, -0.26), "#451a03"),
            ],
        },
        "sofa": {
            "aliases": ["couch", "loveseat"],
            "tags": ["furniture", "indoor", "sit"],
            "sockets": {"seat": [0.0, 0.50, 0.08, 0.0]},
            "parts": [
                _box((1.70, 0.34, 0.82), (0, 0.28, 0), "#1d4ed8"),
                _box((1.50, 0.16, 0.72), (0, 0.48, 0.06), "#3b82f6"),
                _box((1.70, 0.64, 0.20), (0, 0.72, -0.32), "#1e40af"),
                _box((0.20, 0.52, 0.82), (-0.78, 0.52, 0), "#1e3a8a"),
                _box((0.20, 0.52, 0.82), (0.78, 0.52, 0), "#1e3a8a"),
            ],
        },
        "desk": {
            "aliases": ["office_desk", "workstation", "computer_desk"],
            "tags": ["furniture", "office", "indoor", "sit"],
            "sockets": {"seat": [0.0, 0.52, -0.78, 0.0], "table_top": [0.0, 0.88, 0.0, 0.0]},
            "parts": [
                _box((1.55, 0.09, 0.82), (0, 0.84, 0), "#92400e"),
                _box((0.08, 0.82, 0.72), (-0.70, 0.41, 0), "#334155", metal=0.5),
                _box((0.08, 0.82, 0.72), (0.70, 0.41, 0), "#334155", metal=0.5),
                _box((0.58, 0.36, 0.05), (0, 1.16, -0.22), "#0f172a", metal=0.4),
                _box((0.52, 0.30, 0.02), (0, 1.16, -0.19), "#38bdf8", emissive="#0284c7"),
                _box((0.08, 0.14, 0.08), (0, 0.94, -0.22), "#475569", metal=0.5),
            ],
        },
        "table": {
            "aliases": ["dining_table", "coffee_table"],
            "tags": ["furniture", "indoor"],
            "sockets": {"table_top": [0.0, 0.86, 0.0, 0.0]},
            "parts": [
                _box((1.45, 0.10, 0.90), (0, 0.82, 0), "#b45309"),
                _cyl(0.05, 0.04, 0.80, (-0.60, 0.40, -0.35), "#78350f"),
                _cyl(0.05, 0.04, 0.80, (0.60, 0.40, -0.35), "#78350f"),
                _cyl(0.05, 0.04, 0.80, (-0.60, 0.40, 0.35), "#78350f"),
                _cyl(0.05, 0.04, 0.80, (0.60, 0.40, 0.35), "#78350f"),
            ],
        },
        "bed": {
            "aliases": ["mattress", "bunk"],
            "tags": ["furniture", "bedroom", "sit"],
            "sockets": {"seat": [0.0, 0.52, 0.15, 0.0]},
            "parts": [
                _box((1.35, 0.24, 2.00), (0, 0.24, 0), "#78350f"),
                _box((1.25, 0.22, 1.88), (0, 0.46, 0.02), "#f8fafc"),
                _box((1.25, 0.24, 1.25), (0, 0.48, 0.32), "#2563eb"),
                _box((0.92, 0.14, 0.38), (0, 0.62, -0.68), "#e2e8f0"),
                _box((1.35, 0.86, 0.12), (0, 0.58, -0.95), "#451a03"),
            ],
        },
        "door": {
            "aliases": ["doorway", "entrance", "portal_door"],
            "tags": ["building", "indoor", "open_door"],
            "sockets": {"door_handle": [0.38, 0.95, 0.14, 0.0]},
            "parts": [
                _box((1.12, 2.15, 0.16), (0, 1.075, 0), "#451a03"),
                _box((0.94, 2.02, 0.10), (0, 1.02, 0.02), "#b45309"),
                _sph(0.07, (0.36, 0.96, 0.12), "#facc15", metal=0.8),
            ],
        },
        "bench": {
            "aliases": ["park_bench"],
            "tags": ["outdoor", "furniture", "sit"],
            "sockets": {"seat": [0.0, 0.50, 0.05, 0.0]},
            "parts": [
                _box((1.65, 0.08, 0.55), (0, 0.48, 0.02), "#b45309"),
                _box((1.65, 0.42, 0.08), (0, 0.78, -0.24), "#92400e"),
                _box((0.10, 0.46, 0.50), (-0.70, 0.23, 0), "#1e293b", metal=0.6),
                _box((0.10, 0.46, 0.50), (0.70, 0.23, 0), "#1e293b", metal=0.6),
            ],
        },
        "vault_safe": {
            "aliases": ["safe", "bank_vault"],
            "tags": ["finance", "crime", "open_door"],
            "sockets": {"door_handle": [0.25, 0.85, 0.62, 0.0]},
            "parts": [
                _box((1.15, 1.35, 1.05), (0, 0.68, 0), "#334155", metal=0.75),
                _box((0.96, 1.15, 0.10), (0, 0.68, 0.52), "#475569", metal=0.8),
                _cyl(0.18, 0.18, 0.10, (0.14, 0.72, 0.58), "#facc15", rot=(math.pi / 2, 0, 0), metal=0.85),
            ],
        },
        "car_sedan": {
            "aliases": ["car", "auto", "taxi", "vehicle", "sedan"],
            "tags": ["vehicle", "transport", "drive"],
            "sockets": {"driver_seat": [-0.25, 0.55, 0.05, 1.57]},
            "parts": [
                _box((2.35, 0.54, 1.18), (0, 0.52, 0), "#dc2626", metal=0.35),
                _box((1.22, 0.48, 1.04), (-0.12, 1.00, 0), "#ef4444", metal=0.3),
                _box((1.28, 0.34, 0.98), (-0.12, 1.00, 0), "#bae6fd", metal=0.1),
                _cyl(0.28, 0.28, 0.18, (-0.72, 0.28, 0.60), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.28, 0.28, 0.18, (0.72, 0.28, 0.60), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.28, 0.28, 0.18, (-0.72, 0.28, -0.60), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.28, 0.28, 0.18, (0.72, 0.28, -0.60), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _box((0.08, 0.14, 0.24), (1.18, 0.54, 0.38), "#fef08a", emissive="#facc15"),
                _box((0.08, 0.14, 0.24), (1.18, 0.54, -0.38), "#fef08a", emissive="#facc15"),
            ],
        },
        "truck": {
            "aliases": ["army_truck", "lorry", "delivery_truck", "van"],
            "tags": ["vehicle", "transport", "military", "drive"],
            "sockets": {"driver_seat": [0.70, 0.72, 0.0, 1.57]},
            "parts": [
                _box((0.88, 0.85, 1.24), (0.78, 0.74, 0), "#16a34a", metal=0.25),
                _box((1.65, 1.08, 1.32), (-0.52, 0.88, 0), "#15803d"),
                _box((0.12, 0.42, 1.04), (1.18, 0.90, 0), "#bae6fd"),
                _cyl(0.32, 0.32, 0.20, (-0.90, 0.32, 0.64), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.20, (0.78, 0.32, 0.64), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.20, (-0.90, 0.32, -0.64), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.20, (0.78, 0.32, -0.64), "#0f172a", rot=(math.pi / 2, 0, 0)),
            ],
        },
        "helicopter": {
            "aliases": ["chopper", "heli"],
            "tags": ["vehicle", "aircraft", "military", "sky"],
            "sockets": {"driver_seat": [0.25, 0.62, 0.0, 1.57]},
            "parts": [
                _sph(0.65, (0.15, 0.78, 0), "#334155", scale=(1.55, 0.92, 0.86), metal=0.35),
                _sph(0.42, (0.68, 0.82, 0), "#7dd3fc", scale=(1.1, 0.82, 0.75)),
                _box((1.55, 0.16, 0.16), (-1.15, 0.86, 0), "#475569", metal=0.4),
                _box((0.08, 0.42, 0.12), (-1.85, 1.04, 0), "#64748b"),
                _box((2.50, 0.04, 0.14), (0.10, 1.48, 0), "#0f172a", metal=0.6),
                _box((0.14, 0.04, 2.50), (0.10, 1.48, 0), "#0f172a", metal=0.6),
                _cyl(0.08, 0.08, 0.22, (0.10, 1.36, 0), "#94a3b8", metal=0.7),
                _box((1.40, 0.06, 0.08), (0.10, 0.06, 0.46), "#1e293b", metal=0.6),
                _box((1.40, 0.06, 0.08), (0.10, 0.06, -0.46), "#1e293b", metal=0.6),
            ],
        },
        "airplane": {
            "aliases": ["plane", "jet", "flight", "aircraft"],
            "tags": ["vehicle", "aircraft", "sky"],
            "sockets": {"driver_seat": [0.35, 0.58, 0.0, 1.57]},
            "parts": [
                _cyl(0.32, 0.32, 2.25, (0, 0.68, 0), "#f8fafc", rot=(0, 0, math.pi / 2), metal=0.3),
                _sph(0.32, (1.12, 0.68, 0), "#ef4444", scale=(1.2, 1.0, 1.0)),
                _box((0.55, 0.06, 2.35), (0.05, 0.66, 0), "#cbd5e1", metal=0.35),
                _box((0.35, 0.58, 0.08), (-0.98, 1.02, 0), "#2563eb"),
            ],
        },
        "rocket": {
            "aliases": ["spaceship", "missile", "spacecraft"],
            "tags": ["space", "sci-fi", "sky"],
            "sockets": {},
            "parts": [
                _cyl(0.30, 0.36, 1.45, (0, 0.92, 0), "#f8fafc", metal=0.3),
                _cyl(0.01, 0.30, 0.58, (0, 1.92, 0), "#ef4444"),
                _cyl(0.24, 0.34, 0.24, (0, 0.12, 0), "#334155", metal=0.7),
                _box((0.28, 0.42, 0.06), (-0.36, 0.34, 0), "#dc2626"),
                _box((0.28, 0.42, 0.06), (0.36, 0.34, 0), "#dc2626"),
            ],
        },
        "boat": {
            "aliases": ["ship", "yacht", "canoe"],
            "tags": ["vehicle", "ocean", "water", "sit"],
            "sockets": {"seat": [0.0, 0.42, 0.0, 0.0]},
            "parts": [
                _box((1.95, 0.44, 0.92), (0, 0.26, 0), "#b45309"),
                _box((0.80, 0.42, 0.72), (-0.25, 0.68, 0), "#f8fafc"),
                _cyl(0.04, 0.04, 1.15, (0.35, 0.98, 0), "#78350f"),
            ],
        },
        "tree_broadleaf": {
            "aliases": ["tree", "oak", "pine", "forest_tree"],
            "tags": ["nature", "outdoor"],
            "sockets": {},
            "parts": [
                _cyl(0.14, 0.22, 1.15, (0, 0.58, 0), "#78350f"),
                _sph(0.62, (0, 1.48, 0), "#16a34a"),
                _sph(0.46, (-0.36, 1.32, 0.22), "#22c55e"),
                _sph(0.44, (0.34, 1.34, -0.18), "#15803d"),
            ],
        },
        "lamp_post": {
            "aliases": ["streetlight", "street_lamp"],
            "tags": ["street", "outdoor", "night"],
            "sockets": {},
            "parts": [
                _cyl(0.14, 0.22, 0.28, (0, 0.14, 0), "#1e293b", metal=0.7),
                _cyl(0.05, 0.07, 2.20, (0, 1.32, 0), "#334155", metal=0.7),
                _box((0.55, 0.07, 0.07), (0.24, 2.40, 0), "#334155", metal=0.7),
                _sph(0.16, (0.48, 2.28, 0), "#fef08a", emissive="#facc15"),
            ],
        },
        "fountain": {
            "aliases": ["water_fountain", "plaza_fountain"],
            "tags": ["outdoor", "plaza", "water"],
            "sockets": {},
            "parts": [
                _cyl(0.95, 0.85, 0.36, (0, 0.18, 0), "#94a3b8"),
                _cyl(0.82, 0.82, 0.10, (0, 0.34, 0), "#38bdf8", emissive="#0284c7"),
                _cyl(0.22, 0.28, 0.65, (0, 0.62, 0), "#cbd5e1"),
                _sph(0.32, (0, 1.05, 0), "#7dd3fc"),
            ],
        },
        "frog": {
            "aliases": ["toad"],
            "tags": ["animal", "creature", "nature"],
            "sockets": {},
            "parts": [
                _sph(0.36, (0, 0.28, 0), "#22c55e", scale=(1.15, 0.78, 1.15)),
                _sph(0.12, (-0.18, 0.56, 0.24), "#f8fafc"),
                _sph(0.12, (0.18, 0.56, 0.24), "#f8fafc"),
                _sph(0.06, (-0.18, 0.58, 0.32), "#0f172a"),
                _sph(0.06, (0.18, 0.58, 0.32), "#0f172a"),
                _sph(0.16, (-0.34, 0.18, -0.18), "#16a34a", scale=(0.8, 0.7, 1.2)),
                _sph(0.16, (0.34, 0.18, -0.18), "#16a34a", scale=(0.8, 0.7, 1.2)),
            ],
        },
        "bird": {
            "aliases": ["emu", "ostrich", "eagle", "crow", "pigeon"],
            "tags": ["animal", "creature", "nature"],
            "sockets": {},
            "parts": [
                _sph(0.30, (0, 0.55, 0), "#64748b", scale=(0.9, 0.9, 1.3)),
                _sph(0.16, (0, 0.96, 0.24), "#475569"),
                _cyl(0.01, 0.06, 0.18, (0, 0.94, 0.42), "#f97316", rot=(math.pi / 2, 0, 0)),
                _cyl(0.03, 0.03, 0.44, (-0.12, 0.22, 0), "#f59e0b"),
                _cyl(0.03, 0.03, 0.44, (0.12, 0.22, 0), "#f59e0b"),
            ],
        },
        "cat": {
            "aliases": ["kitty", "dog", "pet"],
            "tags": ["animal", "pet", "indoor"],
            "sockets": {},
            "parts": [
                _sph(0.28, (0, 0.34, 0), "#f97316", scale=(0.85, 0.85, 1.3)),
                _sph(0.20, (0, 0.62, 0.28), "#fb923c"),
                _cyl(0.01, 0.08, 0.16, (-0.11, 0.82, 0.28), "#ea580c"),
                _cyl(0.01, 0.08, 0.16, (0.11, 0.82, 0.28), "#ea580c"),
                _cyl(0.04, 0.04, 0.42, (0, 0.48, -0.38), "#ea580c", rot=(-0.6, 0, 0)),
            ],
        },
        "robot_drone": {
            "aliases": ["drone", "robot", "ai_bot"],
            "tags": ["tech", "sci-fi", "sky"],
            "sockets": {},
            "parts": [
                _sph(0.36, (0, 0.85, 0), "#e2e8f0", metal=0.5),
                _box((0.46, 0.16, 0.14), (0, 0.88, 0.30), "#0f172a"),
                _sph(0.09, (0, 0.88, 0.36), "#38bdf8", emissive="#0ea5e9"),
                _cyl(0.28, 0.28, 0.04, (-0.48, 1.05, 0), "#334155", metal=0.6),
                _cyl(0.28, 0.28, 0.04, (0.48, 1.05, 0), "#334155", metal=0.6),
            ],
        },
        "microphone": {
            "aliases": ["mic", "podcast_mic"],
            "tags": ["media", "studio"],
            "sockets": {"hand_grip": [0.0, 0.85, 0.10, 0.0]},
            "parts": [
                _cyl(0.24, 0.28, 0.08, (0, 0.04, 0), "#1e293b", metal=0.7),
                _cyl(0.03, 0.03, 1.15, (0, 0.62, 0), "#475569", metal=0.8),
                _sph(0.11, (0, 1.24, 0.04), "#94a3b8", scale=(0.85, 1.35, 0.85), metal=0.85),
            ],
        },
        "camera_rig": {
            "aliases": ["film_camera", "cinema_camera"],
            "tags": ["media", "studio"],
            "sockets": {"hand_grip": [0.0, 0.95, -0.35, 0.0]},
            "parts": [
                _box((0.36, 0.28, 0.48), (0, 1.05, 0), "#0f172a", metal=0.5),
                _cyl(0.14, 0.11, 0.32, (0, 1.04, 0.36), "#334155", rot=(math.pi / 2, 0, 0), metal=0.7),
                _cyl(0.04, 0.03, 0.92, (-0.22, 0.45, -0.18), "#475569", rot=(0.2, 0, -0.2), metal=0.6),
                _cyl(0.04, 0.03, 0.92, (0.22, 0.45, -0.18), "#475569", rot=(0.2, 0, 0.2), metal=0.6),
                _cyl(0.04, 0.03, 0.92, (0, 0.45, 0.24), "#475569", rot=(-0.22, 0, 0), metal=0.6),
            ],
        },
        "chest": {
            "aliases": ["treasure_chest", "loot_box"],
            "tags": ["history", "adventure", "money"],
            "sockets": {},
            "parts": [
                _box((0.95, 0.46, 0.62), (0, 0.23, 0), "#78350f"),
                _cyl(0.31, 0.31, 0.95, (0, 0.48, 0), "#92400e", rot=(0, 0, math.pi / 2)),
                _box((0.14, 0.16, 0.08), (0, 0.42, 0.33), "#facc15", metal=0.85),
            ],
        },
        "crown": {
            "aliases": ["crown_gold", "royal_crown"],
            "tags": ["history", "royalty"],
            "sockets": {},
            "parts": [
                _cyl(0.32, 0.28, 0.22, (0, 0.11, 0), "#facc15", metal=0.85),
                _cyl(0.01, 0.09, 0.24, (0, 0.32, 0.28), "#fde047", metal=0.85),
                _cyl(0.01, 0.09, 0.24, (0.26, 0.32, 0.08), "#fde047", metal=0.85),
                _cyl(0.01, 0.09, 0.24, (-0.26, 0.32, 0.08), "#fde047", metal=0.85),
                _cyl(0.01, 0.09, 0.24, (0.16, 0.32, -0.22), "#fde047", metal=0.85),
                _cyl(0.01, 0.09, 0.24, (-0.16, 0.32, -0.22), "#fde047", metal=0.85),
            ],
        },
        "sword": {
            "aliases": ["blade", "katana"],
            "tags": ["history", "action"],
            "sockets": {"hand_grip": [0.0, 0.20, 0.0, 0.0]},
            "parts": [
                _box((0.08, 1.05, 0.03), (0, 0.85, 0), "#e2e8f0", metal=0.9),
                _box((0.36, 0.07, 0.08), (0, 0.32, 0), "#facc15", metal=0.8),
                _cyl(0.04, 0.04, 0.26, (0, 0.16, 0), "#78350f"),
            ],
        },
        "laptop": {
            "aliases": ["computer", "macbook", "notebook_pc"],
            "tags": ["tech", "office"],
            "sockets": {},
            "parts": [
                _box((0.52, 0.04, 0.38), (0, 0.02, 0), "#94a3b8", metal=0.6),
                _box((0.52, 0.36, 0.03), (0, 0.20, -0.18), "#64748b", rot=(-0.22, 0, 0), metal=0.6),
                _box((0.46, 0.30, 0.015), (0, 0.20, -0.16), "#38bdf8", rot=(-0.22, 0, 0), emissive="#0284c7"),
            ],
        },
        "tv_screen": {
            "aliases": ["television", "monitor", "tv"],
            "tags": ["tech", "media", "indoor"],
            "sockets": {},
            "parts": [
                _box((1.28, 0.78, 0.08), (0, 0.78, 0), "#0f172a", metal=0.4),
                _box((1.16, 0.66, 0.02), (0, 0.78, 0.04), "#60a5fa", emissive="#2563eb"),
                _cyl(0.06, 0.08, 0.36, (0, 0.22, 0), "#334155", metal=0.6),
                _box((0.56, 0.05, 0.32), (0, 0.025, 0), "#1e293b", metal=0.6),
            ],
        },
        "box_crate": {
            "aliases": ["crate", "parcel", "delivery_box", "package"],
            "tags": ["prop", "shipping"],
            "sockets": {},
            "parts": [
                _box((0.72, 0.72, 0.72), (0, 0.36, 0), "#d97706"),
                _box((0.76, 0.10, 0.76), (0, 0.68, 0), "#92400e"),
                _box((0.76, 0.10, 0.76), (0, 0.05, 0), "#92400e"),
            ],
        },
        "train": {
            "aliases": ["locomotive", "railway", "metro", "subway_train"],
            "tags": ["vehicle", "outdoor", "transport"],
            "sockets": {},
            "parts": [
                _box((3.8, 1.05, 1.35), (0, 0.76, 0), "#dc2626"),
                _box((1.35, 0.92, 1.28), (-1.15, 1.62, 0), "#1e293b", metal=0.4),
                _cyl(0.58, 0.58, 2.25, (0.65, 1.48, 0), "#1e293b", rot=(0, 0, math.pi / 2), metal=0.5),
                _cyl(0.18, 0.22, 0.55, (1.35, 2.15, 0), "#475569", metal=0.6),
                _cyl(0.32, 0.32, 0.18, (-1.2, 0.32, 0.72), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.18, (0.0, 0.32, 0.72), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.18, (1.2, 0.32, 0.72), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.18, (-1.2, 0.32, -0.72), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.18, (0.0, 0.32, -0.72), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.32, 0.32, 0.18, (1.2, 0.32, -0.72), "#0f172a", rot=(math.pi / 2, 0, 0)),
                _cyl(0.16, 0.16, 0.10, (1.82, 1.48, 0), "#facc15", rot=(0, 0, math.pi / 2), emissive="#fde047"),
            ],
        },
        "bridge": {
            "aliases": ["suspension_bridge", "arch_bridge", "footbridge", "overpass"],
            "tags": ["architecture", "outdoor", "structure"],
            "sockets": {"deck": [0.0, 1.20, 0.0, 0.0]},
            "parts": [
                _box((6.2, 0.28, 2.2), (0, 1.10, 0), "#94a3b8"),
                _box((6.2, 0.42, 0.12), (0, 1.45, 1.02), "#475569", metal=0.4),
                _box((6.2, 0.42, 0.12), (0, 1.45, -1.02), "#475569", metal=0.4),
                _box((0.36, 2.95, 0.36), (-2.2, 1.48, 0.98), "#dc2626"),
                _box((0.36, 2.95, 0.36), (-2.2, 1.48, -0.98), "#dc2626"),
                _box((0.36, 2.95, 0.36), (2.2, 1.48, 0.98), "#dc2626"),
                _box((0.36, 2.95, 0.36), (2.2, 1.48, -0.98), "#dc2626"),
                _box((0.28, 0.24, 2.25), (-2.2, 2.85, 0), "#dc2626"),
                _box((0.28, 0.24, 2.25), (2.2, 2.85, 0), "#dc2626"),
            ],
        },
        "suv": {
            "aliases": ["jeep", "van", "police_car", "taxi_car"],
            "tags": ["vehicle", "outdoor", "street"],
            "sockets": {"driver_door": [-0.35, 0.0, 1.15, 0.0]},
            "parts": [
                _box((3.5, 0.72, 1.68), (0, 0.68, 0), "#2563eb"),
                _box((2.1, 0.64, 1.54), (-0.30, 1.32, 0), "#1d4ed8"),
                _box((1.95, 0.42, 1.58), (-0.30, 1.32, 0), "#bae6fd"),
                _cyl(0.36, 0.36, 0.24, (-1.05, 0.36, 0.84), "#111827", rot=(math.pi / 2, 0, 0)),
                _cyl(0.36, 0.36, 0.24, (1.05, 0.36, 0.84), "#111827", rot=(math.pi / 2, 0, 0)),
                _cyl(0.36, 0.36, 0.24, (-1.05, 0.36, -0.84), "#111827", rot=(math.pi / 2, 0, 0)),
                _cyl(0.36, 0.36, 0.24, (1.05, 0.36, -0.84), "#111827", rot=(math.pi / 2, 0, 0)),
                _box((0.10, 0.16, 1.25), (1.76, 0.72, 0), "#fef08a", emissive="#facc15"),
            ],
        },
        "motorcycle": {
            "aliases": ["motorbike", "scooter", "bike"],
            "tags": ["vehicle", "outdoor", "street"],
            "sockets": {},
            "parts": [
                _box((1.25, 0.38, 0.34), (0, 0.62, 0), "#ef4444"),
                _box((0.55, 0.16, 0.30), (-0.25, 0.85, 0), "#1e293b"),
                _cyl(0.04, 0.04, 0.78, (0.48, 0.68, 0), "#94a3b8", rot=(0, 0, -0.35), metal=0.7),
                _box((0.06, 0.06, 0.62), (0.36, 1.04, 0), "#cbd5e1", metal=0.7),
                _cyl(0.30, 0.30, 0.14, (-0.64, 0.30, 0), "#111827", rot=(math.pi / 2, 0, 0)),
                _cyl(0.30, 0.30, 0.14, (0.68, 0.30, 0), "#111827", rot=(math.pi / 2, 0, 0)),
            ],
        },
        "water_tower": {
            "aliases": ["silo", "storage_tank"],
            "tags": ["architecture", "outdoor", "town"],
            "sockets": {},
            "parts": [
                _cyl(0.95, 0.95, 1.55, (0, 2.75, 0), "#cbd5e1", metal=0.3),
                _cyl(0.05, 1.05, 0.72, (0, 3.88, 0), "#dc2626"),
                _cyl(0.07, 0.09, 2.15, (-0.58, 1.05, 0.58), "#475569", metal=0.5),
                _cyl(0.07, 0.09, 2.15, (0.58, 1.05, 0.58), "#475569", metal=0.5),
                _cyl(0.07, 0.09, 2.15, (-0.58, 1.05, -0.58), "#475569", metal=0.5),
                _cyl(0.07, 0.09, 2.15, (0.58, 1.05, -0.58), "#475569", metal=0.5),
            ],
        },
        "street_traffic_light": {
            "aliases": ["stoplight", "traffic_signal", "signal_pole"],
            "tags": ["street", "outdoor", "mechanism"],
            "sockets": {},
            "parts": [
                _cyl(0.09, 0.12, 3.1, (0, 1.55, 0), "#334155", metal=0.6),
                _box((0.46, 1.15, 0.42), (0, 2.75, 0.12), "#1e293b", metal=0.4),
                _sph(0.14, (0, 3.06, 0.34), "#ef4444", emissive="#ef4444"),
                _sph(0.14, (0, 2.75, 0.34), "#f59e0b", emissive="#f59e0b"),
                _sph(0.14, (0, 2.44, 0.34), "#22c55e", emissive="#22c55e"),
                _box((0.55, 0.72, 0.34), (0, 0.92, 0.16), "#475569", metal=0.5),
            ],
        },
        "gear_assembly": {
            "aliases": ["relay_box", "timer_mechanism", "machinery"],
            "tags": ["mechanism", "science", "xray_cutaway"],
            "sockets": {},
            "parts": [
                _box((1.55, 1.35, 0.42), (0, 0.92, -0.10), "#334155", metal=0.4),
                _cyl(0.32, 0.32, 0.12, (-0.32, 1.05, 0.15), "#f59e0b", rot=(math.pi / 2, 0, 0), metal=0.6),
                _cyl(0.22, 0.22, 0.12, (0.24, 0.88, 0.15), "#38bdf8", rot=(math.pi / 2, 0, 0), emissive="#0284c7"),
                _cyl(0.15, 0.15, 0.12, (0.48, 1.24, 0.15), "#ef4444", rot=(math.pi / 2, 0, 0), metal=0.5),
            ],
        },
        "clock_tower": {
            "aliases": ["bell_tower", "town_clock"],
            "tags": ["architecture", "outdoor", "history"],
            "sockets": {},
            "parts": [
                _box((1.65, 3.6, 1.65), (0, 1.80, 0), "#d6cbb5"),
                _cyl(0.08, 1.35, 1.35, (0, 4.25, 0), "#9a3412"),
                _cyl(0.55, 0.55, 0.12, (0, 2.95, 0.86), "#f8fafc", rot=(math.pi / 2, 0, 0)),
                _box((0.08, 0.36, 0.06), (0, 3.06, 0.94), "#0f172a"),
            ],
        },
    }

    manifest_models: dict[str, Any] = {}
    alias_index: dict[str, str] = {}
    for key, spec in models.items():
        glb_path = OUT_DIR / f"{key}.glb"
        _encode_glb(spec["parts"], glb_path)
        manifest_models[key] = {
            "file": f"{key}.glb",
            "license": "CC0-1.0",
            "aliases": spec["aliases"],
            "tags": spec["tags"],
            "sockets": spec["sockets"],
        }
        alias_index[key] = key
        for al in spec["aliases"]:
            alias_index[al] = key

    manifest = {
        "version": 1,
        "license": "CC0-1.0",
        "models": manifest_models,
        "aliases": alias_index,
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    mf = build_all()
    print(f"Built {len(mf['models'])} CC0 .glb models + manifest.json in {OUT_DIR}")
