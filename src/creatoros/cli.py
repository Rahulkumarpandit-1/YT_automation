"""Typer CLI entry point for CreatorOS Milestone 1."""

from __future__ import annotations

import shutil

import typer
from rich.console import Console
from rich.table import Table

from creatoros.analytics import YouTubeAnalyticsSync
from creatoros.config import Settings
from creatoros.db import IntelStore, JobStore
from creatoros.ffmpeg_utils import supports_nvenc
from creatoros.intel import ChannelIntelligence
from creatoros.llm import LLMRouter, is_whatif_topic, suggest_original_topics
from creatoros.models import AspectRatio, Language, PublishStatus, StoryMode, VisualStyle
from creatoros.pipeline import VideoFactoryPipeline
from creatoros.scheduler import (
    BackgroundSchedulerThread,
    DailyAutomationRunner,
    install_windows_background_autopilot,
    run_due_cycles,
    uninstall_windows_background_autopilot,
)
from creatoros.youtube_publisher import YouTubePublisher, load_youtube_credentials

app = typer.Typer(help="CreatorOS — Autonomous AI YouTube Video Factory (Milestone 1)")
console = Console()


@app.command()
def doctor() -> None:
    """Check FFmpeg, GPU/NVENC, Playwright, LLM providers, and audio packages."""
    settings = Settings()
    table = Table(title="CreatorOS Environment Diagnostics")
    table.add_column("Check", style="cyan")
    table.add_column("Status", style="green")
    table.add_column("Details")

    try:
        ff = settings.resolve_ffmpeg()
        has_nvenc = supports_nvenc(ff)
        table.add_row("FFmpeg", "OK", f"{ff} (NVENC: {'yes' if has_nvenc else 'no, using libx264'})")
    except FileNotFoundError as exc:
        table.add_row("FFmpeg", "[red]MISSING[/red]", str(exc))

    try:
        fp = settings.resolve_ffprobe()
        table.add_row("FFprobe", "OK", str(fp))
    except FileNotFoundError as exc:
        table.add_row("FFprobe", "[red]MISSING[/red]", str(exc))

    nvidia = shutil.which("nvidia-smi")
    table.add_row("NVIDIA GPU", "OK" if nvidia else "CPU-ONLY", nvidia or "nvidia-smi not found")

    gw = LLMRouter(settings)
    try:
        providers = gw.available_providers()
    finally:
        gw.close()
    table.add_row(
        "LLM API Keys",
        "OK" if providers else "TEMPLATE/OLLAMA",
        ", ".join(providers) if providers else "No API keys in .env (uses grounded fallback or local Ollama)",
    )

    for pkg in ("kokoro_onnx", "faster_whisper", "playwright", "soundfile"):
        try:
            __import__(pkg)
            table.add_row(f"Package: {pkg}", "OK", "Installed")
        except ImportError as exc:
            table.add_row(f"Package: {pkg}", "[red]MISSING[/red]", str(exc))

    console.print(table)


