"""Channel adapters (ADR-CC-02): translate provider payloads to and from the channel-neutral model.

* WhatsApp Business Platform Cloud API: X-Hub-Signature-256 = "sha256=" + HMAC-SHA256(app secret, raw body);
  messages and statuses arrive under entry[].changes[].value. Interactive replies carry button_reply/list_reply.
* SMS aggregator: signed callbacks, X-Timestamp + X-Signature = HMAC-SHA256(secret, timestamp + "." + body),
  five-minute replay window (section 7.1 "Webhooks").
* PWA chat: no provider; messages arrive through the authenticated API and leave over server-sent events.

Outbound rendering respects each channel's limits: WhatsApp reply buttons (max 3, title max 20 characters),
list messages (max 10 rows, title max 24), body max 1,024; SMS has no buttons, so options become a numbered list
and a number reply is mapped back to the option id.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from typing import Any

from concierge.integrations.messaging import ProviderSend
from concierge.shared import clock
from concierge.shared.phone import normalise_any


@dataclass(frozen=True)
class Media:
    provider_media_id: str
    mime_type: str
    filename: str | None = None
    sha256: str | None = None


@dataclass(frozen=True)
class InboundMessage:
    channel: str
    provider_message_id: str
    received_at: dt.datetime
    address: str  # E.164 for WhatsApp and SMS; empty for PWA (the student comes from the token)
    content_type: str  # text | interactive | image | document | audio | location
    text: str = ""
    reply_id: str | None = None
    media: tuple[Media, ...] = ()
    profile_name: str | None = None
    student_id: str | None = None  # PWA only


@dataclass(frozen=True)
class StatusUpdate:
    channel: str
    provider_message_id: str
    status: str  # sent | delivered | read | failed
    at: dt.datetime
    error_code: str | None = None


@dataclass
class Reply:
    """One outbound bot or agent message in channel-neutral form."""

    text: str
    options: list[tuple[str, str]] = field(default_factory=list)  # (id, title)
    citations: list[dict[str, str]] = field(default_factory=list)  # {article_id, slug, title}
    template_code: str | None = None
    template_params: list[str] = field(default_factory=list)

    def meta(self) -> dict[str, Any]:
        m: dict[str, Any] = {}
        if self.options:
            m["options"] = [{"id": i, "title": t} for i, t in self.options]
        if self.citations:
            m["citations"] = self.citations
        if self.template_code:
            m["template_code"] = self.template_code
        return m


# ------------------------------------------------------------------------------------------------ signatures


def verify_whatsapp_signature(app_secret: str, raw_body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def sign_whatsapp(app_secret: str, raw_body: bytes) -> str:
    return "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()


def verify_sms_signature(
    secret: str,
    raw_body: bytes,
    timestamp: str | None,
    signature: str | None,
    now: dt.datetime | None = None,
    window_seconds: int = 300,
) -> bool:
    if not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    current = int((now or clock.now()).timestamp())
    if abs(current - ts) > window_seconds:
        return False
    expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def sign_sms(secret: str, raw_body: bytes, timestamp: int) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + raw_body, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------------------------------------ WhatsApp


def parse_whatsapp(payload: dict[str, Any]) -> tuple[list[InboundMessage], list[StatusUpdate]]:
    msgs: list[InboundMessage] = []
    statuses: list[StatusUpdate] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                mtype = m.get("type", "text")
                at = dt.datetime.fromtimestamp(int(m.get("timestamp", clock.now().timestamp())), dt.UTC)
                text, reply_id, media = "", None, ()
                if mtype == "text":
                    text = (m.get("text") or {}).get("body", "")
                elif mtype == "interactive":
                    inter = m.get("interactive", {})
                    r = inter.get("button_reply") or inter.get("list_reply") or {}
                    reply_id, text = r.get("id"), r.get("title", "")
                elif mtype == "button":  # quick reply on a template
                    b = m.get("button", {})
                    reply_id, text = b.get("payload"), b.get("text", "")
                elif mtype in ("image", "document", "audio", "video", "sticker"):
                    obj = m.get(mtype, {})
                    text = obj.get("caption", "")
                    media = (
                        Media(
                            obj.get("id", ""),
                            obj.get("mime_type", "application/octet-stream"),
                            obj.get("filename"),
                            obj.get("sha256"),
                        ),
                    )
                elif mtype == "location":
                    loc = m.get("location", {})
                    text = f"location:{loc.get('latitude')},{loc.get('longitude')}"
                content_type = (
                    mtype
                    if mtype in ("text", "interactive", "image", "document", "audio", "location")
                    else ("interactive" if mtype == "button" else "document")
                )
                msgs.append(
                    InboundMessage(
                        channel="whatsapp",
                        provider_message_id=m["id"],
                        received_at=at,
                        address=normalise_any(m["from"]),
                        content_type=content_type,
                        text=text,
                        reply_id=reply_id,
                        media=media,
                        profile_name=names.get(m["from"]),
                    )
                )
            for s in value.get("statuses", []):
                err = (s.get("errors") or [{}])[0].get("code")
                statuses.append(
                    StatusUpdate(
                        "whatsapp",
                        s["id"],
                        s.get("status", "sent"),
                        dt.datetime.fromtimestamp(int(s.get("timestamp", clock.now().timestamp())), dt.UTC),
                        str(err) if err else None,
                    )
                )
    return msgs, statuses


def render_whatsapp(to: str, reply: Reply) -> ProviderSend:
    body = reply.text[:1024]
    if reply.template_code:
        return ProviderSend(
            channel="whatsapp",
            to_e164=to,
            kind="template",
            text=body,
            template_code=reply.template_code,
            template_params=tuple(reply.template_params),
        )
    if reply.options and len(reply.options) <= 3 and all(len(t) <= 20 for _, t in reply.options):
        return ProviderSend(
            channel="whatsapp", to_e164=to, kind="interactive", text=body, buttons=tuple((i, t[:20]) for i, t in reply.options)
        )
    if reply.options:
        return ProviderSend(
            channel="whatsapp",
            to_e164=to,
            kind="interactive",
            text=body,
            list_items=tuple((i, t[:24]) for i, t in reply.options[:10]),
        )
    return ProviderSend(channel="whatsapp", to_e164=to, kind="text", text=body)


def whatsapp_test_payload(
    from_e164: str,
    text: str = "",
    message_id: str = "",
    reply_id: str | None = None,
    reply_title: str | None = None,
    timestamp: int | None = None,
    media: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a Cloud API webhook payload (used by the developer simulator and tests)."""
    wa = from_e164.lstrip("+")
    ts = str(timestamp or int(clock.now().timestamp()))
    msg: dict[str, Any] = {"from": wa, "id": message_id, "timestamp": ts}
    if reply_id:
        msg.update(
            type="interactive",
            interactive={"type": "button_reply", "button_reply": {"id": reply_id, "title": reply_title or reply_id}},
        )
    elif media:
        msg.update(type=media["type"], **{media["type"]: {k: v for k, v in media.items() if k != "type"}})
    else:
        msg.update(type="text", text={"body": text})
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"display_phone_number": "27100000000", "phone_number_id": "PNID"},
                            "contacts": [{"profile": {"name": "Student"}, "wa_id": wa}],
                            "messages": [msg],
                        },
                    }
                ],
            }
        ],
    }


