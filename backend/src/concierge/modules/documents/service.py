"""Document requests (FR-CC-DR-01..06, section 4.6 document request lifecycle).

submitted -> fulfilling -> issued                                   (auto-fulfil: eligible, no approval, no fee)
submitted -> in_review -> (awaiting_payment ->) fulfilling -> issued (manual review, optional fee)
in_review -> rejected (reason code and message to the student); issued -> revoked

Generated PDFs carry a QR code and a verification code. The public verification page shows only validity, issue
date, document type and the file checksum, so a third party can confirm the copy in front of them is unaltered.
"""

from __future__ import annotations

import base64
import datetime as dt
import secrets
import uuid
from dataclasses import dataclass
from decimal import Decimal
from html import escape
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.integrations.documents import ALLOWED_TYPES, render_pdf, sha256, sniff
from concierge.integrations.student_record import StudentProfile
from concierge.modules.channels import outbound
from concierge.modules.conversation.texts import date as fmt_date
from concierge.shared import clock, realtime
from concierge.shared.aftercommit import after_commit
from concierge.shared.audit import SYSTEM, Actor
from concierge.shared.core_models import File
from concierge.shared.errors import Conflict, NotFound, StateConflict, ValidationFailed, field_error
from concierge.shared.events import emit
from concierge.shared.ids import new_id
from concierge.shared.models import DocumentRequest, DocumentType, IssuedDocument

REJECT_CODES = ("not_eligible", "evidence_missing", "evidence_unclear", "duplicate", "outstanding_fees", "other")
STATUS_TEXT = {
    "submitted": "received",
    "in_review": "being reviewed",
    "awaiting_payment": "waiting for payment",
    "fulfilling": "being prepared",
    "issued": "ready to download",
    "rejected": "not approved",
    "revoked": "revoked",
    "closed": "closed",
}
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
ELIGIBILITY_FIELDS = {"registration_status", "funding_type", "level", "campus_id", "programme_id"}
MAX_EVIDENCE_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class Eligibility:
    eligible: bool
    reasons: tuple[str, ...] = ()


def check_eligibility(rule: dict[str, Any] | None, profile: StudentProfile) -> Eligibility:
    """Eligibility is configuration (FR-CC-DR-01): {field: [allowed values]}; every field must match."""
    reasons = []
    for field, allowed in (rule or {}).items():
        if field not in ELIGIBILITY_FIELDS:
            continue
        value = getattr(profile, field, None)
        if str(value) not in {str(a) for a in allowed}:
            label = field.replace("_", " ")
            reasons.append(f"Your {label} must be one of: {', '.join(str(a).replace('_', ' ') for a in allowed)}")
    return Eligibility(not reasons, tuple(reasons))


def type_view(t: DocumentType, elig: Eligibility | None = None) -> dict[str, Any]:
    return {
        "id": t.id,
        "code": t.code,
        "name": t.name,
        "description": t.description,
        "fee": t.fee,
        "turnaround_hours": t.sla_hours,
        "evidence_required": t.evidence_required or [],
        "instant": t.auto_fulfil and not t.requires_approval and t.fee == 0,
        **({"eligible": elig.eligible, "reasons": list(elig.reasons)} if elig else {}),
    }


async def store_evidence(session: AsyncSession, student_id: uuid.UUID, filename: str, declared: str, data: bytes) -> File:
    """Student uploads: type checked by content, scanned, then stored (section 10.4). Infected files are refused."""
    if not data or len(data) > MAX_EVIDENCE_BYTES:
        raise ValidationFailed(errors=[field_error("file", "SIZE", "Files must be between 1 byte and 10 MB")])
    mime = sniff(data, declared)
    if mime is None or mime not in ALLOWED_TYPES:
        raise ValidationFailed(errors=[field_error("file", "TYPE", "Upload a PDF, JPEG or PNG")])
    if not await deps().scanner.scan(data):
        await deps().audit.write(
            session,
            actor=Actor(student_id, "student", "student"),
            action="file.infected",
            resource_kind="student",
            resource_id=student_id,
            outcome="denied",
        )
        raise ValidationFailed(errors=[field_error("file", "INFECTED", "This file failed the virus check")])
    fid = new_id()
    key = f"concierge/students/{student_id}/evidence/{fid}"
    await deps().objects.put(key, data)
    f = File(
        id=fid,
        owner_kind="student",
        owner_id=student_id,
        storage_key=key,
        filename=filename[:200] or "upload",
        mime_type=mime,
        size_bytes=len(data),
        sha256=sha256(data),
        scan_status="clean",
        classification="confidential",
        retention_class="document_request",
    )
    session.add(f)
    await session.flush()
    return f


