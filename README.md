# CreatorOS — AI YouTube Content Creation System

Autonomous, grounded YouTube Shorts & Long-Form production pipeline with Channel Intelligence and a FastAPI Web Studio.

## Quickstart

```powershell
uv sync --group dev
uv run playwright install chromium
uv run creatoros doctor
```

### 1. Launch the Web Studio (Recommended)

```powershell
uv run creatoros web
```
Open `http://127.0.0.1:8000` in your browser to:
- Generate new `9:16` Shorts or `16:9` videos from a topic
- Watch rendered MP4 previews, inspect thumbnails, scripts, citations, and QA reports
- Sync benchmark YouTube channels, inspect learned playbook rules, and turn discovered topics into videos in 1 click

### 2. CLI Usage

```powershell
# Generate a single Short from a topic
uv run creatoros create "Tacoma Narrows Bridge"

# Sync a benchmark channel and extract strategy patterns + original topic ideas
uv run creatoros intel-sync "@RealEngineering" --max-videos 10
uv run creatoros topics

# Check recent jobs or resume an interrupted job
uv run creatoros status
uv run creatoros retry <job_id>

# Phase 4: YouTube OAuth upload, Analytics sync & Daily automation
uv run creatoros yt-auth
uv run creatoros upload <job_id> --privacy private
uv run creatoros analytics-sync
uv run creatoros run-daily --upload-private
```

## Optional API Keys & OAuth (`.env`)

Copy `.env.example` to `.env`:
- `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` — LLM scriptwriting, critic pass & channel intelligence (falls back to local Ollama or deterministic grounded template if unset)
- `YOUTUBE_API_KEY` — YouTube Data API v3 key (optional; unlocks view counts & outlier multipliers—without it, official YouTube RSS feeds + `youtube-transcript-api` still work)
- `YOUTUBE_CLIENT_SECRETS_FILE` — path to Google Desktop OAuth 2.0 client JSON (default `.cache/youtube_client_secret.json`) for `yt-auth`, `upload`, and `analytics-sync`
- `PEXELS_API_KEY` — optional stock B-roll videos alongside Wikipedia, Wikimedia Commons, and NASA Media API
