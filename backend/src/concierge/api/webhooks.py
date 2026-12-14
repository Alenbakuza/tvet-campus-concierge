"""Provider webhooks (section 7.1 "Webhooks"). Signature first, store, answer 200 quickly; processing is a job."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import PlainTextResponse, Response

from concierge.api.common import ok
from concierge.container import deps
from concierge.modules.channels import adapters, inbound
from concierge.shared.db import DbContext
from concierge.shared.errors import Forbidden, ValidationFailed

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
log = logging.getLogger(__name__)
MAX_BODY = 1024 * 1024


async def _count_rejected(kind: str) -> None:
    await deps().kv.incr_window(f"webhook:rejected:{kind}", 3600)


@router.get("/whatsapp")
async def whatsapp_verify(
    mode: str = Query(alias="hub.mode", default=""),
    token: str = Query(alias="hub.verify_token", default=""),
    challenge: str = Query(alias="hub.challenge", default=""),
) -> Response:
    """Cloud API subscription handshake."""
    if mode == "subscribe" and token == deps().settings.whatsapp_verify_token:
        return PlainTextResponse(challenge)
    raise Forbidden()


@router.post("/whatsapp")
async def whatsapp(request: Request, x_hub_signature_256: str | None = Header(default=None)) -> Response:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise ValidationFailed("Payload too large")
    if not adapters.verify_whatsapp_signature(deps().settings.whatsapp_app_secret, raw, x_hub_signature_256):
        await _count_rejected("whatsapp")
        log.warning("rejected WhatsApp webhook with an invalid signature")
        raise Forbidden("Invalid signature")
    try:
        msgs, statuses = adapters.parse_whatsapp(json.loads(raw))
    except (ValueError, KeyError) as exc:
        raise ValidationFailed("Malformed payload") from exc
    async with deps().db.unit_of_work(DbContext.system()) as s:
        new = await inbound.store_events(s, "whatsapp", msgs, statuses)
    return ok({"received": len(msgs) + len(statuses), "new": len(new)})


@router.post("/sms")
async def sms(
    request: Request, x_timestamp: str | None = Header(default=None), x_signature: str | None = Header(default=None)
) -> Response:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise ValidationFailed("Payload too large")
    if not adapters.verify_sms_signature(deps().settings.sms_webhook_secret, raw, x_timestamp, x_signature):
        await _count_rejected("sms")
        raise Forbidden("Invalid signature")
    try:
        msgs, statuses = adapters.parse_sms(json.loads(raw))
    except (ValueError, KeyError) as exc:
        raise ValidationFailed("Malformed payload") from exc
    async with deps().db.unit_of_work(DbContext.system()) as s:
        new = await inbound.store_events(s, "sms", msgs, statuses)
    return ok({"received": len(msgs) + len(statuses), "new": len(new)})
