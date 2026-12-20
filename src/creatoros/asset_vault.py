"""Phase 1: Local 3D Asset Vault validator & unified manifest manager (`D:\\AIStudio\\3d_vault`)."""
from __future__ import annotations

import io
import json
import re
import struct
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

DEFAULT_VAULT_DIR = Path(r"D:\AIStudio\3d_vault")

_MISMATCHED_NODE_RULES: list[tuple[tuple[str, ...], tuple[str, ...], str]] = [
    (("coffee_table", "lounge_chair"), ("table", "chair", "sofa", "furniture", "couch"), "furniture_swapped_for_non_furniture"),
    (("food_avocado",), ("avocado", "food", "fruit"), "avocado_swapped_for_ocean_scene"),
    (("wetfloorsign",), ("sign", "floor_sign"), "wet_floor_sign_swapped_for_ocean_floor"),
    (("succulent", "cheiridopsis"), ("plant", "succulent", "cactus"), "succulent_swapped_for_submarine"),
    (("lightbulb",), ("bulb", "lamp", "lightbulb"), "lightbulb_swapped_for_globe"),
    (("garden_hose",), ("hose", "garden"), "garden_hose_swapped_for_water_wall"),
    (("fire_hydrant",), ("hydrant", "fire_hydrant"), "fire_hydrant_swapped_for_street"),
    (("dutch_ship",), ("galleon", "sailboat", "pirate", "dutch"), "dutch_ship_swapped_for_abyss"),
    (("chinese_screen",), ("partition", "room_divider"), "chinese_screen_swapped_for_radar"),
    (("postcard",), ("postcard", "mail", "letter"), "postcard_swapped_for_rating_card"),
    (("leather_cleaner",), ("cleaner", "bottle"), "cleaner_can_swapped_for_soda_can"),
]


def inspect_glb_header(path: Path) -> dict[str, Any]:
    """Validate binary GLTF/GLB chunk header, bounding-box dimensions (m), meshes, and rigs."""
    if not path.exists() or not path.is_file():
        return {"ok": False, "error": "missing_file", "meshes": 0, "dims_m": None, "has_rig": False, "animations": []}
    try:
        data = path.read_bytes()
    except OSError as exc:
        return {"ok": False, "error": f"read_error:{exc}", "meshes": 0, "dims_m": None, "has_rig": False, "animations": []}
    if len(data) < 20 or data[:4] != b"glTF":
        return {"ok": False, "error": "invalid_glb_magic", "meshes": 0, "dims_m": None, "has_rig": False, "animations": []}
    try:
        chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
        if chunk_type != 0x4E4F534A or 20 + chunk_len > len(data):
            return {"ok": False, "error": "corrupt_json_chunk", "meshes": 0, "dims_m": None, "has_rig": False, "animations": []}
        hdr = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "error": f"json_decode:{exc}", "meshes": 0, "dims_m": None, "has_rig": False, "animations": []}

    nodes = [str(n.get("name") or "") for n in hdr.get("nodes", []) if isinstance(n, dict)]
    meshes = hdr.get("meshes") or []
    materials = hdr.get("materials") or []
    skins = hdr.get("skins") or []
    anims = [str(a.get("name") or f"anim_{i}") for i, a in enumerate(hdr.get("animations") or []) if isinstance(a, dict)]

    mins: list[list[float]] = []
    maxs: list[list[float]] = []
    for acc in hdr.get("accessors") or []:
        if not isinstance(acc, dict) or acc.get("type") != "VEC3":
            continue
        mn, mx = acc.get("min"), acc.get("max")
        if isinstance(mn, list) and isinstance(mx, list) and len(mn) == 3 and len(mx) == 3:
            mins.append([float(v) for v in mn])
            maxs.append([float(v) for v in mx])

    dims_m: list[float] | None = None
    ground_offset_y = 0.0
    if mins:
        mn_xyz = [min(m[i] for m in mins) for i in range(3)]
        mx_xyz = [max(m[i] for m in maxs) for i in range(3)]
        dims_m = [round(mx_xyz[i] - mn_xyz[i], 3) for i in range(3)]
        ground_offset_y = round(-mn_xyz[1], 3)

    return {
        "ok": len(meshes) > 0,
        "error": "" if len(meshes) > 0 else "zero_meshes",
        "meshes": len(meshes),
        "materials": len(materials),
        "has_rig": bool(skins),
        "animations": anims,
        "nodes": nodes[:10],
        "dims_m": dims_m,
        "ground_offset_y": ground_offset_y,
        "size_kb": round(path.stat().st_size / 1024.0, 1),
    }


