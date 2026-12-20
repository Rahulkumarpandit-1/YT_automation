# CreatorOS — AI 3D Explainer & YouTube Shorts Studio

Local-first, zero-mandatory-cost **YouTube Shorts & Documentary Production Studio** built with FastAPI, Three.js GPU rendering, Blender integration, Gemini/Edge TTS, FFmpeg mastering, and YouTube Data/Analytics automation.

Designed to run smoothly on consumer hardware (tested on **Windows 11 · RTX 3050 6 GB VRAM · 24 GB RAM**) using local rendering and open tooling.

---

## Highlights

- **Realistic 3D Explainer Engine (`realistic-3d-explainers`):**
  - Renders vertical **`1080×1920 @ 30 fps`** 3D cutaway Shorts with Three.js inside headless Edge/Chrome (`ANGLE / Direct3D11`).
  - Hybrid workflow combining photoreal anatomy/reference plates with live 3D camera zooms, particle/fluid animation, glowing cutaways, word-highlighted captions, and corner callout tags.
  - Procedural SFX & background music mixed and loudness-normalized to **`~ -14 LUFS`** (true peak `< -1.0 dBFS`).
  - Automated contact-sheet preview (`sheet_*.jpg`) and final QA sheet (`sheet_final.jpg`).
  - YouTube-exact export support: **`h264` · `yuv420p` · `bt709` · `+faststart`**.
- **Interactive Web Studio (`http://127.0.0.1:8010`):**
  - **Daylight Bento Studio** (light mode default) + **Obsidian Precision** dark mode toggle (persisted in `localStorage`, hotkey **`D`**).
  - **Bento KPI Strip** (`Ready Shorts`, `Active Renders`, `3D Explainer`, `Disk & Vault`).
  - **Mode Switcher** directly inside the generator: **`⚡ 3D Explainer`** (fast Three.js template builder) vs **`🎬 Full Pipeline`** (AI Director / Blender / hybrid documentary).
  - **Interactive Keyframe Timeline Filmstrip** with FFmpeg-cached thumbnails, clickable seek, and live synced amber playhead.
  - **Keyboard Shortcuts:** `Space` (play/pause), `←` / `→` (step ±1 frame), `D` (toggle theme).
- **Voice & Alignment:**
  - Supports **Gemini TTS (`Puck`, lively Hinglish/English storytelling)**, unlimited **Edge TTS** voices, and optional local fallbacks.
  - Continuous narration synthesis (natural pacing without word-by-word gaps) plus drift-guarded word timing alignment.
- **Full Production & Growth Pipeline:**
  - `StoryArchitect` → `VisualRouter` → `AssetVault` / `BlenderStages` / `MotionGraphics` / `Realistic3DBridge` → `AnimationEditor` → `QA Gates` → `YouTubePublisher`.
  - Connected YouTube OAuth publishing, scheduling, analytics sync, and channel intelligence (outlier tracking & hook analysis).
  - SQLite checkpointed job store (`JobStore`) and automatic temp redirection (`D:\AIStudio\tmp` when available).

---

## Quickstart (Windows PowerShell)

```powershell
# 1. Install Python dependencies
uv sync --group dev
uv run playwright install chromium

# 2. Install Three.js engine dependencies (for Realistic 3D Explainers)
cd .agents\skills\realistic-3d-explainers\engine
npm ci
cd ..\..\..\..

# 3. Copy env template & add optional API keys
Copy-Item .env.example .env

# 4. Run diagnostics
uv run creatoros doctor
```

### Launch Web Studio

```powershell
uv run creatoros web --host 127.0.0.1 --port 8010
```

Open **`http://127.0.0.1:8010`** in your browser to:
- Generate `9:16` Shorts via **3D Explainer** mode or the **Full Pipeline**
- Preview rendered MP4s with the interactive **6-keyframe timeline filmstrip**
- Inspect automated QA reports, thumbnails, scripts, and per-scene frames
- Publish/schedule directly to YouTube and sync retention analytics

