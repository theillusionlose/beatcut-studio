"""Initial schema: projects, scenes, and jobs tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("music_style", sa.String(length=120), nullable=False),
        sa.Column("aspect_ratio", sa.String(length=10), nullable=False, server_default="16:9"),
        sa.Column("target_clip_duration", sa.Float(), nullable=False, server_default="8.0"),
        sa.Column("lyrics_raw", sa.Text(), nullable=False, server_default=""),
        sa.Column("character_bible", sa.JSON(), nullable=False),
        sa.Column("audio_key", sa.String(length=512), nullable=True),
        sa.Column("vocals_key", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("audio_analysis", sa.JSON(), nullable=True),
        sa.Column("final_video_key", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "scenes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("target_duration_sec", sa.Float(), nullable=False),
        sa.Column("lyrics_segment", sa.Text(), nullable=False, server_default=""),
        sa.Column("scene_description", sa.Text(), nullable=False),
        sa.Column("video_prompt", sa.Text(), nullable=False),
        sa.Column("lip_sync_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("speed_mode", sa.String(length=32), nullable=False, server_default="auto_fit"),
        sa.Column("transition_in", sa.String(length=32), nullable=False, server_default="cut"),
        sa.Column("raw_clip_key", sa.String(length=512), nullable=True),
        sa.Column("raw_clip_etag", sa.String(length=128), nullable=True),
        sa.Column("raw_clip_duration_sec", sa.Float(), nullable=True),
        sa.Column("lipsynced_clip_key", sa.String(length=512), nullable=True),
        sa.Column("lipsync_cache_hash", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="empty"),
    )
    op.create_index("ix_scenes_project_id", "scenes", ["project_id"])

    op.create_table(
        "jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("current_step", sa.String(length=255), nullable=False, server_default="Queued"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_jobs_project_id", "jobs", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_jobs_project_id", table_name="jobs")
    op.drop_table("jobs")
    op.drop_index("ix_scenes_project_id", table_name="scenes")
    op.drop_table("scenes")
    op.drop_table("projects")
