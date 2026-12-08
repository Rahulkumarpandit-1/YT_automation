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


def build_deterministic_story_set_tsx(
    script: VideoScript,
    zones_by_beat: dict[str, dict[str, Any]],
) -> str:
    """Fallback guaranteed-valid TSX rendering Canvas2D story headlines, gauges, books, or screens per beat."""
    blocks: list[str] = []
    for i, sb in enumerate(script.beats):
        bid = sb.beat_id
        objs = [str(o).lower() for o in (sb.story_objects or [])]
        blob = f"{sb.narration} {sb.caption} {' '.join(objs)}".lower()
        title_txt = (sb.headline or sb.caption or sb.narration[:28] or "STORY").replace('"', "'")[:36]
        stat_val = (sb.stat_value or "").replace('"', "'")[:12]
        stat_lbl = (sb.stat_label or "").replace('"', "'")[:14]

        elems: list[str] = []
        if any(w in blob for w in ("book", "page", "library", "kitab", "panna")):
            elems.append(
                f'<OpenBookProp leftTitle="ARCHIVE" rightHeadline={json.dumps(title_txt[:28])} position={{[0, 0.92, -0.95]}} rotation={{[0.48, 0, 0]}} scale={{0.95}} glowColor="#fbbf24" />'
            )
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="newspaper" badge="MISSING ISSUE" title={json.dumps(title_txt)} position={{[0, 2.35, -1.6]}} size={{[1.55, 0.92]}} />'
            )
        elif any(w in blob for w in ("temp", "180", "heat", "pressure", "bar", "gauge", "depth", "km", "meter")):
            lbl = stat_lbl or ("HEAT" if "heat" in blob or "180" in blob else "DEPTH")
            val = stat_val or ("180°C" if "180" in blob else "12KM")
            elems.append(
                f'<DialGauge label={json.dumps(lbl)} valueText={json.dumps(val)} needleFrac={{0.78 + Math.sin(t * 4) * 0.14}} position={{[0, 2.3, -1.45]}} radius={{0.52}} />'
            )
        elif any(w in blob for w in ("phone", "screen", "monitor", "call", "alert", "tv", "computer")):
            elems.append(
                f'<ScreenProp title={json.dumps(stat_lbl or "LIVE ALERT")} metric={json.dumps(stat_val or "ALERT")} position={{[0, 2.25, -1.5]}} size={{[0.95, 1.35]}} />'
            )
        elif any(w in blob for w in ("news", "poster", "headline", "notice", "sign", "contract", "bill")):
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="newspaper" title={json.dumps(title_txt)} subtitle={json.dumps(stat_val)} position={{[0, 2.35, -1.55]}} size={{[1.55, 0.95]}} />'
            )
        elif stat_val:
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="sign" badge={json.dumps(stat_lbl or "FACT")} title={json.dumps(stat_val)} subtitle={json.dumps(title_txt[:28])} position={{[0, 2.45, -1.55]}} size={{[1.45, 0.85]}} />'
            )
        else:
            elems.append(
                f'<TexturedBoard id={json.dumps(bid)} kind="poster" badge={json.dumps(f"SCENE {i + 1}")} title={json.dumps(title_txt)} position={{[0, 2.45, -1.6]}} size={{[1.48, 0.85]}} />'
            )

        blocks.append(f"      case {json.dumps(bid)}: return (<>{''.join(elems)}</>);")

    return (
        "import React from 'react';\n"
        "import type {Tod} from '../../engine/look/look';\n"
        "import {ToonPart, TexturedBoard, DialGauge, ScreenProp, OpenBookProp, BookshelfWall} from '../../engine/kits/dynamic/CanvasProps';\n"
        "export const StorySet: React.FC<{f: number; shot: string; ox: number; oz: number; tod: Tod}> = ({f, shot, ox, oz}) => {\n"
        "  const t = f / 30;\n"
        "  const body = (() => {\n"
        "    switch (shot) {\n"
        + "\n".join(blocks)
        + "\n      default: return null;\n    }\n  })();\n"
        "  if (!body) return null;\n"
        "  return <group position={[ox, 0, oz]}>{body}</group>;\n"
        "};\n"
    )