# ------------------------------------------------------------------------------------------------ SMS


def parse_sms(payload: dict[str, Any]) -> tuple[list[InboundMessage], list[StatusUpdate]]:
    """Aggregator callback shape (normalised by the hub): {"type": "inbound"|"receipt", ...}."""
    kind = payload.get("type")
    if kind == "receipt":
        return [], [
            StatusUpdate(
                "sms",
                payload["message_id"],
                payload.get("status", "delivered"),
                _ts(payload.get("timestamp")),
                payload.get("error_code"),
            )
        ]
    return [
        InboundMessage(
            channel="sms",
            provider_message_id=payload["message_id"],
            received_at=_ts(payload.get("timestamp")),
            address=normalise_any(payload["from"]),
            content_type="text",
            text=str(payload.get("text", "")),
        )
    ], []


def _ts(v: Any) -> dt.datetime:
    try:
        return dt.datetime.fromtimestamp(int(v), dt.UTC)
    except (TypeError, ValueError):
        return clock.now()


def render_sms(to: str, reply: Reply) -> ProviderSend:
    text = reply.text
    if reply.options:
        text += "\n" + "\n".join(f"{n}. {title}" for n, (_, title) in enumerate(reply.options, 1))
        text += "\nReply with a number."
    return ProviderSend(channel="sms", to_e164=to, kind="text", text=text[:1000])


def map_numbered_reply(text: str, last_options: list[dict[str, str]]) -> str | None:
    """SMS: '2' answers the second option of the last bot message."""
    t = text.strip().rstrip(".")
    if t.isdigit() and last_options:
        i = int(t) - 1
        if 0 <= i < len(last_options):
            return last_options[i]["id"]
    return None


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
