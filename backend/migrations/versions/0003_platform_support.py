"""Outbox, inbox, idempotency, webhook inbox, documented column additions, triggers and row-level security.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

from sqlfile import run_sql_file

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0003_platform_support.sql")


def downgrade() -> None:
    # Restore plan: 0003 only adds objects; downgrade by re-running 0002 on an empty schema.
    op.execute("DROP SCHEMA IF EXISTS concierge CASCADE")
    op.execute("CREATE SCHEMA concierge")
    run_sql_file("0002_concierge_schema.sql")
