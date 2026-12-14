"""Test set-up. Integration tests need PostgreSQL with pgvector; the URL comes from CONCIERGE_TEST_DATABASE_URL
(default: a database called concierge_test on localhost). The database is recreated, migrated with Alembic and
seeded once per test run, so every run starts from the same synthetic data."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from asgi_lifespan import LifespanManager

ROOT = Path(__file__).resolve().parents[1]
TEST_DB_URL = os.environ.get("CONCIERGE_TEST_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/concierge_test")
API = "/api/v1/concierge"


def _recreate_database() -> None:
    import psycopg

    base, name = TEST_DB_URL.rsplit("/", 1)
    admin = base.replace("postgresql+psycopg://", "postgresql://") + "/postgres"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        c.execute(f'CREATE DATABASE "{name}"')
    env = {**os.environ, "CONCIERGE_DATABASE_URL": TEST_DB_URL}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)


@pytest.fixture(scope="session")
def settings() -> Any:
    from concierge.settings import Settings

    return Settings(env="test", database_url=TEST_DB_URL, job_mode="inline", dev_login_enabled=True)


@pytest.fixture(scope="session")
async def app(settings: Any) -> AsyncIterator[Any]:
    _recreate_database()
    from concierge.container import deps
    from concierge.main import create_app
    from concierge.seed import seed, seed_articles
    from concierge.shared.db import DbContext

    application = create_app(settings)
    async with deps().db.unit_of_work(DbContext.system()) as s:
        await seed(s)
    await seed_articles()
    async with LifespanManager(application):
        yield application


@pytest.fixture(scope="session")
async def client(app: Any) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def drain() -> None:
    from concierge.shared import jobs

    await jobs.settle()


async def login(client: httpx.AsyncClient, **who: Any) -> dict[str, str]:
    r = await client.post(f"{API}/dev/login", json=who)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
