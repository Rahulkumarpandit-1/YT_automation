"""Per-story Three.js/Remotion TSX Scene & Custom Costume Architect (SegmentZero style)."""

from __future__ import annotations

import json
import re
from typing import Any

from creatoros.config import Settings
from creatoros.llm import LLMRouter
from creatoros.models import AlignedBeat, VideoScript


_TSX_FENCE_RE = re.compile(r"```(?:tsx|typescript|ts|jsx)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def _extract_tsx(raw: str) -> str:
    txt = (raw or "").strip()
    m = _TSX_FENCE_RE.search(txt)
    if m:
        return m.group(1).strip()
    return txt


def build_custom_looks_for_script(script: VideoScript) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Build story-appropriate custom character looks (lab coats, hoodies, librarians, hard hats, aviators).

    Returns ``(custom_looks_dict, char_name_lower -> custom_who_id)``.
    """
    palette = ["#2563eb", "#0f766e", "#b91c1c", "#7c2d12", "#4338ca", "#0369a1"]
    looks: dict[str, dict[str, Any]] = {}
    name_map: dict[str, str] = {}
    topic_low = (script.topic or "").lower()

    idx = 0
    for beat in script.beats:
        for c in (beat.cast or []):
            cname = str(getattr(c, "name", "") or "").strip()
            if not cname:
                continue
            key = cname.lower()
            if key in name_map:
                continue

            who_id = f"story_c{idx}"
            name_map[key] = who_id
            hat_in = str(getattr(c, "hat", "none") or "none").lower()
            shirt_in = str(getattr(c, "shirt_style", "casual") or "casual").lower()
            hair_in = str(getattr(c, "hair_style", "short") or "short").lower()
            skin_in = str(getattr(c, "skin_tone", "warm") or "warm").lower()
            acc_in = str(getattr(c, "accessory", "none") or "none").lower()
            build_in = str(getattr(c, "body_build", "average") or "average").lower()
            out_col = str(getattr(c, "outfit_color", "") or "")
            if not out_col.startswith("#"):
                out_col = palette[idx % len(palette)]

            blob = f"{key} {shirt_in} {hat_in} {acc_in} {topic_low}"

            # Map hat semantically — NEVER default librarians/scientists/students to 1930s boater hats
            hat_kind: str | None = None
            hat_col = "#334155"
            if hat_in == "hard_hat" or any(w in blob for w in ("worker", "engineer", "drill", "pipeline", "construction")):
                hat_kind, hat_col = "hard_hat", "#facc15"
            elif hat_in == "captain" or any(w in blob for w in ("pilot", "baron", "aviator", "cockpit")):
                hat_kind, hat_col = "aviator", "#6b3e22"
            elif hat_in == "crown" or "king" in key:
                hat_kind, hat_col = "crown", "#facc15"
            elif hat_in in ("cap",):
                hat_kind, hat_col = "cap", out_col
            elif hat_in in ("fedora", "detective"):
                hat_kind, hat_col = "fedora", "#3f3848"
            elif hat_in == "boater":
                hat_kind, hat_col = "boater", "#e8c878"

            # Map outfit family cleanly
            outfit = "vest"
            if shirt_in == "lab_coat" or any(w in key for w in ("scientist", "doctor", "prof", "researcher", "geologist")):
                outfit = "lab_coat"
                out_col = "#f8fafc"
            elif shirt_in == "hoodie" or any(w in key for w in ("narrator", "student", "hero", "teen", "boy", "viewer")):
                outfit = "hoodie"
            elif shirt_in == "overalls":
                outfit = "overalls"
            elif shirt_in == "suit" or any(w in key for w in ("boss", "manager", "librarian", "officer", "director", "banker")):
                outfit = "suit"

            hair_style = "part"
            if "bun" in hair_in:
                hair_style = "bun"
            elif "curl" in hair_in or "wave" in hair_in:
                hair_style = "wave"
            elif "spik" in hair_in or "slick" in hair_in:
                hair_style = "slick"

            skin_hex = {"fair": "#fbeadb", "tan": "#e2b48e", "deep": "#b98462"}.get(skin_in, "#f2d6bd")
            hair_hex = "#e5e7eb" if any(w in key for w in ("old", "grand", "senior", "elder", "librarian")) else "#2a1f1a"

            look: dict[str, Any] = {
                "skin": skin_hex,
                "hair": hair_hex,
                "hairStyle": hair_style,
                "outfit": outfit,
                "main": out_col,
                "second": "#e2e8f0" if outfit == "lab_coat" else "#1e293b",
                "accent": "#d0532f" if idx % 2 == 0 else "#0ea5e9",
                "pants": "#1e293b",
                "glasses": acc_in == "glasses" or any(w in key for w in ("librarian", "scientist", "doc", "prof")),
                "mustache": acc_in in ("mustache", "beard") or any(w in key for w in ("boss", "foreman")),
                "wide": 1.12 if build_in in ("heavy", "muscular") else 1.0,
                "scale": max(0.75, min(1.15, float(getattr(c, "scale", 1.0) or 1.0))),
                "shoe": "#1e1b18",
            }
            if hat_kind:
                look["hat"] = hat_kind
                look["hatCol"] = hat_col
                look["hatBand"] = "#1e293b"
            looks[who_id] = look
            idx += 1

    return looks, name_map


_VALID_HAND_PROPS = frozenset({
    "none", "axe", "shovel", "phone", "clipboard", "magnifier", "wrench",
    "rock", "test_tube", "book", "cash", "flashlight", "mug", "paper", "briefcase",
})
_VALID_ACTS = frozenset({
    "idle", "walk", "talk", "push", "point", "cross", "flex", "shrug", "slump", "bounce",
    "cheer", "tired", "tiredWalk", "wink", "lookSide", "think", "present", "proud", "eureka",
    "pull", "wave", "chop", "dig", "operate", "inspect", "read", "phone", "recoil",
})
_VALID_EXPRS = frozenset({
    "neutral", "happy", "fake", "sad", "smirk", "worried", "surprised", "closed",
    "wink", "angry", "smug", "tired", "proud", "rage", "grin", "shock",
})


def infer_hand_prop(blob: str, prop_hint: str = "") -> str:
    """Choose a visible Canvas2D held tool/object matching beat narration and props."""
    low = f"{blob} {prop_hint}".lower()
    if any(w in low for w in ("axe", "chop", "kulhadi", "woodcut", "lumber", "fell tree", "cut tree", "pedh kaat", "ped kaat")):
        return "axe"
    if any(w in low for w in ("shovel", "dig", "plant", "sapling", "seed", "bury", "khod")):
        return "shovel"
    if any(w in low for w in ("magnif", "clue", "microscop", "examine", "check closely", "zoom", "inspect")):
        return "magnifier"
    if any(w in low for w in ("wrench", "repair", "fix", "pipe", "valve", "drill bit", "bolt", "mechanic")):
        return "wrench"
    if any(w in low for w in ("core", "rock", "stone", "magma", "crust", "mineral", "ore")):
        return "rock"
    if any(w in low for w in ("test tube", "sample", "chemical", "dna", "acid", "serum", "lab")):
        return "test_tube"
    if any(w in low for w in ("phone", "mobile", "screen", "call", "text", "app", "whatsapp", "alert")):
        return "phone"
    if any(w in low for w in ("clipboard", "checklist", "report", "log", "inspect", "audit")):
        return "clipboard"
    if any(w in low for w in ("book", "kitab", "diary", "archive", "library", "panna")):
        return "book"
    if any(w in low for w in ("cash", "money", "dollar", "bill", "paise", "rupee", "loan", "profit")):
        return "cash"
    if any(w in low for w in ("torch", "flashlight", "dark", "tunnel", "3 am", "andhera")):
        return "flashlight"
    if any(w in low for w in ("coffee", "tea", "chai", "mug", "cup")):
        return "mug"
    if any(w in low for w in ("briefcase", "suitcase", "bag")):
        return "briefcase"
    if any(w in low for w in ("paper", "notice", "letter", "contract", "receipt", "ticket")):
        return "paper"
    return "none"


def build_deterministic_actor_plans(
    script: VideoScript,
    zones_by_beat: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Build active moving waypoint paths, hand props, and physical task sequences per beat."""
    plans: dict[str, list[dict[str, Any]]] = {}
    for idx, sb in enumerate(script.beats):
        bid = sb.beat_id
        objs = " ".join(str(o) for o in (sb.story_objects or []))
        blob = f"{sb.narration} {sb.caption} {objs} {sb.action}".lower()
        prop_hint = str(getattr(sb, "prop", "none") or "none")
        hp0 = infer_hand_prop(blob, prop_hint)

        # Choose active physical task matching what is narrated
        act0 = "operate" if any(w in blob for w in ("drill", "lever", "machine", "engine", "valve", "pull")) else (
            "chop" if hp0 == "axe" else (
                "dig" if hp0 == "shovel" else (
                    "inspect" if hp0 in ("magnifier", "rock", "test_tube", "flashlight") else (
                        "phone" if hp0 == "phone" else (
                            "read" if hp0 in ("book", "clipboard", "paper") else (
                                "recoil" if any(w in blob for w in ("shock", "stop", "melt", "snap", "scream", "burst", "ud gaye")) else "present"
                            )
                        )
                    )
                )
            )
        )
        expr0 = "shock" if act0 == "recoil" else ("angry" if act0 == "chop" else ("worried" if any(w in blob for w in ("heat", "180", "melt", "warn", "problem", "danger")) else "smug"))
        has_partner = len(sb.cast or []) > 1
        start_x = -0.98 if idx % 2 == 0 else -0.82
        target_x = -0.38 if has_partner else -0.22
        walk_end_f = 18

        actor0: dict[str, Any] = {
            "actor_idx": 0,
            "hand_prop": hp0,
            "path": [[0, start_x, 0.25], [walk_end_f, target_x, 0.22]],
            "seq": [[0, "walk", expr0], [walk_end_f, act0, expr0]],
            "gaze": "prop" if act0 in ("chop", "dig", "operate", "inspect", "read", "phone") else ("partner" if has_partner else "cam"),
        }
        beat_list = [actor0]
        if has_partner:
            hp1 = "clipboard" if act0 in ("chop", "dig", "operate") else ("phone" if hp0 != "phone" else "paper")
            act1 = "recoil" if expr0 in ("shock", "angry") else ("inspect" if act0 == "operate" else "point")
            beat_list.append({
                "actor_idx": 1,
                "hand_prop": hp1,
                "path": [[0, 0.78, -0.05], [22, 0.62, -0.05]],
                "seq": [[0, "lookSide", "worried"], [22, act1, "shock" if act1 == "recoil" else "worried"]],
                "gaze": "partner",
            })
        plans[bid] = beat_list
    return plans


def sanitize_actor_plans(
    raw_plans: Any,
    script: VideoScript,
    fallback_plans: dict[str, list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    """Validate and collision-clamp LLM actor waypoints, hand props, and sequences."""
    if not isinstance(raw_plans, dict):
        return fallback_plans
    out: dict[str, list[dict[str, Any]]] = {}
    for sb in script.beats:
        bid = sb.beat_id
        fb_list = fallback_plans.get(bid, [])
        cand_list = raw_plans.get(bid)
        if not isinstance(cand_list, list) or not cand_list:
            out[bid] = fb_list
            continue
        cleaned: list[dict[str, Any]] = []
        used_idx: set[int] = set()
        for item in cand_list[:2]:
            if not isinstance(item, dict):
                continue
            a_idx = 0 if int(item.get("actor_idx", 0) or 0) == 0 else 1
            if a_idx in used_idx:
                continue
            used_idx.add(a_idx)
            hp = str(item.get("hand_prop") or "none").strip().lower()
            if hp not in _VALID_HAND_PROPS:
                hp = "none"
            raw_path = item.get("path") if isinstance(item.get("path"), list) else []
            path_pts: list[list[float]] = []
            for pt in raw_path[:4]:
                if isinstance(pt, (list, tuple)) and len(pt) >= 3:
                    pf = max(0, int(pt[0]))
                    px = max(-1.15, min(1.15, float(pt[1])))
                    pz = max(-0.25, min(0.55, float(pt[2])))
                    if a_idx == 0 and len(cand_list) > 1:
                        px = min(px, -0.25)
                    elif a_idx == 1:
                        px = max(px, 0.35)
                    path_pts.append([pf, round(px, 3), round(pz, 3)])
            if len(path_pts) < 2 or len({p[0] for p in path_pts}) < 2 or (
                max(p[1] for p in path_pts) - min(p[1] for p in path_pts) < 0.15
                and max(p[2] for p in path_pts) - min(p[2] for p in path_pts) < 0.12
            ):
                path_pts = fb_list[a_idx]["path"] if a_idx < len(fb_list) else [[0, -0.88 if a_idx == 0 else 0.72, 0.25], [18, -0.38 if a_idx == 0 else 0.58, 0.2]]
            path_pts.sort(key=lambda x: x[0])

            raw_seq = item.get("seq") if isinstance(item.get("seq"), list) else []
            seq_pts: list[list[Any]] = []
            for sp in raw_seq[:4]:
                if isinstance(sp, (list, tuple)) and len(sp) >= 2:
                    sf = max(0, int(sp[0]))
                    sact = str(sp[1]).strip()
                    if sact not in _VALID_ACTS:
                        sact = "present"
                    sexpr = str(sp[2]).strip() if len(sp) >= 3 else "smug"
                    if sexpr not in _VALID_EXPRS:
                        sexpr = "smug"
                    seq_pts.append([sf, sact, sexpr])
            fb_seq = fb_list[a_idx]["seq"] if a_idx < len(fb_list) else [[0, "present", "smug"]]
            if not seq_pts:
                seq_pts = fb_seq
            elif len(seq_pts) == 1 and seq_pts[0][1] in ("talk", "idle", "present") and fb_seq and fb_seq[-1][1] in ("chop", "dig", "operate", "inspect", "read", "phone", "recoil"):
                seq_pts = fb_seq
            seq_pts.sort(key=lambda x: x[0])

            fb_hp = str(fb_list[a_idx].get("hand_prop") or "none") if a_idx < len(fb_list) else "none"
            if hp == "none" and fb_hp != "none":
                hp = fb_hp

            gaze = str(item.get("gaze") or "cam").strip().lower()
            if gaze not in ("cam", "partner", "prop"):
                gaze = "cam"
            cleaned.append({
                "actor_idx": a_idx,
                "hand_prop": hp,
                "path": path_pts,
                "seq": seq_pts,
                "gaze": gaze,
            })
        out[bid] = cleaned or fb_list
    return out


def _sanitize_tsx_positions(tsx: str) -> str:
    """Prevent props/trees/boards from spawning on [0,0,0] inside an actor's torso or static particles."""
    # Move trees/levers placed at origin [0,0,0] cleanly beside the right hand of the walking actor
    tsx = re.sub(
        r"(<(?:AnimTreeProp|AnimLeverProp)\b[^>]*?\bposition=\{)\[\s*0(?:\.0+)?\s*,\s*0(?:\.0+)?\s*,\s*0(?:\.0+)?\s*\](\})",
        r"\g<1>[0.52, 0, -0.32]\g<2>",
        tsx,
    )
    # Lift boards/dials/screens placed at z=0 [0, y, 0] cleanly behind cast at z=-1.35
    tsx = re.sub(
        r"(<(?:DialGauge|ScreenProp|TexturedBoard|OpenBookProp)\b[^>]*?\bposition=\{)\[\s*0(?:\.0+)?\s*,\s*([0-9.]+)\s*,\s*0(?:\.0+)?\s*\](\})",
        lambda m: f"{m.group(1)}[0, {max(1.85, float(m.group(2))) if 'OpenBookProp' not in m.group(1) else 0.9}, -1.25]{m.group(3)}",
        tsx,
    )
    # Ensure BurstParticles never stays permanently invisible at progress={1}
    tsx = re.sub(
        r"(<BurstParticles\b[^>]*?\bprogress=\{)\s*1(?:\.0+)?\s*(\})",
        r"\g<1>(lf > 12 ? ((lf - 12) % 24) / 24 : 0)\g<2>",
        tsx,
    )
    return tsx


def build_deterministic_story_set_tsx(
    script: VideoScript,
    zones_by_beat: dict[str, dict[str, Any]],
) -> str:
    """Fallback guaranteed-valid TSX rendering animated 3D story events & Canvas2D props per beat."""
    blocks: list[str] = []
    for i, sb in enumerate(script.beats):
        bid = sb.beat_id
        objs = [str(o).lower() for o in (sb.story_objects or [])]
        blob = f"{sb.narration} {sb.caption} {' '.join(objs)}".lower()
        title_txt = (sb.headline or sb.caption or sb.narration[:28] or "STORY").replace('"', "'")[:36]
        stat_val = (sb.stat_value or "").replace('"', "'")[:12]
        stat_lbl = (sb.stat_label or "").replace('"', "'")[:14]

        elems: list[str] = []
        if any(w in blob for w in ("tree", "ped", "sapling", "plant", "chop", "forest", "woodcut")):
            is_cut = any(w in blob for w in ("cut", "chop", "kaat", "fall", "fell", "axe"))
            if is_cut:
                elems.append(
                    '<AnimTreeProp position={[0.25, 0, -0.35]} cutProgress={Math.min(1, Math.max(0, (lf - 14) / 24))} />'
                )
                elems.append(
                    '<BurstParticles position={[0.25, 0.52, -0.25]} progress={lf > 14 ? ((lf - 14) % 20) / 20 : 0} color="#fde68a" />'
                )
            else:
                elems.append(
                    '<AnimTreeProp position={[0.25, 0, -0.35]} growProgress={Math.min(1, Math.max(0.1, lf / 34))} leafColor="#22c55e" />'
                )
        elif any(w in blob for w in ("lever", "switch", "drill", "valve", "machine", "engine")):
            elems.append(
                '<AnimLeverProp position={[0.18, 0, -0.4]} pullProgress={Math.min(1, Math.max(0, (lf - 12) / 18))} />'
            )
            lbl = stat_lbl or ("HEAT" if "heat" in blob or "180" in blob else "DEPTH")
            val = stat_val or ("180°C" if "180" in blob else "12KM")
            elems.append(
                f'<DialGauge label={json.dumps(lbl)} valueText={json.dumps(val)} needleFrac={{Math.min(0.96, 0.25 + (lf / 42) * 0.7)}} position={{[0, 2.25, -1.4]}} radius={{0.5}} />'
            )
        elif any(w in blob for w in ("book", "page", "library", "kitab", "panna")):
            elems.append(
                f'<OpenBookProp leftTitle="ARCHIVE" rightHeadline={json.dumps(title_txt[:28])} position={{[0, 0.92, -0.95]}} rotation={{[0.48, 0, 0]}} scale={{0.95}} glowColor="#fbbf24" />'
            )
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="newspaper" badge="MISSING ISSUE" title={json.dumps(title_txt)} position={{[0, 2.2, -1.55]}} size={{[1.55, 0.92]}} />'
            )
        elif any(w in blob for w in ("temp", "180", "heat", "pressure", "bar", "gauge", "depth", "km", "meter")):
            lbl = stat_lbl or ("HEAT" if "heat" in blob or "180" in blob else "DEPTH")
            val = stat_val or ("180°C" if "180" in blob else "12KM")
            elems.append(
                f'<DialGauge label={json.dumps(lbl)} valueText={json.dumps(val)} needleFrac={{Math.min(0.95, 0.35 + (lf / 36) * 0.58)}} position={{[0, 2.2, -1.4]}} radius={{0.52}} />'
            )
        elif any(w in blob for w in ("phone", "screen", "monitor", "call", "alert", "tv", "computer")):
            elems.append(
                f'<ScreenProp title={json.dumps(stat_lbl or "LIVE ALERT")} metric={json.dumps(stat_val or "ALERT")} position={{[0, 2.15, -1.45]}} size={{[0.95, 1.35]}} />'
            )
        elif any(w in blob for w in ("news", "poster", "headline", "notice", "sign", "contract", "bill")):
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="newspaper" title={json.dumps(title_txt)} subtitle={json.dumps(stat_val)} position={{[0, 2.2, -1.55]}} size={{[1.55, 0.95]}} />'
            )
        elif stat_val:
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="sign" badge={json.dumps(stat_lbl or "FACT")} title={json.dumps(stat_val)} subtitle={json.dumps(title_txt[:28])} position={{[0, 2.2, -1.5]}} size={{[1.45, 0.85]}} />'
            )
        else:
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="poster" badge={json.dumps(f"SCENE {i + 1}")} title={json.dumps(title_txt)} position={{[0, 2.2, -1.55]}} size={{[1.48, 0.85]}} />'
            )

        blocks.append(f"      case {json.dumps(bid)}: return (<>{''.join(elems)}</>);")

    return (
        "import React from 'react';\n"
        "import type {Tod} from '../../engine/look/look';\n"
        "import {ToonPart, TexturedBoard, DialGauge, ScreenProp, OpenBookProp, BookshelfWall, AnimTreeProp, AnimLeverProp, BurstParticles} from '../../engine/kits/dynamic/CanvasProps';\n"
        "export const StorySet: React.FC<{f: number; lf?: number; shot: string; ox: number; oz: number; tod: Tod}> = ({f, lf = f, shot, ox, oz}) => {\n"
        "  const t = f / 30;\n"
        "  const body = (() => {\n"
        "    switch (shot) {\n"
        + "\n".join(blocks)
        + "\n      default: return null;\n    }\n  })();\n"
        "  if (!body) return null;\n"
        "  return <group position={[ox, 0, oz]}>{body}</group>;\n"
        "};\n"
    )


