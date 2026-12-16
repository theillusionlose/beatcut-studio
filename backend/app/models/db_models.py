"""SQLAlchemy ORM models for Project, Scene, and Job."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ProjectModel(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    music_style: Mapped[str] = mapped_column(String(120), nullable=False)
    aspect_ratio: Mapped[str] = mapped_column(String(10), nullable=False, default="16:9")
    target_clip_duration: Mapped[float] = mapped_column(Float, nullable=False, default=8.0)
    lyrics_raw: Mapped[str] = mapped_column(Text, nullable=False, default="")
    character_bible: Mapped[dict] = mapped_column(JSON, nullable=False)
    reference_image_keys: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    audio_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    vocals_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    audio_analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    final_video_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    scenes: Mapped[list[SceneModel]] = relationship(
        "SceneModel",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="SceneModel.index",
    )
    jobs: Mapped[list[JobModel]] = relationship(
        "JobModel",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="JobModel.created_at.desc()",
    )


class SceneModel(Base):
    __tablename__ = "scenes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    target_duration_sec: Mapped[float] = mapped_column(Float, nullable=False)
    lyrics_segment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    scene_description: Mapped[str] = mapped_column(Text, nullable=False)
    video_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    lip_sync_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    speed_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="auto_fit")
    transition_in: Mapped[str] = mapped_column(String(32), nullable=False, default="cut")
    raw_clip_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    raw_clip_etag: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_clip_duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    lipsynced_clip_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    lipsync_cache_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="empty")

    project: Mapped[ProjectModel] = relationship("ProjectModel", back_populates="scenes")


class JobModel(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_step: Mapped[str] = mapped_column(String(255), nullable=False, default="Queued")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    project: Mapped[ProjectModel] = relationship("ProjectModel", back_populates="jobs")
