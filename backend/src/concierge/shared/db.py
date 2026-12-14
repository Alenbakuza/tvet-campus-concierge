"""Database engine, sessions and the row-level security context (section 6.1, 8.2).

Each unit of work opens one transaction. Immediately after BEGIN the session sets the transaction-local
settings that the RLS policies read (app.privileged, app.student_id). A session without a context sees no
personal rows at all, which makes a forgotten authorisation check fail closed.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Session


class Base(DeclarativeBase):
    pass


@dataclass(frozen=True)
class DbContext:
    """Who the transaction acts for. privileged=True for staff (after their own authorisation check) and
    for system jobs; a student context carries the student id."""

    privileged: bool
    student_id: uuid.UUID | None = None

    @staticmethod
    def system() -> DbContext:
        return DbContext(privileged=True)

    @staticmethod
    def student(student_id: uuid.UUID) -> DbContext:
        return DbContext(privileged=False, student_id=student_id)

    @staticmethod
    def anonymous() -> DbContext:
        return DbContext(privileged=False)


@event.listens_for(Session, "after_begin")
def _apply_rls_context(session: Session, transaction: Any, connection: Any) -> None:
    ctx: DbContext | None = session.info.get("db_context")
    privileged = "on" if ctx and ctx.privileged else "off"
    student = str(ctx.student_id) if ctx and ctx.student_id else ""
    connection.exec_driver_sql(
        "SELECT set_config('app.privileged', %s, true), set_config('app.student_id', %s, true)",
        (privileged, student),
    )


class Database:
    def __init__(self, url: str, pool_size: int = 10, statement_timeout_ms: int = 10_000) -> None:
        self.engine: AsyncEngine = create_async_engine(
            url,
            pool_size=pool_size,
            max_overflow=pool_size,
            pool_pre_ping=True,
            connect_args={
                "options": f"-c statement_timeout={statement_timeout_ms} "
                "-c idle_in_transaction_session_timeout=30000 -c timezone=UTC"
            },
        )
        self._factory = async_sessionmaker(self.engine, expire_on_commit=False, autoflush=True)

    def session(self, ctx: DbContext) -> AsyncSession:
        s = self._factory()
        s.info["db_context"] = ctx
        return s

    @asynccontextmanager
    async def unit_of_work(self, ctx: DbContext) -> AsyncIterator[AsyncSession]:
        """One transaction: commit on success, roll back on any exception."""
        s = self.session(ctx)
        try:
            yield s
            await s.commit()
        except BaseException:
            await s.rollback()
            raise
        finally:
            await s.close()

    async def dispose(self) -> None:
        await self.engine.dispose()