def generate_story_set_tsx(
    script: VideoScript,
    zones_by_beat: dict[str, dict[str, Any]],
    settings: Settings | None = None,
    *,
    prev_tsx: str = "",
    error_feedback: str = "",
) -> str:
    """Use the LLM (Groq/Gemini) as a Three.js Scene Architect to write bespoke StorySet.tsx for this script.

    Generates rich multi-part Three.js hero objects + Canvas2D newspapers/gauges/books/screens positioned
    relative to each beat's `[ox, 0, oz]` stage without ever blocking the characters at `x = ±0.58, z = 0..0.3`.
    """
    if settings is None or (not settings.groq_api_key and not settings.gemini_api_key and not settings.openrouter_api_key):
        return build_deterministic_story_set_tsx(script, zones_by_beat)

    # Unit tests or tiny fake keys skip live external TSX network calls
    if settings.gemini_api_key and len(settings.gemini_api_key) < 25 and not settings.groq_api_key:
        return build_deterministic_story_set_tsx(script, zones_by_beat)

    beat_brief = [
        {
            "beat_id": b.beat_id,
            "narration": b.narration,
            "headline": b.headline,
            "stat_value": b.stat_value,
            "stat_label": b.stat_label,
            "zone": zones_by_beat.get(b.beat_id, {}).get("zone", "room"),
            "roomKind": zones_by_beat.get(b.beat_id, {}).get("roomKind", "none"),
            "outdoorKind": zones_by_beat.get(b.beat_id, {}).get("outdoorKind", "none"),
            "story_objects": b.story_objects,
            "action": b.action,
        }
        for b in script.beats
    ]

    sys_msg = (
        "You are an expert SegmentZero / Three.js + Remotion 3D Technical Artist.\n"
        "Write ONE valid TypeScript React file (`StorySet.tsx`) that renders bespoke story-specific 3D objects, Canvas2D signs, dials, books, machines, or props FOR EACH BEAT of the script!\n"
        "STRICT IMPORTS (use ONLY these exact imports, NOTHING else!):\n"
        "  import React from 'react';\n"
        "  import type {Tod} from '../../engine/look/look';\n"
        "  import {ToonPart, TexturedBoard, DialGauge, ScreenProp, OpenBookProp, BookshelfWall} from '../../engine/kits/dynamic/CanvasProps';\n\n"
        "STRICT COMPONENT API:\n"
        "- Export EXACTLY: `export const StorySet: React.FC<{f: number; shot: string; ox: number; oz: number; tod: Tod}> = ({f, shot, ox, oz}) => { const t = f / 30; ... };`\n"
        "- Available components inside `<group position={[ox, 0, oz]}>`:\n"
        "  1. `<ToonPart shape=\"box\"|\"cyl\"|\"sph\"|\"cone\"|\"torus\" color=\"#hex\" position={[x,y,z]} rotation={[rx,ry,rz]} scale={[sx,sy,sz]} emissive=\"#hex\" emissiveIntensity={0.8} />`\n"
        "  2. `<TexturedBoard id=\"...\" kind=\"poster\"|\"newspaper\"|\"chalkboard\"|\"sign\" badge=\"SHORT\" title=\"CRISP HEADLINE\" subtitle=\"Detail\" bg=\"#fbf3e0\" fg=\"#241726\" accent=\"#d0532f\" position={[x,y,z]} rotation={[rx,ry,rz]} size={[w,h]} />`\n"
        "  3. `<DialGauge label=\"180°C HEAT\" valueText=\"180°C\" needleFrac={0.2..0.95} position={[x,y,z]} radius={0.48} rimColor=\"#d97706\" />`\n"
        "  4. `<ScreenProp title=\"DEPTH\" metric=\"12KM\" accent=\"#38bdf8\" bg=\"#0f172a\" position={[x,y,z]} size={[0.9,1.25]} />`\n"
        "  5. `<OpenBookProp leftTitle=\"CHAPTER 9\" rightHeadline=\"MISSING TODAY!\" position={[x,y,z]} rotation={[0.45,0,0]} scale={0.95} glowColor=\"#fbbf24\" />`\n"
        "  6. `<BookshelfWall position={[x,0,z]} width={3.0} height={3.4} shelves={4} />`\n\n"
        "SPATIAL LAYOUT RULES (CRITICAL — ZERO BLOCKED FACES OR OVERLAPS!):\n"
        "- Camera looks from `+z` toward `z = 0`. Real animated characters are rendered automatically around `x = ±0.58`, `y = 0..1.5`, `z = 0..0.3` — NEVER create box/cylinder placeholder stand-ins for characters!\n"
        "- Put tall focal props/signs/gauges centered BEHIND or ABOVE the cast (`x = 0`, `y = 2.0..2.5`, `z = -1.55..-1.25`) OR waist-high center-table objects (`x = 0`, `y = 0.35..0.95`, `z = -0.85..-0.55`). Never stack two displays at the same `[x, y]`; place a second display side-by-side (`x = -0.85` / `+0.85`).\n"
        "- Animate props cleanly with `t = f / 30` (rotating drills, pulsing magma glow, sweeping gauge needle, flying sparks, floating page!).\n"
        "- NEVER invent custom Hooks (`useMemo`, `useState`) or raw `new THREE...` calls inside switch cases. Return pure JSX inside `switch (shot)`!\n"
        "Return a JSON object with a single key `tsx` containing the complete TypeScript React source code: `{\"tsx\": \"import React...\"}`."
    )

    usr_msg = f"STORY TOPIC: {script.topic}\nBEATS:\n{json.dumps(beat_brief, ensure_ascii=False)}"
    if error_feedback and prev_tsx:
        usr_msg += f"\n\nFIX THIS PREVIOUS TSX COMPILER/RUNTIME ERROR:\n{error_feedback[:900]}\n\nPREVIOUS TSX:\n{prev_tsx[:4000]}"

    router = LLMRouter(settings)
    try:
        data, _prov = router.complete_json(sys_msg, usr_msg)
        raw_tsx = str(data.get("tsx") or "") if isinstance(data, dict) else ""
        tsx = _extract_tsx(raw_tsx)
        if "export const StorySet" in tsx and "CanvasProps" in tsx and "return" in tsx:
            return tsx
    except Exception:
        pass
    finally:
        router.close()
    return build_deterministic_story_set_tsx(script, zones_by_beat)
