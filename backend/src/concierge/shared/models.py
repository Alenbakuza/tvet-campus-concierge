"""SQLAlchemy models for the `concierge` schema.

Generated from the migrated database with sqlacodegen and post-processed by gen_models_post.py
(`make models`). Constraints and indexes live in the migrations, which are the source of truth, so the
models carry columns only. Optimistic locking (section 8.2) uses row_version as the version column.
Do not edit by hand: change the migration, migrate, and regenerate.
"""

# ruff: noqa: UP045, F401
from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Any, Optional

from pgvector.sqlalchemy.vector import VECTOR
from sqlalchemy import BigInteger, Boolean, Date, DateTime, Integer, LargeBinary, Numeric, SmallInteger, Text, Time, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from concierge.shared.db import Base
from concierge.shared.ids import new_id


class Article(Base):
    __tablename__ = "article"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    audience: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'student'::text"))
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    department: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'::text"))
    review_by: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'article'::text"))
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False, server_default=text("'{}'::text[]"))
    view_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    helpful_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    unhelpful_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    campus_ids: Mapped[Optional[list[uuid.UUID]]] = mapped_column(ARRAY(Uuid()))
    published_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    expires_on: Mapped[Optional[datetime.date]] = mapped_column(Date)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    programme_ids: Mapped[Optional[list[uuid.UUID]]] = mapped_column(ARRAY(Uuid()))
    variant_of: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    scheduled_publish_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    draft_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class ArticleVersion(Base):
    __tablename__ = "article_version"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    article_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    author_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    change_note: Mapped[Optional[str]] = mapped_column(Text)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    approved_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    published_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    review_comment: Mapped[Optional[str]] = mapped_column(Text)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class BusinessCalendar(Base):
    __tablename__ = "business_calendar"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'Africa/Johannesburg'::text"))
    weekly_hours: Mapped[Any] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class ConsentText(Base):
    __tablename__ = "consent_text"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Conversation(Base):
    __tablename__ = "conversation"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'bot'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    is_sandbox: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    identity_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    language: Mapped[Optional[str]] = mapped_column(Text)
    ticket_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    last_message_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    assigned_agent_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    address_hash: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    address_enc: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    window_expires_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    campus_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class FeatureFlag(Base):
    __tablename__ = "feature_flag"
    __table_args__ = {"schema": "concierge"}

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    description: Mapped[Optional[str]] = mapped_column(Text)


class GlossaryTerm(Base):
    __tablename__ = "glossary_term"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    term: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    synonyms: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text()))
    preferred_translation: Mapped[Optional[Any]] = mapped_column(JSONB)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class IdempotencyKey(Base):
    __tablename__ = "idempotency_key"
    __table_args__ = {"schema": "concierge"}

    principal_id: Mapped[str] = mapped_column(Text, primary_key=True)
    endpoint: Mapped[str] = mapped_column(Text, primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    request_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    status_code: Mapped[Optional[int]] = mapped_column(Integer)
    response: Mapped[Optional[Any]] = mapped_column(JSONB)


class InboundEvent(Base):
    __tablename__ = "inbound_event"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_event_id: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    payload_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    received_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'::text"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    processed_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    last_error: Mapped[Optional[str]] = mapped_column(Text)


class InboxEvent(Base):
    __tablename__ = "inbox_event"
    __table_args__ = {"schema": "concierge"}

    consumer: Mapped[str] = mapped_column(Text, primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    processed_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))


class JobLedger(Base):
    __tablename__ = "job_ledger"
    __table_args__ = {"schema": "concierge"}

    job: Mapped[str] = mapped_column(Text, primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    done_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))


class Notice(Base):
    __tablename__ = "notice"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    audience: Mapped[Any] = mapped_column(JSONB, nullable=False)
    publish_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    emergency: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    expires_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by_role: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Operation(Base):
    __tablename__ = "operation"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'::text"))
    params: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    result: Mapped[Optional[Any]] = mapped_column(JSONB)
    error: Mapped[Optional[str]] = mapped_column(Text)


