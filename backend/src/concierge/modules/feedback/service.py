"""Surveys and feedback (FR-CC-SV-01..04).

- Case surveys (csat): one invitation per case (ticket, appointment, conversation), sent within 5 minutes.
  Ticket ratings also arrive through the chat rating flow and ticketing.rate; both create follow-ups for 1 or 2.
- Ad hoc surveys: up to 10 questions for a segment. Responses are anonymous unless the survey is identified.
  Duplicate answers are prevented through survey_invite, which holds the student id; the response row does not.
- Results are aggregated with groups under the minimum size (default 5) suppressed.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.modules.channels import outbound
from concierge.shared import clock, realtime
from concierge.shared.errors import Conflict, NotFound, StateConflict, ValidationFailed, field_error
from concierge.shared.ids import new_id
from concierge.shared.models import (
    FollowupTask,
    Queue,
    Survey,
    SurveyInvite,
    SurveyQuestion,
    SurveyResponse,
    Ticket,
)
from concierge.shared.params import params

CSAT_TITLE = "How did we do?"
MAX_QUESTIONS = 10
SURVEY_NS = uuid.UUID("6b1f3e2a-9c51-4c0e-8f5c-1c0de5a1f00d")


async def csat_survey(session: AsyncSession) -> Survey:
    s = (
        await session.execute(select(Survey).where(Survey.kind == "csat", Survey.status == "open").limit(1))
    ).scalar_one_or_none()
    if s:
        return s
    s = Survey(id=new_id(), title=CSAT_TITLE, kind="csat", identified=False, status="open")
    session.add(s)
    await session.flush()
    session.add_all(
        [
            SurveyQuestion(
                id=new_id(),
                survey_id=s.id,
                position=1,
                kind="scale",
                prompt="How would you rate the help?",
                required=True,
                options={"min": 1, "max": 5},
            ),
            SurveyQuestion(
                id=new_id(), survey_id=s.id, position=2, kind="text", prompt="Anything we could do better?", required=False
            ),
        ]
    )
    await session.flush()
    return s


async def invite_case_survey(session: AsyncSession, student_id: uuid.UUID, case_kind: str, case_id: uuid.UUID) -> bool:
    """FR-CC-SV-01: once per case. Returns False when this case was already invited."""
    s = await csat_survey(session)
    now = clock.now()
    row = await session.execute(
        insert(SurveyInvite)
        .values(
            id=new_id(),
            survey_id=s.id,
            student_id=student_id,
            case_kind=case_kind,
            case_id=case_id,
            due_at=now + dt.timedelta(minutes=5),
            sent_at=now,
        )
        .on_conflict_do_nothing()
        .returning(SurveyInvite.id)
    )
    if row.scalar_one_or_none() is None:
        return False
    await outbound.notify_student(session, student_id, "survey_invite", {"kind": case_kind}, category="service", topic="surveys")
    await realtime.publish(f"student:{student_id}", "survey", survey_id=s.id)
    return True


async def _questions(session: AsyncSession, survey_id: uuid.UUID) -> list[SurveyQuestion]:
    return list(
        (
            await session.execute(
                select(SurveyQuestion).where(SurveyQuestion.survey_id == survey_id).order_by(SurveyQuestion.position)
            )
        )
        .scalars()
        .all()
    )


def validate_answers(questions: Iterable[SurveyQuestion], answers: dict[str, Any]) -> dict[str, Any]:
    """Answers keyed by question id. Unknown ids are rejected; required questions must be answered."""
    qs = {str(q.id): q for q in questions}
    errors = [field_error(f"answers.{k}", "UNKNOWN_QUESTION", "Not a question in this survey") for k in answers if k not in qs]
    clean: dict[str, Any] = {}
    for qid, q in qs.items():
        v = answers.get(qid)
        if v in (None, "", []):
            if q.required:
                errors.append(field_error(f"answers.{qid}", "REQUIRED", "Please answer this question"))
            continue
        opts = q.options or {}
        if q.kind == "scale":
            lo, hi = int(opts.get("min", 1)), int(opts.get("max", 5))
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                errors.append(field_error(f"answers.{qid}", "OUT_OF_RANGE", f"Choose a number from {lo} to {hi}"))
                continue
        elif q.kind == "single":
            if v not in opts.get("choices", []):
                errors.append(field_error(f"answers.{qid}", "INVALID_CHOICE", "Choose one of the options"))
                continue
        elif q.kind == "multi":
            if not isinstance(v, list) or not v or any(x not in opts.get("choices", []) for x in v):
                errors.append(field_error(f"answers.{qid}", "INVALID_CHOICE", "Choose from the options"))
                continue
            v = sorted(set(v))
        elif q.kind == "text":
            v = str(v).strip()[:1000]
        clean[qid] = v
    if errors:
        raise ValidationFailed(errors=errors)
    return clean


async def pending(session: AsyncSession, student_id: uuid.UUID) -> list[dict[str, Any]]:
    """Open case invitations and open ad hoc surveys for the student's segments that are not answered yet."""
    from concierge.modules.broadcast import service as broadcast

    now = clock.now()
    out: list[dict[str, Any]] = []
    invites = (
        await session.execute(
            select(SurveyInvite, Survey)
            .join(Survey, Survey.id == SurveyInvite.survey_id)
            .where(
                SurveyInvite.student_id == student_id,
                SurveyInvite.answered_at.is_(None),
                Survey.status == "open",
                SurveyInvite.sent_at > now - dt.timedelta(days=14),
            )
            .order_by(SurveyInvite.sent_at.desc())
        )
    ).all()
    for inv, s in invites:
        out.append(await _survey_view(session, s, invite_id=inv.id, case_kind=inv.case_kind, case_id=inv.case_id))
    adhoc = (
        (
            await session.execute(
                select(Survey).where(
                    Survey.kind == "adhoc",
                    Survey.status == "open",
                    (Survey.opens_at.is_(None)) | (Survey.opens_at <= now),
                    (Survey.closes_at.is_(None)) | (Survey.closes_at > now),
                )
            )
        )
        .scalars()
        .all()
    )
    for s in adhoc:
        if s.segment_id and not await broadcast.in_segment(session, s.segment_id, student_id):
            continue
        answered = await session.scalar(
            select(SurveyInvite.id).where(
                SurveyInvite.survey_id == s.id,
                SurveyInvite.case_kind == "adhoc",
                SurveyInvite.case_id == uuid.uuid5(SURVEY_NS, f"{s.id}:{student_id}"),
            )
        )
        if not answered:
            out.append(await _survey_view(session, s))
    return out


