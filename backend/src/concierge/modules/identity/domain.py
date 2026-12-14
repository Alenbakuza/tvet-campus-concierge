"""Identity domain (FR-CC-ID-01..08, BR-CC-01, ADR-CC-05). Pure Python: no framework or database imports."""

from __future__ import annotations

import datetime as dt
import secrets
import uuid
from dataclasses import dataclass, field

_ISSUER = object()


@dataclass(frozen=True)
class VerifiedStudent:
    """Proof that a request may receive this student's personal data (section 8.4 "Identity checks").

    Only the identity module can construct one (it passes the private issuer token). Every self-service tool
    takes a VerifiedStudent, so calling a tool with a bare, unverified student id is a type error, and the
    student id always comes from the session, never from model output.
    """

    student_id: uuid.UUID
    channel: str
    identity_id: uuid.UUID | None
    verified_at: dt.datetime
    language: str = "en"
    campus_id: uuid.UUID | None = None
    _issuer: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._issuer is not _ISSUER:
            raise TypeError("VerifiedStudent can only be issued by the identity module")


def issue_verified(
    student_id: uuid.UUID,
    channel: str,
    identity_id: uuid.UUID | None,
    verified_at: dt.datetime,
    language: str = "en",
    campus_id: uuid.UUID | None = None,
) -> VerifiedStudent:
    return VerifiedStudent(student_id, channel, identity_id, verified_at, language, campus_id, _ISSUER)


def verification_is_fresh(status: str, verified_at: dt.datetime | None, now: dt.datetime, reverify_days: int) -> bool:
    """BR-CC-01: personal data only on an address verified within the last [180] days."""
    return status == "verified" and verified_at is not None and now - verified_at <= dt.timedelta(days=reverify_days)


def generate_code(length: int = 6) -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(length))


def is_locked(locked_at: dt.datetime | None, unlocked_by: uuid.UUID | None, now: dt.datetime, lockout_minutes: int) -> bool:
    return locked_at is not None and unlocked_by is None and now - locked_at < dt.timedelta(minutes=lockout_minutes)
