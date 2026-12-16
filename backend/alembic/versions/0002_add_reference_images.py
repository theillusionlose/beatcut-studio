"""Add reference_image_keys column to projects table.

Revision ID: 0002_add_reference_images
Revises: 0001_initial_schema
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0002_add_reference_images"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "reference_image_keys",
            sa.JSON(),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("projects", "reference_image_keys")
