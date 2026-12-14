"""Helper to run a reviewed SQL file from a migration."""

from __future__ import annotations

from pathlib import Path

from alembic import op

SQL_DIR = Path(__file__).parent / "sql"


def run_sql_file(name: str) -> None:
    sql = (SQL_DIR / name).read_text(encoding="utf-8")
    # Send the script straight to psycopg without parameters, so '%' in format() strings is not a placeholder.
    dbapi_conn = op.get_bind().connection.driver_connection
    with dbapi_conn.cursor() as cur:
        cur.execute(sql.encode("utf-8"))
