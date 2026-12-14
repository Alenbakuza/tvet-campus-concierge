-- LOCAL STAND-IN FOR THE SMART TVET PLATFORM CORE.
--
-- In a College deployment the `core` schema is owned by the platform core (student record service,
-- documents service, notification service, audit service, settings). Campus Concierge only references
-- these tables by foreign key (ITS-SAD-CC-001 section 6.2) and never writes to them.
--
-- This migration creates a minimal compatible shape so that the application runs end to end on a
-- developer laptop and in CI. Every statement is IF NOT EXISTS, so it is a no-op where the real core
-- schema is already present. Set CONCIERGE_SKIP_CORE_STANDIN=1 to skip it entirely.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS core;

CREATE TABLE IF NOT EXISTS core.campus (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code text NOT NULL UNIQUE,
    name text NOT NULL,
    timezone text NOT NULL DEFAULT 'Africa/Johannesburg'
);

CREATE TABLE IF NOT EXISTS core.programme (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code text NOT NULL UNIQUE,
    name text NOT NULL,
    level text NOT NULL
);

-- Canonical read model of a student, synchronised from the student information system by the core.
CREATE TABLE IF NOT EXISTS core.student (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    student_number text NOT NULL UNIQUE,
    first_name text NOT NULL,
    last_name text NOT NULL,
    date_of_birth date NOT NULL,
    mobile_e164 text,
    email text,
    campus_id uuid REFERENCES core.campus(id),
    programme_id uuid REFERENCES core.programme(id),
    level text,
    study_year smallint,
    funding_type text,
    registration_status text NOT NULL DEFAULT 'registered',
    home_language text NOT NULL DEFAULT 'en',
    tags text[] NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Staff directory (in production: Keycloak users synchronised by the core).
CREATE TABLE IF NOT EXISTS core.staff (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    username text NOT NULL UNIQUE,
    display_name text NOT NULL,
    email text,
    roles text[] NOT NULL DEFAULT '{}',
    campus_ids uuid[] NOT NULL DEFAULT '{}',
    languages text[] NOT NULL DEFAULT '{en}',
    is_active boolean NOT NULL DEFAULT true,
    on_call boolean NOT NULL DEFAULT false
);

-- File metadata (documents service). Bytes live in object storage under storage_key.
CREATE TABLE IF NOT EXISTS core.file (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_kind text NOT NULL,
    owner_id uuid,
    filename text NOT NULL,
    mime_type text NOT NULL,
    size_bytes bigint NOT NULL,
    sha256 bytea,
    storage_key text NOT NULL UNIQUE,
    classification text NOT NULL DEFAULT 'confidential',
    retention_class text NOT NULL DEFAULT 'ticket',
    scan_status text NOT NULL DEFAULT 'pending' CHECK (scan_status IN ('pending', 'clean', 'infected')),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Notification templates (notification service). WhatsApp templates carry the provider approval status.
CREATE TABLE IF NOT EXISTS core.notification_template (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code text NOT NULL,
    channel text NOT NULL CHECK (channel IN ('whatsapp', 'sms', 'email', 'push', 'any')),
    language text NOT NULL,
    category text NOT NULL DEFAULT 'service' CHECK (category IN ('service', 'marketing', 'safety')),
    body text NOT NULL,
    params text[] NOT NULL DEFAULT '{}',
    provider_status text NOT NULL DEFAULT 'approved' CHECK (provider_status IN ('approved', 'pending', 'rejected')),
    is_enabled boolean NOT NULL DEFAULT true,
    UNIQUE (code, channel, language)
);

-- Business parameters changed by the College (section 8.6).
CREATE TABLE IF NOT EXISTS core.settings (
    key text PRIMARY KEY,
    value jsonb NOT NULL,
    description text,
    effective_from timestamptz NOT NULL DEFAULT now(),
    changed_by uuid,
    changed_at timestamptz NOT NULL DEFAULT now()
);

-- Append-only, hash-chained audit log (audit service, section 10.6).
CREATE TABLE IF NOT EXISTS core.audit_entry (
    seq bigserial PRIMARY KEY,
    id uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    at timestamptz NOT NULL DEFAULT now(),
    application text NOT NULL DEFAULT 'concierge',
    actor_id uuid,
    actor_type text NOT NULL,
    actor_role text,
    on_behalf_of uuid,
    ip inet,
    user_agent text,
    action text NOT NULL,
    resource_kind text,
    resource_id text,
    outcome text NOT NULL DEFAULT 'success' CHECK (outcome IN ('success', 'denied', 'failed')),
    detail jsonb NOT NULL DEFAULT '{}',
    reason text,
    request_id text,
    trace_id text,
    prev_hash bytea,
    hash bytea NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_entry_action_at ON core.audit_entry (action, at);
CREATE INDEX IF NOT EXISTS ix_audit_entry_resource ON core.audit_entry (resource_kind, resource_id);

-- The audit log is append-only: block updates and deletes at the database.
CREATE OR REPLACE FUNCTION core.audit_entry_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'core.audit_entry is append-only';
END $$;
DROP TRIGGER IF EXISTS trg_audit_entry_immutable ON core.audit_entry;
CREATE TRIGGER trg_audit_entry_immutable BEFORE UPDATE OR DELETE ON core.audit_entry
    FOR EACH ROW EXECUTE FUNCTION core.audit_entry_immutable();
