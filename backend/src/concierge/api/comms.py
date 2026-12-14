"""Segments, broadcasts, notices and surveys (section 7.3, FR-CC-NT-01..07, FR-CC-SV-01..04)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from concierge.api.common import JSON, StaffP, StudentP, ok, uow
from concierge.modules.broadcast import service as broadcast
from concierge.modules.feedback import service as feedback
from concierge.shared.audit import Actor
from concierge.shared.authz import Resource, authorize
from concierge.shared.core_models import Campus, NotificationTemplate, Programme, Student
from concierge.shared.errors import Forbidden, NotFound
from concierge.shared.models import Broadcast, FollowupTask, Segment, Survey

router = APIRouter(tags=["broadcasts"])


def _actor(p: Any) -> Actor:
    return Actor(p.id, p.kind, p.primary_role)


class PreviewIn(BaseModel):
    definition: dict[str, Any]


@router.post("/segments/preview")
async def preview(body: PreviewIn, p: StaffP) -> JSON:
    await authorize(p, "preview", Resource("concierge:broadcast"))
    async with uow(p) as s:
        return ok(await broadcast.preview(s, body.definition))


class SegmentIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    definition: dict[str, Any]


@router.post("/segments", status_code=201)
async def save_segment(body: SegmentIn, p: StaffP) -> JSON:
    await authorize(p, "create", Resource("concierge:broadcast"))
    async with uow(p) as s:
        seg = await broadcast.save_segment(s, p.id, body.name, body.definition)
        return ok({"id": seg.id, "name": seg.name, "count": seg.last_count, "definition": seg.definition}, 201)


@router.get("/segments/options")
async def segment_options(p: StaffP) -> JSON:
    """Choices for the segment builder: campuses and programmes by name, and the values present in student records."""
    await authorize(p, "preview", Resource("concierge:broadcast"))
    async with uow(p) as s:

        async def distinct(col: Any) -> list[Any]:
            return [v for (v,) in (await s.execute(select(col).distinct().order_by(col))).all() if v is not None]

        return ok(
            {
                "campuses": [
                    {"id": i, "name": n} for i, n in (await s.execute(select(Campus.id, Campus.name).order_by(Campus.name))).all()
                ],
                "programmes": [
                    {"id": i, "name": n}
                    for i, n in (await s.execute(select(Programme.id, Programme.name).order_by(Programme.name))).all()
                ],
                "levels": await distinct(Student.level),
                "study_years": await distinct(Student.study_year),
                "funding_types": await distinct(Student.funding_type),
                "registration_statuses": await distinct(Student.registration_status),
                "languages": ["en", "zu"],
            }
        )


@router.get("/segments")
async def segments(p: StaffP) -> JSON:
    await authorize(p, "read", Resource("concierge:broadcast"))
    async with uow(p) as s:
        rows = (await s.execute(select(Segment).order_by(Segment.name))).scalars().all()
        return ok({"items": [{"id": x.id, "name": x.name, "definition": x.definition, "count": x.last_count} for x in rows]})


@router.get("/broadcast-templates")
async def broadcast_templates(p: StaffP) -> JSON:
    await authorize(p, "read", Resource("concierge:broadcast"))
    async with uow(p) as s:
        rows = (
            (
                await s.execute(
                    select(NotificationTemplate).where(NotificationTemplate.language == "en").order_by(NotificationTemplate.code)
                )
            )
            .scalars()
            .all()
        )
        return ok(
            {
                "items": [
                    {
                        "code": t.code,
                        "params": t.params,
                        "body": t.body,
                        "category": t.category,
                        "approved": t.provider_status == "approved" and t.is_enabled,
                    }
                    for t in rows
                ]
            }
        )


class BroadcastIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    segment_id: uuid.UUID
    template_code: str
    template_params: dict[str, str] = Field(default_factory=dict)
    channel_plan: list[Literal["whatsapp", "sms", "app"]] = Field(default_factory=lambda: ["whatsapp", "sms", "app"])
    purpose: Literal["service", "marketing", "emergency"] = "service"
    topic: str = Field(default="general", max_length=40)
    scheduled_at: dt.datetime | None = None
    expires_at: dt.datetime | None = None


@router.post("/broadcasts", status_code=201)
async def create(body: BroadcastIn, p: StaffP) -> JSON:
    action = "create_emergency" if body.purpose == "emergency" else "create"
    await authorize(p, action, Resource("concierge:broadcast"))
    async with uow(p) as s:
        b = await broadcast.create(s, _actor(p), **body.model_dump())
        await s.flush()
        return ok(broadcast.view(b), 201)


@router.get("/broadcasts")
async def list_broadcasts(p: StaffP, status: str | None = None) -> JSON:
    if not (p.has("communications_officer") or p.has("supervisor")):
        raise Forbidden()
    async with uow(p) as s:
        q = select(Broadcast).order_by(Broadcast.created_at.desc()).limit(100)
        if status:
            q = q.where(Broadcast.status.in_(status.split(",")))
        return ok({"items": [broadcast.view(b) for b in (await s.execute(q)).scalars().all()]})


async def _res(b: Broadcast) -> Resource:
    return Resource("concierge:broadcast", str(b.id), {"created_by": b.created_by})


@router.post("/broadcasts/{broadcast_id}/submit")
async def submit(broadcast_id: uuid.UUID, p: StaffP) -> JSON:
    async with uow(p) as s:
        b = await broadcast.get(s, broadcast_id, lock=True)
        if b.emergency:
            if not p.has("supervisor"):
                raise Forbidden("Emergency broadcasts are submitted by a supervisor")
        else:
            await authorize(p, "submit", await _res(b))
        return ok(broadcast.view(await broadcast.submit(s, b, _actor(p))))


@router.post("/broadcasts/{broadcast_id}/approve")
async def approve(broadcast_id: uuid.UUID, p: StaffP) -> JSON:
    async with uow(p) as s:
        b = await broadcast.get(s, broadcast_id, lock=True)
        await authorize(p, "approve_emergency" if b.emergency else "approve", await _res(b))
        return ok(broadcast.view(await broadcast.approve(s, b, _actor(p))))


class RejectIn(BaseModel):
    comment: str = Field(min_length=3, max_length=1000)


@router.post("/broadcasts/{broadcast_id}/reject")
async def reject(broadcast_id: uuid.UUID, body: RejectIn, p: StaffP) -> JSON:
    async with uow(p) as s:
        b = await broadcast.get(s, broadcast_id, lock=True)
        await authorize(p, "approve_emergency" if b.emergency else "reject", await _res(b))
        return ok(broadcast.view(await broadcast.reject(s, b, _actor(p), body.comment)))


@router.post("/broadcasts/{broadcast_id}/cancel")
async def cancel(broadcast_id: uuid.UUID, p: StaffP) -> JSON:
    async with uow(p) as s:
        b = await broadcast.get(s, broadcast_id, lock=True)
        if not (p.has("communications_officer") or (b.emergency and p.has("supervisor"))):
            raise Forbidden()
        return ok(broadcast.view(await broadcast.cancel(s, b, _actor(p))))


@router.get("/broadcasts/{broadcast_id}/stats")
async def stats(broadcast_id: uuid.UUID, p: StaffP) -> JSON:
    if not (p.has("communications_officer") or p.has("supervisor")):
        raise Forbidden()
    async with uow(p) as s:
        return ok(await broadcast.stats(s, await broadcast.get(s, broadcast_id)))


# ------------------------------------------------------------------------------------------------ student side


@router.get("/me/notices", tags=["notices"])
async def notices(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok({"items": await broadcast.notices_for(s, p.id)})


class NoticeMarkIn(BaseModel):
    action: Literal["read", "dismiss"] = "read"


@router.post("/me/notices/{notice_id}", tags=["notices"])
async def mark_notice(notice_id: uuid.UUID, body: NoticeMarkIn, p: StudentP) -> JSON:
    async with uow(p) as s:
        await broadcast.mark_notice(s, p.id, notice_id, dismiss=body.action == "dismiss")
        return ok({"id": notice_id, "action": body.action})


@router.get("/me/surveys/pending", tags=["surveys"])
async def pending(p: StudentP) -> JSON:
    async with uow(p) as s:
        return ok({"items": await feedback.pending(s, p.id)})


class ResponseIn(BaseModel):
    answers: dict[str, Any]
    invite_id: uuid.UUID | None = None


@router.post("/me/surveys/{survey_id}/responses", status_code=201, tags=["surveys"])
async def respond(survey_id: uuid.UUID, body: ResponseIn, p: StudentP) -> JSON:
    await authorize(p, "respond", Resource("concierge:survey", str(survey_id)))
    async with uow(p) as s:
        r = await feedback.respond(s, p.id, survey_id, body.answers, body.invite_id)
        return ok({"id": r.id, "thanks": True}, 201)


# ------------------------------------------------------------------------------------------------ staff surveys


class QuestionIn(BaseModel):
    kind: Literal["single", "multi", "scale", "text"]
    prompt: str = Field(min_length=3, max_length=300)
    required: bool = True
    options: dict[str, Any] | None = None


class SurveyIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    identified: bool = False
    segment_id: uuid.UUID | None = None
    questions: list[QuestionIn] = Field(min_length=1, max_length=10)
    opens_at: dt.datetime | None = None
    closes_at: dt.datetime | None = None


@router.post("/surveys", status_code=201, tags=["surveys"])
async def create_survey(body: SurveyIn, p: StaffP) -> JSON:
    await authorize(p, "create", Resource("concierge:survey"))
    async with uow(p) as s:
        sv = await feedback.create_adhoc(
            s,
            p.id,
            title=body.title,
            identified=body.identified,
            segment_id=body.segment_id,
            questions=[q.model_dump() for q in body.questions],
            opens_at=body.opens_at,
            closes_at=body.closes_at,
        )
        return ok({"id": sv.id, "status": sv.status}, 201)


class SurveyStatusIn(BaseModel):
    status: Literal["open", "closed"]


@router.post("/surveys/{survey_id}/status", tags=["surveys"])
async def survey_status(survey_id: uuid.UUID, body: SurveyStatusIn, p: StaffP) -> JSON:
    await authorize(p, "update", Resource("concierge:survey", str(survey_id)))
    async with uow(p) as s:
        sv = await s.get(Survey, survey_id, with_for_update=True)
        if sv is None or sv.kind != "adhoc":
            raise NotFound()
        sv.status, sv.updated_by = body.status, p.id
        return ok({"id": sv.id, "status": sv.status})


@router.get("/surveys", tags=["surveys"])
async def list_surveys(p: StaffP) -> JSON:
    await authorize(p, "read_results", Resource("concierge:survey"))
    async with uow(p) as s:
        rows = (await s.execute(select(Survey).order_by(Survey.created_at.desc()).limit(100))).scalars().all()
        return ok(
            {
                "items": [
                    {"id": x.id, "title": x.title, "kind": x.kind, "status": x.status, "identified": x.identified} for x in rows
                ]
            }
        )


@router.get("/surveys/{survey_id}/results", tags=["surveys"])
async def survey_results(survey_id: uuid.UUID, p: StaffP, by: str = "all") -> JSON:
    await authorize(p, "read_results", Resource("concierge:survey", str(survey_id)))
    async with uow(p) as s:
        return ok(await feedback.results(s, survey_id, by))


@router.get("/followups", tags=["surveys"])
async def followups(p: StaffP, status: Literal["open", "done"] = "open") -> JSON:
    """FR-CC-SV-03: low-rating and no-show follow-up tasks for supervisors."""
    if not p.has("supervisor"):
        raise Forbidden()
    async with uow(p) as s:
        rows = (
            (
                await s.execute(
                    select(FollowupTask).where(FollowupTask.status == status).order_by(FollowupTask.created_at.desc()).limit(200)
                )
            )
            .scalars()
            .all()
        )
        return ok(
            {
                "items": [
                    {
                        "id": f.id,
                        "kind": f.kind,
                        "ticket_id": f.ticket_id,
                        "queue_id": f.queue_id,
                        "note": f.note,
                        "status": f.status,
                        "created_at": f.created_at,
                    }
                    for f in rows
                ]
            }
        )