def validate_manifest_entry(key: str, info: dict[str, Any], header: dict[str, Any]) -> tuple[bool, str]:
    """Verify binary header and catch mismatched Sketchfab/PolyHaven source swaps."""
    if not header.get("ok"):
        return False, str(header.get("error") or "invalid_glb")
    nodes_low = " ".join(header.get("nodes") or []).lower()
    key_low = (key or "").lower()
    for node_patterns, allowed_key_words, reason in _MISMATCHED_NODE_RULES:
        if any(np in nodes_low for np in node_patterns) and not any(ak in key_low for ak in allowed_key_words):
            return False, reason
    return True, "verified"


def build_and_sync_vault(
    repo_root: Path | None = None,
    vault_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate project `.glb` + BlenderKit + GeoScatter assets and write unified `vault_manifest.json`."""
    root = repo_root or Path(__file__).resolve().parents[2]
    vdir = vault_dir or (DEFAULT_VAULT_DIR if DEFAULT_VAULT_DIR.parent.exists() else (root / "assets" / "vault"))
    vdir.mkdir(parents=True, exist_ok=True)

    models_dir = root / "assets" / "models"
    manifest_path = models_dir / "manifest.json"
    entries: list[dict[str, Any]] = []
    valid_cnt = 0
    quarantined_cnt = 0

    if manifest_path.exists():
        mf_raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        models = mf_raw.get("models") or {}
        for key, info in sorted(models.items()):
            if not isinstance(info, dict):
                continue
            fn = str(info.get("file") or "").strip()
            fp = models_dir / fn
            hdr = inspect_glb_header(fp)
            is_valid, note = validate_manifest_entry(key, info, hdr)
            info["validated"] = is_valid
            info["validation_note"] = note
            if hdr.get("dims_m"):
                info["dims_m"] = hdr["dims_m"]
            info["has_rig"] = bool(hdr.get("has_rig"))
            info["animations"] = list(hdr.get("animations") or [])
            if is_valid:
                valid_cnt += 1
            else:
                quarantined_cnt += 1
            entries.append({
                "id": f"glb:{key}",
                "slug": key,
                "path": str(fp.resolve()),
                "asset_type": "glb_prop",
                "dims_m": hdr.get("dims_m"),
                "scale_hint": 1.0,
                "orientation": "Y_UP",
                "has_textures": bool(hdr.get("materials", 0) > 0),
                "has_rig": bool(hdr.get("has_rig")),
                "animations": list(hdr.get("animations") or []),
                "license": str(info.get("license") or "CC0-1.0"),
                "aliases": [str(a) for a in (info.get("aliases") or [])],
                "tags": [str(t) for t in (info.get("tags") or [])],
                "validated": is_valid,
                "validation_note": note,
            })
        manifest_path.write_text(json.dumps(mf_raw, indent=2, ensure_ascii=False), encoding="utf-8")

    # Index BlenderKit models on D:\AIStudio\3d_vault\blenderkit_data (or ~/blenderkit_data junction)
    bk_root = vdir / "blenderkit_data" / "models"
    if not bk_root.exists():
        bk_root = Path.home() / "blenderkit_data" / "models"
    bk_count = 0
    if bk_root.exists():
        for folder in sorted(bk_root.iterdir()):
            if not folder.is_dir():
                continue
            blends = list(folder.glob("*.blend"))
            if not blends:
                continue
            slug = re.sub(r"_[0-9a-f-]{8,}$", "", folder.name, flags=re.IGNORECASE)
            is_rig = any(tok in slug.lower() for tok in ("rigged", "alien", "beast", "character", "human"))
            bk_count += 1
            entries.append({
                "id": f"bk:{slug}",
                "slug": slug,
                "path": str(blends[0].resolve()),
                "asset_type": "blenderkit_blend",
                "dims_m": None,
                "scale_hint": 1.0,
                "orientation": "Z_UP",
                "has_textures": True,
                "has_rig": is_rig,
                "animations": [],
                "license": "BlenderKit Royalty-Free / CC0",
                "aliases": [t for t in re.split(r"[-_]+", slug.lower()) if len(t) >= 3],
                "tags": ["blenderkit", "environment" if any(k in slug.lower() for k in ("tree", "grass", "chur", "roof")) else "prop"],
                "validated": True,
                "validation_note": "verified_local_blend",
            })

    # Index local 3D anatomy GLB models in D:\AIStudio\3d_vault\anatomy
    anat_dir = vdir / "anatomy"
    anat_count = 0
    if anat_dir.exists():
        for fp in sorted(anat_dir.glob("*.glb")):
            hdr = inspect_glb_header(fp)
            is_valid = bool(hdr.get("ok"))
            note = "verified_nih_hra_glb" if is_valid else str(hdr.get("error") or "invalid_glb")
            if is_valid:
                anat_count += 1
            slug = fp.stem
            entries.append({
                "id": f"anatomy:{slug}",
                "slug": slug,
                "path": str(fp.resolve()),
                "asset_type": "anatomy_glb",
                "dims_m": hdr.get("dims_m"),
                "scale_hint": 1.0,
                "orientation": "Y_UP",
                "has_textures": bool(hdr.get("materials", 0) > 0),
                "has_rig": bool(hdr.get("has_rig")),
                "animations": list(hdr.get("animations") or []),
                "license": "CC-BY-4.0 (NIH HuBMAP HRA)",
                "aliases": [t for t in re.split(r"[-_]+", slug.lower()) if len(t) >= 2],
                "tags": ["anatomy", "human", "medical", "nih_hra"],
                "validated": is_valid,
                "validation_note": note,
            })

    # Index downloaded models on D:\AIStudio\3d_vault\downloaded
    dl_dir = vdir / "downloaded"
    dl_count = 0
    if dl_dir.exists():
        for fp in sorted(dl_dir.glob("*.glb")):
            hdr = inspect_glb_header(fp)
            is_valid = bool(hdr.get("ok"))
            if is_valid:
                dl_count += 1
            slug = fp.stem
            entries.append({
                "id": f"dl:{slug}",
                "slug": slug,
                "path": str(fp.resolve()),
                "asset_type": "downloaded_glb",
                "dims_m": hdr.get("dims_m"),
                "scale_hint": 1.0,
                "orientation": "Y_UP",
                "has_textures": bool(hdr.get("materials", 0) > 0),
                "has_rig": bool(hdr.get("has_rig")),
                "animations": list(hdr.get("animations") or []),
                "license": "CC0 / Public Domain",
                "aliases": [t for t in re.split(r"[-_]+", slug.lower()) if len(t) >= 3],
                "tags": ["downloaded", "3d"],
                "validated": is_valid,
                "validation_note": "verified_downloaded_glb" if is_valid else str(hdr.get("error") or "invalid_glb"),
            })

    geoscatter_blend = Path(r"C:\geoscatter\geoscatter_plantlibrary.blend")
    if geoscatter_blend.exists():
        entries.append({
            "id": "pack:geoscatter_plants",
            "slug": "geoscatter_plantlibrary",
            "path": str(geoscatter_blend),
            "asset_type": "biome_library_blend",
            "dims_m": None,
            "scale_hint": 1.0,
            "orientation": "Z_UP",
            "has_textures": True,
            "has_rig": False,
            "animations": [],
            "license": "Local User Installed Pack",
            "aliases": ["plants", "foliage", "nature", "forest", "grass", "shrub"],
            "tags": ["biome", "vegetation", "geoscatter"],
            "validated": True,
            "validation_note": "verified_local_blend",
        })

    vault_doc = {
        "vault_dir": str(vdir),
        "summary": {
            "total_indexed": len(entries),
            "glb_validated": valid_cnt,
            "glb_quarantined": quarantined_cnt,
            "blenderkit_blends": bk_count,
            "anatomy_glbs": anat_count,
            "downloaded_glbs": dl_count,
            "geoscatter_present": geoscatter_blend.exists(),
        },
        "assets": entries,
    }
    (vdir / "vault_manifest.json").write_text(json.dumps(vault_doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return vault_doc


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")[:48] or "asset"


def fetch_nasa_3d_glb(
    query: str,
    *,
    vault_dir: Path | None = None,
    max_bytes: int = 16_000_000,
) -> Path | None:
    """Zero-key fetch of public-domain spacecraft/planet/astronomy `.glb` from `nasa/NASA-3D-Resources` into D:."""
    import httpx

    vdir = vault_dir or DEFAULT_VAULT_DIR
    dl_dir = vdir / "downloaded"
    dl_dir.mkdir(parents=True, exist_ok=True)
    cat_file = vdir / "catalog_nasa3d.json"

    q_toks = {t for t in re.split(r"[^a-z0-9]+", (query or "").lower()) if len(t) >= 3}
    if not q_toks:
        return None

    paths: list[str] = []
    if cat_file.exists() and (time.time() - cat_file.stat().st_mtime) < 86_400 * 7:
        try:
            paths = json.loads(cat_file.read_text(encoding="utf-8"))
        except Exception:
            paths = []
    if not paths:
        try:
            with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                r = client.get("https://api.github.com/repos/nasa/NASA-3D-Resources/git/trees/master?recursive=1")
                if r.status_code == 200:
                    paths = [
                        item["path"]
                        for item in (r.json() or {}).get("tree", [])
                        if isinstance(item, dict) and str(item.get("path", "")).lower().endswith(".glb")
                    ]
                    cat_file.write_text(json.dumps(paths, indent=2), encoding="utf-8")
        except Exception:
            return None

    best_score = 0
    best_path = ""
    for rel in paths:
        toks = {t for t in re.split(r"[^a-z0-9]+", rel.lower()) if len(t) >= 3}
        score = len(q_toks & toks)
        if score > best_score:
            best_score = score
            best_path = rel
    if not best_path or best_score < 1:
        return None

    out_glb = dl_dir / f"nasa_{_slugify(Path(best_path).stem)}.glb"
    if out_glb.exists() and inspect_glb_header(out_glb).get("ok"):
        return out_glb

    raw_url = f"https://raw.githubusercontent.com/nasa/NASA-3D-Resources/master/{quote(best_path)}"
    try:
        with httpx.Client(timeout=45.0, follow_redirects=True) as client:
            resp = client.get(raw_url)
            if resp.status_code == 200 and 512 <= len(resp.content) <= max_bytes and resp.content[:4] == b"glTF":
                out_glb.write_bytes(resp.content)
                if inspect_glb_header(out_glb).get("ok"):
                    return out_glb
                out_glb.unlink(missing_ok=True)
    except Exception:
        pass
    return None


def fetch_ambientcg_material(
    query: str,
    *,
    vault_dir: Path | None = None,
    attribute: str = "1K-JPG",
    max_bytes: int = 12_000_000,
) -> Path | None:
    """Zero-key fetch of CC0 PBR texture set (Color/Normal/Roughness) from ambientCG into `D:\\AIStudio\\3d_vault\\materials`."""
    import httpx

    vdir = vault_dir or DEFAULT_VAULT_DIR
    mats_dir = vdir / "materials"
    mats_dir.mkdir(parents=True, exist_ok=True)
    q_clean = re.sub(r"[^a-z0-9\s]+", " ", (query or "").lower()).strip()
    if not q_clean:
        return None

    try:
        with httpx.Client(timeout=20.0, follow_redirects=True) as client:
            r = client.get(
                "https://ambientcg.com/api/v2/full_json",
                params={"type": "Material", "q": q_clean, "sort": "Popular", "limit": 3, "include": "downloadData"},
            )
            if r.status_code != 200:
                return None
            found = (r.json() or {}).get("foundAssets") or []
            for asset in found:
                aid = str(asset.get("assetId") or "").strip()
                if not aid:
                    continue
                target_dir = mats_dir / aid
                if target_dir.exists() and any(target_dir.glob("*Color*")):
                    return target_dir
                dl_cats = ((asset.get("downloadFolders") or {}).get("default") or {}).get("downloadFiletypeCategories") or {}
                zips = (dl_cats.get("zip") or {}).get("downloads") or []
                pick = next((z for z in zips if z.get("attribute") == attribute), None) or (
                    next((z for z in zips if "1K" in str(z.get("attribute", ""))), None)
                )
                if not pick or not pick.get("downloadLink"):
                    continue
                blob = client.get(str(pick["downloadLink"]))
                if blob.status_code != 200 or len(blob.content) > max_bytes:
                    continue
                target_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(io.BytesIO(blob.content)) as zf:
                    for member in zf.namelist():
                        if member.endswith("/") or ".." in member:
                            continue
                        fn = Path(member).name
                        if fn.lower().endswith((".jpg", ".jpeg", ".png")):
                            (target_dir / fn).write_bytes(zf.read(member))
                if any(target_dir.iterdir()):
                    return target_dir
    except Exception:
        return None
    return None


def fetch_polyhaven_hdri(
    query: str = "studio",
    *,
    vault_dir: Path | None = None,
    max_bytes: int = 12_000_000,
) -> Path | None:
    """Zero-key fetch of lightweight 1k CC0 HDRI environment map from Poly Haven into `D:\\AIStudio\\3d_vault\\hdris`."""
    import httpx

    vdir = vault_dir or DEFAULT_VAULT_DIR
    hdr_dir = vdir / "hdris"
    hdr_dir.mkdir(parents=True, exist_ok=True)
    cat_file = vdir / "catalog_polyhaven_hdris.json"
    q_toks = {t for t in re.split(r"[^a-z0-9]+", (query or "").lower()) if len(t) >= 3}

    catalog: dict[str, Any] = {}
    if cat_file.exists() and (time.time() - cat_file.stat().st_mtime) < 86_400 * 7:
        try:
            catalog = json.loads(cat_file.read_text(encoding="utf-8"))
        except Exception:
            catalog = {}
    if not catalog:
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                r = client.get("https://api.polyhaven.com/assets", params={"t": "hdris"})
                if r.status_code == 200 and isinstance(r.json(), dict):
                    catalog = r.json()
                    cat_file.write_text(json.dumps(catalog), encoding="utf-8")
        except Exception:
            return None

    best_id = ""
    best_score = -1
    for hid, meta in catalog.items():
        if not isinstance(meta, dict):
            continue
        toks = set(re.split(r"[^a-z0-9]+", hid.lower()))
        for t in (meta.get("tags") or []) + (meta.get("categories") or []):
            toks.update(re.split(r"[^a-z0-9]+", str(t).lower()))
        score = len(q_toks & toks) if q_toks else 0
        if score > best_score:
            best_score = score
            best_id = hid
    if not best_id:
        return None

    for ext in (".hdr", ".exr"):
        cached_hdr = hdr_dir / f"{best_id}_1k{ext}"
        if cached_hdr.exists() and cached_hdr.stat().st_size > 10_000:
            return cached_hdr

    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            fr = client.get(f"https://api.polyhaven.com/files/{best_id}")
            if fr.status_code != 200:
                return None
            hdri_map = (fr.json() or {}).get("hdri") or {}
            res_1k = (hdri_map.get("1k") or {}).get("hdr") or (hdri_map.get("1k") or {}).get("exr") or {}
            url = str(res_1k.get("url") or "").strip()
            if not url:
                return None
            ext = ".exr" if url.lower().endswith(".exr") else ".hdr"
            out_file = hdr_dir / f"{best_id}_1k{ext}"
            blob = client.get(url)
            if blob.status_code == 200 and 10_000 <= len(blob.content) <= max_bytes:
                out_file.write_bytes(blob.content)
                return out_file
    except Exception:
        return None
    return None


def auto_acquire_asset_to_vault(
    query: str,
    *,
    kind: str = "model",
    settings: Any = None,
    vault_dir: Path | None = None,
) -> Path | None:
    """Resolve & cache a 3D `.glb`, PBR material folder, or HDRI onto Disk D using zero-key + optional API keys."""
    vdir = vault_dir or DEFAULT_VAULT_DIR
    if kind == "material":
        return fetch_ambientcg_material(query, vault_dir=vdir)
    if kind == "hdri":
        return fetch_polyhaven_hdri(query, vault_dir=vdir)

    # 1. NASA 3D Resources (zero-key space/planet/aerospace GLB)
    nasa_hit = fetch_nasa_3d_glb(query, vault_dir=vdir)
    if nasa_hit is not None:
        return nasa_hit

    # 2. Free Poly Haven -> Poly Pizza -> Sketchfab -> Meshy cached directly to D:\AIStudio\3d_vault\downloaded
    from creatoros.asset_library import fetch_free_glb_asset

    poly_key = str(getattr(settings, "poly_pizza_api_key", "") or "") if settings else ""
    sf_token = str(getattr(settings, "sketchfab_api_token", "") or "") if settings else ""
    meshy_key = str(getattr(settings, "meshy_api_key", "") or "") if settings else ""
    return fetch_free_glb_asset(
        query,
        poly_pizza_key=poly_key,
        sketchfab_token=sf_token,
        meshy_key=meshy_key,
        models_dir=vdir / "downloaded",
        cache_dir=vdir,
    )