async def _ref(session: AsyncSession) -> str:
    n = int(await session.scalar(text("SELECT nextval('concierge.document_request_ref_seq')")) or 0)
    return f"DR-{clock.now().astimezone(clock.SAST).year}-{n:06d}"


async def request(
    session: AsyncSession,
    student_id: uuid.UUID,
    type_id: uuid.UUID,
    *,
    purpose: str | None,
    evidence_file_ids: list[uuid.UUID],
    delivery_channel: str,
    previous_request_id: uuid.UUID | None = None,
) -> DocumentRequest:
    t = await session.get(DocumentType, type_id)
    if t is None or not t.active:
        raise NotFound("This document type is not available")
    profile = await deps().students.get(session, student_id)
    if profile is None:
        raise NotFound()
    elig = check_eligibility(t.eligibility, profile)
    if not elig.eligible:
        raise ValidationFailed(errors=[field_error("document_type_id", "NOT_ELIGIBLE", r) for r in elig.reasons])
    open_same = await session.scalar(
        select(DocumentRequest.id).where(
            DocumentRequest.student_id == student_id,
            DocumentRequest.document_type_id == t.id,
            DocumentRequest.status.in_(("submitted", "in_review", "awaiting_payment", "fulfilling")),
        )
    )
    if open_same:
        raise Conflict("You already have an open request for this document")
    for fid in evidence_file_ids:
        f = await session.get(File, fid)
        if f is None or f.owner_kind != "student" or f.owner_id != student_id or f.scan_status != "clean":
            raise ValidationFailed(errors=[field_error("evidence_file_ids", "INVALID", "Upload the file again")])
    needed = len(t.evidence_required or [])
    if len(evidence_file_ids) < needed:
        raise ValidationFailed(
            errors=[
                field_error(
                    "evidence_file_ids",
                    "REQUIRED",
                    f"Attach: {', '.join(x.replace('_', ' ') for x in t.evidence_required or [])}",
                )
            ]
        )
    if previous_request_id:
        prev = await session.get(DocumentRequest, previous_request_id)
        if prev is None or prev.student_id != student_id or prev.status != "rejected":
            raise ValidationFailed(
                errors=[field_error("previous_request_id", "INVALID", "Only a rejected request can be resubmitted")]
            )
    now = clock.now()
    r = DocumentRequest(
        id=new_id(),
        ref=await _ref(session),
        student_id=student_id,
        document_type_id=t.id,
        status="submitted",
        delivery_channel=delivery_channel,
        purpose=(purpose or "").strip()[:300] or None,
        evidence_file_ids=evidence_file_ids,
        fee=t.fee,
        due_at=now + dt.timedelta(hours=t.sla_hours),
        created_by=student_id,
        previous_request_id=previous_request_id,
    )
    session.add(r)
    await session.flush()
    await emit(
        session, "concierge.document_request.submitted", r.id, {"request_id": r.id, "type": t.code, "student_id": student_id}
    )
    if t.auto_fulfil and not t.requires_approval:
        await _after_approval(session, r, t, SYSTEM)
    else:
        r.status = "in_review"
        await realtime.publish("documents", "document_request.submitted", request_id=r.id)
    return r


async def _after_approval(session: AsyncSession, r: DocumentRequest, t: DocumentType, actor: Actor) -> None:
    if r.fee and r.fee > 0 and r.paid_at is None:
        r.status = "awaiting_payment"
        r.payment_ref = r.payment_ref or r.ref.replace("-", "")
        await _notify(session, r, t)
        return
    r.status = "fulfilling"
    after_commit(session, "fulfil_document", {"request_id": str(r.id)})


async def _notify(session: AsyncSession, r: DocumentRequest, t: DocumentType) -> None:
    status = STATUS_TEXT.get(r.status, r.status)
    if r.status == "awaiting_payment":
        status += f". Pay R {r.fee} with reference {r.payment_ref}"
    if r.status == "rejected" and r.decision_reason:
        status += f". {r.decision_reason}"
    await outbound.notify_student(
        session,
        r.student_id,
        "document_status",
        {"ref": r.ref, "document": t.name, "status": status},
        category="service",
        topic="documents",
    )
    await realtime.publish(f"student:{r.student_id}", "document_request", request_id=r.id, status=r.status)


