-- Platform support tables and the documented additions to the appendix 17.1 DDL.
--
-- Every addition here is required by a rule elsewhere in ITS-SAD-CC-001 that the appendix DDL does not
-- carry a column for. Each one names the section that needs it. See docs/spec-deviations.md.

------------------------------------------------------------------------------------------------------
-- Reliability primitives (section 8.2, ADR-06, section 8.4 "Webhook handling")
------------------------------------------------------------------------------------------------------

-- Transactional outbox: events are written in the same transaction as the state change.
CREATE TABLE concierge.outbox_event (
    id uuid PRIMARY KEY,
    type text NOT NULL,
    subject text,
    dataschema text NOT NULL,
    data jsonb NOT NULL,
    traceparent text,
    correlation_id text,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    last_error text
);
CREATE INDEX ix_outbox_event_unpublished ON concierge.outbox_event (occurred_at) WHERE published_at IS NULL;
COMMENT ON TABLE concierge.outbox_event IS 'Transactional outbox (ADR-06). Relay publishes to RabbitMQ; retained 30 days.';

-- Idempotent consumers: (consumer, event_id) is inserted first inside the handler transaction.
CREATE TABLE concierge.inbox_event (
    consumer text NOT NULL,
    event_id uuid NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer, event_id)
);

-- Idempotent endpoints: first response stored 24 hours and replayed for the same key and payload hash.
CREATE TABLE concierge.idempotency_key (
    principal_id text NOT NULL,
    endpoint text NOT NULL,
    key text NOT NULL,
    request_hash bytea NOT NULL,
    status_code integer,
    response jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (principal_id, endpoint, key)
);

-- Durable webhook inbox: provider payloads are stored before the 200 is returned (section 7.1, 8.4).
CREATE TABLE concierge.inbound_event (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider text NOT NULL CHECK (provider IN ('whatsapp', 'sms', 'pwa')),
    provider_event_id text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('message', 'status')),
    payload_enc bytea NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'done', 'failed')),
    attempts integer NOT NULL DEFAULT 0,
    processed_at timestamptz,
    last_error text,
    UNIQUE (provider, provider_event_id, kind)
);
CREATE INDEX ix_inbound_event_pending ON concierge.inbound_event (received_at) WHERE status IN ('pending', 'failed');

-- Ledger that makes scheduled jobs idempotent, e.g. sla_watchdog by (ticket, threshold),
-- appointment_reminders by (appointment, kind), article_review_reminders by (article, date).
CREATE TABLE concierge.job_ledger (
    job text NOT NULL,
    key text NOT NULL,
    done_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job, key)
);

-- Feature flags (section 9.1) exposed through /config.
CREATE TABLE concierge.feature_flag (
    key text PRIMARY KEY,
    enabled boolean NOT NULL DEFAULT false,
    description text,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Long-running operations (section 7.1): exports, DSAR packages, bulk updates.
CREATE TABLE concierge.operation (
    id uuid PRIMARY KEY,
    kind text NOT NULL,
    requested_by uuid,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'awaiting_approval')),
    params jsonb NOT NULL DEFAULT '{}',
    result jsonb,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Human-readable references: CC-2027-004512 style.
CREATE SEQUENCE concierge.ticket_ref_seq;
CREATE SEQUENCE concierge.document_request_ref_seq;
CREATE SEQUENCE concierge.walkin_queue_seq;

------------------------------------------------------------------------------------------------------
-- Additions to appendix tables
------------------------------------------------------------------------------------------------------

-- Anonymous conversations have no identity row, so the conversation is found by the hashed address
-- (4.5 "No match means anonymous"). The WhatsApp 24-hour window is per conversation (FR-CC-CV-08).
-- Sandbox conversations are excluded from reports (FR-CC-AN-08).
ALTER TABLE concierge.conversation
    ADD COLUMN address_hash bytea,
    ADD COLUMN address_enc bytea,
    ADD COLUMN window_expires_at timestamptz,
    ADD COLUMN is_sandbox boolean NOT NULL DEFAULT false,
    ADD COLUMN campus_id uuid;
