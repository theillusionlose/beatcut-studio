"""Application configuration and system media tool checks."""

from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Centralized configuration loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "BeatCut Studio"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"

    # Database
    database_url: str = "postgresql+psycopg://beatcut:beatcut_dev@localhost:5432/beatcut"

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_task_always_eager: bool = False

    # Object Storage (MinIO / Cloudflare R2 / S3)
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "beatcut-media"
    s3_region: str = "us-east-1"
    s3_use_ssl: bool = False

    # LLM Provider
    llm_provider: Literal["gemini", "mock"] = "gemini"
    gemini_api_key: str = Field(default="")
    gemini_model: str = "gemini-2.5-flash"

    # Lip-Sync Provider
    lipsync_provider: Literal["mock", "musetalk", "latentsync", "synclabs"] = "mock"
    lipsync_api_url: str = ""
    lipsync_api_key: str = ""

    # Media Binaries
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def _probe_binary_version(binary: str) -> str:
    resolved = shutil.which(binary)
    if resolved is None:
        raise FileNotFoundError(
            f"Required media binary '{binary}' was not found on PATH."
        )
    result = subprocess.run(
        [resolved, "-version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    first_line = result.stdout.splitlines()[0].strip() if result.stdout else ""
    if not first_line:
        raise RuntimeError(f"Failed to read version output from '{binary}'.")
    return first_line


def check_media_binaries(settings: Settings | None = None) -> dict[str, str]:
    """Verify that ffmpeg and ffprobe are installed and executable."""
    cfg = settings or get_settings()
    return {
        "ffmpeg": _probe_binary_version(cfg.ffmpeg_bin),
        "ffprobe": _probe_binary_version(cfg.ffprobe_bin),
    }