async def decide(
    session: AsyncSession, r: DocumentRequest, actor: Actor, *, approve: bool, code: str | None, message: str | None
) -> DocumentRequest:
    """FR-CC-DR-04: approve, or reject with a reason code and a message to the student."""
    if r.status != "in_review":
        raise StateConflict("This request is not waiting for review")
    t = await session.get(DocumentType, r.document_type_id)
    assert t is not None
    r.decided_by, r.updated_by = actor.id, actor.id
    if approve:
        await deps().audit.write(
            session, actor=actor, action="document_request.approved", resource_kind="document_request", resource_id=r.id
        )
        await _after_approval(session, r, t, actor)
        if r.status == "fulfilling":
            await _notify(session, r, t)
        return r
    if code not in REJECT_CODES:
        raise ValidationFailed(errors=[field_error("code", "INVALID", f"Choose one of {', '.join(REJECT_CODES)}")])
    if not (message or "").strip():
        raise ValidationFailed(errors=[field_error("message", "REQUIRED", "Tell the student why and what to do next")])
    r.status, r.decision_code, r.decision_reason = "rejected", code, message.strip()[:1000]  # type: ignore[union-attr]
    await deps().audit.write(
        session,
        actor=actor,
        action="document_request.rejected",
        resource_kind="document_request",
        resource_id=r.id,
        detail={"code": code},
    )
    await _notify(session, r, t)
    return r


async def payment_received(session: AsyncSession, payment_ref: str, amount: Decimal) -> DocumentRequest | None:
    """FR-CC-DR-05: the finance confirmation event releases the document without staff action."""
    r = (
        await session.execute(select(DocumentRequest).where(DocumentRequest.payment_ref == payment_ref).with_for_update())
    ).scalar_one_or_none()
    if r is None or r.status != "awaiting_payment":
        return None
    if amount < r.fee:
        return None  # part payment: the request waits; finance follows up with the student
    t = await session.get(DocumentType, r.document_type_id)
    assert t is not None
    r.paid_at = clock.now()
    r.status = "fulfilling"
    after_commit(session, "fulfil_document", {"request_id": str(r.id)})
    await _notify(session, r, t)
    return r


def _code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def _qr_data_uri(url: str) -> str:
    import segno

    svg = segno.make(url, error="m").svg_inline(scale=3)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


BODY = {
    "proof_of_registration": "This is to confirm that the student named above is registered with the College for the "
    "{year} academic year in the programme shown.",
    "academic_record": "This record lists the results of the student named above as held in the student information "
    "system on the date of issue.",
    "employer_letter": "To whom it may concern: the student named above is registered with the College and is studying "
    "towards the qualification shown.",
}


def render_document(
    t: DocumentType, r: DocumentRequest, p: StudentProfile, code: str, base_url: str, issued: dt.datetime
) -> bytes:
    e = escape
    verify_url = f"{base_url.rstrip('/')}/{code}"  # the student app's public verify page
    body = BODY.get(t.code, "This document was issued by the College at the student's request.").format(
        year=issued.astimezone(clock.SAST).year
    )
    html = f"""<html><head><style>
    @page {{ size: A4; margin: 20mm; }} body {{ font-family: sans-serif; font-size: 11pt; color: #111; }}
    h1 {{ font-size: 16pt; }} .muted {{ color: #555; font-size: 9pt; }} table td {{ padding: 2px 10px 2px 0; }}
    .verify {{ margin-top: 30mm; border-top: 1px solid #ccc; padding-top: 4mm; display: flex; gap: 6mm; }}
    </style></head><body>
    <p class="muted">TVET College</p>
    <h1>{e(t.name)}</h1>
    <table>
      <tr><td>Name</td><td><b>{e(p.display_name)}</b></td></tr>
      <tr><td>Student number</td><td>{e(p.student_number)}</td></tr>
      <tr><td>Programme</td><td>{e(p.programme_name or "-")} ({e(p.level or "-")})</td></tr>
      <tr><td>Campus</td><td>{e(p.campus_name or "-")}</td></tr>
      <tr><td>Reference</td><td>{e(r.ref)}</td></tr>
      <tr><td>Date of issue</td><td>{e(fmt_date(issued))}</td></tr>
    </table>
    <p>{e(body)}</p>
    {"<p>Purpose: " + e(r.purpose) + "</p>" if r.purpose else ""}
    <div class="verify">
      <img src="{_qr_data_uri(verify_url)}" width="90" height="90" alt="">
      <div class="muted">Verify this document at {e(verify_url)}<br>Verification code: <b>{e(code)}</b><br>
      The verification page shows whether the document is valid and its checksum.</div>
    </div>
    </body></html>"""
    return render_pdf(html)