async def _survey_view(session: AsyncSession, s: Survey, **extra: Any) -> dict[str, Any]:
    return {
        "id": s.id,
        "title": s.title,
        "kind": s.kind,
        "identified": s.identified,
        "notice": "Your answers are linked to your name." if s.identified else "Your answers are anonymous.",
        "questions": [
            {"id": q.id, "kind": q.kind, "prompt": q.prompt, "required": q.required, "options": q.options}
            for q in await _questions(session, s.id)
        ],
        **extra,
    }


async def respond(
    session: AsyncSession, student_id: uuid.UUID, survey_id: uuid.UUID, answers: dict[str, Any], invite_id: uuid.UUID | None
) -> SurveyResponse:
    s = await session.get(Survey, survey_id)
    if s is None:
        raise NotFound()
    now = clock.now()
    if s.status != "open" or (s.closes_at and s.closes_at <= now):
        raise StateConflict("This survey is closed")
    clean = validate_answers(await _questions(session, s.id), answers)
    ticket_id: uuid.UUID | None = None
    dims: dict[str, Any] = {}
    if s.kind == "csat":
        inv = await session.get(SurveyInvite, invite_id, with_for_update=True) if invite_id else None
        if inv is None or inv.student_id != student_id or inv.survey_id != s.id:
            raise NotFound("This survey invitation was not found")
        if inv.answered_at:
            raise Conflict("You already answered this survey")
        inv.answered_at = now
        dims["case_kind"] = inv.case_kind
        if inv.case_kind == "ticket":
            ticket_id = inv.case_id
    else:
        from concierge.modules.broadcast import service as broadcast

        if s.segment_id and not await broadcast.in_segment(session, s.segment_id, student_id):
            raise NotFound()
        claim = await session.execute(
            insert(SurveyInvite)
            .values(
                id=new_id(),
                survey_id=s.id,
                student_id=student_id,
                case_kind="adhoc",
                case_id=uuid.uuid5(SURVEY_NS, f"{s.id}:{student_id}"),
                due_at=now,
                sent_at=now,
                answered_at=now,
            )
            .on_conflict_do_nothing()
            .returning(SurveyInvite.id)
        )
        if claim.scalar_one_or_none() is None:
            raise Conflict("You already answered this survey")
    from concierge.container import deps

    profile = await deps().students.get(session, student_id)
    if profile and profile.campus_id:
        dims["campus_id"] = str(profile.campus_id)
    if ticket_id:
        t = await session.get(Ticket, ticket_id)
        if t:
            dims.update(category=t.category, agent_id=str(t.assignee_id) if t.assignee_id else None)
    r = SurveyResponse(
        id=new_id(),
        survey_id=s.id,
        answers={"answers": clean, "dims": dims},
        submitted_at=now,
        student_id=student_id if s.identified else None,
        ticket_id=ticket_id,
    )
    session.add(r)
    if s.kind == "csat":
        await _low_rating_followup(session, s, clean, ticket_id, dims)
    return r


