"""Messaging provider port (integration hub adapters for the WhatsApp Business Platform and the SMS aggregator,
section 7.4). Concierge's channel adapters build provider-neutral sends; the hub turns them into Cloud API or
aggregator calls.

`FakeMessagingProvider` keeps every send in memory so the developer simulator (/dev/simulator) and the tests
can read what a phone would have received, and can make WhatsApp fail for a number to exercise SMS fallback.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx

from concierge.shared import clock


class ProviderError(Exception):
    def __init__(self, code: str, retryable: bool = False) -> None:
        super().__init__(code)
        self.code, self.retryable = code, retryable


@dataclass(frozen=True)
class ProviderSend:
    channel: Literal["whatsapp", "sms"]
    to_e164: str
    kind: Literal["text", "interactive", "template", "document"]
    text: str = ""
    buttons: tuple[tuple[str, str], ...] = ()  # (id, title)
    list_items: tuple[tuple[str, str], ...] = ()
    template_code: str | None = None
    template_language: str | None = None
    template_params: tuple[str, ...] = ()
    document_url: str | None = None
    document_name: str | None = None


class MessagingProvider(Protocol):
    async def send(self, msg: ProviderSend) -> str: ...
    async def fetch_media(self, provider_media_id: str) -> bytes: ...


@dataclass
class FakeMessagingProvider:
    sent: list[dict[str, Any]] = field(default_factory=list)
    fail_whatsapp_for: set[str] = field(default_factory=set)
    fail_all: set[str] = field(default_factory=set)  # channel names that are "down"
    media: dict[str, bytes] = field(default_factory=dict)  # provider media id -> bytes (set by the simulator)
    _seq: Any = field(default_factory=lambda: itertools.count(1))

    async def fetch_media(self, provider_media_id: str) -> bytes:
        if provider_media_id not in self.media:
            raise ProviderError("media_not_found")
        return self.media[provider_media_id]

    async def send(self, msg: ProviderSend) -> str:
        if msg.channel in self.fail_all:
            raise ProviderError("provider_unavailable", retryable=True)
        if msg.channel == "whatsapp" and msg.to_e164 in self.fail_whatsapp_for:
            raise ProviderError("131026_undeliverable")  # Cloud API: message undeliverable
        n = next(self._seq)
        pid = f"wamid.FAKE{n:08d}" if msg.channel == "whatsapp" else f"sms-FAKE{n:08d}"
        self.sent.append(
            {
                "provider_message_id": pid,
                "at": clock.now().isoformat(),
                "channel": msg.channel,
                "to": msg.to_e164,
                "kind": msg.kind,
                "text": msg.text,
                "buttons": list(msg.buttons),
                "list_items": list(msg.list_items),
                "template_code": msg.template_code,
                "template_params": list(msg.template_params),
                "document_url": msg.document_url,
            }
        )
        return pid

    def inbox(self, e164: str) -> list[dict[str, Any]]:
        return [m for m in self.sent if m["to"] == e164]

    def clear(self) -> None:
        self.sent.clear()
        self.fail_whatsapp_for.clear()
        self.fail_all.clear()


class HubMessagingProvider:
    """Calls the integration hub's messaging interface. The hub owns provider credentials (Vault), throttling,
    circuit breakers and the provider-specific payloads."""

    def __init__(self, base_url: str) -> None:
        self._c = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(10, connect=3))

    async def send(self, msg: ProviderSend) -> str:
        r = await self._c.post(
            f"/v1/messaging/{msg.channel}/messages",
            json={
                "to": msg.to_e164,
                "kind": msg.kind,
                "text": msg.text,
                "buttons": msg.buttons,
                "list": msg.list_items,
                "template": {"code": msg.template_code, "language": msg.template_language, "params": msg.template_params}
                if msg.template_code
                else None,
                "document": {"url": msg.document_url, "filename": msg.document_name} if msg.document_url else None,
            },
        )
        if r.status_code >= 500:
            raise ProviderError("hub_unavailable", retryable=True)
        if r.status_code >= 400:
            raise ProviderError(r.json().get("code", "rejected"))
        return str(r.json()["provider_message_id"])

    async def fetch_media(self, provider_media_id: str) -> bytes:
        r = await self._c.get(f"/v1/messaging/whatsapp/media/{provider_media_id}")
        if r.status_code >= 400:
            raise ProviderError("media_unavailable", retryable=r.status_code >= 500)
        return r.content
