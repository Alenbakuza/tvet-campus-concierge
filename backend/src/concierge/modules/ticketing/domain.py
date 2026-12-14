"""Ticket lifecycle (section 4.6 "Ticket lifecycle") and routing rules (FR-CC-TK-03). Pure domain code."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Any

from concierge.shared.errors import StateConflict, ValidationFailed, field_error

STATUSES = ("new", "open", "pending_student", "pending_internal", "on_hold", "resolved", "closed")
PRIORITIES = ("low", "normal", "high", "urgent")
PRIORITY_RANK = {p: i for i, p in enumerate(PRIORITIES)}
RESOLUTION_CODES = ("answered", "action_taken", "referred", "duplicate", "no_response", "not_in_scope", "cancelled_by_student")
CLOCK_STOPPED = frozenset({"pending_student", "on_hold"})  # SLA clock stops; runs in new, open, pending_internal
OPEN_STATES = frozenset({"new", "open", "pending_student", "pending_internal", "on_hold"})

# (from, action) -> to. Anything not listed is STATE_CONFLICT.
TRANSITIONS: dict[tuple[str, str], str] = {
    ("new", "accept"): "open",
    ("open", "ask_student"): "pending_student",
    ("pending_student", "student_replied"): "open",
    ("pending_student", "autoresolve"): "resolved",
    ("open", "wait_internal"): "pending_internal",
    ("pending_internal", "internal_done"): "open",
    ("open", "hold"): "on_hold",
    ("on_hold", "release"): "open",
    ("open", "resolve"): "resolved",
    ("pending_internal", "resolve"): "resolved",
    ("resolved", "reopen"): "open",
    ("resolved", "close"): "closed",
    # Merge closes a duplicate from any open state (FR-CC-TK-08); recorded as resolved with code "duplicate".
    **{(s, "merge"): "resolved" for s in ("new", "open", "pending_student", "pending_internal", "on_hold")},
}

# PATCH status -> action, for agents changing status from the workspace.
STATUS_ACTIONS: dict[tuple[str, str], str] = {
    (src, dst): action for (src, action), dst in TRANSITIONS.items() if action not in ("merge", "autoresolve")
}


def transition(current: str, action: str) -> str:
    try:
        return TRANSITIONS[(current, action)]
    except KeyError as exc:
        raise StateConflict(f"A ticket that is {current.replace('_', ' ')} cannot be changed that way") from exc


def action_for(current: str, target: str) -> str:
    if current == target:
        raise StateConflict("The ticket already has that status")
    try:
        return STATUS_ACTIONS[(current, target)]
    except KeyError as exc:
        raise StateConflict(f"A ticket cannot move from {current.replace('_', ' ')} to {target.replace('_', ' ')}") from exc


def check_resolution(code: str | None) -> str:
    if code not in RESOLUTION_CODES:
        raise ValidationFailed(errors=[field_error("resolution_code", "REQUIRED", "Choose a resolution code")])
    return code


def check_hold(reason: str | None, review_on: dt.date | None, today: dt.date) -> None:
    errors = []
    if not reason or not reason.strip():
        errors.append(field_error("hold_reason", "REQUIRED", "Give a reason for the hold"))
    if review_on is None or review_on < today:
        errors.append(field_error("hold_review_on", "REQUIRED", "Choose a review date from today"))
    if errors:
        raise ValidationFailed(errors=errors)


def can_student_reopen(status: str, resolved_at: dt.datetime | None, now: dt.datetime, reopen_days: int) -> bool:
    return status == "resolved" and resolved_at is not None and now - resolved_at <= dt.timedelta(days=reopen_days)


def make_ref(year: int, seq: int) -> str:
    return f"CC-{year}-{seq:06d}"


@dataclass(frozen=True)
class RoutingInput:
    category: str
    priority: str = "normal"
    campus_id: uuid.UUID | None = None
    programme_id: uuid.UUID | None = None
    language: str | None = None
    welfare: bool = False


@dataclass(frozen=True)
class RuleSpec:
    id: uuid.UUID
    priority_order: int
    conditions: dict[str, Any]
    queue_id: uuid.UUID
    active: bool = True


@dataclass
class RoutingTrace:
    queue_id: uuid.UUID | None
    rule_id: uuid.UUID | None
    steps: list[dict[str, Any]] = field(default_factory=list)


def _matches(cond: dict[str, Any], t: RoutingInput) -> tuple[bool, str]:
    for key, wanted in cond.items():
        if key == "welfare":
            if bool(wanted) != t.welfare:
                return False, f"welfare is {t.welfare}"
            continue
        value = getattr(t, key, None)
        allowed = [str(w) for w in (wanted if isinstance(wanted, list) else [wanted])]
        if value is None or str(value) not in allowed:
            return False, f"{key}={value} not in {allowed}"
    return True, "all conditions matched"


def route(rules: list[RuleSpec], t: RoutingInput) -> RoutingTrace:
    """First active rule by priority_order wins; a rule with no conditions is a catch-all."""
    trace = RoutingTrace(None, None)
    for r in sorted(rules, key=lambda r: r.priority_order):
        if not r.active:
            trace.steps.append({"rule_id": str(r.id), "matched": False, "why": "inactive"})
            continue
        ok, why = _matches(r.conditions, t)
        trace.steps.append({"rule_id": str(r.id), "matched": ok, "why": why})
        if ok:
            trace.queue_id, trace.rule_id = r.queue_id, r.id
            return trace
    return trace


@dataclass(frozen=True)
class AgentCandidate:
    staff_id: uuid.UUID
    status: str
    open_load: int
    max_load: int
    languages: tuple[str, ...]
    skills: tuple[str, ...]


def pick_agent(cands: list[AgentCandidate], language: str | None, category: str) -> AgentCandidate | None:
    """Section 8.4 "Assignment": online, matching skill and language, lowest open_load below max_load."""
    eligible = [
        c
        for c in cands
        if c.status == "online"
        and c.open_load < c.max_load
        and (not language or language in c.languages)
        and (not c.skills or category in c.skills or "*" in c.skills)
    ]
    if not eligible:
        return None
    return sorted(eligible, key=lambda c: (c.open_load, str(c.staff_id)))[0]
