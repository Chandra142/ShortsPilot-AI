"""Centralized cloud-first configuration loader and validator for ShortsPilot AI."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _parse_float(value: str | None, default: float) -> float:
    if value is None or value.strip() == "":
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


def _parse_csv(value: str | None, default: List[str]) -> List[str]:
    if value is None or value.strip() == "":
        return list(default)
    return [item.strip().lower() for item in value.split(",") if item.strip()]


def _resolve_path(raw: str | None, fallback: str, base_dir: Path) -> Path:
    text = (raw or fallback).strip()
    path = Path(text)
    if path.is_absolute():
        return path
    return (base_dir / path).resolve()


def _detect_espeak_binary(configured: str, base_dir: Path) -> str:
    """Detect optional legacy eSpeak NG binary (never used as default in cloud mode)."""
    if configured and Path(configured).exists():
        return configured
    if configured:
        found = shutil.which(configured)
        if found:
            return found
    found = shutil.which("espeak-ng") or shutil.which("espeak")
    if found:
        return found
    tools_root = base_dir / "tools" / "espeak-ng"
    if tools_root.exists():
        for exe in tools_root.rglob("espeak-ng.exe"):
            return str(exe)
    return "espeak-ng"


@dataclass
class Settings:
    """Application settings loaded from environment / .env (cloud-first defaults)."""

    base_dir: Path = BASE_DIR
    app_name: str = "ShortsPilot AI"
    app_host: str = "127.0.0.1"
    app_port: int = 8501
    timezone: str = "Asia/Kolkata"
    operating_mode: str = "cloud"  # cloud (default) | manual_offline

    database_path: Path = field(default_factory=lambda: BASE_DIR / "data" / "shortspilot.db")
    output_dir: Path = field(default_factory=lambda: BASE_DIR / "output")
    temp_dir: Path = field(default_factory=lambda: BASE_DIR / "temp")
    cache_dir: Path = field(default_factory=lambda: BASE_DIR / "cache")
    log_dir: Path = field(default_factory=lambda: BASE_DIR / "logs")
    assets_dir: Path = field(default_factory=lambda: BASE_DIR / "assets")
    prompts_dir: Path = field(default_factory=lambda: BASE_DIR / "prompts")
    secrets_dir: Path = field(default_factory=lambda: BASE_DIR / "secrets")

    # Video specs
    video_width: int = 720
    video_height: int = 1280
    video_fps: int = 24
    video_min_seconds: int = 30
    video_max_seconds: int = 45
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    ffmpeg_threads: int = 2

    # Hardware safety thresholds (8 GB RAM CPU-only)
    max_concurrent_jobs: int = 1
    min_available_ram_mb: int = 1024
    critical_min_available_ram_mb: int = 400
    min_free_disk_mb: int = 2048
    max_cache_size_mb: int = 2048
    max_upload_size_mb: int = 250
    max_concurrent_downloads: int = 1

    # Cloud-first LLM Router (Ollama removed from active pipeline)
    llm_primary_provider: str = "gemini"
    llm_fallback_providers: List[str] = field(default_factory=lambda: ["groq"])
    llm_auto_fallback: bool = True
    offline_template_enabled: bool = False
    ollama_enabled: bool = False

    # Google Gemini (primary LLM + TTS)
    gemini_enabled: bool = True
    gemini_api_key: str = ""
    gemini_model: str = "auto"
    gemini_temperature: float = 0.8
    gemini_max_output_tokens: int = 4096
    gemini_timeout_seconds: int = 60
    gemini_free_tier_confirmed: bool = False

    # Groq optional cloud backup
    groq_enabled: bool = False
    groq_api_key: str = ""
    groq_model: str = "auto"
    groq_timeout_seconds: int = 60
    groq_free_tier_confirmed: bool = False

    # Cloud Hindi Voiceover
    tts_provider: str = "auto_cloud"  # auto_cloud | gemini_tts | azure_tts | google_cloud_tts | user_upload | espeak
    tts_language: str = "hi"
    tts_voice: str = "Kore"
    gemini_tts_model: str = "gemini-3.8-flash-lite-tts"
    gemini_tts_style: str = "warm, calm, clear and motivating Hindi narrator"
    gemini_tts_timeout_seconds: int = 90
    tts_generation_mode: str = "full_script"  # full_script | per_scene
    tts_audio_cache_enabled: bool = True
    tts_auto_resume: bool = True
    tts_fallback_models: List[str] = field(default_factory=lambda: ["gemini-3.8-flash-tts"])
    cloud_tts_api_key: str = ""
    google_tts_api_key: str = ""
    azure_speech_key: str = ""
    azure_speech_region: str = ""
    azure_tts_voice: str = "hi-IN-MadhurNeural"
    tts_speed: int = 150
    tts_pitch: int = 50
    tts_volume: int = 100
    espeak_path: str = "espeak-ng"

    # Subtitles
    subtitle_font_name: str = "Noto Sans Devanagari"
    subtitle_font_size: int = 44
    subtitle_highlight_color: str = "#FFD166"

    # Cloud visual collection (Wikimedia Commons keyless primary; Pexels/Pixabay optional disabled)
    visual_provider: str = "wikimedia"  # wikimedia | auto | pexels | local | procedural
    wikimedia_enabled: bool = True
    wikimedia_max_requests_per_minute: int = 10
    pexels_enabled: bool = False
    pexels_api_key: str = ""
    pixabay_enabled: bool = False
    pixabay_api_key: str = ""
    allow_procedural_fallback: bool = False

    # Quota & cache limits (application-level defaults, NOT official provider quotas)
    max_llm_requests_per_video: int = 3
    max_llm_requests_per_day: int = 15
    max_tts_requests_per_day: int = 10
    max_tts_requests_per_video: int = 2
    max_llm_retries: int = 2
    llm_cache_enabled: bool = True
    llm_cache_ttl_hours: int = 168
    llm_input_token_budget: int = 4000
    llm_cooldown_seconds: int = 300

    # Strict zero-budget protection
    allow_paid_api: bool = False
    max_daily_api_cost_usd: float = 0.0
    max_monthly_api_cost_usd: float = 0.0

    # Background music
    background_music_enabled: bool = False
    background_music_volume: float = 0.12

    # Autonomous agent & audience learning schedule
    daily_video_limit: int = 2
    daily_publish_limit: int = 2
    generation_time_1: str = "08:00"
    generation_time_2: str = "14:00"
    publish_time_1: str = "12:30"
    publish_time_2: str = "19:00"
    daily_publish_times: List[str] = field(default_factory=lambda: ["12:30", "19:00"])
    audience_learning_enabled: bool = True
    analytics_sync_time: str = "22:00"
    strategy_review_interval_days: int = 7
    exploration_min_days: int = 14
    min_mature_videos_per_category: int = 5
    optimization_exploit_ratio: float = 0.60
    established_niche_exploit_ratio: float = 0.80
    allow_content_series: bool = True
    max_series_episodes: int = 3
    review_required_before_publication: bool = True
    auto_generate: bool = False
    auto_upload: bool = False
    default_visibility: str = "private"

    # YouTube Data API v3
    youtube_client_secrets_path: Path = field(default_factory=lambda: BASE_DIR / "secrets" / "client_secret.json")
    youtube_token_path: Path = field(default_factory=lambda: BASE_DIR / "secrets" / "token.json")

    def ensure_directories(self) -> None:
        for folder in (
            self.database_path.parent,
            self.output_dir,
            self.temp_dir,
            self.cache_dir,
            self.log_dir,
            self.assets_dir / "fonts",
            self.assets_dir / "footage",
            self.assets_dir / "music",
            self.assets_dir / "backgrounds",
            self.assets_dir / "manifests",
            self.prompts_dir,
            self.secrets_dir,
            self.database_path.parent / "backups",
        ):
            folder.mkdir(parents=True, exist_ok=True)

    def secret_values(self) -> List[str]:
        return [
            s
            for s in (
                self.gemini_api_key,
                self.groq_api_key,
                self.pexels_api_key,
                self.pixabay_api_key,
                self.cloud_tts_api_key,
                self.google_tts_api_key,
                self.azure_speech_key,
            )
            if s and len(s) >= 6
        ]

    def validate(self) -> List[str]:
        issues: List[str] = []
        if self.operating_mode not in {"cloud", "manual_offline"}:
            issues.append(f"OPERATING_MODE invalid: {self.operating_mode} (expected cloud or manual_offline).")
        if not (1 <= self.app_port <= 65535):
            issues.append(f"APP_PORT out of range (1-65535): {self.app_port}")
        if self.video_width < 360 or self.video_height < 640 or self.video_width % 2 or self.video_height % 2:
            issues.append(f"Invalid video dimensions {self.video_width}x{self.video_height}.")
        if not (12 <= self.video_fps <= 60):
            issues.append(f"VIDEO_FPS out of range (12-60): {self.video_fps}")
        if not (1 <= self.ffmpeg_threads <= 4):
            issues.append(f"FFMPEG_THREADS={self.ffmpeg_threads} exceeds conservative CPU-only range (1-4).")
        if self.max_concurrent_jobs != 1:
            issues.append("MAX_CONCURRENT_JOBS should remain 1 on 8 GB RAM hardware.")
        if self.critical_min_available_ram_mb >= self.min_available_ram_mb:
            issues.append("CRITICAL_MIN_AVAILABLE_RAM_MB must be lower than MIN_AVAILABLE_RAM_MB.")
        if self.ollama_enabled:
            issues.append("Ollama has been removed from the active cloud-first pipeline; OLLAMA_ENABLED should stay false.")
        if self.operating_mode == "cloud" and self.offline_template_enabled:
            issues.append("OFFLINE_TEMPLATE_ENABLED is true while OPERATING_MODE=cloud; autonomous mode still enforces cloud-only.")
        if not self.allow_paid_api and (self.max_daily_api_cost_usd > 0 or self.max_monthly_api_cost_usd > 0):
            issues.append("ALLOW_PAID_API=false enforces $0 spend caps regardless of USD cap settings.")
        if self.app_host not in {"127.0.0.1", "localhost", "::1"}:
            issues.append(f"APP_HOST={self.app_host} binds beyond localhost; verify firewall security.")
        return issues

    def safe_dict(self) -> Dict[str, Any]:
        def _mask(secret: str) -> str:
            if not secret:
                return ""
            if len(secret) <= 8:
                return "****"
            return f"{secret[:4]}...{secret[-4:]}"

        return {
            "app_name": self.app_name,
            "operating_mode": self.operating_mode,
            "app_host": self.app_host,
            "app_port": self.app_port,
            "timezone": self.timezone,
            "video": f"{self.video_width}x{self.video_height}@{self.video_fps}fps",
            "ffmpeg_threads": self.ffmpeg_threads,
            "min_available_ram_mb": self.min_available_ram_mb,
            "critical_min_available_ram_mb": self.critical_min_available_ram_mb,
            "min_free_disk_mb": self.min_free_disk_mb,
            "max_concurrent_downloads": self.max_concurrent_downloads,
            "llm_primary_provider": self.llm_primary_provider,
            "llm_fallback_providers": self.llm_fallback_providers,
            "offline_template_enabled": self.offline_template_enabled,
            "ollama_enabled": self.ollama_enabled,
            "gemini_enabled": self.gemini_enabled,
            "gemini_api_key": _mask(self.gemini_api_key),
            "gemini_model": self.gemini_model,
            "gemini_free_tier_confirmed": self.gemini_free_tier_confirmed,
            "groq_enabled": self.groq_enabled,
            "groq_api_key": _mask(self.groq_api_key),
            "groq_free_tier_confirmed": self.groq_free_tier_confirmed,
            "tts_provider": self.tts_provider,
            "gemini_tts_model": self.gemini_tts_model,
            "gemini_tts_timeout_seconds": self.gemini_tts_timeout_seconds,
            "tts_generation_mode": self.tts_generation_mode,
            "tts_audio_cache_enabled": self.tts_audio_cache_enabled,
            "tts_auto_resume": self.tts_auto_resume,
            "tts_fallback_models": self.tts_fallback_models,
            "tts_voice": self.tts_voice,
            "cloud_tts_api_key": _mask(self.cloud_tts_api_key or self.google_tts_api_key),
            "azure_speech_key": _mask(self.azure_speech_key),
            "azure_speech_region": self.azure_speech_region,
            "visual_provider": self.visual_provider,
            "wikimedia_enabled": self.wikimedia_enabled,
            "wikimedia_max_requests_per_minute": self.wikimedia_max_requests_per_minute,
            "pexels_enabled": self.pexels_enabled,
            "pexels_api_key": _mask(self.pexels_api_key),
            "pixabay_enabled": self.pixabay_enabled,
            "pixabay_api_key": _mask(self.pixabay_api_key),
            "allow_procedural_fallback": self.allow_procedural_fallback,
            "max_llm_requests_per_video": self.max_llm_requests_per_video,
            "max_llm_requests_per_day": self.max_llm_requests_per_day,
            "max_tts_requests_per_day": self.max_tts_requests_per_day,
            "max_tts_requests_per_video": self.max_tts_requests_per_video,
            "allow_paid_api": self.allow_paid_api,
            "max_daily_api_cost_usd": self.max_daily_api_cost_usd,
            "max_monthly_api_cost_usd": self.max_monthly_api_cost_usd,
            "daily_video_limit": self.daily_video_limit,
            "daily_publish_limit": self.daily_publish_limit,
            "generation_time_1": self.generation_time_1,
            "generation_time_2": self.generation_time_2,
            "publish_time_1": self.publish_time_1,
            "publish_time_2": self.publish_time_2,
            "analytics_sync_time": self.analytics_sync_time,
            "audience_learning_enabled": self.audience_learning_enabled,
            "exploration_min_days": self.exploration_min_days,
            "min_mature_videos_per_category": self.min_mature_videos_per_category,
            "optimization_exploit_ratio": self.optimization_exploit_ratio,
            "established_niche_exploit_ratio": self.established_niche_exploit_ratio,
            "allow_content_series": self.allow_content_series,
            "max_series_episodes": self.max_series_episodes,
            "review_required_before_publication": self.review_required_before_publication,
            "auto_generate": self.auto_generate,
            "auto_upload": self.auto_upload,
            "default_visibility": self.default_visibility,
        }


def load_settings(env_file: Path | None = None, base_dir: Path | None = None, override: bool = False) -> Settings:
    root = (base_dir or BASE_DIR).resolve()
    env_path = env_file or (root / ".env")
    if env_path.exists():
        load_dotenv(env_path, override=override)

    env = os.environ
    ffmpeg_raw = env.get("FFMPEG_PATH", "ffmpeg").strip() or "ffmpeg"
    ffprobe_raw = env.get("FFPROBE_PATH", "ffprobe").strip() or "ffprobe"
    ffmpeg_resolved = shutil.which(ffmpeg_raw) or ffmpeg_raw
    ffprobe_resolved = shutil.which(ffprobe_raw) or ffprobe_raw

    return Settings(
        base_dir=root,
        app_name=env.get("APP_NAME", "ShortsPilot AI").strip() or "ShortsPilot AI",
        app_host=env.get("APP_HOST", "127.0.0.1").strip() or "127.0.0.1",
        app_port=_parse_int(env.get("APP_PORT"), 8501),
        timezone=env.get("TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata",
        operating_mode=(env.get("OPERATING_MODE", "cloud").strip() or "cloud").lower(),
        database_path=_resolve_path(env.get("DATABASE_PATH"), "data/shortspilot.db", root),
        output_dir=_resolve_path(env.get("OUTPUT_DIR"), "output", root),
        temp_dir=_resolve_path(env.get("TEMP_DIR"), "temp", root),
        cache_dir=_resolve_path(env.get("CACHE_DIR"), "cache", root),
        log_dir=_resolve_path(env.get("LOG_DIR"), "logs", root),
        assets_dir=_resolve_path(env.get("ASSETS_DIR"), "assets", root),
        prompts_dir=_resolve_path(env.get("PROMPTS_DIR"), "prompts", root),
        secrets_dir=_resolve_path(env.get("SECRETS_DIR"), "secrets", root),
        video_width=_parse_int(env.get("VIDEO_WIDTH"), 720),
        video_height=_parse_int(env.get("VIDEO_HEIGHT"), 1280),
        video_fps=_parse_int(env.get("VIDEO_FPS"), 24),
        video_min_seconds=_parse_int(env.get("VIDEO_MIN_SECONDS"), 30),
        video_max_seconds=_parse_int(env.get("VIDEO_MAX_SECONDS"), 45),
        ffmpeg_path=ffmpeg_resolved,
        ffprobe_path=ffprobe_resolved,
        ffmpeg_threads=max(1, min(4, _parse_int(env.get("FFMPEG_THREADS"), 2))),
        max_concurrent_jobs=1,
        min_available_ram_mb=_parse_int(env.get("MIN_AVAILABLE_RAM_MB"), 1024),
        critical_min_available_ram_mb=_parse_int(env.get("CRITICAL_MIN_AVAILABLE_RAM_MB"), 400),
        min_free_disk_mb=_parse_int(env.get("MIN_FREE_DISK_MB"), 2048),
        max_cache_size_mb=_parse_int(env.get("MAX_CACHE_SIZE_MB"), 2048),
        max_upload_size_mb=_parse_int(env.get("MAX_UPLOAD_SIZE_MB"), 250),
        max_concurrent_downloads=max(1, min(2, _parse_int(env.get("MAX_CONCURRENT_DOWNLOADS"), 1))),
        llm_primary_provider=(env.get("LLM_PRIMARY_PROVIDER", "gemini").strip() or "gemini").lower(),
        llm_fallback_providers=_parse_csv(env.get("LLM_FALLBACK_PROVIDERS"), ["groq"]),
        llm_auto_fallback=_parse_bool(env.get("LLM_AUTO_FALLBACK"), True),
        offline_template_enabled=_parse_bool(env.get("OFFLINE_TEMPLATE_ENABLED"), False),
        ollama_enabled=_parse_bool(env.get("OLLAMA_ENABLED"), False),
        gemini_enabled=_parse_bool(env.get("GEMINI_ENABLED"), True),
        gemini_api_key=env.get("GEMINI_API_KEY", "").strip(),
        gemini_model=env.get("GEMINI_MODEL", "auto").strip() or "auto",
        gemini_temperature=_parse_float(env.get("GEMINI_TEMPERATURE"), 0.8),
        gemini_max_output_tokens=_parse_int(env.get("GEMINI_MAX_OUTPUT_TOKENS"), 4096),
        gemini_timeout_seconds=_parse_int(env.get("GEMINI_TIMEOUT_SECONDS"), 60),
        gemini_free_tier_confirmed=_parse_bool(env.get("GEMINI_FREE_TIER_CONFIRMED"), False),
        groq_enabled=_parse_bool(env.get("GROQ_ENABLED"), False),
        groq_api_key=env.get("GROQ_API_KEY", "").strip(),
        groq_model=env.get("GROQ_MODEL", "auto").strip() or "auto",
        groq_timeout_seconds=_parse_int(env.get("GROQ_TIMEOUT_SECONDS"), 60),
        groq_free_tier_confirmed=_parse_bool(env.get("GROQ_FREE_TIER_CONFIRMED"), False),
        tts_provider=(env.get("TTS_PROVIDER", "auto_cloud").strip() or "auto_cloud").lower(),
        tts_language=env.get("TTS_LANGUAGE", "hi").strip() or "hi",
        tts_voice=env.get("TTS_VOICE", "Kore").strip() or "Kore",
        gemini_tts_model=env.get("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts").strip() or "gemini-3.8-flash-lite-tts",
        gemini_tts_style=env.get("GEMINI_TTS_STYLE", "warm, calm, clear and motivating Hindi narrator").strip(),
        gemini_tts_timeout_seconds=max(15, _parse_int(env.get("GEMINI_TTS_TIMEOUT_SECONDS"), 90)),
        tts_generation_mode=(env.get("TTS_GENERATION_MODE", "full_script").strip() or "full_script").lower(),
        tts_audio_cache_enabled=_parse_bool(env.get("TTS_AUDIO_CACHE_ENABLED"), True),
        tts_auto_resume=_parse_bool(env.get("TTS_AUTO_RESUME"), True),
        tts_fallback_models=_parse_csv(env.get("TTS_FALLBACK_MODELS"), ["gemini-3.8-flash-tts"]),
        cloud_tts_api_key=env.get("CLOUD_TTS_API_KEY", "").strip(),
        google_tts_api_key=env.get("GOOGLE_TTS_API_KEY", "").strip(),
        azure_speech_key=env.get("AZURE_SPEECH_KEY", "").strip(),
        azure_speech_region=env.get("AZURE_SPEECH_REGION", "").strip(),
        azure_tts_voice=env.get("AZURE_TTS_VOICE", "hi-IN-MadhurNeural").strip() or "hi-IN-MadhurNeural",
        tts_speed=_parse_int(env.get("TTS_SPEED"), 150),
        tts_pitch=_parse_int(env.get("TTS_PITCH"), 50),
        tts_volume=_parse_int(env.get("TTS_VOLUME"), 100),
        espeak_path=_detect_espeak_binary(env.get("ESPEAK_PATH", "").strip(), root),
        subtitle_font_name=env.get("SUBTITLE_FONT_NAME", "Noto Sans Devanagari").strip() or "Noto Sans Devanagari",
        subtitle_font_size=_parse_int(env.get("SUBTITLE_FONT_SIZE"), 44),
        subtitle_highlight_color=env.get("SUBTITLE_HIGHLIGHT_COLOR", "#FFD166").strip() or "#FFD166",
        visual_provider=(env.get("VISUAL_PROVIDER", "wikimedia").strip() or "wikimedia").lower(),
        wikimedia_enabled=_parse_bool(env.get("WIKIMEDIA_ENABLED"), True),
        wikimedia_max_requests_per_minute=max(1, min(30, _parse_int(env.get("WIKIMEDIA_MAX_REQUESTS_PER_MINUTE"), 10))),
        pexels_enabled=_parse_bool(env.get("PEXELS_ENABLED"), False),
        pexels_api_key=env.get("PEXELS_API_KEY", "").strip(),
        pixabay_enabled=_parse_bool(env.get("PIXABAY_ENABLED"), False),
        pixabay_api_key=env.get("PIXABAY_API_KEY", "").strip(),
        allow_procedural_fallback=_parse_bool(env.get("ALLOW_PROCEDURAL_FALLBACK"), False),
        max_llm_requests_per_video=_parse_int(env.get("MAX_LLM_REQUESTS_PER_VIDEO"), 3),
        max_llm_requests_per_day=_parse_int(env.get("MAX_LLM_REQUESTS_PER_DAY"), 15),
        max_tts_requests_per_day=max(1, _parse_int(env.get("MAX_TTS_REQUESTS_PER_DAY"), 10)),
        max_tts_requests_per_video=max(1, _parse_int(env.get("MAX_TTS_REQUESTS_PER_VIDEO"), 2)),
        max_llm_retries=_parse_int(env.get("MAX_LLM_RETRIES"), 2),
        llm_cache_enabled=_parse_bool(env.get("LLM_CACHE_ENABLED"), True),
        llm_cache_ttl_hours=_parse_int(env.get("LLM_CACHE_TTL_HOURS"), 168),
        llm_input_token_budget=_parse_int(env.get("LLM_INPUT_TOKEN_BUDGET"), 4000),
        llm_cooldown_seconds=_parse_int(env.get("LLM_COOLDOWN_SECONDS"), 300),
        allow_paid_api=_parse_bool(env.get("ALLOW_PAID_API"), False),
        max_daily_api_cost_usd=max(0.0, _parse_float(env.get("MAX_DAILY_API_COST_USD"), 0.0)),
        max_monthly_api_cost_usd=max(0.0, _parse_float(env.get("MAX_MONTHLY_API_COST_USD"), 0.0)),
        background_music_enabled=_parse_bool(env.get("BACKGROUND_MUSIC_ENABLED"), False),
        background_music_volume=_parse_float(env.get("BACKGROUND_MUSIC_VOLUME"), 0.12),
        daily_video_limit=max(1, min(4, _parse_int(env.get("DAILY_VIDEO_LIMIT"), 2))),
        daily_publish_limit=max(1, min(4, _parse_int(env.get("DAILY_PUBLISH_LIMIT"), 2))),
        generation_time_1=env.get("GENERATION_TIME_1", "08:00").strip() or "08:00",
        generation_time_2=env.get("GENERATION_TIME_2", "14:00").strip() or "14:00",
        publish_time_1=env.get("PUBLISH_TIME_1", "12:30").strip() or "12:30",
        publish_time_2=env.get("PUBLISH_TIME_2", "19:00").strip() or "19:00",
        daily_publish_times=_parse_csv(env.get("DAILY_PUBLISH_TIMES"), ["12:30", "19:00"]),
        audience_learning_enabled=_parse_bool(env.get("AUDIENCE_LEARNING_ENABLED"), True),
        analytics_sync_time=env.get("ANALYTICS_SYNC_TIME", "22:00").strip() or "22:00",
        strategy_review_interval_days=max(1, _parse_int(env.get("STRATEGY_REVIEW_INTERVAL_DAYS"), 7)),
        exploration_min_days=max(1, _parse_int(env.get("EXPLORATION_MIN_DAYS"), 14)),
        min_mature_videos_per_category=max(2, _parse_int(env.get("MIN_MATURE_VIDEOS_PER_CATEGORY"), 5)),
        optimization_exploit_ratio=max(0.1, min(0.95, _parse_float(env.get("OPTIMIZATION_EXPLOIT_RATIO"), 0.60))),
        established_niche_exploit_ratio=max(0.2, min(0.98, _parse_float(env.get("ESTABLISHED_NICHE_EXPLOIT_RATIO"), 0.80))),
        allow_content_series=_parse_bool(env.get("ALLOW_CONTENT_SERIES"), True),
        max_series_episodes=max(2, min(5, _parse_int(env.get("MAX_SERIES_EPISODES"), 3))),
        review_required_before_publication=_parse_bool(env.get("REVIEW_REQUIRED_BEFORE_PUBLICATION"), True),
        auto_generate=_parse_bool(env.get("AUTO_GENERATE"), False),
        auto_upload=_parse_bool(env.get("AUTO_UPLOAD"), False),
        default_visibility=(env.get("DEFAULT_VISIBILITY", "private").strip() or "private").lower(),
        youtube_client_secrets_path=_resolve_path(
            env.get("YOUTUBE_CLIENT_SECRETS_PATH"), "secrets/client_secret.json", root
        ),
        youtube_token_path=_resolve_path(
            env.get("YOUTUBE_TOKEN_PATH"), "secrets/token.json", root
        ),
    )


def upsert_env_values(updates: Dict[str, str], env_path: Path | None = None) -> Path:
    """Safely update or insert key=value entries in local .env without losing comments."""
    target = env_path or (BASE_DIR / ".env")
    if not target.exists():
        example = BASE_DIR / ".env.example"
        target.write_text(example.read_text(encoding="utf-8") if example.exists() else "", encoding="utf-8")

    lines = target.read_text(encoding="utf-8").splitlines()
    remaining = dict(updates)
    new_lines: List[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            clean_val = str(remaining.pop(key)).replace("\r", "").replace("\n", "")
            new_lines.append(f"{key}={clean_val}")
        else:
            new_lines.append(line)
    for key, val in remaining.items():
        clean_val = str(val).replace("\r", "").replace("\n", "")
        new_lines.append(f"{key}={clean_val}")

    target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return target
