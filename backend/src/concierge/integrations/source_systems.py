"""Source system ports reached through the integration hub (section 7.4): student information system (timetable,
released results, registration, key dates, exams), finance (fee account), NSFAS/funder status and stipends.

The fakes generate deterministic synthetic data from the student id, so every developer and test sees the same
values, and can be switched off to rehearse outages (journey J-10: "take finance stub down").
"""

from __future__ import annotations

import datetime as dt
import hashlib
import random
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from concierge.shared import clock


class SourceUnavailable(Exception):
    """The source system did not answer in time (circuit open, timeout or 5xx)."""


@dataclass(frozen=True)
class ClassSession:
    starts_at: dt.datetime
    ends_at: dt.datetime
    subject: str
    venue: str
    lecturer: str
    changed: bool = False
    change_note: str | None = None


@dataclass(frozen=True)
class SubjectResult:
    subject: str
    period: str
    mark: int
    outcome: str
    components: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Payment:
    paid_on: dt.date
    amount: Decimal
    reference: str


@dataclass(frozen=True)
class FeeAccount:
    balance: Decimal
    due_date: dt.date | None
    due_amount: Decimal
    payment_reference: str
    last_payments: tuple[Payment, ...]
    as_at: dt.datetime


@dataclass(frozen=True)
class FundingStatus:
    funder: str  # NSFAS | bursary | none
    status_code: str  # funder's code, mapped to wording by the selfservice module
    outstanding_documents: tuple[str, ...]
    as_at: dt.datetime


@dataclass(frozen=True)
class StipendStatus:
    status: str  # approved | paid | on_hold | not_applicable
    period: str
    expected_on: dt.date | None
    as_at: dt.datetime


@dataclass(frozen=True)
class RegistrationInfo:
    status: str
    programme: str
    campus: str
    level: str
    key_dates: tuple[tuple[str, dt.date], ...]
    exams: tuple[tuple[str, dt.datetime, str], ...]  # subject, starts_at, venue


class StudentInfoSystem(Protocol):
    async def timetable(self, student_id: uuid.UUID, start: dt.date, end: dt.date) -> list[ClassSession]: ...
    async def results(self, student_id: uuid.UUID) -> list[SubjectResult]: ...
    async def registration(
        self, student_id: uuid.UUID, programme: str, campus: str, level: str, status: str
    ) -> RegistrationInfo: ...


class FinanceSystem(Protocol):
    async def fee_account(self, student_id: uuid.UUID) -> FeeAccount: ...


class FunderStatus(Protocol):
    async def funding(self, student_id: uuid.UUID, funding_type: str | None) -> FundingStatus: ...


def _rng(student_id: uuid.UUID, salt: str) -> random.Random:
    seed = int.from_bytes(hashlib.sha256(f"{student_id}:{salt}".encode()).digest()[:8], "big")
    return random.Random(seed)


SUBJECTS = [
    ("Mathematics N4", "Mr Pillay"),
    ("Engineering Science N4", "Ms Khumalo"),
    ("Electrical Trade Theory", "Mr Dube"),
    ("Industrial Electronics N4", "Ms Naidoo"),
    ("Business English", "Ms Mokoena"),
    ("Life Orientation", "Mr Ndlovu"),
]
VENUES = ["Block A 12", "Block B 03", "Workshop 2", "Lab 1", "Hall C"]

# Results released by the registrar (BR-CC-02): only these periods are ever returned.
RELEASED_PERIODS = ["2026 Trimester 1", "2026 Trimester 2"]


@dataclass
class OutageSwitch:
    """Lets tests and the simulator take a source system down."""

    down: set[str] = field(default_factory=set)

    def check(self, system: str) -> None:
        if system in self.down:
            raise SourceUnavailable(system)


outages = OutageSwitch()