async def _low_rating_followup(
    session: AsyncSession, s: Survey, answers: dict[str, Any], ticket_id: uuid.UUID | None, dims: dict[str, Any]
) -> None:
    """FR-CC-SV-03: a 1 or 2 creates a supervisor follow-up task (visible in the supervisor queue at once)."""
    qs = await _questions(session, s.id)
    scale = next((q for q in qs if q.kind == "scale"), None)
    score = answers.get(str(scale.id)) if scale else None
    if score is None or score > 2:
        return
    queue_id = None
    if ticket_id and (t := await session.get(Ticket, ticket_id)):
        queue_id = t.queue_id
    if queue_id is None:
        queue_id = (await session.execute(select(Queue.id).where(Queue.name == "Supervisors"))).scalar_one_or_none()
    session.add(
        FollowupTask(
            id=new_id(),
            kind="low_rating",
            ticket_id=ticket_id,
            queue_id=queue_id,
            note=f"Low rating {score}/5 for a {dims.get('case_kind', 'case')}",
        )
    )
    await realtime.publish("desk", "supervisor.alert", ticket_id=ticket_id, reason="low_rating")


def aggregate(rows: Iterable[tuple[str | None, int]], min_size: int) -> list[dict[str, Any]]:
    """Average scores per group; groups smaller than min_size are suppressed (FR-CC-SV-04)."""
    groups: dict[str | None, list[int]] = {}
    for key, score in rows:
        groups.setdefault(key, []).append(score)
    out = []
    suppressed = 0
    for key, scores in sorted(groups.items(), key=lambda kv: str(kv[0])):
        if len(scores) < min_size:
            suppressed += 1
            continue
        out.append(
            {
                "group": key,
                "responses": len(scores),
                "average": round(sum(scores) / len(scores), 2),
                "low": sum(1 for x in scores if x <= 2),
            }
        )
    if suppressed:
        out.append({"group": None, "suppressed_groups": suppressed, "note": f"Groups under {min_size} are hidden"})
    return out


async def results(session: AsyncSession, survey_id: uuid.UUID, by: str) -> dict[str, Any]:
    s = await session.get(Survey, survey_id)
    if s is None:
        raise NotFound()
    if by not in ("campus_id", "category", "agent_id", "case_kind", "all"):
        raise ValidationFailed(errors=[field_error("by", "INVALID", "Group by campus_id, category, agent_id or case_kind")])
    min_size = int(await params.get(session, "survey.min_group_size"))
    qs = await _questions(session, s.id)
    rows = (await session.execute(select(SurveyResponse.answers).where(SurveyResponse.survey_id == s.id))).scalars().all()
    per_question = []
    for q in qs:
        if q.kind == "scale":
            pairs = [((r.get("dims") or {}).get(by) if by != "all" else "all", r["answers"].get(str(q.id))) for r in rows]
            per_question.append(
                {
                    "question": q.prompt,
                    "kind": q.kind,
                    "groups": aggregate([(k, v) for k, v in pairs if isinstance(v, int)], min_size),
                }
            )
        elif q.kind in ("single", "multi"):
            counts: dict[str, int] = {}
            for r in rows:
                v = r["answers"].get(str(q.id))
                for x in v if isinstance(v, list) else ([v] if v else []):
                    counts[x] = counts.get(x, 0) + 1
            total = sum(counts.values())
            per_question.append(
                {"question": q.prompt, "kind": q.kind, "counts": counts if total >= min_size else {}, "responses": total}
            )
        else:
            n = sum(1 for r in rows if r["answers"].get(str(q.id)))
            per_question.append({"question": q.prompt, "kind": q.kind, "responses": n})
    return {"survey_id": s.id, "title": s.title, "responses": len(rows), "by": by, "questions": per_question}


async def create_adhoc(
    session: AsyncSession,
    actor_id: uuid.UUID,
    *,
    title: str,
    identified: bool,
    segment_id: uuid.UUID | None,
    questions: list[dict[str, Any]],
    opens_at: dt.datetime | None,
    closes_at: dt.datetime | None,
) -> Survey:
    if not 1 <= len(questions) <= MAX_QUESTIONS:
        raise ValidationFailed(errors=[field_error("questions", "COUNT", f"Use 1 to {MAX_QUESTIONS} questions")])
    for i, q in enumerate(questions):
        if q["kind"] in ("single", "multi") and len((q.get("options") or {}).get("choices", [])) < 2:
            raise ValidationFailed(errors=[field_error(f"questions.{i}.options", "CHOICES", "Give at least two choices")])
    s = Survey(
        id=new_id(),
        title=title,
        kind="adhoc",
        identified=identified,
        segment_id=segment_id,
        status="draft",
        opens_at=opens_at,
        closes_at=closes_at,
        created_by=actor_id,
    )
    session.add(s)
    await session.flush()
    for i, q in enumerate(questions, start=1):
        opts = q.get("options") or ({"min": 1, "max": 5} if q["kind"] == "scale" else None)
        session.add(
            SurveyQuestion(
                id=new_id(),
                survey_id=s.id,
                position=i,
                kind=q["kind"],
                prompt=q["prompt"],
                required=bool(q.get("required", True)),
                options=opts,
                created_by=actor_id,
            )
        )
    await session.flush()
    return s
