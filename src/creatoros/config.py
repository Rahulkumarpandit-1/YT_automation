"""Configuration and binary discovery for CreatorOS."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _configure_temp_root() -> Path | None:
    """Keep heavy temp render & model cache dirs (Blender/FFmpeg/GPU/Whisper/HF) on D:\\ when available."""
    d_root = Path(r"D:\AIStudio")
    d_cache = Path(r"D:\CreatorOS_Cache")
    if d_root.exists():
        d_tmp = d_root / "tmp"
        try:
            d_tmp.mkdir(parents=True, exist_ok=True)
            d_tmp_s = str(d_tmp)
            os.environ["TMP"] = d_tmp_s
            os.environ["TEMP"] = d_tmp_s
            tempfile.tempdir = d_tmp_s
            if d_cache.exists() or Path("D:/").exists():
                (d_cache / "hf").mkdir(parents=True, exist_ok=True)
                (d_cache / "whisper").mkdir(parents=True, exist_ok=True)
                (d_cache / "hdri").mkdir(parents=True, exist_ok=True)
                os.environ.setdefault("HF_HOME", str(d_cache / "hf"))
                os.environ.setdefault("TORCH_HOME", str(d_cache / "torch"))
            return d_tmp
        except Exception:
            return None
    return None


_configure_temp_root()


def _discover_binary(explicit: str | None, name: str) -> Path | None:
    """Locate ffmpeg/ffprobe binary from explicit config, PATH, or local Windows install dirs."""
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p

    found = shutil.which(name)
    if found:
        return Path(found)

    exe_name = f"{name}.exe" if os.name == "nt" else name
    local_app = os.environ.get("LOCALAPPDATA")
    candidates: list[Path] = []
    if local_app:
        candidates.extend([
            Path(local_app) / "Programs" / "ffmpeg",
            Path(local_app) / "Microsoft" / "WinGet" / "Packages",
        ])

    for root in candidates:
        if not root.exists():
            continue
        for match in root.rglob(exe_name):
            if match.is_file():
                return match

    if name == "ffmpeg":
        try:
            import imageio_ffmpeg

            exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
            if exe.is_file():
                return exe
        except Exception:
            pass
    return None


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # Optional LLM API keys
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    openrouter_api_key: str = Field(default="", alias="OPENROUTER_API_KEY")
    openrouter_model: str = Field(default="openrouter/free", alias="OPENROUTER_MODEL")
    sarvam_api_key: str = Field(default="", alias="SARVAM_API_KEY")

    # Optional local Ollama
    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="qwen2.5:7b", alias="OLLAMA_MODEL")

    # Optional YouTube Data API v3 key (for Channel Intelligence view/outlier stats)
    youtube_api_key: str = Field(default="", alias="YOUTUBE_API_KEY")
    youtube_client_secrets_file: Path = Field(
        default_factory=lambda: Path.cwd() / ".cache" / "youtube_client_secret.json",
        alias="YOUTUBE_CLIENT_SECRETS_FILE",
    )
    youtube_category_id: str = "28"  # Science & Technology

    # Optional stock video & free 3D GLB asset APIs
    pexels_api_key: str = Field(default="", alias="PEXELS_API_KEY")
    poly_pizza_api_key: str = Field(default="", alias="POLY_PIZZA_API_KEY")
    sketchfab_api_token: str = Field(default="", alias="SKETCHFAB_API_TOKEN")
    meshy_api_key: str = Field(default="", alias="MESHY_API_KEY")

    # Optional explicit ffmpeg/ffprobe paths
    creatoros_ffmpeg_bin: str = Field(default="", alias="CREATOROS_FFMPEG_BIN")
    creatoros_ffprobe_bin: str = Field(default="", alias="CREATOROS_FFPROBE_BIN")

    # Paths
    workspace_dir: Path = Field(default_factory=lambda: Path.cwd())
    db_path: Path = Field(default_factory=lambda: Path.cwd() / "creatoros.db")
    cache_dir: Path = Field(default_factory=lambda: Path.cwd() / ".cache")
    output_dir: Path = Field(default_factory=lambda: Path.cwd() / "output")

    # Voice & audio settings
    gemini_tts_model: str = Field(default="gemini-3.1-flash-tts-preview", alias="GEMINI_TTS_MODEL")
    gemini_tts_voice: str = Field(default="Puck", alias="GEMINI_TTS_VOICE")
    default_language: Literal["hi", "hinglish", "en"] = Field(default="hinglish", alias="CREATOROS_LANGUAGE")
    kokoro_voice: str = "am_michael"
    kokoro_speed: float = 1.12
    target_lufs: float = -14.0
    ambient_volume_db: float = -18.0

    # Video defaults
    default_aspect_ratio: Literal["9:16", "16:9"] = "9:16"
    default_visual_style: Literal["ricks_v11", "cartoon", "remotion_kit", "documentary"] = "ricks_v11"
    default_fps: int = 30
    animate_on_twos: bool = True
    render_quality: Literal["fast", "balanced", "rich"] = Field(default="balanced", alias="CREATOROS_RENDER_QUALITY")
    # Opt in to the kit's GPU renderer (render_gpu.mjs, ~5-8x faster than software WebGL). Falls back to software if no GPU.
    gpu_render: bool = Field(default=False, alias="CREATOROS_GPU_RENDER")
    whisper_model_size: str = "small"
    hook_max_words_en: int = 10
    hook_max_words_hi: int = 12

    def hook_word_limit(self, language: str = "en") -> int:
        return self.hook_max_words_hi if (language or "en").strip().lower() in ("hi", "hinglish") else self.hook_max_words_en

    @property
    def models_dir(self) -> Path:
        return self.cache_dir / "models"

    @property
    def sfx_dir(self) -> Path:
        return self.cache_dir / "sfx"

    @property
    def hdri_dir(self) -> Path:
        d = Path(r"D:\CreatorOS_Cache\hdri")
        return d if d.exists() or Path("D:/").exists() else (self.cache_dir / "hdri")

    @property
    def whisper_cache_dir(self) -> Path:
        d = Path(r"D:\CreatorOS_Cache\whisper")
        return d if d.exists() or Path("D:/").exists() else (self.cache_dir / "whisper")

    @property
    def youtube_token_file(self) -> Path:
        return self.cache_dir / "youtube_token.json"

    def resolve_fonts_dir(self) -> Path | None:
        p = Path(__file__).resolve().parents[2] / "assets" / "fonts"
        return p if p.exists() and any(p.glob("*.ttf")) else None

    def resolve_ffmpeg(self) -> Path:
        path = _discover_binary(self.creatoros_ffmpeg_bin or None, "ffmpeg")
        if path is None:
            raise FileNotFoundError(
                "ffmpeg not found. Install FFmpeg or set CREATOROS_FFMPEG_BIN in .env."
            )
        return path

    def resolve_ffprobe(self) -> Path:
        path = _discover_binary(self.creatoros_ffprobe_bin or None, "ffprobe")
        if path is None:
            raise FileNotFoundError(
                "ffprobe not found. Install FFmpeg or set CREATOROS_FFPROBE_BIN in .env."
            )
        return path

    def dimensions(self, aspect_ratio: Literal["9:16", "16:9"] | None = None) -> tuple[int, int]:
        ratio = aspect_ratio or self.default_aspect_ratio
        return (1080, 1920) if ratio == "9:16" else (1920, 1080)