CREATE INDEX ix_conversation_channel_address ON concierge.conversation (channel, address_hash);
ALTER TABLE concierge.conversation ADD CONSTRAINT fk_conversation_ticket_id
    FOREIGN KEY (ticket_id) REFERENCES concierge.ticket(id);

-- Structured, non-personal parts of a message (quick replies, citations, template code) and SMS
-- fallback linkage (FR-CC-CV-02).
ALTER TABLE concierge.message
    ADD COLUMN meta jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN fallback_of uuid REFERENCES concierge.message(id),
    ADD COLUMN channel text;

-- The OTP challenge remembers which address asked, so the link can be made after verification
-- (4.5 step 5), and records lock-out (FR-CC-ID-02).
ALTER TABLE concierge.otp_challenge
    ADD COLUMN link_address_hash bytea,
    ADD COLUMN link_address_enc bytea,
    ADD COLUMN link_channel text CHECK (link_channel IN ('whatsapp', 'sms', 'pwa')),
    ADD COLUMN locked_at timestamptz,
    ADD COLUMN unlocked_by uuid;

-- Ticket SLA clock pause/resume (FR-CC-TK-04), hold review (4.6), merge target (FR-CC-TK-08),
-- 7-day autoresolve and 48-hour reminder (4.6), rating comment (FR-CC-TK-09).
ALTER TABLE concierge.ticket
    ADD COLUMN sla_paused_at timestamptz,
    ADD COLUMN pending_since timestamptz,
    ADD COLUMN hold_reason text,
    ADD COLUMN hold_review_on date,
    ADD COLUMN merged_into_id uuid REFERENCES concierge.ticket(id),
    ADD COLUMN rating_comment text,
    ADD COLUMN triage jsonb,
    ADD COLUMN summary text,
    ADD CONSTRAINT ck_ticket_satisfaction CHECK (satisfaction BETWEEN 1 AND 5),
    ADD CONSTRAINT ck_ticket_resolution_code CHECK (resolution_code IS NULL OR resolution_code IN
        ('answered', 'action_taken', 'referred', 'duplicate', 'no_response', 'not_in_scope', 'cancelled_by_student'));
CREATE INDEX ix_ticket_status_first_response_due ON concierge.ticket (status, first_response_due);