def generate_story_plan_and_tsx(
    script: VideoScript,
    zones_by_beat: dict[str, dict[str, Any]],
    settings: Settings | None = None,
    *,
    prev_tsx: str = "",
    error_feedback: str = "",
) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Co-design animated `StorySet.tsx` + synchronized character waypoints, hand props & poses."""
    fb_plans = build_deterministic_actor_plans(script, zones_by_beat)
    if settings is None or (not settings.groq_api_key and not settings.gemini_api_key and not settings.openrouter_api_key):
        return build_deterministic_story_set_tsx(script, zones_by_beat), fb_plans

    # Unit tests or tiny fake keys skip live external TSX network calls
    if settings.gemini_api_key and len(settings.gemini_api_key) < 25 and not settings.groq_api_key:
        return build_deterministic_story_set_tsx(script, zones_by_beat), fb_plans

    beat_brief = [
        {
            "beat_id": b.beat_id,
            "narration": b.narration,
            "headline": b.headline,
            "stat_value": b.stat_value,
            "stat_label": b.stat_label,
            "cast_count": len(b.cast or []) or 1,
            "zone": zones_by_beat.get(b.beat_id, {}).get("zone", "room"),
            "roomKind": zones_by_beat.get(b.beat_id, {}).get("roomKind", "none"),
            "outdoorKind": zones_by_beat.get(b.beat_id, {}).get("outdoorKind", "none"),
            "story_objects": b.story_objects,
            "action": b.action,
        }
        for b in script.beats
    ]

    sys_msg = (
        "You are an expert SegmentZero / Three.js + Remotion 3D Technical Director.\n"
        "Co-design BOTH:\n"
        "  (A) `tsx`: ONE valid TypeScript React file (`StorySet.tsx`) depicting the PHYSICAL STORY ACTION happening per beat (driven by `lf` = frames since beat start, 30fps!).\n"
        "  (B) `actor_plans`: Per-beat synchronized character blocking (`path` waypoints, held `hand_prop`, active task `seq`, `gaze`) so characters WALK UP TO AND PHYSICALLY INTERACT WITH your 3D objects instead of standing still waving limbs!\n\n"
        "STRICT IMPORTS FOR `tsx` (use ONLY these exact imports, NOTHING else!):\n"
        "  import React from 'react';\n"
        "  import type {Tod} from '../../engine/look/look';\n"
        "  import {ToonPart, TexturedBoard, DialGauge, ScreenProp, OpenBookProp, BookshelfWall, AnimTreeProp, AnimLeverProp, BurstParticles} from '../../engine/kits/dynamic/CanvasProps';\n\n"
        "STRICT COMPONENT SIGNATURE:\n"
        "  export const StorySet: React.FC<{f: number; lf?: number; shot: string; ox: number; oz: number; tod: Tod}> = ({f, lf = f, shot, ox, oz}) => { const t = f / 30; ... };\n"
        "AVAILABLE 3D COMPONENTS inside `<group position={[ox, 0, oz]}>`:\n"
        "  1. `<AnimTreeProp position={[x,0,z]} scale={1} cutProgress={0..1} growProgress={0.1..1} leafColor=\"#16a34a\" />` (fells tree off stump OR sprouts sapling!)\n"
        "  2. `<AnimLeverProp position={[x,0,z]} pullProgress={0..1} labelColor=\"#ef4444\" />` (switches machine handle + red/green beacon!)\n"
        "  3. `<BurstParticles position={[x,y,z]} progress={0..1} color=\"#fde68a\" emissive=\"\" count={6} />` (sawdust, sparks, dirt, steam droplets!)\n"
        "  4. `<ToonPart shape=\"box\"|\"cyl\"|\"sph\"|\"cone\"|\"torus\" color=\"#hex\" position={[x,y,z]} rotation={[rx,ry,rz]} scale={[sx,sy,sz]} emissive=\"#hex\" emissiveIntensity={0.8} />`\n"
        "  5. `<TexturedBoard id=\"...\" kind=\"poster\"|\"newspaper\"|\"chalkboard\"|\"sign\" badge=\"SHORT\" title=\"HEADLINE\" subtitle=\"Detail\" bg=\"#fbf3e0\" fg=\"#241726\" accent=\"#d0532f\" position={[x,y,z]} size={[w,h]} />`\n"
        "  6. `<DialGauge label=\"180°C HEAT\" valueText=\"180°C\" needleFrac={0.2..0.96} position={[x,y,z]} radius={0.48} rimColor=\"#d97706\" />`\n"
        "  7. `<ScreenProp title=\"DEPTH\" metric=\"12KM\" accent=\"#38bdf8\" bg=\"#0f172a\" position={[x,y,z]} size={[0.9,1.25]} />`\n"
        "  8. `<OpenBookProp leftTitle=\"CHAPTER\" rightHeadline=\"TWIST\" position={[x,y,z]} rotation={[0.45,0,0]} scale={0.95} glowColor=\"#fbbf24\" />`\n"
        "  9. `<BookshelfWall position={[x,0,z]} width={3.0} height={3.4} shelves={4} />`\n\n"
        "ACTIVE STORYTELLING RULES (CRITICAL!):\n"
        "- Animate real cause-and-effect state changes INSIDE `switch (shot)` using `lf` per beat (NEVER share the same object across all shots without `switch (shot)`!). Keep `growProgress={1}` on trees being cut, and place ground interactive objects cleanly to the actor's right (`[0.52, 0, -0.32]`). Examples: tree bends/falls at `lf >= 16` + `BurstParticles` sawdust; lever pulls + gauge needle sweeps `0.25 -> 0.95`; drill rig spins faster + magma sparks rise.\n"
        "- NEVER create box/cylinder stand-ins (`x=±0.58`) for characters — real animated characters render automatically!\n"
        "- Keep focal physical interactive objects cleanly reachable at ground/waist (`[0.25, 0, -0.35]` or `[0.18, 0, -0.4]`), and never stack two wall boards/gauges at the exact same `[0, 2.2, -1.35]` coordinate.\n"
        "- NEVER use `TexturedBoard` lazily as your only prop when the beat describes physical action (`cutting a tree`, `digging`, `pulling lever`, `drilling`, `examining rock`).\n\n"
        "ACTOR PLANS (`actor_plans`) SCHEMA:\n"
        "For EACH beat_id map to a list of 1 or 2 actors (matching `cast_count`):\n"
        "  `{\"actor_idx\": 0, \"hand_prop\": \"none|axe|shovel|phone|clipboard|magnifier|wrench|rock|test_tube|book|cash|flashlight|mug|paper|briefcase\", \"path\": [[0, -0.95, 0.25], [18, -0.38, 0.22]], \"seq\": [[0, \"walk\", \"happy\"], [18, \"chop\", \"angry\"]], \"gaze\": \"prop|partner|cam\"}`\n"
        "- Valid acts: `walk|chop|dig|operate|inspect|read|phone|recoil|point|shrug|eureka|present|flex|cross|wave|lookSide|think|talk|bounce|cheer|push|pull|slump|tired|wink|proud|idle`.\n"
        "- Valid exprs: `neutral|happy|fake|sad|smirk|worried|surprised|closed|wink|angry|smug|tired|proud|rage|grin|shock`.\n"
        "- Whenever an actor approaches a prop or tree, move their X path (`[-0.95 -> -0.38]` or `[0.95 -> 0.45]`) during frames `0..18` with `act=\"walk\"` so the rig automatically turns side-profile walking into position, then switch at frame `18` to `chop|dig|operate|inspect|read|recoil`!\n"
        "Return strict JSON: `{\"tsx\": \"import React...\", \"actor_plans\": {\"beat_1\": [...]}}`"
    )

    usr_msg = f"STORY TOPIC: {script.topic}\nBEATS:\n{json.dumps(beat_brief, ensure_ascii=False)}"
    if error_feedback and prev_tsx:
        usr_msg += f"\n\nFIX THIS PREVIOUS TSX/STAGE ISSUE:\n{error_feedback[:900]}\n\nPREVIOUS TSX:\n{prev_tsx[:4000]}"

    router = LLMRouter(settings)
    try:
        data, _prov = router.complete_json(sys_msg, usr_msg)
        raw_tsx = str(data.get("tsx") or "") if isinstance(data, dict) else ""
        tsx = _sanitize_tsx_positions(_extract_tsx(raw_tsx))
        plans = sanitize_actor_plans(data.get("actor_plans") if isinstance(data, dict) else None, script, fb_plans)
        if "export const StorySet" in tsx and "CanvasProps" in tsx and "switch (shot)" in tsx and "return" in tsx:
            return tsx, plans
    except Exception:
        pass
    finally:
        router.close()
    return build_deterministic_story_set_tsx(script, zones_by_beat), fb_plans


def generate_story_set_tsx(
    script: VideoScript,
    zones_by_beat: dict[str, dict[str, Any]],
    settings: Settings | None = None,
    *,
    prev_tsx: str = "",
    error_feedback: str = "",
) -> str:
    """Backwards-compatible wrapper returning the StorySet.tsx source string."""
    tsx, _ = generate_story_plan_and_tsx(
        script, zones_by_beat, settings=settings, prev_tsx=prev_tsx, error_feedback=error_feedback
    )
    return tsx
