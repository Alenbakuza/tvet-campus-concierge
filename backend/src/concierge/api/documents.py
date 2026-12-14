"""Document requests and public verification (section 7.3, FR-CC-DR-01..06)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Header, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from concierge.api.common import JSON, StaffP, StudentP, idempotent, ok, uow
from concierge.container import deps
from concierge.modules.documents import service as documents
from concierge.shared.audit import Actor
from concierge.shared.authz import Resource, authorize
from concierge.shared.core_models import File as FileRow
from concierge.shared.db import DbContext
from concierge.shared.errors import NotFound, RateLimited
from concierge.shared.models import DocumentRequest, DocumentType, IssuedDocument

router = APIRouter(tags=["documents"])
public = APIRouter(tags=["public"])


def _actor(p: Any) -> Actor:
    return Actor(p.id, p.kind, p.primary_role)


@router.get("/document-types")
async def types(p: StudentP) -> JSON:
    """Available types with an eligibility pre-check for this student."""
    async with uow(p) as s:
        profile = await deps().students.get(s, p.id)
        rows = (
            (await s.execute(select(DocumentType).where(DocumentType.active.is_(True)).order_by(DocumentType.name)))
            .scalars()
            .all()
        )
        return ok(
            {
                "items": [
                    documents.type_view(t, documents.check_eligibility(t.eligibility, profile) if profile else None) for t in rows
                ]
            }
        )


@router.post("/me/files", status_code=201)
async def upload(p: StudentP, file: Annotated[UploadFile, File()]) -> JSON:
    data = await file.read(documents.MAX_EVIDENCE_BYTES + 1)
    async with uow(p) as s:
        f = await documents.store_evidence(s, p.id, file.filename or "upload", file.content_type or "", data)
        return ok({"id": f.id, "filename": f.filename, "mime_type": f.mime_type, "size_bytes": f.size_bytes}, 201)


class RequestIn(BaseModel):
    document_type_id: uuid.UUID
    purpose: str | None = Field(default=None, max_length=300)
    evidence_file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)
    delivery_channel: Literal["app", "whatsapp", "email"] = "app"
    previous_request_id: uuid.UUID | None = None


@router.post("/me/document-requests", status_code=201)
async def create_request(body: RequestIn, p: StudentP, idempotency_key: Annotated[str | None, Header()] = None) -> JSON:
    await authorize(p, "create", Resource("concierge:document_request", attr={"student_id": p.id}))
    async with uow(p) as s, idempotent(s, p, "POST /me/document-requests", idempotency_key, body.model_dump(mode="json")) as slot:
        if "replay" in slot:
            return ok(slot["replay"][1], slot["replay"][0])
        r = await documents.request(
            s,
            p.id,
            body.document_type_id,
            purpose=body.purpose,
            evidence_file_ids=body.evidence_file_ids,
            delivery_channel=body.delivery_channel,
            previous_request_id=body.previous_request_id,
        )
        resp = documents.request_view(r, await s.get(DocumentType, r.document_type_id))
        slot["result"] = (201, resp)
        return ok(resp, 201)


async def _issued(s: Any, request_ids: list[uuid.UUID]) -> dict[uuid.UUID, IssuedDocument]:
    if not request_ids:
        return {}
    rows = (await s.execute(select(IssuedDocument).where(IssuedDocument.request_id.in_(request_ids)))).scalars().all()
    return {d.request_id: d for d in rows}


@router.get("/me/document-requests")
async def my_requests(p: StudentP) -> JSON:
    async with uow(p) as s:
        rows = (
            await s.execute(
                select(DocumentRequest, DocumentType)
                .join(DocumentType, DocumentType.id == DocumentRequest.document_type_id)
                .where(DocumentRequest.student_id == p.id)
                .order_by(DocumentRequest.created_at.desc())
                .limit(100)
            )
        ).all()
        issued = await _issued(s, [r.id for r, _ in rows])
        return ok({"items": [documents.request_view(r, t, issued.get(r.id)) for r, t in rows]})


@router.get("/me/document-requests/{request_id}/download")
async def download(request_id: uuid.UUID, p: StudentP) -> Response:
    async with uow(p) as s:
        r = await s.get(DocumentRequest, request_id)
        if r is None or r.student_id != p.id or r.status != "issued":
            raise NotFound()
        doc = (await _issued(s, [r.id])).get(r.id)
        f = await s.get(FileRow, doc.file_id) if doc else None
        if doc is None or f is None or doc.revoked_at:
            raise NotFound()
        data = await deps().objects.get(f.storage_key)
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{f.filename}"', "Cache-Control": "no-store"},
    )


# ------------------------------------------------------------------------------------------------ document officers


@router.get("/document-requests")
async def worklist(p: StaffP, status: str = "in_review") -> JSON:
    await authorize(p, "read", Resource("concierge:document_request"))
    async with uow(p) as s:
        rows = (
            await s.execute(
                select(DocumentRequest, DocumentType)
                .join(DocumentType, DocumentType.id == DocumentRequest.document_type_id)
                .where(DocumentRequest.status.in_(status.split(",")))
                .order_by(DocumentRequest.due_at)
                .limit(200)
            )
        ).all()
        out = []
        for r, t in rows:
            prof = await deps().students.get(s, r.student_id)
            out.append(
                {
                    **documents.request_view(r, t),
                    "student": prof.display_name if prof else None,
                    "student_number": prof.student_number if prof else None,
                    "evidence_file_ids": r.evidence_file_ids or [],
                }
            )
        return ok({"items": out})


@router.get("/document-requests/{request_id}/evidence/{file_id}")
async def evidence(request_id: uuid.UUID, file_id: uuid.UUID, p: StaffP) -> Response:
    await authorize(p, "decide", Resource("concierge:document_request", str(request_id)))
    async with uow(p) as s:
        r = await s.get(DocumentRequest, request_id)
        if r is None or file_id not in (r.evidence_file_ids or []):
            raise NotFound()
        f = await s.get(FileRow, file_id)
        if f is None:
            raise NotFound()
        await deps().audit.write(
            s,
            actor=_actor(p),
            action="document_request.evidence_viewed",
            resource_kind="document_request",
            resource_id=r.id,
            detail={"file_id": str(file_id)},
        )
        data = await deps().objects.get(f.storage_key)
    return Response(
        data,
        media_type=f.mime_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"},
    )


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    code: str | None = None
    message: str | None = Field(default=None, max_length=1000)


@router.post("/document-requests/{request_id}/decision")
async def decision(request_id: uuid.UUID, body: DecisionIn, p: StaffP) -> JSON:
    await authorize(p, "decide", Resource("concierge:document_request", str(request_id)))
    async with uow(p) as s:
        r = await s.get(DocumentRequest, request_id, with_for_update=True)
        if r is None:
            raise NotFound()
        r = await documents.decide(s, r, _actor(p), approve=body.decision == "approve", code=body.code, message=body.message)
        return ok(documents.request_view(r, await s.get(DocumentType, r.document_type_id)))


class RevokeIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/document-requests/{request_id}/revoke")
async def revoke(request_id: uuid.UUID, body: RevokeIn, p: StaffP) -> JSON:
    await authorize(p, "revoke", Resource("concierge:document_request", str(request_id)))
    async with uow(p) as s:
        r = await s.get(DocumentRequest, request_id, with_for_update=True)
        if r is None:
            raise NotFound()
        await documents.revoke(s, r, _actor(p), body.reason)
        return ok({"id": r.id, "status": r.status})


# ------------------------------------------------------------------------------------------------ public


@public.get("/public/documents/verify/{code}")
async def verify(code: str, request: Request) -> JSON:
    """Public and rate limited: 30 lookups per hour per address (ASSUMED), minimal fields only."""
    ip = request.client.host if request.client else "unknown"
    if await deps().kv.incr_window(f"verify:{ip}", 3600) > 30:
        raise RateLimited()
    async with deps().db.unit_of_work(DbContext.system()) as s:
        result = await documents.verify(s, code[:20])
    if result is None:
        raise NotFound("No document has this verification code")
    return ok(result, headers={"Cache-Control": "no-store"})