class FakeSIS:
    async def timetable(self, student_id: uuid.UUID, start: dt.date, end: dt.date) -> list[ClassSession]:
        outages.check("sis")
        r = _rng(student_id, "timetable")
        subjects = r.sample(SUBJECTS, 4)
        out: list[ClassSession] = []
        day = start
        while day <= end:
            if day.weekday() < 5:
                for slot, hour in enumerate((8, 10, 13)):
                    if (day.toordinal() + slot) % 4 == 3:
                        continue
                    subj, lecturer = subjects[(day.toordinal() + slot) % len(subjects)]
                    starts = dt.datetime.combine(day, dt.time(hour), tzinfo=clock.SAST)
                    changed = (day.toordinal() + slot) % 9 == 0
                    out.append(
                        ClassSession(
                            starts_at=starts,
                            ends_at=starts + dt.timedelta(minutes=90),
                            subject=subj,
                            venue=VENUES[(day.toordinal() + slot) % len(VENUES)],
                            lecturer=lecturer,
                            changed=changed,
                            change_note="Venue changed" if changed else None,
                        )
                    )
            day += dt.timedelta(days=1)
        return out

    async def results(self, student_id: uuid.UUID) -> list[SubjectResult]:
        outages.check("sis")
        r = _rng(student_id, "results")
        out = []
        for period in RELEASED_PERIODS:
            for subj, _ in r.sample(SUBJECTS, 3):
                ica, exam = r.randint(40, 95), r.randint(35, 95)
                mark = round(ica * 0.4 + exam * 0.6)
                out.append(
                    SubjectResult(
                        subject=subj,
                        period=period,
                        mark=mark,
                        outcome="Pass" if mark >= 50 else "Not yet competent",
                        components=(("Classwork (ICASS)", ica), ("Exam", exam)),
                    )
                )
        return out

    async def registration(self, student_id: uuid.UUID, programme: str, campus: str, level: str, status: str) -> RegistrationInfo:
        outages.check("sis")
        year = clock.today_sast().year
        r = _rng(student_id, "exams")
        exams = []
        for i, (subj, _) in enumerate(r.sample(SUBJECTS, 3)):
            starts = dt.datetime(year, 11, 10 + i * 3, 9, 0, tzinfo=clock.SAST)
            if starts < clock.now():
                starts = starts.replace(year=year + 1)
            exams.append((subj, starts, "Exam Hall C"))
        return RegistrationInfo(
            status=status,
            programme=programme,
            campus=campus,
            level=level,
            key_dates=(
                ("Registration for next term closes", dt.date(year + 1, 1, 24)),
                ("Classes start", dt.date(year + 1, 1, 27)),
                ("Fee payment due", dt.date(year + 1, 2, 28)),
            ),
            exams=tuple(exams),
        )


class FakeFinance:
    async def fee_account(self, student_id: uuid.UUID) -> FeeAccount:
        outages.check("finance")
        r = _rng(student_id, "fees")
        balance = Decimal(r.choice([0, 1250, 3480, 5600, 12450])) + Decimal(r.randint(0, 99)) / 100
        today = clock.today_sast()
        payments = tuple(
            Payment(
                paid_on=today - dt.timedelta(days=30 * (i + 1)),
                amount=Decimal(r.choice([500, 1000, 1500])),
                reference=f"PAY{r.randint(100000, 999999)}",
            )
            for i in range(2)
        )
        due = today.replace(day=28) if today.day < 28 else (today + dt.timedelta(days=10)).replace(day=28)
        return FeeAccount(
            balance=balance,
            due_date=due if balance > 0 else None,
            due_amount=min(balance, Decimal(1500)),
            payment_reference=f"FEE-{str(student_id)[:8].upper()}",
            last_payments=payments,
            as_at=clock.now(),
        )


# Funder status codes as delivered by the hub's NSFAS file mapping. Unknown codes must raise an alert (SD-04).
class FakeFunder:
    async def funding(self, student_id: uuid.UUID, funding_type: str | None) -> FundingStatus:
        outages.check("funder")
        if not funding_type or funding_type == "self":
            return FundingStatus(funder="none", status_code="NOT_FUNDED", outstanding_documents=(), as_at=clock.now())
        r = _rng(student_id, "funding")
        code = r.choice(["APPROVED", "APPROVED", "PENDING_DOCS", "EVALUATION", "XQ9"])
        docs = ("Parent or guardian ID copy", "Proof of household income") if code == "PENDING_DOCS" else ()
        return FundingStatus(
            funder="NSFAS" if funding_type == "nsfas" else "Bursary",
            status_code=code,
            outstanding_documents=docs,
            as_at=clock.now(),
        )
