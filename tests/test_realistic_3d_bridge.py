from __future__ import annotations

from pathlib import Path

from creatoros.realistic_3d_bridge import (
    create_realistic_3d_project,
    is_realistic_3d_ready,
    list_realistic_3d_templates,
    read_project_summary,
)


def test_realistic_3d_engine_ready() -> None:
    status = is_realistic_3d_ready()
    assert status["ready"] is True, f"Engine not ready: {status}"
    assert status["three_installed"] is True
    assert status["render_mjs"] is True
    assert status["audio_mjs"] is True
    assert status["browser"]


def test_realistic_3d_templates_available() -> None:
    templates = list_realistic_3d_templates()
    assert "starter" in templates
    assert "wifi" in templates
    assert "microwave" in templates


def test_create_vertical_starter_project(tmp_path: Path) -> None:
    dest = tmp_path / "r3d_vert_test"
    out = create_realistic_3d_project(dest, title="Hole in Plane Window", template="starter", vertical=True, force=True)
    shot = out / "shot.html"
    assert shot.exists()
    html = shot.read_text(encoding="utf-8")
    assert "width: 1080, height: 1920," in html
    assert "<title>Hole in Plane Window</title>" in html
    summary = read_project_summary(out)
    assert summary["has_shot_html"] is True
    assert summary["has_final_mp4"] is False
