"""Local stand-in for the platform core schema (no-op where the real core exists).

Revision ID: 0001
Revises:
"""

import os

from alembic import op

from sqlfile import run_sql_file

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    if os.environ.get("CONCIERGE_SKIP_CORE_STANDIN") == "1":
        return
    run_sql_file("0001_core_standin.sql")


def downgrade() -> None:
    if os.environ.get("CONCIERGE_SKIP_CORE_STANDIN") == "1":
        return
    op.execute("DROP SCHEMA IF EXISTS core CASCADE")
