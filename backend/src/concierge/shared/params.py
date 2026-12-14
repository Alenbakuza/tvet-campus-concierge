"""Business parameters (section 8.6), stored in core.settings and cached for at most 60 seconds so a change takes
effect within one minute without a deployment. Defaults below are the specification's defaults; values marked
ASSUMED are this build's choice where the document leaves the value open (see docs/decisions.md).
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.shared.core_models import Settings as SettingRow

DEFAULTS: dict[str, Any] = {
    "otp.length": 6,
    "otp.ttl_seconds": 300,
    "otp.max_per_hour_student": 5,
    "otp.max_per_hour_ip": 20,
    "otp.max_attempts": 5,
    "otp.lockout_minutes": 15,
    "identity.reverify_days": 180,
    "identity.max_numbers_per_student": 3,
    "session.ttl_minutes": 30,
    "nlu.confidence_min": 0.6,
    "nlu.max_clarifications": 2,
    "rag.score_min": 0.62,
    "rag.top_k": 6,
    "rag.candidates": 20,
    "quiet_hours.start": "20:00",
    "quiet_hours.end": "07:00",
    # Minutes of business time by priority (BR-CC-08). Low = 1 working day, ASSUMED 8 business hours.
    "sla.urgent.first_response_min": 30,
    "sla.high.first_response_min": 120,
    "sla.normal.first_response_min": 240,
    "sla.low.first_response_min": 480,
    # Resolution targets are not given in the document. ASSUMED: urgent 1 day, high 2, normal 3, low 5 (business).
    "sla.urgent.resolution_min": 480,
    "sla.high.resolution_min": 960,
    "sla.normal.resolution_min": 1440,
    "sla.low.resolution_min": 2400,
    "sla.escalate_at_pct": [75, 100],
    "ticket.autoresolve_days": 7,
    "ticket.reopen_days": 7,
    "ticket.pending_reminder_hours": 48,
    "ticket.lock_seconds": 60,
    "appointment.cancel_cutoff_hours": 4,
    "appointment.max_active_per_service": 2,
    "appointment.no_show_warning_threshold": 3,
    "broadcast.max_per_second": 20,
    "survey.min_group_size": 5,
    "export.approval_rows": 10000,
    "ai.monthly_token_budget": 2_000_000,  # ASSUMED; "set at kickoff" in the document
    "chat.max_message_chars": 1000,
    "chat.rate_per_minute": 10,
    "welfare.oncall_contact": "Campus wellness on-call line: 0800 000 000",  # ASSUMED placeholder number
    "student_number.pattern": r"^\d{8,10}$",
    "status.stale_hours": 24,
}

_TTL = 60.0


class Params:
    def __init__(self) -> None:
        self._cache: dict[str, Any] = {}
        self._loaded_at = 0.0

    async def _refresh(self, session: AsyncSession) -> None:
        rows = (await session.execute(select(SettingRow.key, SettingRow.value))).all()
        self._cache = {k: v for k, v in rows}
        self._loaded_at = time.monotonic()

    async def get(self, session: AsyncSession, key: str) -> Any:
        if time.monotonic() - self._loaded_at > _TTL:
            await self._refresh(session)
        if key in self._cache:
            return self._cache[key]
        if key not in DEFAULTS:
            raise KeyError(f"unknown parameter {key}")
        return DEFAULTS[key]

    def invalidate(self) -> None:
        self._loaded_at = 0.0


params = Params()