class OutboxEvent(Base):
    __tablename__ = "outbox_event"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    dataschema: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[Any] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    subject: Mapped[Optional[str]] = mapped_column(Text)
    traceparent: Mapped[Optional[str]] = mapped_column(Text)
    correlation_id: Mapped[Optional[str]] = mapped_column(Text)
    published_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    last_error: Mapped[Optional[str]] = mapped_column(Text)


class SlaPolicy(Base):
    __tablename__ = "sla_policy"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    targets: Mapped[Any] = mapped_column(JSONB, nullable=False)
    escalation: Mapped[Any] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Ticket(Base):
    __tablename__ = "ticket"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'normal'::text"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'new'::text"))
    queue_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    reopened_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    welfare_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    conversation_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    subcategory: Mapped[Optional[str]] = mapped_column(Text)
    assignee_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    first_response_due: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    resolution_due: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    first_responded_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    resolved_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    resolution_code: Mapped[Optional[str]] = mapped_column(Text)
    satisfaction: Mapped[Optional[int]] = mapped_column(SmallInteger)
    language: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    sla_paused_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    pending_since: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    hold_reason: Mapped[Optional[str]] = mapped_column(Text)
    hold_review_on: Mapped[Optional[datetime.date]] = mapped_column(Date)
    merged_into_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    rating_comment: Mapped[Optional[str]] = mapped_column(Text)
    triage: Mapped[Optional[Any]] = mapped_column(JSONB)
    summary: Mapped[Optional[str]] = mapped_column(Text)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class UnansweredQuestion(Base):
    __tablename__ = "unanswered_question"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    redacted_text: Mapped[str] = mapped_column(Text, nullable=False)
    asked_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    is_sandbox: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    language: Mapped[Optional[str]] = mapped_column(Text)
    best_score: Mapped[Optional[decimal.Decimal]] = mapped_column(Numeric(4, 3))
    cluster_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    conversation_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)


class AgentPresence(Base):
    __tablename__ = "agent_presence"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    staff_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    since: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    open_load: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))


class ArticleChunk(Base):
    __tablename__ = "article_chunk"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    article_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    text_: Mapped[str] = mapped_column("text", Text, nullable=False)
    tsv: Mapped[Optional[Any]] = mapped_column(TSVECTOR)
    embedding: Mapped[Optional[Any]] = mapped_column(VECTOR(1024))
    article_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)


class ArticleTranslation(Base):
    __tablename__ = "article_translation"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    article_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    reviewed_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class BlockedAddress(Base):
    __tablename__ = "blocked_address"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    address_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    blocked_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    expires_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class CalendarException(Base):
    __tablename__ = "calendar_exception"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    calendar_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    on_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    closed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    hours: Mapped[Optional[Any]] = mapped_column(JSONB)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class CannedResponse(Base):
    __tablename__ = "canned_response"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    category: Mapped[Optional[str]] = mapped_column(Text)
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class DocumentType(Base):
    __tablename__ = "document_type"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    eligibility: Mapped[Any] = mapped_column(JSONB, nullable=False)
    fee: Mapped[decimal.Decimal] = mapped_column(Numeric(14, 2), nullable=False, server_default=text("0"))
    sla_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("48"))
    auto_fulfil: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    template_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    evidence_required: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text()))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    description: Mapped[Optional[str]] = mapped_column(Text)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class QualityReview(Base):
    __tablename__ = "quality_review"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    scores: Mapped[Any] = mapped_column(JSONB, nullable=False)
    overall: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    comment: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Queue(Base):
    __tablename__ = "queue"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    campus_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    languages: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text()))
    calendar_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    sla_policy_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Segment(Base):
    __tablename__ = "segment"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    definition: Mapped[Any] = mapped_column(JSONB, nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    last_count: Mapped[Optional[int]] = mapped_column(Integer)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Service(Base):
    __tablename__ = "service"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    campus_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    duration_min: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    buffer_min: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    capacity: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("1"))
    min_notice_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("12"))
    max_days_ahead: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("30"))
    cancel_cutoff_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("4"))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    description: Mapped[Optional[str]] = mapped_column(Text)
    what_to_bring: Mapped[Optional[str]] = mapped_column(Text)
    venue: Mapped[Optional[str]] = mapped_column(Text)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Session(Base):
    __tablename__ = "session"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    conversation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    started_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    context: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    ended_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    end_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class TicketEvent(Base):
    __tablename__ = "ticket_event"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    event: Mapped[str] = mapped_column(Text, nullable=False)
    at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    before: Mapped[Optional[Any]] = mapped_column(JSONB)
    after: Mapped[Optional[Any]] = mapped_column(JSONB)