@app.command()
def create(
    topic: str = typer.Argument("auto", help="Topic string, or 'auto' to pick an original story automatically."),
    aspect: AspectRatio = typer.Option(AspectRatio.SHORTS, "--aspect", help="Target aspect ratio: 9:16 or 16:9."),
    style: VisualStyle = typer.Option(VisualStyle.CARTOON, "--style", help="Visual engine: cartoon (default for Shorts) or documentary."),
    story_mode: StoryMode = typer.Option(
        StoryMode.AUTO,
        "--story-mode",
        help="Story mode: auto (viral mix), comedy_skit, horror, movie_series, twist_story, mystery, whatif, true_story, custom.",
    ),
    lang: Language = typer.Option(Language.HINGLISH, "--lang", help="Generation & narration language: hinglish (default), hi, or en."),
    voice: str = typer.Option("Puck", "--voice", help="Gemini voice actor: Puck, Fenrir, Orus, Charon, Aoede, Kore."),
    script_text: str | None = typer.Option(None, "--script", help="Provide your own custom script text directly."),
    script_file: str | None = typer.Option(None, "--script-file", help="Path to a .txt file containing your custom script."),
    preserve_exact: bool = typer.Option(True, "--exact-words/--polish-script", help="Keep your custom script's exact spoken words unchanged."),
    ai_director: bool = typer.Option(True, "--ai-director/--zero-token-director", help="Use Gemini to choreograph cameras/NPCs for custom script, or 0-token local director."),
    require_llm: bool = typer.Option(False, "--require-llm", help="Fail instead of falling back to grounded template."),
) -> None:
    """Create a complete video from a topic string, 'auto' topic, or your own custom script."""
    from pathlib import Path

    settings = Settings()
    loaded_script = script_text
    if script_file:
        loaded_script = Path(script_file).read_text(encoding="utf-8")
    if loaded_script and loaded_script.strip():
        story_mode = StoryMode.CUSTOM
        if topic.strip().lower() in ("", "auto"):
            topic = loaded_script.strip().splitlines()[0][:60]
    elif topic.strip().lower() in ("", "auto"):
        past = {j.topic for j in JobStore(settings.db_path).list_jobs(limit=100)}
        pick_mode = story_mode.value
        topic = suggest_original_topics(settings, exclude_topics=past, count=1, story_mode=pick_mode, language=lang.value)[0]
        if story_mode == StoryMode.AUTO:
            story_mode = StoryMode.WHATIF if is_whatif_topic(topic) else StoryMode.TWIST_STORY
    pipeline = VideoFactoryPipeline(settings)
    console.print(f"[bold cyan]Starting CreatorOS ({style.value}/{story_mode.value}/{lang.value}) pipeline[/bold cyan] for topic: [bold]{topic}[/bold]")

    job, script, qa = pipeline.run(
        topic,
        aspect_ratio=aspect,
        visual_style=style,
        story_mode=story_mode,
        language=lang,
        voice=voice,
        custom_script=loaded_script,
        preserve_exact_script=preserve_exact,
        use_llm_director=ai_director,
        allow_template_fallback=not require_llm,
    )

    console.print(f"\n[bold]Job ID:[/bold] {job.job_id}")
    console.print(f"[bold]Status:[/bold] {job.status.value}")
    console.print(f"[bold]LLM Provider:[/bold] {script.llm_provider_used} | [bold]Words:[/bold] {script.total_words}")
    console.print(f"[bold]Title #1:[/bold] {script.title_candidates[0]}")
    console.print(f"[bold]Output MP4:[/bold] {qa.video_path}")

    qa_table = Table(title="Automated QA Report")
    qa_table.add_column("Check")
    qa_table.add_column("Result")
    qa_table.add_column("Detail")
    for c in qa.checks:
        badge = "[green]PASS[/green]" if c.passed else "[red]FAIL[/red]"
        qa_table.add_row(c.name, badge, c.detail)
    console.print(qa_table)


@app.command()
def status(limit: int = typer.Option(15, "--limit", help="Number of recent jobs to show.")) -> None:
    """List recent CreatorOS pipeline jobs."""
    store = JobStore(Settings().db_path)
    jobs = store.list_jobs(limit=limit)
    table = Table(title="CreatorOS Jobs")
    table.add_column("Job ID")
    table.add_column("Status")
    table.add_column("Aspect")
    table.add_column("Topic")
    table.add_column("Output")
    for j in jobs:
        table.add_row(j.job_id, j.status.value, j.aspect_ratio.value, j.topic[:40], j.output_video_path or "-")
    console.print(table)


@app.command()
def retry(
    job_id: str = typer.Argument(..., help="Existing job_id to resume from its last completed stage."),
    require_llm: bool = typer.Option(False, "--require-llm"),
) -> None:
    """Resume an incomplete or failed job from cached stage outputs."""
    pipeline = VideoFactoryPipeline(Settings())
    job, script, qa = pipeline.run("", job_id=job_id, allow_template_fallback=not require_llm)
    console.print(f"Resumed {job.job_id}: {job.status.value} -> {qa.video_path}")


@app.command("intel-sync")
def intel_sync(
    channel: str = typer.Argument(..., help="Benchmark YouTube @handle, channel URL, or UC... ID."),
    max_videos: int = typer.Option(12, "--max-videos", help="Recent uploads to inspect."),
    no_transcripts: bool = typer.Option(False, "--no-transcripts", help="Skip transcript hook extraction."),
) -> None:
    """Sync a benchmark channel and optionally extract strategy patterns + topic backlog."""
    settings = Settings()
    intel = ChannelIntelligence(settings)
    ch, videos = intel.sync_channel(channel, max_videos=max_videos, fetch_transcripts=not no_transcripts)
    console.print(f"[bold green]Synced:[/bold green] {ch.title} ({ch.channel_id}) — {len(videos)} videos")
    patterns, ideas = intel.generate_insights()
    console.print(f"[bold cyan]Extracted:[/bold cyan] {len(patterns)} playbook patterns, {len(ideas)} topic ideas")


@app.command()
def topics(limit: int = typer.Option(15, "--limit")) -> None:
    """Show discovered topic ideas in the backlog."""
    store = IntelStore(Settings().db_path)
    items = store.list_topics(limit=limit)
    table = Table(title="CreatorOS Topic Backlog")
    table.add_column("ID")
    table.add_column("Score")
    table.add_column("Status")
    table.add_column("Topic")
    table.add_column("Angle")
    for t in items:
        table.add_row(t.topic_id, f"{t.score:.2f}", t.status.value, t.topic[:40], t.angle[:50])
    console.print(table)


