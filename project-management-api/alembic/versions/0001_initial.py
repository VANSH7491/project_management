"""initial schema + full-text search triggers

Revision ID: 0001_initial
Revises:
Create Date: 2024-01-01 00:00:00

This migration creates the entire schema from the SQLAlchemy metadata (so the
ORM models remain the single source of truth for columns and indexes) and then
installs the PostgreSQL full-text-search triggers that keep
issues.search_vector in sync with the issue title/description and the text of
all of its comments.
"""
from __future__ import annotations

from alembic import op

# Import models so Base.metadata is fully populated
import app.models  # noqa: F401
from app.core.database import Base
from app.core.fts import CREATE_STATEMENTS, DROP_STATEMENTS

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # Create all tables + indexes from the ORM metadata
    Base.metadata.create_all(bind=bind)
    # Full-text search triggers
    for stmt in CREATE_STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    for stmt in DROP_STATEMENTS:
        op.execute(stmt)
    Base.metadata.drop_all(bind=bind)
