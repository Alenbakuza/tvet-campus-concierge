"""Student record service port (section 4.2): resolves a student number / date of birth / id to the canonical
person. Concierge stores only the student id and never copies marks or fees.

FakeStudentRecord reads the local core stand-in tables (seeded with synthetic students). The production adapter
calls the core student record API with a service token; see docs/integration-points.md.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.shared.core_models import Campus, Programme, Student


@dataclass(frozen=True)
class StudentProfile:
    id: uuid.UUID
    student_number: str
    first_name: str
    last_name: str
    date_of_birth: dt.date
    mobile_e164: str | None
    email: str | None
    campus_id: uuid.UUID | None
    campus_name: str | None
    programme_id: uuid.UUID | None
    programme_name: str | None
    level: str | None
    study_year: int | None
    funding_type: str | None
    registration_status: str
    home_language: str
    tags: tuple[str, ...]

    @property
    def display_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class StudentRecordPort(Protocol):
    async def find(self, session: AsyncSession, student_number: str, dob: dt.date) -> StudentProfile | None: ...
    async def get(self, session: AsyncSession, student_id: uuid.UUID) -> StudentProfile | None: ...


class FakeStudentRecord:
    async def _load(self, session: AsyncSession, where: object) -> StudentProfile | None:
        row = (
            await session.execute(
                select(Student, Campus.name, Programme.name)
                .outerjoin(Campus, Campus.id == Student.campus_id)
                .outerjoin(Programme, Programme.id == Student.programme_id)
                .where(where)  # type: ignore[arg-type]
            )
        ).first()
        if row is None:
            return None
        s, campus_name, programme_name = row
        return StudentProfile(
            id=s.id,
            student_number=s.student_number,
            first_name=s.first_name,
            last_name=s.last_name,
            date_of_birth=s.date_of_birth,
            mobile_e164=s.mobile_e164,
            email=s.email,
            campus_id=s.campus_id,
            campus_name=campus_name,
            programme_id=s.programme_id,
            programme_name=programme_name,
            level=s.level,
            study_year=s.study_year,
            funding_type=s.funding_type,
            registration_status=s.registration_status,
            home_language=s.home_language,
            tags=tuple(s.tags or ()),
        )

    async def find(self, session: AsyncSession, student_number: str, dob: dt.date) -> StudentProfile | None:
        p = await self._load(session, Student.student_number == student_number)
        # Compare date of birth after the lookup and return the same None for both failures (no enumeration).
        if p is None or p.date_of_birth != dob:
            return None
        return p

    async def get(self, session: AsyncSession, student_id: uuid.UUID) -> StudentProfile | None:
        return await self._load(session, Student.id == student_id)