@app.command()
def web(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
) -> None:
    """Launch the CreatorOS Web Studio dashboard."""
    import logging
    import uvicorn

    from creatoros.web import create_app

    class _QuietPollFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            msg = record.getMessage()
            return not any(p in msg and '" 200' in msg for p in ('"GET /api/jobs ', '"GET /api/health ', '"GET /api/publish/status '))

    logging.getLogger("uvicorn.access").addFilter(_QuietPollFilter())
    console.print(f"[bold cyan]CreatorOS Web Studio running at[/bold cyan] http://{host}:{port}")
    uvicorn.run(create_app(Settings()), host=host, port=port, log_level="info")


@app.command("yt-auth")
def yt_auth() -> None:
    """Authorize CreatorOS with your YouTube channel via OAuth 2.0 (saves token locally)."""
    settings = Settings()
    try:
        load_youtube_credentials(settings, interactive=True)
    except FileNotFoundError as exc:
        console.print(f"[bold red]Setup required:[/bold red] {exc}")
        raise typer.Exit(code=1)
    console.print(f"[bold green]OAuth authorized.[/bold green] Token cached at {settings.youtube_token_file}")


@app.command()
def upload(
    job_id: str = typer.Argument(..., help="QA_PASSED job_id to upload to YouTube."),
    privacy: PublishStatus = typer.Option(PublishStatus.PRIVATE, "--privacy", help="private (default), unlisted, or public."),
    publish_at: str = typer.Option("", "--publish-at", help="Optional RFC3339 scheduled publish time (requires private)."),
) -> None:
    """Upload a QA-passed video and thumbnail to YouTube via OAuth."""
    rec = YouTubePublisher(Settings()).upload_job(
        job_id,
        privacy_status=privacy,
        scheduled_publish_at=publish_at or None,
    )
    console.print(
        f"[bold green]Uploaded:[/bold green] https://youtu.be/{rec.youtube_video_id} "
        f"(privacy={rec.privacy_status.value}, thumbnail_applied={rec.thumbnail_applied})"
    )


@app.command("analytics-sync")
def analytics_sync() -> None:
    """Sync YouTube Analytics v2 retention & Reporting API reach into CreatorOS."""
    perfs = YouTubeAnalyticsSync(Settings()).sync_all()
    console.print(f"[bold cyan]Synced analytics for {len(perfs)} uploaded video(s).[/bold cyan]")
    for p in perfs:
        console.print(
            f"  {p.youtube_video_id}: views={p.views}, avg_ret={p.average_view_percentage:.1f}%, "
            f"ctr={p.impressions_ctr}, weakest_beat={p.weakest_beat_id}"
        )


@app.command("run-daily")
def run_daily(
    upload_private: bool = typer.Option(False, "--upload-private", help="Also upload QA-passed video as private if OAuth is connected."),
) -> None:
    """Execute one full daily automation cycle (sync intel -> produce top topic -> critic gate upload -> analytics sync)."""
    run = DailyAutomationRunner(Settings()).run_once(auto_upload_private=upload_private)
    console.print(f"[bold]{run.run_id}[/bold] [{run.status}] :: {run.summary}")


@app.command("autopilot-tick")
def autopilot_tick() -> None:
    """Check all enabled automation cycles and execute any due cycle headlessly (used by OS scheduler)."""
    runs = run_due_cycles(Settings())
    for r in runs:
        console.print(f"[bold]{r.run_id}[/bold] [{r.status}] :: {r.summary}")


@app.command("autopilot-daemon")
def autopilot_daemon() -> None:
    """Run headless background autopilot loop continuously without opening the web UI."""
    import time

    sched = BackgroundSchedulerThread(Settings())
    sched.start()
    console.print("[bold green]CreatorOS headless autopilot daemon running.[/bold green] Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(10.0)
    except KeyboardInterrupt:
        sched.stop()


@app.command("install-autopilot")
def install_autopilot() -> None:
    """Register silent Windows Scheduled Task so cycles run 24/7 even without browser or terminal open."""
    res = install_windows_background_autopilot(Settings())
    console.print(f"[bold green]Installed:[/bold green] {res['task_name']} -> {res['detail']}")


@app.command("uninstall-autopilot")
def uninstall_autopilot() -> None:
    """Remove the Windows background Scheduled Task."""
    res = uninstall_windows_background_autopilot(Settings())
    console.print(f"[bold yellow]Status:[/bold yellow] {res['detail']}")
