"""Stage 0 smoke tests: configuration, core dependencies, and FFmpeg/FFprobe availability."""

from pathlib import Path

from app.config import Settings, check_media_binaries, get_settings


def test_settings_defaults():
    settings = Settings(_env_file=None)
    assert settings.app_name == "BeatCut Studio"
    assert settings.api_v1_prefix == "/api/v1"
    assert settings.s3_bucket == "beatcut-media"
    assert settings.ffmpeg_bin == "ffmpeg"
    assert settings.ffprobe_bin == "ffprobe"


def test_get_settings_singleton():
    assert get_settings() is get_settings()


def test_ffmpeg_and_ffprobe_available():
    versions = check_media_binaries()
    assert "ffmpeg version" in versions["ffmpeg"].lower()
    assert "ffprobe version" in versions["ffprobe"].lower()


def test_core_dependencies_importable():
    import boto3
    import celery
    import fastapi
    import librosa
    import pydantic_settings
    import redis
    import sqlalchemy
    import uvicorn

    for mod in (boto3, celery, fastapi, librosa, pydantic_settings, redis, sqlalchemy, uvicorn):
        assert mod is not None


def test_stage0_monorepo_files_exist():
    repo_root = Path(__file__).resolve().parents[2]
    assert (repo_root / "docker-compose.yml").is_file()
    assert (repo_root / "backend" / "pyproject.toml").is_file()
    assert (repo_root / "backend" / ".env.example").is_file()
    assert (repo_root / "mobile").is_dir()
