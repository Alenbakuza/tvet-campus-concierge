"""SQLAlchemy models for the `core` schema.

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


class AuditEntry(Base):
    __tablename__ = "audit_entry"
    __table_args__ = {"schema": "core"}

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, server_default=text("gen_random_uuid()"))
    at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    application: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'concierge'::text"))
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'success'::text"))
    detail: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    actor_role: Mapped[Optional[str]] = mapped_column(Text)
    on_behalf_of: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    ip: Mapped[Optional[Any]] = mapped_column(INET)
    user_agent: Mapped[Optional[str]] = mapped_column(Text)
    resource_kind: Mapped[Optional[str]] = mapped_column(Text)
    resource_id: Mapped[Optional[str]] = mapped_column(Text)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    request_id: Mapped[Optional[str]] = mapped_column(Text)
    trace_id: Mapped[Optional[str]] = mapped_column(Text)
    prev_hash: Mapped[Optional[bytes]] = mapped_column(LargeBinary)


class Campus(Base):
    __tablename__ = "campus"
    __table_args__ = {"schema": "core"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'Africa/Johannesburg'::text"))


class File(Base):
    __tablename__ = "file"
    __table_args__ = {"schema": "core"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    owner_kind: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    classification: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'confidential'::text"))
    retention_class: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ticket'::text"))
    scan_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'::text"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    sha256: Mapped[Optional[bytes]] = mapped_column(LargeBinary)


class NotificationTemplate(Base):
    __tablename__ = "notification_template"
    __table_args__ = {"schema": "core"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'service'::text"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False, server_default=text("'{}'::text[]"))
    provider_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'approved'::text"))
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class Programme(Base):
    __tablename__ = "programme"
    __table_args__ = {"schema": "core"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[str] = mapped_column(Text, nullable=False)


class Settings(Base):
    __tablename__ = "settings"
    __table_args__ = {"schema": "core"}

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    effective_from: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    changed_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    description: Mapped[Optional[str]] = mapped_column(Text)
    changed_by: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)


class Staff(Base):
    __tablename__ = "staff"
    __table_args__ = {"schema": "core"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    roles: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False, server_default=text("'{}'::text[]"))
    campus_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid()), nullable=False, server_default=text("'{}'::uuid[]"))
    languages: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False, server_default=text("'{en}'::text[]"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    on_call: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    email: Mapped[Optional[str]] = mapped_column(Text)


class Student(Base):
    __tablename__ = "student"
    __table_args__ = {"schema": "core"}

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    student_number: Mapped[str] = mapped_column(Text, nullable=False)
    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    last_name: Mapped[str] = mapped_column(Text, nullable=False)
    date_of_birth: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    registration_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'registered'::text"))
    home_language: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'::text"))
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False, server_default=text("'{}'::text[]"))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(True), nullable=False, server_default=text("now()"))
    mobile_e164: Mapped[Optional[str]] = mapped_column(Text)
    email: Mapped[Optional[str]] = mapped_column(Text)
    campus_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    programme_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid)
    level: Mapped[Optional[str]] = mapped_column(Text)
    study_year: Mapped[Optional[int]] = mapped_column(SmallInteger)
    funding_type: Mapped[Optional[str]] = mapped_column(Text)
