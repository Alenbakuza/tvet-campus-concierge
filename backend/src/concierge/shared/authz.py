"""Authorisation (section 3.1, 10.2, ADR-04): role-based access with attribute conditions, deny by default.

The executable policies for deployment are the Cerbos YAML files in policies/. This module is the in-process
policy decision point used locally and in tests; it encodes the same role matrix (section 3.1) rule for rule,
and every rule carries the id of its Cerbos counterpart so decisions can be traced. `CerbosAuthorizer` calls a
real PDP when CONCIERGE_AUTHZ_MODE=cerbos. tests/unit/test_policies.py exercises every role against every
action in the matrix.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from concierge.shared.auth import Principal
from concierge.shared.errors import Forbidden

log = logging.getLogger("concierge.authz")


@dataclass(frozen=True)
class Resource:
    kind: str
    id: str | None = None
    attr: dict[str, Any] = field(default_factory=dict)


Cond = Callable[[Principal, Resource], bool]


def _always(p: Principal, r: Resource) -> bool:
    return True


def _own(p: Principal, r: Resource) -> bool:
    sid = r.attr.get("student_id")
    return sid is not None and str(sid) == str(p.id)


def _in_queue(p: Principal, r: Resource) -> bool:
    q = r.attr.get("queue_id")
    return q is not None and uuid.UUID(str(q)) in p.queue_ids


def _in_campus(p: Principal, r: Resource) -> bool:
    if p.all_campuses:
        return True
    c = r.attr.get("campus_id")
    return c is None or uuid.UUID(str(c)) in p.campus_ids


def _not_creator(p: Principal, r: Resource) -> bool:
    creator = r.attr.get("created_by") or r.attr.get("author_id")
    return creator is None or str(creator) != str(p.id)


def _assignee_or_supervisor(p: Principal, r: Resource) -> bool:
    return str(r.attr.get("assignee_id")) == str(p.id) or ("supervisor" in p.roles and _in_campus(p, r))


def _mfa(p: Principal, r: Resource) -> bool:
    return p.mfa


def _all(*conds: Cond) -> Cond:
    return lambda p, r: all(c(p, r) for c in conds)


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str
    actions: frozenset[str]
    roles: frozenset[str]
    cond: Cond = _always


def rule(rid: str, kind: str, actions: str, roles: str, cond: Cond = _always) -> Rule:
    return Rule(rid, kind, frozenset(actions.split()), frozenset(roles.split()), cond)


STAFF_DASHBOARD = (
    "agent supervisor knowledge_manager content_editor communications_officer appointment_officer"
    " document_officer administrator information_officer analyst"
)

RULES: list[Rule] = [
    # Conversations and tickets
    rule("conversation.student.own", "concierge:conversation", "read send feedback", "student", _own),
    rule("conversation.agent.queue", "concierge:conversation", "read reply return_to_bot", "agent", _in_queue),
    rule("conversation.supervisor.campus", "concierge:conversation", "read reply return_to_bot", "supervisor", _in_campus),
    rule("conversation.io.read", "concierge:conversation", "read", "information_officer"),
    rule("ticket.student.own", "concierge:ticket", "read reply rate reopen", "student", _own),
    rule("ticket.student.create", "concierge:ticket", "create_own", "student"),
    rule("ticket.agent.queue", "concierge:ticket", "read reply note update assign_self lock link watch", "agent", _in_queue),
    rule("ticket.agent.reassign", "concierge:ticket", "reassign escalate", "agent", _in_queue),
    rule("ticket.staff.create", "concierge:ticket", "create_on_behalf", "agent supervisor"),
    rule(
        "ticket.supervisor.campus",
        "concierge:ticket",
        "read reply note update assign_self lock link watch reassign escalate merge bulk_update change_sla",
        "supervisor",
        _in_campus,
    ),
    rule("ticket.context", "concierge:ticket", "read_context", "agent supervisor", _all(_assignee_or_supervisor, _mfa)),
    rule("canned.staff", "concierge:canned_response", "read create update", "agent supervisor"),
    rule("queue.live", "concierge:queue", "read_live", "supervisor"),
    rule("queue.read", "concierge:queue", "read", "agent supervisor administrator"),
    rule("queue.config", "concierge:queue", "configure simulate", "supervisor administrator"),
    rule("identity.student.own", "concierge:identity", "read unlink", "student", _own),
    rule("identity.staff.block", "concierge:identity", "block unlock_otp", "agent supervisor"),
    rule("consent.student.own", "concierge:consent", "read update", "student", _own),
    # Knowledge and content
    rule("article.read.published", "concierge:article", "read_published", "student " + STAFF_DASHBOARD),
    rule("article.draft", "concierge:article", "read create update submit", "supervisor knowledge_manager content_editor"),
    rule("article.approve", "concierge:article", "approve publish reject retire", "knowledge_manager", _not_creator),
    rule("article.translate", "concierge:article", "translate", "knowledge_manager content_editor"),
    rule("article.gaps", "concierge:article", "read_gaps test", "knowledge_manager content_editor"),
    rule("flow.edit", "concierge:flow", "read update", "knowledge_manager content_editor administrator"),
    rule("flow.approve", "concierge:flow", "publish", "knowledge_manager administrator", _not_creator),
    # Broadcasts, appointments, documents
    rule("broadcast.create", "concierge:broadcast", "read create update submit preview stats cancel", "communications_officer"),
    rule("broadcast.approve", "concierge:broadcast", "approve reject", "communications_officer", _not_creator),
    rule("broadcast.emergency.create", "concierge:broadcast", "create_emergency", "supervisor"),
    # Supervisors compose emergencies, so they need to choose and preview a segment and follow delivery.
    rule("broadcast.supervisor.read", "concierge:broadcast", "read preview stats", "supervisor"),
    # ASSUMED: either approver of an emergency may be a supervisor or a communications officer, never the creator.
    rule(
        "broadcast.emergency.approve",
        "concierge:broadcast",
        "approve_emergency",
        "supervisor communications_officer",
        _not_creator,
    ),
    rule("appointment.student.own", "concierge:appointment", "read book reschedule cancel checkin", "student", _own),
    rule("appointment.staff", "concierge:appointment", "read checkin manage", "agent supervisor appointment_officer"),
    rule("service.config", "concierge:service", "configure", "appointment_officer administrator"),
    rule("service.read", "concierge:service", "read", "student agent supervisor appointment_officer administrator"),
    rule("docreq.student.own", "concierge:document_request", "read create", "student", _own),
    rule("docreq.officer", "concierge:document_request", "read decide revoke", "document_officer"),
    rule("notice.student", "concierge:notice", "read", "student"),
    rule("notice.manage", "concierge:notice", "create update", "communications_officer"),
    rule("survey.student", "concierge:survey", "respond", "student"),
    rule(
        "survey.manage", "concierge:survey", "create update read_results", "communications_officer knowledge_manager supervisor"
    ),
    # Insight and administration
    rule("dashboard.read", "concierge:dashboard", "read", STAFF_DASHBOARD),
    rule("export.run", "concierge:export", "create", "supervisor analyst"),
    rule("export.approve", "concierge:export", "approve", "supervisor"),
    rule("quality.review", "concierge:quality", "read score", "supervisor"),
    rule("quality.read", "concierge:quality", "read", "knowledge_manager"),
    rule("dsar.run", "concierge:dsar", "export erase", "information_officer", _mfa),
    rule("settings.manage", "concierge:settings", "read update", "administrator"),
    rule("audit.read", "concierge:audit", "read", "information_officer"),
    rule("sandbox.use", "concierge:sandbox", "use", "knowledge_manager content_editor administrator supervisor"),
]


@dataclass(frozen=True)
class Decision:
    allowed: bool
    rule_id: str | None


def decide(p: Principal, action: str, res: Resource) -> Decision:
    for r in RULES:
        if r.kind == res.kind and action in r.actions and p.roles.intersection(r.roles) and r.cond(p, res):
            return Decision(True, r.id)
    return Decision(False, None)


class Authorizer(Protocol):
    async def check(self, p: Principal, action: str, res: Resource) -> Decision: ...


class LocalAuthorizer:
    async def check(self, p: Principal, action: str, res: Resource) -> Decision:
        return decide(p, action, res)


class CerbosAuthorizer:
    """Calls the Cerbos PDP HTTP API (/api/check/resources)."""

    def __init__(self, url: str) -> None:
        self._client = httpx.AsyncClient(base_url=url, timeout=2.0)

    async def check(self, p: Principal, action: str, res: Resource) -> Decision:
        body = {
            "principal": {
                "id": str(p.id),
                "roles": sorted(p.roles),
                "attr": {
                    "campus_ids": [str(c) for c in p.campus_ids],
                    "queue_ids": [str(q) for q in p.queue_ids],
                    "all_campuses": p.all_campuses,
                    "mfa": p.mfa,
                },
            },
            "resources": [
                {
                    "actions": [action],
                    "resource": {
                        "kind": res.kind,
                        "id": res.id or "new",
                        "attr": {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in res.attr.items()},
                    },
                }
            ],
        }
        r = await self._client.post("/api/check/resources", json=body)
        r.raise_for_status()
        effect = r.json()["results"][0]["actions"][action]
        return Decision(effect == "EFFECT_ALLOW", "cerbos")


_authorizer: Authorizer = LocalAuthorizer()


def configure(authorizer: Authorizer) -> None:
    global _authorizer
    _authorizer = authorizer


async def authorize(p: Principal, action: str, res: Resource) -> None:
    """Raise Forbidden unless allowed. The decision is logged with the rule id (section 7.1)."""
    d = await _authorizer.check(p, action, res)
    log.info(
        "authz %s",
        {
            "principal": str(p.id),
            "role": p.primary_role,
            "action": action,
            "kind": res.kind,
            "resource": res.id,
            "allowed": d.allowed,
            "rule": d.rule_id,
        },
    )
    if not d.allowed:
        raise Forbidden(extra={"_authz": {"action": action, "kind": res.kind, "resource": res.id}})


async def allowed(p: Principal, action: str, res: Resource) -> bool:
    return (await _authorizer.check(p, action, res)).allowed
