-- ShortsPilot AI SQLite Schema (v1)
-- Foreign keys and WAL mode are enabled per connection in database/db.py.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topics (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    target_audience TEXT NOT NULL DEFAULT 'Indian students and young adults',
    central_message TEXT NOT NULL,
    suggested_tone TEXT NOT NULL DEFAULT 'empathetic_practical',
    creative_angle TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'curated',
    use_count INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_topics_category ON topics(category, is_active, use_count);

CREATE TABLE IF NOT EXISTS scripts (
    id TEXT PRIMARY KEY,
    topic_id TEXT,
    topic_text TEXT NOT NULL,
    category TEXT NOT NULL,
    target_audience TEXT NOT NULL DEFAULT 'Indian students and young adults',
    hook TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    practical_takeaway TEXT NOT NULL DEFAULT '',
    ending TEXT NOT NULL DEFAULT '',
    script_hash TEXT NOT NULL,
    word_count INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL DEFAULT 'manual',
    model TEXT NOT NULL DEFAULT '',
    generation_params_json TEXT NOT NULL DEFAULT '{}',
    content_package_json TEXT NOT NULL DEFAULT '{}',
    quality_score REAL,
    duplicate_flagged INTEGER NOT NULL DEFAULT 0,
    similarity_score REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (topic_id) REFERENCES topics(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_scripts_hash ON scripts(script_hash);
CREATE INDEX IF NOT EXISTS idx_scripts_created ON scripts(created_at DESC);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    asset_type TEXT NOT NULL, -- video, image, audio, font
    source_provider TEXT NOT NULL, -- procedural, local, pexels, user_upload, system
    local_path TEXT NOT NULL,
    file_hash TEXT,
    title TEXT NOT NULL DEFAULT '',
    keywords_json TEXT NOT NULL DEFAULT '[]',
    creator_name TEXT NOT NULL DEFAULT '',
    creator_url TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    license_name TEXT NOT NULL DEFAULT 'unknown',
    license_verified INTEGER NOT NULL DEFAULT 0,
    width INTEGER,
    height INTEGER,
    duration_seconds REAL,
    downloaded_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_type ON assets(asset_type, source_provider);
CREATE INDEX IF NOT EXISTS idx_assets_hash ON assets(file_hash);

CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    job_id TEXT,
    script_id TEXT NOT NULL,
    topic_text TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    hashtags_json TEXT NOT NULL DEFAULT '[]',
    keywords_json TEXT NOT NULL DEFAULT '[]',
    thumbnail_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'READY_FOR_REVIEW',
    output_dir TEXT NOT NULL,
    video_path TEXT,
    cover_path TEXT,
    narration_path TEXT,
    srt_path TEXT,
    ass_path TEXT,
    duration_seconds REAL DEFAULT 0.0,
    file_size_bytes INTEGER DEFAULT 0,
    width INTEGER DEFAULT 0,
    height INTEGER DEFAULT 0,
    fps REAL DEFAULT 0.0,
    script_provider TEXT NOT NULL DEFAULT '',
    llm_model TEXT NOT NULL DEFAULT '',
    tts_provider TEXT NOT NULL DEFAULT '',
    visual_providers_json TEXT NOT NULL DEFAULT '[]',
    quality_status TEXT NOT NULL DEFAULT 'PENDING',
    quality_report_json TEXT NOT NULL DEFAULT '{}',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    sources_json TEXT NOT NULL DEFAULT '[]',
    review_notes TEXT NOT NULL DEFAULT '',
    approved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (script_id) REFERENCES scripts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_videos_status ON videos(status, created_at DESC);

CREATE TABLE IF NOT EXISTS scenes (
    id TEXT PRIMARY KEY,
    video_id TEXT,
    script_id TEXT NOT NULL,
    scene_number INTEGER NOT NULL,
    narration_hindi TEXT NOT NULL,
    visual_keywords_json TEXT NOT NULL DEFAULT '[]',
    visual_description TEXT NOT NULL DEFAULT '',
    visual_style TEXT NOT NULL DEFAULT 'procedural_gradient',
    mood TEXT NOT NULL DEFAULT 'reflective',
    caption_chunks_json TEXT NOT NULL DEFAULT '[]',
    highlight_words_json TEXT NOT NULL DEFAULT '[]',
    start_time REAL NOT NULL DEFAULT 0.0,
    end_time REAL NOT NULL DEFAULT 0.0,
    duration_seconds REAL NOT NULL DEFAULT 0.0,
    timing_source TEXT NOT NULL DEFAULT 'estimated', -- measured, estimated, user_provided
    asset_id TEXT,
    audio_path TEXT,
    render_path TEXT,
    render_hash TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE,
    FOREIGN KEY (script_id) REFERENCES scripts(id) ON DELETE CASCADE,
    FOREIGN KEY (asset_id) REFERENCES assets(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_scenes_script ON scenes(script_id, scene_number);
CREATE INDEX IF NOT EXISTS idx_scenes_video ON scenes(video_id, scene_number);

CREATE TABLE IF NOT EXISTS asset_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL,
    video_id TEXT NOT NULL,
    scene_number INTEGER,
    used_at TEXT NOT NULL,
    FOREIGN KEY (asset_id) REFERENCES assets(id) ON DELETE CASCADE,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS generation_jobs (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    mode TEXT NOT NULL DEFAULT 'manual', -- manual, semi_auto, autonomous
    status TEXT NOT NULL DEFAULT 'QUEUED',
    stage TEXT NOT NULL DEFAULT 'QUEUED',
    progress_pct REAL NOT NULL DEFAULT 0.0,
    topic_text TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'student_motivation',
    script_id TEXT,
    video_id TEXT,
    params_json TEXT NOT NULL DEFAULT '{}',
    output_dir TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 2,
    next_retry_at TEXT,
    retry_reason TEXT NOT NULL DEFAULT '',
    checkpoint_stage TEXT NOT NULL DEFAULT '',
    timing_source TEXT NOT NULL DEFAULT '',
    worker_id TEXT,
    heartbeat_at TEXT,
    peak_ram_mb REAL DEFAULT 0.0,
    started_at TEXT,
    completed_at TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (script_id) REFERENCES scripts(id) ON DELETE SET NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON generation_jobs(status, created_at DESC);

CREATE TABLE IF NOT EXISTS generation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    level TEXT NOT NULL DEFAULT 'INFO', -- DEBUG, INFO, WARNING, ERROR
    stage TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES generation_jobs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_events_created ON generation_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_job ON generation_events(job_id, id DESC);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    id TEXT PRIMARY KEY,
    schedule_date TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    run_time_local TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    job_id TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES generation_jobs(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS upload_records (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL DEFAULT 'youtube',
    youtube_video_id TEXT,
    visibility TEXT NOT NULL DEFAULT 'private',
    scheduled_publish_at_utc TEXT,
    altered_content_disclosure INTEGER NOT NULL DEFAULT 1,
    made_for_kids INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'UPLOAD_PENDING',
    bytes_uploaded INTEGER DEFAULT 0,
    total_bytes INTEGER DEFAULT 0,
    resumable_uri_encrypted TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    response_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_uploads_video ON upload_records(video_id, created_at DESC);

CREATE TABLE IF NOT EXISTS analytics_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL,
    youtube_video_id TEXT,
    views INTEGER,
    likes INTEGER,
    comments INTEGER,
    watch_time_minutes REAL,
    avg_view_duration_seconds REAL,
    avg_percentage_viewed REAL,
    raw_json TEXT NOT NULL DEFAULT '{}',
    fetched_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_analytics_video ON analytics_snapshots(video_id, fetched_at DESC);

CREATE TABLE IF NOT EXISTS series_queue (
    id TEXT PRIMARY KEY,
    series_id TEXT NOT NULL,
    part_number INTEGER NOT NULL DEFAULT 2,
    total_parts INTEGER NOT NULL DEFAULT 2,
    parent_video_id TEXT,
    parent_script_id TEXT,
    parent_script_summary TEXT NOT NULL DEFAULT '',
    topic_text TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING', -- PENDING | COMPLETED | CANCELLED
    created_video_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (parent_video_id) REFERENCES videos(id) ON DELETE SET NULL,
    FOREIGN KEY (parent_script_id) REFERENCES scripts(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_series_queue_status ON series_queue(status, created_at ASC);

-- Audience Learning & Content Growth Engine Tables (v2)
CREATE TABLE IF NOT EXISTS video_performance_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL,
    youtube_video_id TEXT NOT NULL,
    snapshot_bucket TEXT NOT NULL DEFAULT 'adhoc', -- 6h | 24h | 48h | 7d | 30d | adhoc
    age_hours REAL,
    privacy_status TEXT NOT NULL DEFAULT 'unknown',
    views INTEGER,
    engaged_views INTEGER,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER,
    watch_time_minutes REAL,
    avg_view_duration_seconds REAL,
    avg_percentage_viewed REAL,
    retention_json TEXT,
    subscribers_gained INTEGER,
    subscribers_lost INTEGER,
    traffic_sources_json TEXT,
    demographics_json TEXT,
    returning_viewers_pct REAL,
    source_api TEXT NOT NULL DEFAULT 'data_api_v3',
    raw_json TEXT NOT NULL DEFAULT '{}',
    fetched_at TEXT NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_perf_snap_vid_bucket ON video_performance_snapshots(video_id, snapshot_bucket, fetched_at DESC);
CREATE INDEX IF NOT EXISTS idx_perf_snap_yt ON video_performance_snapshots(youtube_video_id, fetched_at DESC);

CREATE TABLE IF NOT EXISTS category_performance (
    category TEXT PRIMARY KEY,
    learning_phase TEXT NOT NULL DEFAULT 'exploration',
    video_count INTEGER NOT NULL DEFAULT 0,
    mature_video_count INTEGER NOT NULL DEFAULT 0,
    median_engaged_views REAL,
    median_views REAL,
    median_retention_pct REAL,
    median_watch_seconds REAL,
    median_engagement_rate REAL,
    median_sub_conversion REAL,
    median_share_rate REAL,
    composite_score REAL,
    confidence_level TEXT NOT NULL DEFAULT 'insufficient', -- insufficient | emerging | confident
    allocation_weight REAL NOT NULL DEFAULT 0.0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audience_insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    insight_type TEXT NOT NULL, -- category_ranking | comment_theme | creative_pattern | warning
    summary TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT 'deterministic', -- deterministic | gemini_interpretation | channel_comments
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_experiments (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    dimension TEXT NOT NULL, -- hook_style | emotional_tone | duration_band | series_format
    variant_a TEXT NOT NULL,
    variant_b TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE', -- ACTIVE | CONCLUDED | CANCELLED
    winner TEXT,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    concluded_at TEXT
);

CREATE TABLE IF NOT EXISTS content_strategy_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phase TEXT NOT NULL, -- exploration | optimization | niche_development | continuous_improvement
    primary_category TEXT,
    allocation_json TEXT NOT NULL DEFAULT '{}',
    reason TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    gemini_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS video_series (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    format_type TEXT NOT NULL DEFAULT 'two_part', -- two_part | three_part | educational_series
    is_fictional INTEGER NOT NULL DEFAULT 0,
    character_notes TEXT NOT NULL DEFAULT '',
    voice_config TEXT NOT NULL DEFAULT '',
    visual_style TEXT NOT NULL DEFAULT '',
    planned_total_episodes INTEGER NOT NULL DEFAULT 2,
    planned_conclusion TEXT NOT NULL DEFAULT '',
    youtube_playlist_id TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE', -- ACTIVE | COMPLETED | CANCELLED
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS series_episodes (
    id TEXT PRIMARY KEY,
    series_id TEXT NOT NULL,
    episode_number INTEGER NOT NULL,
    topic_text TEXT NOT NULL,
    video_id TEXT,
    script_id TEXT,
    youtube_video_id TEXT,
    previous_summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING', -- PENDING | GENERATED | UPLOADED | SCHEDULED | PUBLISHED
    scheduled_date TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(series_id, episode_number),
    FOREIGN KEY (series_id) REFERENCES video_series(id) ON DELETE CASCADE,
    FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS agent_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_type TEXT NOT NULL, -- category_selection | phase_transition | series_creation | strategy_review | analytics_skip
    chosen_value TEXT NOT NULL,
    reason TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- ==============================================================================
-- LLM Multi-Provider Tracking, Caching, Health & Model Discovery Tables
-- ==============================================================================

CREATE TABLE IF NOT EXISTS llm_usage_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    video_id TEXT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    operation TEXT NOT NULL, -- content_generation, topic_generation, evaluation, metadata, test_connection
    attempt_number INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL, -- success, failed, cached, blocked
    http_status INTEGER,
    error_category TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER, -- NULL when provider does not report actual tokens
    output_tokens INTEGER,
    thought_tokens INTEGER,
    cached_tokens INTEGER,
    total_tokens INTEGER,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL, -- NULL when pricing is unverified or unknown
    cost_basis TEXT NOT NULL DEFAULT 'unknown', -- free_tier, verified_paid_rate, zero_local, unknown
    is_cached_hit INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_created ON llm_usage_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_llm_usage_provider ON llm_usage_logs(provider, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_llm_usage_video ON llm_usage_logs(video_id, job_id);

CREATE TABLE IF NOT EXISTS llm_cache (
    prompt_hash TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    operation TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_health (
    provider TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'unknown', -- healthy, degraded, cooldown, disabled, unconfigured
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    cooldown_until TEXT,
    last_error_category TEXT NOT NULL DEFAULT '',
    last_error_message TEXT NOT NULL DEFAULT '',
    last_latency_ms INTEGER,
    last_checked_at TEXT
);

CREATE TABLE IF NOT EXISTS model_catalog (
    model_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    supports_generation INTEGER NOT NULL DEFAULT 1,
    supports_json INTEGER NOT NULL DEFAULT 1,
    is_deprecated INTEGER NOT NULL DEFAULT 0,
    is_paid_only INTEGER NOT NULL DEFAULT 0,
    tier_note TEXT NOT NULL DEFAULT 'unverified',
    input_token_limit INTEGER,
    output_token_limit INTEGER,
    rank_score REAL NOT NULL DEFAULT 0.0,
    raw_json TEXT NOT NULL DEFAULT '{}',
    discovered_at TEXT NOT NULL
);