class TicketLink(Base):
    __tablename__ = "ticket_link"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    other_ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class TicketWatcher(Base):
    __tablename__ = "ticket_watcher"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    staff_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Appointment(Base):
    __tablename__ = "appointment"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    service_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    starts_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    ends_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'booked'::text"))
    booked_via: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    staff_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    venue: Mapped[Optional[str]] = mapped_column(Text)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    cancel_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    checkin_code: Mapped[Optional[str]] = mapped_column(Text)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Broadcast(Base):
    __tablename__ = "broadcast"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    segment_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_plan: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False)
    template_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'::text"))
    emergency: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    purpose: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'service'::text"))
    template_params: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    topic: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'general'::text"))
    scheduled_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    approved_by_2: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    sent_count: Mapped[Optional[int]] = mapped_column(Integer)
    failed_count: Mapped[Optional[int]] = mapped_column(Integer)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    expires_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    review_comment: Mapped[Optional[str]] = mapped_column(Text)
    skipped_count: Mapped[Optional[int]] = mapped_column(Integer)
    started_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    finished_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class ChannelIdentity(Base):
    __tablename__ = "channel_identity"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    address_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    address_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    verified_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    verification_method: Mapped[Optional[str]] = mapped_column(Text)
    last_inbound_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    provider_ref: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Consent(Base):
    __tablename__ = "consent"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    decided_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    consent_text_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class DocumentRequest(Base):
    __tablename__ = "document_request"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    document_type_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'submitted'::text"))
    delivery_channel: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    fee: Mapped[decimal.Decimal] = mapped_column(Numeric(14, 2), nullable=False, server_default=text("0"))
    purpose: Mapped[Optional[str]] = mapped_column(Text)
    evidence_file_ids: Mapped[Optional[list[uuid.UUID]]] = mapped_column(ARRAY(Uuid()))
    payment_ref: Mapped[Optional[str]] = mapped_column(Text)
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    decision_reason: Mapped[Optional[str]] = mapped_column(Text)
    due_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    paid_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    previous_request_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    decision_code: Mapped[Optional[str]] = mapped_column(Text)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class FlowRun(Base):
    __tablename__ = "flow_run"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    flow_code: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    slots: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    started_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    current_step: Mapped[Optional[str]] = mapped_column(Text)
    finished_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class FollowupTask(Base):
    __tablename__ = "followup_task"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'open'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    ticket_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    queue_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    note: Mapped[Optional[str]] = mapped_column(Text)
    done_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    done_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)


class Message(Base):
    __tablename__ = "message"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    conversation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    sender_type: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'::text"))
    sent_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    meta: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    session_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    sender_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    body_enc: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    provider_message_id: Mapped[Optional[str]] = mapped_column(Text)
    failure_code: Mapped[Optional[str]] = mapped_column(Text)
    template_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    language: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    fallback_of: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    channel: Mapped[Optional[str]] = mapped_column(Text)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class NoticeRead(Base):
    __tablename__ = "notice_read"
    __table_args__ = {"schema": "concierge"}

    notice_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    read_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    dismissed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))


