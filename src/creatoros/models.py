"""Pydantic v2 data contracts and state-machine definitions for CreatorOS."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class AspectRatio(StrEnum):
    SHORTS = "9:16"
    LONG = "16:9"


class VisualStyle(StrEnum):
    CARTOON = "cartoon"
    DOCUMENTARY = "documentary"
    REMOTION_KIT = "remotion_kit"
    RICKS_V11 = "ricks_v11"
    HYBRID_CINEMA = "hybrid_cinema"
    DOCUMENTARY_PRO = "documentary_pro"


class StoryMode(StrEnum):
    AUTO = "auto"
    WHATIF = "whatif"
    ALT_WORLD = "alt_world"
    TWIST_STORY = "twist_story"
    COMEDY_SKIT = "comedy_skit"
    HORROR = "horror"
    MYSTERY = "mystery"
    MOVIE_SERIES = "movie_series"
    TRUE_STORY = "true_story"
    CUSTOM = "custom"


class Language(StrEnum):
    HINDI = "hi"
    HINGLISH = "hinglish"
    ENGLISH = "en"


class JobStatus(StrEnum):
    TOPIC_CREATED = "TOPIC_CREATED"
    RESEARCHED = "RESEARCHED"
    SCRIPTED = "SCRIPTED"
    ASSETS_READY = "ASSETS_READY"
    RENDERED = "RENDERED"
    QA_PASSED = "QA_PASSED"
    QA_FAILED = "QA_FAILED"
    FAILED = "FAILED"


class SceneType(StrEnum):
    HOOK_CARD = "hook_card"
    ARCHIVAL_MEDIA = "archival_media"
    STOCK_CLIP = "stock_clip"
    STAT_CALLOUT = "stat_callout"
    TIMELINE_CARD = "timeline_card"
    DIAGRAM_SPLIT = "diagram_split"
    OUTRO_LOOP = "outro_loop"


class SFXType(StrEnum):
    NONE = "none"
    WHOOSH = "whoosh"
    POP = "pop"
    RISER = "riser"
    IMPACT = "impact"
    TICK = "tick"
    BOING = "boing"
    DING = "ding"
    CASH = "cash"


class SplitViewSpec(BaseModel):
    """Dual side-by-side 3D contrast view (e.g., tail section vs luxury front car)."""

    left_setting: str = "train_car"
    left_theme: str = "gritty_slum"
    left_label: str = "TAIL"
    right_setting: str = "train_car"
    right_theme: str = "luxury_gold"
    right_label: str = "LUXURY"


class WorldSpec(BaseModel):
    """Procedural 3D scene specification composed dynamically by the LLM for ANY story environment."""

    room_type: Literal[
        "enclosed_room", "hallway_catwalk", "shop_counter", "outdoor_street", "lab_stage",
        "open_landscape", "open_plaza",
    ] = "enclosed_room"
    wall_color: str = "#334155"
    wall_pattern: Literal["brick", "tile", "wood", "concrete", "plaster", "none"] = "brick"
    floor_color: str = "#475569"
    floor_pattern: Literal["concrete", "wood", "tile", "grass", "cobble", "grid"] = "concrete"
    window_bars: bool = False
    light_shaft: bool = True
    ceiling_fixture: Literal["fluorescent", "chandelier", "spotlight", "none"] = "fluorescent"
    sign_text: str = ""
    inner_door_color: str = ""
    ground_detail: Literal["none", "road_path", "river_stream", "runway_strip", "fence_border"] = "none"
    scatter_type: Literal["none", "trees", "rocks", "pillars", "crates", "crystals", "lamps"] = "none"
    landmark_type: Literal["none", "arch_gate", "tower", "bridge", "dome", "monument", "watchtower"] = "none"
    hill_color: str = "#22c55e"
    foliage_color: str = "#16a34a"


class PropPrimitive(BaseModel):
    """Data-driven geometric 3D prop primitive composed dynamically by the LLM for any story."""

    shape: Literal[
        "box", "cylinder", "sphere", "cone", "torus", "arch", "screen", "plant", "tree", "vehicle",
        "sign_board", "shelf_rack", "liquid_pour", "paint_roller_wall", "stopwatch_dial",
        "swatch_card", "story_card", "floor_crack", "bucket_bowl", "table_counter", "cell_bars", "ring", "star_cluster",
        "sun_disc", "light_beam", "glow_halo", "nebula_cloud", "foliage_cluster", "water_ripples", "planet_ringed",
    ] = "box"
    color: str = "#64748b"
    label: str = ""
    emissive: str = ""
    emissiveIntensity: float = 0.9
    opacity: float = 1.0
    x: float = 0.0
    y: float = 0.5
    z: float = 0.0
    sx: float = 1.0
    sy: float = 1.0
    sz: float = 1.0
    rx: float = 0.0
    ry: float = 0.0
    rz: float = 0.0
    motion: Literal[
        "static", "spin", "bob", "pour", "drip", "glide", "sway", "pulse",
        "paint_stroke", "tick", "grow", "travel_x", "orbit", "flicker_fade", "trail",
        "hover", "rise", "fall", "shake_impact", "fly_across",
    ] = "static"


class CharacterSpec(BaseModel):
    """Persistent 3D/2D cel-shaded cartoon character definition."""

    name: str = "Narrator"
    hat: Literal["none", "top_hat", "bowler", "beret", "hard_hat", "captain", "detective", "crown", "cap"] = "none"
    hair_style: Literal["short", "spiky", "parted", "curly", "bun", "hoodie", "bald"] = "short"
    skin_tone: Literal["warm", "tan", "fair", "deep", "cartoon_white"] = "warm"
    outfit_color: str = "#334155"
    shirt_style: Literal["suit", "vest", "stripes", "lab_coat", "overalls", "hoodie", "casual", "uniform", "tank_top", "apron"] = "casual"
    accessory: Literal["none", "mustache", "glasses", "monocle", "beard"] = "none"
    body_build: Literal["slim", "average", "heavy", "muscular"] = "average"
    character_style: Literal["pill_stickman", "stickman", "full_body", "chibi", "noir_silhouette", "bot", "stocky_authority"] = "pill_stickman"
    scale: float = Field(default=1.0, ge=0.2, le=2.2)
    power_aura: str = Field(default="", max_length=24)
    float_y: float = Field(default=0.0, ge=0.0, le=2.5)
    badge_text: str = Field(default="", max_length=24)


class MediaCandidate(BaseModel):
    """Vetted public-domain, CC, or licensed stock asset candidate."""

    asset_id: str
    provider: Literal["wikimedia", "nasa", "wikipedia", "pexels", "local"]
    media_type: Literal["image", "video"]
    url: str
    title: str
    license_name: str
    attribution: str = ""
    local_path: str | None = None
    width: int | None = None
    height: int | None = None


class SourceFact(BaseModel):
    """Grounded factual snippet retrieved from external sources."""

    fact_id: str
    source_name: str
    source_url: str
    claim: str


class ResearchDossier(BaseModel):
    """All grounded facts and candidate visuals gathered for a topic."""

    topic: str
    canonical_title: str
    summary: str
    facts: list[SourceFact] = Field(default_factory=list)
    media_candidates: list[MediaCandidate] = Field(default_factory=list)
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ActionCue(BaseModel):
    """Word-anchored sub-beat action/camera/prop/SFX change inside a single beat."""

    trigger_phrase: str = ""
    actor: int = 0
    action: str = ""
    mood: str = ""
    camera: str = ""
    prop: str = ""
    prop_fx: Literal["", "none", "sparkle", "flash", "shake", "speed_lines", "web", "nest", "sweat", "dust", "glow"] = ""
    sfx: SFXType = SFXType.NONE
    speak_mode: Literal["", "narrator", "dialogue"] = ""


class ResolvedCue(BaseModel):
    """Timestamp-resolved sub-beat action cue synchronized to audio words."""

    t_offset_sec: float = 0.0
    actor: int = 0
    action: str = ""
    mood: str = ""
    camera: str = ""
    prop: str = ""
    prop_fx: str = ""
    sfx: SFXType = SFXType.NONE
    speak_mode: str = ""


class StoryboardBeat(BaseModel):
    """Single narrative and visual beat in a video storyboard."""

    beat_id: str
    narration: str = Field(min_length=3)
    caption: str = Field(default="")
    scene_type: SceneType
    headline: str = Field(default="", max_length=70)
    subtext: str = Field(default="", max_length=140)
    stat_value: str = Field(default="", max_length=32)
    stat_label: str = Field(default="", max_length=48)
    visual_query: str = Field(default="")
    media_asset_id: str | None = None
    sfx: SFXType = SFXType.WHOOSH
    source_fact_ids: list[str] = Field(default_factory=list)
    requires_citation: bool = True
    # Cartoon storytelling direction fields (with safe defaults)
    setting: str = "office_desk"
    arch_theme: str = "default"
    camera: str = "two_shot"
    mood: str = "deadpan"
    action: str = "talk"
    prop: str = "none"
    shot_type: str = "character_scene"
    prop_text: str = ""
    scene_palette: str = "warm_day"
    weather: str = "auto"
    transition: str = "whip_left"
    staging: str = "dialogue_pair"
    speak_mode: Literal["narrator", "dialogue"] = "narrator"
    visual_focus: str = ""
    action_verb: str = ""
    action_target: str = ""
    biome: str = ""
    weather_fx: str = ""
    split_view: SplitViewSpec | None = None
    world_spec: WorldSpec | None = None
    story_objects: list[str] = Field(default_factory=list)
    custom_props: list[PropPrimitive] = Field(default_factory=list)
    bg_crowd: int = Field(default=2, ge=0, le=6)
    active_speaker: int = 0
    cast: list[CharacterSpec] = Field(default_factory=list)
    cues: list[ActionCue] = Field(default_factory=list)
    # Documentary & Storyboard Architect fields (backward-compatible defaults)
    narrative_stage: str = ""
    visual_objective: str = ""
    visual_medium: str = "auto"
    foreground_elements: list[str] = Field(default_factory=list)
    background_elements: list[str] = Field(default_factory=list)
    object_motion: str = ""
    lighting: str = ""
    subtitle_hint: str = ""
    motion_template: str = ""
    motion_params: dict[str, Any] = Field(default_factory=dict)
    image_prompt: str = ""


class HookCandidate(BaseModel):
    """Single ranked opening-line candidate generated for Phase S7 hook optimization."""

    opener: str
    caption: str = ""
    visual_element: str = ""
    rank: int = 0
    rank_reason: str = ""
    curiosity: int = Field(default=0, ge=0, le=10)
    curiosity_reason: str = ""
    specificity: int = Field(default=0, ge=0, le=10)
    specificity_reason: str = ""
    clarity: int = Field(default=0, ge=0, le=10)
    clarity_reason: str = ""
    emotional_pull: int = Field(default=0, ge=0, le=10)
    emotional_pull_reason: str = ""
    total_score: float = 0.0
    valid: bool = True
    rejection_reasons: list[str] = Field(default_factory=list)


class HookTelemetryRecord(BaseModel):
    """Per-video hook experiment record stored in SQLite for analytics-sync comparison."""

    job_id: str
    topic: str = ""
    genre: str = "auto"
    length_sec: float = 0.0
    chosen_opener: str = ""
    hook_candidates: list[HookCandidate] = Field(default_factory=list)
    viewed_vs_swiped_away_rate: float | None = None
    viewed_vs_swiped_away_proxy: float | None = None
    viewed_vs_swiped_away_source: Literal[
        "actual_studio", "proxy_retention_5pct", "proxy_avp", "unavailable"
    ] = "unavailable"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class VideoScript(BaseModel):
    """Complete structured script, metadata, and storyboard."""

    topic: str
    title_candidates: list[str] = Field(min_length=1, max_length=5)
    description: str
    hashtags: list[str] = Field(default_factory=list)
    hook_summary: str
    loop_bridge: str = ""
    pinned_comment: str = ""
    chosen_opener: str = ""
    hook_candidates: list[HookCandidate] = Field(default_factory=list)
    style_profile: str = ""
    music_mood: str = ""
    llm_provider_used: str = "template"
    fact_check_notes: list[str] = Field(default_factory=list)
    beats: list[StoryboardBeat] = Field(min_length=3)

    @property
    def total_words(self) -> int:
        return sum(len(b.narration.split()) for b in self.beats)


class WordTimestamp(BaseModel):
    """Word-level timestamp from forced alignment / Whisper."""

    word: str
    start: float
    end: float


class AlignedBeat(BaseModel):
    """Storyboard beat with exact audio timing and rendered clip path."""

    beat_id: str
    start_sec: float
    end_sec: float
    duration_sec: float
    audio_path: str
    visual_path: str | None = None
    sfx: SFXType = SFXType.NONE
    words: list[WordTimestamp] = Field(default_factory=list)
    cues: list[ResolvedCue] = Field(default_factory=list)


class QACheck(BaseModel):
    name: str
    passed: bool
    detail: str


class QAReport(BaseModel):
    passed: bool
    video_path: str
    duration_sec: float
    width: int
    height: int
    integrated_lufs: float | None = None
    true_peak_db: float | None = None
    checks: list[QACheck] = Field(default_factory=list)


class JobRecord(BaseModel):
    """Persisted pipeline state for a single video job."""

    job_id: str
    topic: str
    aspect_ratio: AspectRatio = AspectRatio.SHORTS
    status: JobStatus = JobStatus.TOPIC_CREATED
    work_dir: str
    output_video_path: str | None = None
    error_message: str | None = None
    retry_count: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TopicStatus(StrEnum):
    PENDING = "PENDING"
    PRODUCED = "PRODUCED"
    DISMISSED = "DISMISSED"


class ChannelRecord(BaseModel):
    """Tracked benchmark YouTube channel for intelligence analysis."""

    channel_id: str
    handle_or_url: str
    title: str
    uploads_playlist_id: str = ""
    subscriber_count: int | None = None
    median_views: float | None = None
    last_synced_at: datetime | None = None


class ChannelVideoRecord(BaseModel):
    """Public metadata for a channel video (refreshed/purged within 30-day ToS rule)."""

    video_id: str
    channel_id: str
    title: str
    description: str = ""
    published_at: datetime
    duration_sec: int | None = None
    view_count: int | None = None
    like_count: int | None = None
    comment_count: int | None = None
    outlier_score: float | None = None
    hook_snippet: str = ""
    thumbnail_url: str = ""
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PatternRule(BaseModel):
    """Generalized structural strategy distilled from benchmark channels."""

    pattern_id: str
    niche: str
    pattern_type: Literal["hook", "title", "visual", "pacing", "avoid"]
    title: str
    guidance: str
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TopicIdea(BaseModel):
    """Original video topic idea generated from niche intelligence."""

    topic_id: str
    topic: str
    angle: str
    hook_concept: str
    source_channel_title: str = ""
    score: float = 0.0
    status: TopicStatus = TopicStatus.PENDING
    job_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PublishStatus(StrEnum):
    PRIVATE = "private"
    UNLISTED = "unlisted"
    PUBLIC = "public"
    FAILED = "failed"


class PublishedVideoRecord(BaseModel):
    """Metadata for a video uploaded to YouTube via OAuth."""

    youtube_video_id: str
    job_id: str
    title: str
    privacy_status: PublishStatus = PublishStatus.PRIVATE
    thumbnail_applied: bool = False
    scheduled_publish_at: str | None = None
    uploaded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RetentionPoint(BaseModel):
    """Single point on the YouTube Analytics retention curve."""

    elapsed_ratio: float
    audience_watch_ratio: float
    relative_retention_performance: float | None = None


class VideoPerformanceRecord(BaseModel):
    """YouTube Analytics v2 + Reporting API performance metrics for an uploaded video."""

    youtube_video_id: str
    job_id: str
    views: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    watch_time_minutes: float = 0.0
    average_view_duration_sec: float = 0.0
    average_view_percentage: float = 0.0
    subscribers_gained: int = 0
    impressions: int | None = None
    impressions_ctr: float | None = None
    viewed_vs_swiped_away_rate: float | None = None
    viewed_vs_swiped_away_proxy: float | None = None
    viewed_vs_swiped_away_source: Literal[
        "actual_studio", "proxy_retention_5pct", "proxy_avp", "unavailable"
    ] = "unavailable"
    weakest_beat_id: str | None = None
    retention_curve: list[RetentionPoint] = Field(default_factory=list)
    synced_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SchedulerSettings(BaseModel):
    """Persistent daily automation configuration."""

    enabled: bool = False
    cadence_mode: Literal["daily", "interval"] = "daily"
    cycle_interval_hours: int = Field(default=24, ge=1, le=168)
    daily_hour_utc: int = Field(default=6, ge=0, le=23)
    daily_minute_utc: int = Field(default=0, ge=0, le=59)
    auto_upload_private: bool = False
    upload_mode: Literal["none", "private", "unlisted", "public", "scheduled"] = "private"
    schedule_delay_hours: int = Field(default=2, ge=1, le=168)
    publish_gap_hours: int = Field(default=6, ge=1, le=72)
    preferred_publish_time_utc: str = Field(default="", max_length=8)
    preferred_publish_times_utc: list[str] = Field(default_factory=list)
    videos_per_run: int = Field(default=1, ge=1, le=5)
    aspect_ratio: AspectRatio = AspectRatio.SHORTS
    visual_style: VisualStyle = VisualStyle.RICKS_V11
    story_mode: StoryMode = StoryMode.AUTO
    language: Language = Language.HINGLISH
    voice: str = Field(default="Puck", max_length=32)
    niche: str = "What-If Stories & Mind-Blowing Concepts"
    auto_upload_existing_ready: bool = False
    min_publish_score: int = Field(default=76, ge=0, le=100)


class AutomationCycle(SchedulerSettings):
    """Editable & deletable autonomous production+upload cycle schedule."""

    cycle_id: str = "default"
    name: str = "Main Daily Cycle"
    last_run_date: str | None = None
    last_run_at: datetime | None = None


class ProductionReviewReport(BaseModel):
    """Full human-level Pre-Publish Director & Retention Critic inspection."""

    overall_score: int = Field(ge=0, le=100)
    approved_for_publish: bool = False
    verdict: Literal["PUBLISH_APPROVED", "NEEDS_UPGRADE", "REJECTED"] = "NEEDS_UPGRADE"
    scroll_stop_hook_score: int = Field(ge=0, le=100)
    story_loop_score: int = Field(ge=0, le=100)
    character_acting_score: int = Field(ge=0, le=100)
    visual_production_score: int = Field(ge=0, le=100)
    director_summary: str
    audience_reaction: str
    vision_used: bool = False
    blockers: list[str] = Field(default_factory=list)
    improvements_applied: list[str] = Field(default_factory=list)
    beat_notes: list[dict[str, Any]] = Field(default_factory=list)
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ScheduleRunRecord(BaseModel):
    """Execution audit log entry for an automated daily run."""

    run_id: str
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    status: Literal["RUNNING", "SUCCEEDED", "FAILED"] = "RUNNING"
    summary: str = ""
    error_message: str | None = None


class PublishQueueItem(BaseModel):
    """User-managed generated video queued for smart collision-free YouTube scheduling."""

    job_id: str
    title: str = ""
    position: int = 0
    desired_publish_at: str | None = None
    privacy_status: Literal["private", "unlisted", "public", "scheduled"] = "scheduled"
    added_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AudienceCritiqueReport(BaseModel):
    """Audience appeal, hook strength, story flow, animation quality & voice fit score."""

    overall_score: int = Field(ge=0, le=100)
    passed: bool = True
    verdict: Literal["AUDIENCE_HIT", "PASSABLE", "NEEDS_IMPROVEMENT"] = "AUDIENCE_HIT"
    will_audience_like: str
    hook_score: int = Field(ge=0, le=100)
    story_flow_score: int = Field(ge=0, le=100)
    animation_score: int = Field(ge=0, le=100)
    voice_fit_score: int = Field(ge=0, le=100)
    strengths: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    suggested_fixes: list[str] = Field(default_factory=list)


class NicheIntelligenceReport(BaseModel):
    """Deep niche analysis with audience psychology, hook templates, voice/genre fit, and ideas."""

    niche: str
    demand_score: int = Field(ge=0, le=100)
    competition_level: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"
    recommended_story_mode: StoryMode = StoryMode.TWIST_STORY
    recommended_voice: str = "Puck"
    viewer_psychology: str
    winning_hooks: list[str] = Field(default_factory=list)
    visual_tropes: list[str] = Field(default_factory=list)
    patterns: list[PatternRule] = Field(default_factory=list)
    topic_ideas: list[TopicIdea] = Field(default_factory=list)



