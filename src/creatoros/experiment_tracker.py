"""Controlled 6-video experiment tracker for CreatorOS (`content_experiments` table).

Keeps Pillar 1 (Human Body Mysteries) fixed with consistent voice (`Puck 1.00x`) and
3D cutaway style while measuring each video at matched age checkpoints (`24h / 72h / 7d`).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BODY_MYSTERIES_BATCH = "body_mysteries_exp_01"

DEFAULT_SIX_EXPERIMENTS: tuple[dict[str, str], ...] = (
    {
        "experiment_id": "exp01_wrinkled_fingers",
        "topic": "Paani Mein Ungliyan Sikud Kyun Jaati Hain? (3D Anatomy)",
        "main_curiosity": "An unexpected nervous-system grip response — NOT water soaking skin",
        "target_duration_band": "22-28s",
        "primary_variable": "baseline_body_mystery_24s",
    },
    {
        "experiment_id": "exp02_eye_twitch",
        "topic": "Aankh Achanak Kyun Fadfadati Hai? (3D Nerve Cutaway)",
        "main_curiosity": "A familiar mystery — tiny eyelid muscle misfiring (myokymia)",
        "target_duration_band": "22-28s",
        "primary_variable": "familiar_relatable_symptom",
    },
    {
        "experiment_id": "exp03_cant_tickle_yourself",
        "topic": "Khud Ko Gudgudi Kyun Nahi Hoti? (3D Brain Test)",
        "main_curiosity": "Self-testable brain prediction cancellation inside the cerebellum",
        "target_duration_band": "22-28s",
        "primary_variable": "instant_self_test_shareability",
    },
    {
        "experiment_id": "exp04_recorded_voice",
        "topic": "Apni Awaaz Recording Mein Ajeeb Kyun Lagti Hai? (3D Ear & Skull)",
        "main_curiosity": "Personal shock — bone conduction inside skull vs air conduction",
        "target_duration_band": "22-28s",
        "primary_variable": "personal_validation_hook",
    },
    {
        "experiment_id": "exp05_brain_freeze",
        "topic": "Thandi Cheez Khaane Se Brain Freeze Kyun Hota Hai? (3D Cutaway)",
        "main_curiosity": "Everyday physical reaction — blood vessels & trigeminal nerve alarm",
        "target_duration_band": "30-36s",
        "primary_variable": "duration_test_30_36s_only_if_earned",
    },
    {
        "experiment_id": "exp06_sleep_jerk",
        "topic": "Sote Waqt Achanak Body Jhatka Kyun Maarti Hai? (Hypnic Jerk 3D)",
        "main_curiosity": "Surprising universal experience — falling sensation during sleep transition",
        "target_duration_band": "30-36s",
        "primary_variable": "duration_test_30_36s_only_if_earned",
    },
)


def ensure_experiments_schema(db_path: Path | str) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS content_experiments (
                experiment_id TEXT PRIMARY KEY,
                batch_name TEXT NOT NULL,
                pillar TEXT NOT NULL,
                topic TEXT NOT NULL,
                main_curiosity TEXT NOT NULL,
                target_duration_band TEXT NOT NULL,
                primary_variable TEXT NOT NULL,
                voice_locked TEXT NOT NULL DEFAULT 'Puck 1.00x',
                style_locked TEXT NOT NULL DEFAULT '3d_cutaway_dark_studio',
                status TEXT NOT NULL DEFAULT 'PLANNED',
                youtube_video_id TEXT,
                script_score REAL,
                notes TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.commit()
    finally:
        conn.close()


def seed_six_body_mystery_experiments(db_path: Path | str) -> int:
    """Idempotently seed the 6 Pillar-1 Human Body Mysteries experiments."""
    ensure_experiments_schema(db_path)
    now = datetime.now(timezone.utc).isoformat()
    inserted = 0
    conn = sqlite3.connect(str(db_path))
    try:
        for exp in DEFAULT_SIX_EXPERIMENTS:
            cur = conn.execute(
                """INSERT OR IGNORE INTO content_experiments (
                    experiment_id, batch_name, pillar, topic, main_curiosity,
                    target_duration_band, primary_variable, voice_locked, style_locked,
                    status, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    exp["experiment_id"],
                    BODY_MYSTERIES_BATCH,
                    "human_body_mysteries",
                    exp["topic"],
                    exp["main_curiosity"],
                    exp["target_duration_band"],
                    exp["primary_variable"],
                    "Puck 1.00x",
                    "3d_cutaway_dark_studio",
                    "PLANNED",
                    now,
                    now,
                ),
            )
            inserted += cur.rowcount
        conn.commit()
    finally:
        conn.close()
    return inserted


def list_experiments(db_path: Path | str, batch_name: str = BODY_MYSTERIES_BATCH) -> list[dict[str, Any]]:
    ensure_experiments_schema(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM content_experiments WHERE batch_name = ? ORDER BY experiment_id",
            (batch_name,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