### Realistic 3D Explainer CLI Workflow

```powershell
# Scaffold a vertical 9:16 project
uv run python .agents\skills\realistic-3d-explainers\scripts\new_project.py D:\AIStudio\r3d_projects\my_short --from starter --title "My Short" --vertical

# Render fast preview stills contact sheet
node .agents\skills\realistic-3d-explainers\engine\render.mjs D:\AIStudio\r3d_projects\my_short --scale 0.5 --stills 0.15,2.2,4.0,9.5,16.0 --tag a_
uv run python .agents\skills\realistic-3d-explainers\scripts\sheet.py D:\AIStudio\r3d_projects\my_short --tag a_

# Full 1080x1920 @ 30fps render + SFX/music mix + QA sheet
node .agents\skills\realistic-3d-explainers\engine\render.mjs D:\AIStudio\r3d_projects\my_short --scale 1.0
node .agents\skills\realistic-3d-explainers\engine\audio.mjs D:\AIStudio\r3d_projects\my_short
uv run python .agents\skills\realistic-3d-explainers\scripts\deliver.py D:\AIStudio\r3d_projects\my_short
```

### YouTube Export Mastering (Zero Color Shift)

```powershell
ffmpeg -y -i final.mp4 -c:v libx264 -preset slow -crf 17 `
  -pix_fmt yuv420p -colorspace bt709 -color_primaries bt709 -color_trc bt709 `
  -color_range tv -movflags +faststart -c:a copy final_video.mp4
```

### Tests

```powershell
uv run pytest tests/test_realistic_3d_bridge.py tests/test_m1_reliability_guards.py -q
```

---

## Project Structure

```text
src/creatoros/
  web.py                    # FastAPI Web Studio (Daylight Bento + Dark Mode + Filmstrip + 3D API)
  pipeline.py               # End-to-end VideoFactoryPipeline orchestrator
  realistic_3d_bridge.py    # Bridge to the Three.js realistic-3d-explainers engine
  story_architect.py        # Hook-first story & beat planning
  visual_router.py          # Hybrid media routing (3D, Blender, motion GFX, real footage)
  researcher.py             # Video-first NASA / Wikimedia / Pexels media fetcher
  blender_stages.py         # Reusable Blender 3D stages & cutaway renderers
  animation_editor.py       # FFmpeg composition, transitions, and clip tracking
  tts.py                    # Gemini TTS (Puck) + Edge TTS continuous narration
  aligner.py                # Drift-guarded word/beat timestamp alignment
  qa.py                     # Automated script, asset, motion, and final render QA gates
  youtube_publisher.py      # YouTube OAuth upload, scheduling & metadata management
  config.py                 # Environment config & D:\AIStudio\tmp redirection
.agents/skills/realistic-3d-explainers/
  engine/                   # render.mjs (Three.js GPU capture) & audio.mjs (SFX/music mixer)
  scripts/                  # new_project.py, free_voice.py, sheet.py, deliver.py
  templates/                # starter.html vertical/landscape template
  examples/                 # microwave & wifi reference scenes
tests/                      # Pytest unit & reliability regression suite
```

---

## Environment Variables (`.env`)

Copy `.env.example` to `.env` (never commit `.env`):

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Gemini LLM scriptwriting & Gemini TTS (`Puck`, etc.) |
| `GROQ_API_KEY` / `OPENROUTER_API_KEY` | Optional fallback LLM providers |
| `YOUTUBE_API_KEY` | Optional YouTube Data API v3 key for channel stats & outliers |
| `YOUTUBE_CLIENT_SECRETS_FILE` | Google Desktop OAuth JSON (default `.cache/youtube_client_secret.json`) |
| `PEXELS_API_KEY` | Optional stock B-roll alongside NASA & Wikimedia Commons |

Large binary assets (`assets/models/*.glb`, `*.blend`, `output/`, `*.mp4`, `*.db`, `.venv/`, `node_modules/`) are intentionally excluded via `.gitignore`.