async def fulfil(session: AsyncSession, request_id: uuid.UUID) -> IssuedDocument | None:
    """Generate, store and send the document (FR-CC-DR-03). Idempotent: an issued request is left alone."""
    import asyncio

    r = await session.get(DocumentRequest, request_id, with_for_update=True)
    if r is None or r.status != "fulfilling":
        return None
    existing = (await session.execute(select(IssuedDocument).where(IssuedDocument.request_id == r.id))).scalar_one_or_none()
    if existing:
        return existing
    t = await session.get(DocumentType, r.document_type_id)
    profile = await deps().students.get(session, r.student_id)
    assert t is not None and profile is not None
    code = _code()
    issued = clock.now()
    pdf = await asyncio.to_thread(render_document, t, r, profile, code, deps().settings.verification_base_url, issued)
    fid = new_id()
    key = f"concierge/documents/{r.student_id}/{fid}.pdf"
    await deps().objects.put(key, pdf)
    session.add(
        File(
            id=fid,
            owner_kind="document_request",
            owner_id=r.id,
            storage_key=key,
            filename=f"{t.code}-{r.ref}.pdf",
            mime_type="application/pdf",
            size_bytes=len(pdf),
            sha256=sha256(pdf),
            scan_status="clean",
            classification="confidential",
            retention_class="issued_document",
        )
    )
    await session.flush()
    doc = IssuedDocument(id=new_id(), request_id=r.id, file_id=fid, sha256=sha256(pdf), verification_code=code, issued_at=issued)
    session.add(doc)
    r.status = "issued"
    await emit(session, "concierge.document.issued", doc.id, {"request_id": r.id, "type": t.code, "student_id": r.student_id})
    await outbound.notify_student(
        session, r.student_id, "document_ready", {"ref": r.ref, "document": t.name}, category="service", topic="documents"
    )
    await realtime.publish(f"student:{r.student_id}", "document_request", request_id=r.id, status=r.status)
    return doc


async def revoke(session: AsyncSession, r: DocumentRequest, actor: Actor, reason: str) -> IssuedDocument:
    doc = (await session.execute(select(IssuedDocument).where(IssuedDocument.request_id == r.id))).scalar_one_or_none()
    if doc is None or r.status != "issued":
        raise StateConflict("Only an issued document can be revoked")
    if not reason.strip():
        raise ValidationFailed(errors=[field_error("reason", "REQUIRED", "Give a reason")])
    doc.revoked_at, doc.revoked_reason = clock.now(), reason.strip()[:500]
    r.status, r.updated_by = "revoked", actor.id
    await deps().audit.write(
        session,
        actor=actor,
        action="document.revoked",
        resource_kind="issued_document",
        resource_id=doc.id,
        reason=reason.strip()[:500],
    )
    return doc


async def verify(session: AsyncSession, code: str) -> dict[str, Any] | None:
    """FR-CC-DR-06: minimal fields only. No name, student number or programme."""
    norm = code.strip().upper()
    if len(norm) == 12 and "-" not in norm:
        norm = f"{norm[:4]}-{norm[4:8]}-{norm[8:]}"
    doc = (await session.execute(select(IssuedDocument).where(IssuedDocument.verification_code == norm))).scalar_one_or_none()
    if doc is None:
        return None
    r = await session.get(DocumentRequest, doc.request_id)
    t = await session.get(DocumentType, r.document_type_id) if r else None
    return {
        "valid": doc.revoked_at is None,
        "status": "revoked" if doc.revoked_at else "valid",
        "document_type": t.name if t else None,
        "issued_on": fmt_date(doc.issued_at),
        "document_id": doc.id,
        "sha256": doc.sha256.hex(),
        **({"revoked_on": fmt_date(doc.revoked_at)} if doc.revoked_at else {}),
    }


def request_view(r: DocumentRequest, t: DocumentType | None, doc: IssuedDocument | None = None) -> dict[str, Any]:
    return {
        "id": r.id,
        "ref": r.ref,
        "status": r.status,
        "status_text": STATUS_TEXT.get(r.status, r.status),
        "document_type": t.name if t else None,
        "document_type_id": r.document_type_id,
        "purpose": r.purpose,
        "fee": r.fee,
        "payment_ref": r.payment_ref if r.status == "awaiting_payment" else None,
        "paid_at": r.paid_at,
        "decision_code": r.decision_code,
        "decision_reason": r.decision_reason,
        "due_at": r.due_at,
        "created_at": r.created_at,
        "evidence_count": len(r.evidence_file_ids or []),
        "download": doc is not None and doc.revoked_at is None and r.status == "issued",
        "verification_code": doc.verification_code if doc and r.status == "issued" else None,
    }