CREATE TABLE concierge.ticket_attachment (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id uuid NOT NULL REFERENCES concierge.ticket(id),
    ticket_message_id uuid REFERENCES concierge.ticket_message(id),
    file_id uuid NOT NULL REFERENCES core.file(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid
);
CREATE INDEX ix_ticket_attachment_ticket_id ON concierge.ticket_attachment (ticket_id);

ALTER TABLE concierge.agent_presence ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();

-- Article governance (FR-CC-KB-01, KB-06, C-02).
ALTER TABLE concierge.article
    ADD COLUMN kind text NOT NULL DEFAULT 'article' CHECK (kind IN ('article', 'faq', 'guide')),
    ADD COLUMN programme_ids uuid[],
    ADD COLUMN tags text[] NOT NULL DEFAULT '{}',
    ADD COLUMN variant_of uuid REFERENCES concierge.article(id),
    ADD COLUMN scheduled_publish_at timestamptz,
    ADD COLUMN draft_version_id uuid REFERENCES concierge.article_version(id),
    ADD COLUMN view_count integer NOT NULL DEFAULT 0,
    ADD COLUMN helpful_count integer NOT NULL DEFAULT 0,
    ADD COLUMN unhelpful_count integer NOT NULL DEFAULT 0;
ALTER TABLE concierge.article ADD CONSTRAINT fk_article_published_version_id
    FOREIGN KEY (published_version_id) REFERENCES concierge.article_version(id);
ALTER TABLE concierge.article_version ADD COLUMN review_comment text;

-- Retrieval indexes (section 6.5): HNSW (m=16, ef_construction=64) plus full text.
ALTER TABLE concierge.article_chunk ADD COLUMN article_id uuid REFERENCES concierge.article(id);
CREATE INDEX ix_article_chunk_embedding ON concierge.article_chunk
    USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX ix_article_chunk_tsv ON concierge.article_chunk USING gin (tsv);

CREATE OR REPLACE FUNCTION concierge.article_chunk_tsv() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    -- English gets stemming; isiZulu and the R2 languages use the language-neutral 'simple' parser.
    NEW.tsv := to_tsvector(CASE WHEN NEW.language = 'en' THEN 'english'::regconfig ELSE 'simple'::regconfig END,
                           NEW.text);
    RETURN NEW;
END $$;
CREATE TRIGGER trg_article_chunk_tsv BEFORE INSERT OR UPDATE OF text, language ON concierge.article_chunk
    FOR EACH ROW EXECUTE FUNCTION concierge.article_chunk_tsv();

ALTER TABLE concierge.unanswered_question ADD COLUMN conversation_id uuid,
    ADD COLUMN is_sandbox boolean NOT NULL DEFAULT false;

-- Appointments: walk-up / QR check-in code (FR-CC-AP-04); one booking per slot is enforced with an
-- advisory lock on (service_id, date) in the application (section 8.4); capacity can exceed 1 so no exclusion constraint.
ALTER TABLE concierge.appointment ADD COLUMN checkin_code text UNIQUE;
ALTER TABLE concierge.service ADD COLUMN description text,
    ADD COLUMN what_to_bring text,
    ADD COLUMN venue text;

-- Documents: fee handling (FR-CC-DR-05), resubmission link (4.6), auto-fulfil timing.
ALTER TABLE concierge.document_request
    ADD COLUMN fee numeric(14,2) NOT NULL DEFAULT 0,
    ADD COLUMN paid_at timestamptz,
    ADD COLUMN previous_request_id uuid REFERENCES concierge.document_request(id),
    ADD COLUMN decision_code text;
ALTER TABLE concierge.document_type ADD COLUMN requires_approval boolean NOT NULL DEFAULT true,
    ADD COLUMN description text;

-- Broadcasts: purpose drives consent rules (BR-CC-04), rejection comment (4.6), body parameters.
ALTER TABLE concierge.broadcast
    ADD COLUMN purpose text NOT NULL DEFAULT 'service' CHECK (purpose IN ('service', 'marketing', 'emergency')),
    ADD COLUMN template_params jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN topic text NOT NULL DEFAULT 'general',
    ADD COLUMN expires_at timestamptz,
    ADD COLUMN review_comment text,
    ADD COLUMN skipped_count integer,
    ADD COLUMN started_at timestamptz,
    ADD COLUMN finished_at timestamptz;
ALTER TABLE concierge.broadcast DROP CONSTRAINT IF EXISTS broadcast_status_check;
ALTER TABLE concierge.broadcast ADD CONSTRAINT broadcast_status_check
    CHECK (status IN ('draft', 'pending_approval', 'scheduled', 'sending', 'paused', 'sent', 'cancelled'));

CREATE TABLE concierge.notice_read (
    notice_id uuid NOT NULL REFERENCES concierge.notice(id),
    student_id uuid NOT NULL REFERENCES core.student(id),
    read_at timestamptz NOT NULL DEFAULT now(),
    dismissed boolean NOT NULL DEFAULT false,
    PRIMARY KEY (notice_id, student_id)
);

-- Survey dispatch is "one per case" (section 8.5).
CREATE TABLE concierge.survey_invite (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    survey_id uuid NOT NULL REFERENCES concierge.survey(id),
    student_id uuid NOT NULL REFERENCES core.student(id),
    case_kind text NOT NULL CHECK (case_kind IN ('ticket', 'appointment', 'conversation', 'adhoc')),
    case_id uuid NOT NULL,
    due_at timestamptz NOT NULL,
    sent_at timestamptz,
    answered_at timestamptz,
    UNIQUE (survey_id, case_kind, case_id)
);
CREATE INDEX ix_survey_invite_student_id ON concierge.survey_invite (student_id);

-- Low ratings create supervisor follow-up tasks (FR-CC-SV-03).
CREATE TABLE concierge.followup_task (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL,
    ticket_id uuid REFERENCES concierge.ticket(id),
    queue_id uuid REFERENCES concierge.queue(id),
    note text,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
    created_at timestamptz NOT NULL DEFAULT now(),
    done_at timestamptz,
    done_by uuid
);

------------------------------------------------------------------------------------------------------
-- Standard column behaviour (section 6.1): updated_at maintained by trigger.
------------------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION concierge.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

DO $$
DECLARE t record;
BEGIN
    FOR t IN
        SELECT c.table_name FROM information_schema.columns c
        JOIN information_schema.tables tb ON tb.table_schema = c.table_schema AND tb.table_name = c.table_name
        WHERE c.table_schema = 'concierge' AND c.column_name = 'updated_at' AND tb.table_type = 'BASE TABLE'
    LOOP
        EXECUTE format('CREATE TRIGGER trg_%I_touch BEFORE UPDATE ON concierge.%I
                        FOR EACH ROW EXECUTE FUNCTION concierge.touch_updated_at()', t.table_name, t.table_name);
    END LOOP;
END $$;

------------------------------------------------------------------------------------------------------
-- Row-level security on personal data tables (section 6.1, ADR-04): defence in depth behind the
-- application's authorisation checks. The API sets app.roles and app.student_id per transaction.
-- Staff and system contexts pass; a student context sees only its own rows; no context sees nothing.
------------------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION concierge.app_privileged() RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT coalesce(current_setting('app.privileged', true), '') = 'on'
$$;
CREATE OR REPLACE FUNCTION concierge.app_student_id() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.student_id', true), '')::uuid
$$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['channel_identity', 'otp_challenge', 'consent', 'notification_pref', 'conversation',
                             'ticket', 'appointment', 'document_request', 'status_cache', 'tool_call_log',
                             'broadcast_recipient', 'survey_response', 'survey_invite', 'notice_read']
    LOOP
        EXECUTE format('ALTER TABLE concierge.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE concierge.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY p_%I_access ON concierge.%I USING (concierge.app_privileged() OR student_id = concierge.app_student_id())
                        WITH CHECK (concierge.app_privileged() OR student_id = concierge.app_student_id())', t, t);
    END LOOP;
END $$;

ALTER TABLE concierge.message ENABLE ROW LEVEL SECURITY;
ALTER TABLE concierge.message FORCE ROW LEVEL SECURITY;
CREATE POLICY p_message_access ON concierge.message
    USING (concierge.app_privileged() OR EXISTS (
        SELECT 1 FROM concierge.conversation c WHERE c.id = conversation_id AND c.student_id = concierge.app_student_id()))
    WITH CHECK (concierge.app_privileged() OR EXISTS (
        SELECT 1 FROM concierge.conversation c WHERE c.id = conversation_id AND c.student_id = concierge.app_student_id()));

ALTER TABLE concierge.ticket_message ENABLE ROW LEVEL SECURITY;
ALTER TABLE concierge.ticket_message FORCE ROW LEVEL SECURITY;
CREATE POLICY p_ticket_message_access ON concierge.ticket_message
    USING (concierge.app_privileged() OR (visibility = 'public' AND EXISTS (
        SELECT 1 FROM concierge.ticket t WHERE t.id = ticket_id AND t.student_id = concierge.app_student_id())))
    WITH CHECK (concierge.app_privileged() OR (visibility = 'public' AND EXISTS (
        SELECT 1 FROM concierge.ticket t WHERE t.id = ticket_id AND t.student_id = concierge.app_student_id())));

-- Survey responses: students may insert their own (anonymous surveys carry no student id).
DROP POLICY p_survey_response_access ON concierge.survey_response;
CREATE POLICY p_survey_response_access ON concierge.survey_response
    USING (concierge.app_privileged() OR student_id = concierge.app_student_id())
    WITH CHECK (concierge.app_privileged() OR student_id IS NULL OR student_id = concierge.app_student_id());
