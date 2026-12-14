"""Loud quality-fallback tracking.

The V1.1 pipeline has several places where it quietly swaps in a simpler result
(no LLM key, bad LLM JSON/JS, syntax error, GPU missing). The job still "succeeds",
but the video is generic. This module records every such downgrade so it can be
written to ``fallbacks.json`` and used to block auto-publishing.
"""
from __future__ import annotations

import contextvars
import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger("creatoros.fallbacks")

MAJOR = "major"  # visibly lowers quality -> blocks auto-publish
MINOR = "minor"  # worth knowing, does not block


@dataclass
class FallbackEvent:
    stage: str
    reason: str
    severity: str = MAJOR
    detail: str = ""


_events: contextvars.ContextVar[list[FallbackEvent] | None] = contextvars.ContextVar(
    "creatoros_fallback_events", default=None
)


def begin_collection() -> list[FallbackEvent]:
    """Start (or restart) collecting fallback events for the current job/context."""
    lst: list[FallbackEvent] = []
    _events.set(lst)
    return lst


def record_fallback(stage: str, reason: str, *, severity: str = MAJOR, detail: str = "") -> FallbackEvent:
    """Record a downgrade. Always logs; stores it when a collection is active."""
    ev = FallbackEvent(stage=stage, reason=reason, severity=severity, detail=(detail or "")[:400])
    log.warning("FALLBACK [%s] %s (%s) %s", severity, stage, reason, ev.detail)
    lst = _events.get()
    if lst is not None:
        lst.append(ev)
    return ev


def current_events() -> list[FallbackEvent]:
    return list(_events.get() or [])


def write_report(path: Path, events: list[FallbackEvent] | None = None) -> dict[str, Any]:
    evs = list(events) if events is not None else current_events()
    report = {
        "count": len(evs),
        "major": sum(1 for e in evs if e.severity == MAJOR),
        "events": [asdict(e) for e in evs],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def load_report(path: Path) -> list[FallbackEvent]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[FallbackEvent] = []
    for e in data.get("events", []):
        if isinstance(e, dict) and e.get("stage") and e.get("reason"):
            out.append(
                FallbackEvent(
                    stage=str(e["stage"]),
                    reason=str(e["reason"]),
                    severity=str(e.get("severity", MAJOR)),
                    detail=str(e.get("detail", "")),
                )
            )
    return out


def blocker_messages(events: list[FallbackEvent]) -> list[str]:
    """Human-readable publish blockers for MAJOR fallbacks (deduplicated)."""
    msgs: list[str] = []
    for e in events:
        if e.severity != MAJOR:
            continue
        msg = f"Quality fallback in '{e.stage}': {e.reason} - output is generic until this is fixed."
        if msg not in msgs:
            msgs.append(msg)
    return msgs


def apply_to_review(review: Any, events: list[FallbackEvent]) -> bool:
    """Mutate a ProductionReviewReport: add blockers and withdraw approval. Returns True if changed."""
    msgs = blocker_messages(events)
    if not msgs:
        return False
    for m in msgs:
        if m not in review.blockers:
            review.blockers.append(m)
    review.approved_for_publish = False
    if getattr(review, "verdict", "") == "PUBLISH_APPROVED":
        review.verdict = "NEEDS_UPGRADE"
    return True
