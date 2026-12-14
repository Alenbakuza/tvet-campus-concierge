"""Composition root. Builds every adapter once from settings and exposes them to modules.

Modules get collaborators from `deps()` instead of importing concrete adapters, so tests and the local stack
swap fakes in one place.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

from concierge.integrations.ai_gateway import AIGateway, FakeAIGateway, HttpAIGateway
from concierge.integrations.documents import (
    ClamdScanner,
    FakeScanner,
    LocalObjectStore,
    MalwareScanner,
    ObjectStore,
)
from concierge.integrations.messaging import FakeMessagingProvider, HubMessagingProvider, MessagingProvider
from concierge.integrations.source_systems import (
    FakeFinance,
    FakeFunder,
    FakeSIS,
    FinanceSystem,
    FunderStatus,
    StudentInfoSystem,
)
from concierge.integrations.student_record import FakeStudentRecord, StudentRecordPort
from concierge.settings import Settings
from concierge.shared import authz, jobs
from concierge.shared.audit import AuditWriter
from concierge.shared.auth import LocalTokenService, OidcVerifier
from concierge.shared.crypto import FieldCipher
from concierge.shared.db import Database
from concierge.shared.events import EventBus, InProcessBus
from concierge.shared.kv import KeyValueStore, MemoryKV, RedisKV


@dataclass
class Deps:
    settings: Settings
    db: Database
    cipher: FieldCipher
    audit: AuditWriter
    tokens: LocalTokenService
    oidc: OidcVerifier | None
    kv: KeyValueStore
    bus: EventBus
    students: StudentRecordPort
    sis: StudentInfoSystem
    finance: FinanceSystem
    funder: FunderStatus
    ai: AIGateway
    messaging: MessagingProvider
    objects: ObjectStore
    scanner: MalwareScanner


_deps: Deps | None = None


def build(settings: Settings) -> Deps:
    global _deps
    if settings.authz_mode == "cerbos":
        authz.configure(authz.CerbosAuthorizer(settings.cerbos_url))
    else:
        authz.configure(authz.LocalAuthorizer())
    if settings.job_mode == "celery":
        jobs.configure(jobs.CeleryRunner())
    else:
        jobs.configure(jobs.InlineRunner())
    _deps = Deps(
        settings=settings,
        db=Database(settings.database_url, settings.db_pool_size, settings.db_statement_timeout_ms),
        cipher=FieldCipher(settings.data_key_b64, settings.blind_index_key_b64),
        audit=AuditWriter(base64.b64decode(settings.audit_hmac_key_b64)),
        tokens=LocalTokenService(
            issuer=f"{settings.public_base_url}/local-idp",
            audience=settings.oidc_audience,
            private_key_pem=settings.local_jwt_private_key_pem,
            access_ttl=settings.access_token_ttl_seconds,
        ),
        oidc=OidcVerifier(settings.oidc_issuer, settings.oidc_audience, settings.oidc_jwks_url) if settings.oidc_issuer else None,
        kv=RedisKV(settings.redis_url) if settings.redis_url else MemoryKV(),
        bus=InProcessBus(),
        students=FakeStudentRecord(),
        sis=FakeSIS(),
        finance=FakeFinance(),
        funder=FakeFunder(),
        ai=HttpAIGateway(settings.ai_gateway_url) if settings.ai_gateway_provider == "gateway" else FakeAIGateway(),
        messaging=HubMessagingProvider(settings.integration_hub_url)
        if settings.messaging_provider == "hub"
        else FakeMessagingProvider(),
        objects=LocalObjectStore(settings.object_store_path),
        scanner=ClamdScanner(settings.clamav_host, settings.clamav_port)
        if settings.malware_scanner == "clamav"
        else FakeScanner(),
    )
    return _deps


def deps() -> Deps:
    if _deps is None:
        raise RuntimeError("container not built; call concierge.container.build(settings) at start-up")
    return _deps