class NotificationPref(Base):
    __tablename__ = "notification_pref"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'::text"))
    preferred_channel: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'whatsapp'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    quiet_start: Mapped[Optional[datetime.time]] = mapped_column(Time)
    quiet_end: Mapped[Optional[datetime.time]] = mapped_column(Time)
    muted_topics: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text()))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class OtpChallenge(Base):
    __tablename__ = "otp_challenge"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    code_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sent_to_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("5"))
    request_channel: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    consumed_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    source_ip: Mapped[Optional[Any]] = mapped_column(INET)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    link_address_hash: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    link_address_enc: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    link_channel: Mapped[Optional[str]] = mapped_column(Text)
    locked_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    unlocked_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class QueueMember(Base):
    __tablename__ = "queue_member"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    queue_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    staff_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    max_load: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("8"))
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'agent'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    skills: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text()))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class RoutingRule(Base):
    __tablename__ = "routing_rule"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    priority_order: Mapped[int] = mapped_column(Integer, nullable=False)
    conditions: Mapped[Any] = mapped_column(JSONB, nullable=False)
    queue_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class ServiceRoster(Base):
    __tablename__ = "service_roster"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    service_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    staff_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_time: Mapped[datetime.time] = mapped_column(Time, nullable=False)
    end_time: Mapped[datetime.time] = mapped_column(Time, nullable=False)
    venue: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class SlotBlock(Base):
    __tablename__ = "slot_block"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    starts_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    ends_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    service_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    staff_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class StatusCache(Base):
    __tablename__ = "status_cache"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    payload_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    as_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Survey(Base):
    __tablename__ = "survey"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    identified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    segment_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    opens_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    closes_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class ToolCallLog(Base):
    __tablename__ = "tool_call_log"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    conversation_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    tool: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)


class BotFeedback(Base):
    __tablename__ = "bot_feedback"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    message_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    helpful: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    reason: Mapped[Optional[str]] = mapped_column(Text)
    comment: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class BroadcastRecipient(Base):
    __tablename__ = "broadcast_recipient"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    broadcast_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    provider_message_id: Mapped[Optional[str]] = mapped_column(Text)
    sent_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class Checkin(Base):
    __tablename__ = "checkin"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    service_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    arrived_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    appointment_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    queue_no: Mapped[Optional[int]] = mapped_column(Integer)
    called_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    served_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class IntentLog(Base):
    __tablename__ = "intent_log"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    message_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    intent: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[decimal.Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    redacted_text: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str] = mapped_column(Text, nullable=False)
    route: Mapped[str] = mapped_column(Text, nullable=False)


class IssuedDocument(Base):
    __tablename__ = "issued_document"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    sha256: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    verification_code: Mapped[str] = mapped_column(Text, nullable=False)
    issued_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    revoked_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    revoked_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class MessageAttachment(Base):
    __tablename__ = "message_attachment"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    message_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    scan_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class SurveyInvite(Base):
    __tablename__ = "survey_invite"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    survey_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    case_kind: Mapped[str] = mapped_column(Text, nullable=False)
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    due_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    sent_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))
    answered_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(True))


class SurveyQuestion(Base):
    __tablename__ = "survey_question"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    survey_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    options: Mapped[Optional[Any]] = mapped_column(JSONB)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class SurveyResponse(Base):
    __tablename__ = "survey_response"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    survey_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    answers: Mapped[Any] = mapped_column(JSONB, nullable=False)
    submitted_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    ticket_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class TicketMessage(Base):
    __tablename__ = "ticket_message"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    visibility: Mapped[str] = mapped_column(Text, nullable=False)
    body_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    author_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    channel: Mapped[Optional[str]] = mapped_column(Text)
    message_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)

    __mapper_args__ = {"version_id_col": row_version, "eager_defaults": True}


class TicketAttachment(Base):
    __tablename__ = "ticket_attachment"
    __table_args__ = {"schema": "concierge"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    ticket_message_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
