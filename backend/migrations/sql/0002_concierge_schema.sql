-- Campus Concierge schema, transcribed verbatim from ITS-SAD-CC-001 appendix 17.1 (PostgreSQL DDL).
-- Any deviation from the appendix is made in a later migration, never here, so this file stays diffable against the spec.

CREATE SCHEMA IF NOT EXISTS concierge;
-- A verified link between a channel address and a student.
CREATE TABLE concierge.channel_identity (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
student_id uuid NOT NULL,
channel text NOT NULL
CHECK (channel IN ('whatsapp', 'sms', 'pwa')),
address_hash bytea NOT NULL,
address_enc bytea NOT NULL,
status text NOT NULL DEFAULT 'pending'
CHECK (status IN ('pending', 'verified', 'needs_verification', 'blocked', 'unlinked')),
verified_at timestamptz,
verification_method text
CHECK (verification_method IN ('otp', 'agent_assisted')),
last_inbound_at timestamptz,
provider_ref text,
UNIQUE (channel, address_hash),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_channel_identity_student_id ON concierge.channel_identity (student_id);
-- A one-time code issued to prove possession of the registered mobile number.
CREATE TABLE concierge.otp_challenge (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
student_id uuid NOT NULL,
purpose text NOT NULL
CHECK (purpose IN ('link', 'pwa_login', 'reverify')),
code_hash bytea NOT NULL,
sent_to_hash bytea NOT NULL,
expires_at timestamptz NOT NULL,
attempts smallint NOT NULL DEFAULT 0,
max_attempts smallint NOT NULL DEFAULT 5,
consumed_at timestamptz,
source_ip inet,
request_channel text NOT NULL,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_otp_challenge_student_id ON concierge.otp_challenge (student_id);
CREATE INDEX ix_otp_challenge_student_id_created_at ON concierge.otp_challenge (student_id, created_at);
-- A number blocked from linking or messaging.
CREATE TABLE concierge.blocked_address (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
address_hash bytea NOT NULL UNIQUE,
reason text NOT NULL,
blocked_by uuid,
expires_at timestamptz,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_blocked_address_blocked_by ON concierge.blocked_address (blocked_by);
-- A versioned wording shown to students when consent is requested.
CREATE TABLE concierge.consent_text (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
purpose text NOT NULL
CHECK (purpose IN ('service', 'marketing', 'research')),
version integer NOT NULL,
language text NOT NULL,
body text NOT NULL,
effective_from date NOT NULL,
UNIQUE (purpose, version, language),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
-- A student's consent decision for one purpose and channel.
CREATE TABLE concierge.consent (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
student_id uuid NOT NULL,
purpose text NOT NULL
CHECK (purpose IN ('service', 'marketing', 'research')),
channel text NOT NULL
CHECK (channel IN ('whatsapp', 'sms', 'email', 'push')),
granted boolean NOT NULL,
consent_text_id uuid,
decided_at timestamptz NOT NULL,
source text NOT NULL
CHECK (source IN ('chat', 'app', 'keyword', 'agent')),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_consent_student_id ON concierge.consent (student_id);
CREATE INDEX ix_consent_consent_text_id ON concierge.consent (consent_text_id);
CREATE INDEX ix_consent_student_id_purpose_channel ON concierge.consent (student_id, purpose, channel);
-- Language, preferred channel and quiet hours chosen by the student.
CREATE TABLE concierge.notification_pref (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
student_id uuid NOT NULL UNIQUE,
language text NOT NULL DEFAULT 'en',
preferred_channel text NOT NULL DEFAULT 'whatsapp'
CHECK (preferred_channel IN ('whatsapp', 'sms', 'email', 'push')),
quiet_start time,
quiet_end time,
muted_topics text[],
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
-- A continuous thread between a student (or anonymous address) and the College across sessions.
CREATE TABLE concierge.conversation (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
student_id uuid,
identity_id uuid,
channel text NOT NULL
CHECK (channel IN ('whatsapp', 'sms', 'pwa', 'email')),
state text NOT NULL DEFAULT 'bot'
CHECK (state IN ('bot', 'waiting_agent', 'with_agent', 'closed')),
language text,
ticket_id uuid,
last_message_at timestamptz,
assigned_agent_id uuid,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_conversation_student_id ON concierge.conversation (student_id);
CREATE INDEX ix_conversation_identity_id ON concierge.conversation (identity_id);
CREATE INDEX ix_conversation_last_message_at ON concierge.conversation (last_message_at);
CREATE INDEX ix_conversation_assigned_agent_id ON concierge.conversation (assigned_agent_id);
-- A bounded interaction with a flow context stored for up to 30 minutes of inactivity.
CREATE TABLE concierge.session (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
conversation_id uuid NOT NULL,
started_at timestamptz NOT NULL,
ended_at timestamptz,
context jsonb NOT NULL DEFAULT '{}',
end_reason text
CHECK (end_reason IN ('timeout', 'handover', 'completed', 'error')),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_session_conversation_id ON concierge.session (conversation_id);
-- One inbound or outbound message.
CREATE TABLE concierge.message (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
conversation_id uuid NOT NULL,
session_id uuid,
direction text NOT NULL
CHECK (direction IN ('in', 'out')),
sender_type text NOT NULL
CHECK (sender_type IN ('student', 'bot', 'agent', 'system')),
sender_id uuid,
content_type text NOT NULL
CHECK (content_type IN ('text', 'image', 'document', 'audio', 'location', 'interactive', 'template')),
body_enc bytea,
provider_message_id text,
status text NOT NULL DEFAULT 'queued'
CHECK (status IN ('queued', 'sent', 'delivered', 'read', 'failed')),
failure_code text,
template_id uuid,
language text,
sent_at timestamptz NOT NULL,
UNIQUE (provider_message_id, sent_at),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_message_conversation_id ON concierge.message (conversation_id);
CREATE INDEX ix_message_session_id ON concierge.message (session_id);
CREATE INDEX ix_message_provider_message_id ON concierge.message (provider_message_id);
CREATE INDEX ix_message_conversation_id_sent_at ON concierge.message (conversation_id, sent_at);
-- A file attached to a message.
CREATE TABLE concierge.message_attachment (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
message_id uuid NOT NULL,
file_id uuid NOT NULL,
mime_type text NOT NULL,
size_bytes integer NOT NULL,
scan_status text NOT NULL DEFAULT 'pending'
CHECK (scan_status IN ('pending', 'clean', 'infected')),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_message_attachment_message_id ON concierge.message_attachment (message_id);
CREATE INDEX ix_message_attachment_file_id ON concierge.message_attachment (file_id);
-- The execution of one dialogue flow within a session.
CREATE TABLE concierge.flow_run (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
session_id uuid NOT NULL,
flow_code text NOT NULL,
status text NOT NULL
CHECK (status IN ('active', 'completed', 'cancelled', 'failed')),
current_step text,
slots jsonb NOT NULL DEFAULT '{}',
started_at timestamptz NOT NULL,
finished_at timestamptz,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_flow_run_session_id ON concierge.flow_run (session_id);
CREATE INDEX ix_flow_run_flow_code ON concierge.flow_run (flow_code);
-- The classification result for each student message, used for quality and training (redacted text only).
CREATE TABLE concierge.intent_log (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
message_id uuid NOT NULL UNIQUE,
intent text NOT NULL,
confidence numeric(4,3) NOT NULL,
redacted_text text NOT NULL,
model_version text NOT NULL,
route text NOT NULL
CHECK (route IN ('flow', 'rag', 'handover', 'clarify', 'refuse'))
);
-- Thumbs up or down on a bot answer, with an optional reason.
CREATE TABLE concierge.bot_feedback (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
message_id uuid NOT NULL,
helpful boolean NOT NULL,
reason text
CHECK (reason IN ('wrong', 'outdated', 'unclear', 'missing', 'other')),
comment text,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_bot_feedback_message_id ON concierge.bot_feedback (message_id);
-- Log of data tool calls made for a conversation (no values).
CREATE TABLE concierge.tool_call_log (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
conversation_id uuid NOT NULL,
student_id uuid NOT NULL,
tool text NOT NULL,
outcome text NOT NULL
CHECK (outcome IN ('ok', 'cache', 'unavailable', 'denied')),
latency_ms integer NOT NULL
);
CREATE INDEX ix_tool_call_log_conversation_id ON concierge.tool_call_log (conversation_id);
CREATE INDEX ix_tool_call_log_student_id ON concierge.tool_call_log (student_id);
-- Short-lived cached results from source systems to ride out outages.
CREATE TABLE concierge.status_cache (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
student_id uuid NOT NULL,
kind text NOT NULL
CHECK (kind IN ('timetable', 'results', 'fees', 'funding', 'stipend', 'registration')),
payload_enc bytea NOT NULL,
as_at timestamptz NOT NULL,
expires_at timestamptz NOT NULL,
UNIQUE (student_id, kind),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_status_cache_student_id ON concierge.status_cache (student_id);
-- A knowledge article (the stable identity across versions).
CREATE TABLE concierge.article (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
slug text NOT NULL UNIQUE,
category text NOT NULL,
audience text NOT NULL DEFAULT 'student'
CHECK (audience IN ('student', 'staff', 'both')),
owner_id uuid NOT NULL,
department text NOT NULL,
campus_ids uuid[],
status text NOT NULL DEFAULT 'draft'
CHECK (status IN ('draft', 'in_review', 'approved', 'published', 'expired', 'retired')),
published_version_id uuid,
review_by date NOT NULL,
expires_on date,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_article_category ON concierge.article (category);
CREATE INDEX ix_article_owner_id ON concierge.article (owner_id);
-- An immutable version of an article.
CREATE TABLE concierge.article_version (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
article_id uuid NOT NULL,
version integer NOT NULL,
title text NOT NULL,
body_md text NOT NULL,
change_note text,
author_id uuid NOT NULL,
approved_by uuid,
approved_at timestamptz,
published_at timestamptz,
UNIQUE (article_id, version),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_article_version_article_id ON concierge.article_version (article_id);
CREATE INDEX ix_article_version_author_id ON concierge.article_version (author_id);
CREATE INDEX ix_article_version_approved_by ON concierge.article_version (approved_by);
-- A translation of an article version.
CREATE TABLE concierge.article_translation (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
article_version_id uuid NOT NULL,
language text NOT NULL
CHECK (language IN ('en', 'zu', 'af', 'xh', 'st')),
title text NOT NULL,
body_md text NOT NULL,
method text NOT NULL
CHECK (method IN ('human', 'machine_draft')),
reviewed_by uuid,
reviewed_at timestamptz,
UNIQUE (article_version_id, language),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_article_translation_article_version_id ON concierge.article_translation (article_version_id);
CREATE INDEX ix_article_translation_reviewed_by ON concierge.article_translation (reviewed_by);
-- A passage of a published article with its search vector and embedding.
CREATE TABLE concierge.article_chunk (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
article_version_id uuid NOT NULL,
language text NOT NULL,
position integer NOT NULL,
text text NOT NULL,
tsv tsvector,
embedding vector(1024)
);
CREATE INDEX ix_article_chunk_article_version_id ON concierge.article_chunk (article_version_id);
CREATE INDEX ix_article_chunk_language ON concierge.article_chunk (language);
-- College vocabulary and synonyms used to improve retrieval and translation.
CREATE TABLE concierge.glossary_term (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
term text NOT NULL,
language text NOT NULL,
synonyms text[],
preferred_translation jsonb,
UNIQUE (term, language),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
-- A question the bot could not answer, kept redacted for content gap analysis.
CREATE TABLE concierge.unanswered_question (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
redacted_text text NOT NULL,
language text,
best_score numeric(4,3),
cluster_id uuid,
asked_at timestamptz NOT NULL
);
CREATE INDEX ix_unanswered_question_cluster_id ON concierge.unanswered_question (cluster_id);
-- A work queue for tickets.
CREATE TABLE concierge.queue (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
name text NOT NULL UNIQUE,
campus_id uuid,
languages text[],
calendar_id uuid,
sla_policy_id uuid,
active boolean NOT NULL DEFAULT true,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_queue_campus_id ON concierge.queue (campus_id);
CREATE INDEX ix_queue_calendar_id ON concierge.queue (calendar_id);
CREATE INDEX ix_queue_sla_policy_id ON concierge.queue (sla_policy_id);
-- An agent's membership and skills in a queue.
CREATE TABLE concierge.queue_member (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
queue_id uuid NOT NULL,
staff_id uuid NOT NULL,
skills text[],
max_load smallint NOT NULL DEFAULT 8,
role text NOT NULL DEFAULT 'agent'
CHECK (role IN ('agent', 'supervisor')),
UNIQUE (queue_id, staff_id),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_queue_member_queue_id ON concierge.queue_member (queue_id);
CREATE INDEX ix_queue_member_staff_id ON concierge.queue_member (staff_id);
-- A rule that selects a queue for a new ticket.
CREATE TABLE concierge.routing_rule (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
priority_order integer NOT NULL,
conditions jsonb NOT NULL,
queue_id uuid NOT NULL,
active boolean NOT NULL DEFAULT true,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_routing_rule_queue_id ON concierge.routing_rule (queue_id);
-- Response and resolution targets by priority.
CREATE TABLE concierge.sla_policy (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
name text NOT NULL UNIQUE,
targets jsonb NOT NULL,
escalation jsonb NOT NULL,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
-- Opening hours for SLA and reminders.
CREATE TABLE concierge.business_calendar (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
name text NOT NULL UNIQUE,
timezone text NOT NULL DEFAULT 'Africa/Johannesburg',
weekly_hours jsonb NOT NULL,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
-- A holiday or closure.
CREATE TABLE concierge.calendar_exception (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
calendar_id uuid NOT NULL,
on_date date NOT NULL,
closed boolean NOT NULL,
hours jsonb,
reason text,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_calendar_exception_calendar_id ON concierge.calendar_exception (calendar_id);
-- A case that needs a person.
CREATE TABLE concierge.ticket (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
ref text NOT NULL UNIQUE,
student_id uuid,
source text NOT NULL
CHECK (source IN ('handover', 'app', 'email', 'agent')),
conversation_id uuid,
category text NOT NULL,
subcategory text,
priority text NOT NULL DEFAULT 'normal'
CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
status text NOT NULL DEFAULT 'new'
CHECK (status IN ('new', 'open', 'pending_student', 'pending_internal', 'on_hold', 'resolved', 'closed')),
queue_id uuid NOT NULL,
assignee_id uuid,
subject text NOT NULL,
first_response_due timestamptz,
resolution_due timestamptz,
first_responded_at timestamptz,
resolved_at timestamptz,
resolution_code text,
satisfaction smallint,
reopened_count smallint NOT NULL DEFAULT 0,
language text,
welfare_flag boolean NOT NULL DEFAULT false,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_ticket_student_id ON concierge.ticket (student_id);
CREATE INDEX ix_ticket_conversation_id ON concierge.ticket (conversation_id);
CREATE INDEX ix_ticket_category ON concierge.ticket (category);
CREATE INDEX ix_ticket_queue_id ON concierge.ticket (queue_id);
CREATE INDEX ix_ticket_assignee_id ON concierge.ticket (assignee_id);
CREATE INDEX ix_ticket_queue_id_status_resolution_due ON concierge.ticket (queue_id, status, resolution_due);
-- A public reply or internal note on a ticket.
CREATE TABLE concierge.ticket_message (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
ticket_id uuid NOT NULL,
author_type text NOT NULL
CHECK (author_type IN ('student', 'agent', 'system')),
author_id uuid,
visibility text NOT NULL
CHECK (visibility IN ('public', 'internal')),
body_enc bytea NOT NULL,
channel text,
message_id uuid,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_ticket_message_ticket_id ON concierge.ticket_message (ticket_id);
CREATE INDEX ix_ticket_message_message_id ON concierge.ticket_message (message_id);
-- Immutable history of changes on a ticket.
CREATE TABLE concierge.ticket_event (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
ticket_id uuid NOT NULL,
event text NOT NULL,
actor_id uuid,
before jsonb,
after jsonb,
at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_ticket_event_ticket_id ON concierge.ticket_event (ticket_id);
-- Relationship between tickets (duplicate, parent, related).
CREATE TABLE concierge.ticket_link (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
ticket_id uuid NOT NULL,
other_ticket_id uuid NOT NULL,
kind text NOT NULL
CHECK (kind IN ('duplicate', 'parent', 'related')),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_ticket_link_ticket_id ON concierge.ticket_link (ticket_id);
CREATE INDEX ix_ticket_link_other_ticket_id ON concierge.ticket_link (other_ticket_id);
-- A staff member following a ticket.
CREATE TABLE concierge.ticket_watcher (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
ticket_id uuid NOT NULL,
staff_id uuid NOT NULL,
UNIQUE (ticket_id, staff_id),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_ticket_watcher_ticket_id ON concierge.ticket_watcher (ticket_id);
CREATE INDEX ix_ticket_watcher_staff_id ON concierge.ticket_watcher (staff_id);
-- A reusable reply with variables.
CREATE TABLE concierge.canned_response (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
title text NOT NULL,
body_md text NOT NULL,
language text NOT NULL,
category text,
owner_id uuid,
shared boolean NOT NULL DEFAULT true,
usage_count integer NOT NULL DEFAULT 0,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_canned_response_owner_id ON concierge.canned_response (owner_id);
-- Current availability of an agent.
CREATE TABLE concierge.agent_presence (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
staff_id uuid NOT NULL UNIQUE,
status text NOT NULL
CHECK (status IN ('online', 'busy', 'away', 'offline')),
since timestamptz NOT NULL,
open_load smallint NOT NULL DEFAULT 0
);
-- A bookable service.
CREATE TABLE concierge.service (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
name text NOT NULL,
campus_id uuid NOT NULL,
duration_min smallint NOT NULL,
buffer_min smallint NOT NULL DEFAULT 0,
capacity smallint NOT NULL DEFAULT 1,
min_notice_hours smallint NOT NULL DEFAULT 12,
max_days_ahead smallint NOT NULL DEFAULT 30,
cancel_cutoff_hours smallint NOT NULL DEFAULT 4,
owner_id uuid,
active boolean NOT NULL DEFAULT true,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_service_campus_id ON concierge.service (campus_id);
CREATE INDEX ix_service_owner_id ON concierge.service (owner_id);
-- Weekly availability of staff for a service.
CREATE TABLE concierge.service_roster (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
service_id uuid NOT NULL,
staff_id uuid NOT NULL,
weekday smallint NOT NULL,
start_time time NOT NULL,
end_time time NOT NULL,
venue text NOT NULL,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_service_roster_service_id ON concierge.service_roster (service_id);
CREATE INDEX ix_service_roster_staff_id ON concierge.service_roster (staff_id);
-- A period when a service or staff member is unavailable.
CREATE TABLE concierge.slot_block (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
service_id uuid,
staff_id uuid,
starts_at timestamptz NOT NULL,
ends_at timestamptz NOT NULL,
reason text,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_slot_block_service_id ON concierge.slot_block (service_id);
CREATE INDEX ix_slot_block_staff_id ON concierge.slot_block (staff_id);
-- A booking.
CREATE TABLE concierge.appointment (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
service_id uuid NOT NULL,
student_id uuid NOT NULL,
staff_id uuid,
starts_at timestamptz NOT NULL,
ends_at timestamptz NOT NULL,
venue text,
status text NOT NULL DEFAULT 'booked'
CHECK (status IN ('booked', 'cancelled', 'checked_in', 'in_progress', 'completed', 'no_show')),
booked_via text NOT NULL
CHECK (booked_via IN ('chat', 'app', 'agent')),
reason text,
cancel_reason text,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_appointment_service_id ON concierge.appointment (service_id);
CREATE INDEX ix_appointment_student_id ON concierge.appointment (student_id);
CREATE INDEX ix_appointment_staff_id ON concierge.appointment (staff_id);
CREATE INDEX ix_appointment_starts_at ON concierge.appointment (starts_at);
CREATE INDEX ix_appointment_staff_id_starts_at ON concierge.appointment (staff_id, starts_at);
-- Arrival and queue position for an appointment or walk-in.
CREATE TABLE concierge.checkin (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
appointment_id uuid,
student_id uuid NOT NULL,
service_id uuid NOT NULL,
arrived_at timestamptz NOT NULL,
queue_no integer,
called_at timestamptz,
served_at timestamptz,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_checkin_appointment_id ON concierge.checkin (appointment_id);
CREATE INDEX ix_checkin_student_id ON concierge.checkin (student_id);
CREATE INDEX ix_checkin_service_id ON concierge.checkin (service_id);
-- A document the College issues on request.
CREATE TABLE concierge.document_type (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
code text NOT NULL UNIQUE,
name text NOT NULL,
owner_id uuid NOT NULL,
eligibility jsonb NOT NULL,
evidence_required text[],
fee numeric(14,2) NOT NULL DEFAULT 0,
sla_hours integer NOT NULL DEFAULT 48,
auto_fulfil boolean NOT NULL DEFAULT false,
template_id uuid NOT NULL,
active boolean NOT NULL DEFAULT true,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_document_type_owner_id ON concierge.document_type (owner_id);
-- A student's request for a document.
CREATE TABLE concierge.document_request (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
ref text NOT NULL UNIQUE,
student_id uuid NOT NULL,
document_type_id uuid NOT NULL,
status text NOT NULL DEFAULT 'submitted'
CHECK (status IN ('submitted', 'in_review', 'awaiting_payment', 'fulfilling', 'issued', 'rejected', 'revoked', 'closed')),
purpose text,
delivery_channel text NOT NULL,
evidence_file_ids uuid[],
payment_ref text,
decided_by uuid,
decision_reason text,
due_at timestamptz,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_document_request_student_id ON concierge.document_request (student_id);
CREATE INDEX ix_document_request_document_type_id ON concierge.document_request (document_type_id);
CREATE INDEX ix_document_request_decided_by ON concierge.document_request (decided_by);
-- A generated document with its verification code.
CREATE TABLE concierge.issued_document (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
request_id uuid NOT NULL UNIQUE,
file_id uuid NOT NULL,
sha256 bytea NOT NULL,
verification_code text NOT NULL UNIQUE,
issued_at timestamptz NOT NULL,
revoked_at timestamptz,
revoked_reason text,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_issued_document_file_id ON concierge.issued_document (file_id);
-- A notice shown in the student feed.
CREATE TABLE concierge.notice (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
title text NOT NULL,
body_md text NOT NULL,
topic text NOT NULL,
audience jsonb NOT NULL,
publish_at timestamptz NOT NULL,
expires_at timestamptz,
emergency boolean NOT NULL DEFAULT false,
created_by_role text,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
-- A saved definition of an audience.
CREATE TABLE concierge.segment (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
name text NOT NULL UNIQUE,
definition jsonb NOT NULL,
owner_id uuid NOT NULL,
last_count integer,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_segment_owner_id ON concierge.segment (owner_id);
-- A message sent to a segment.
CREATE TABLE concierge.broadcast (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
title text NOT NULL,
segment_id uuid NOT NULL,
channel_plan text[] NOT NULL,
template_id uuid NOT NULL,
status text NOT NULL DEFAULT 'draft'
CHECK (status IN ('draft', 'pending_approval', 'scheduled', 'sending', 'sent', 'cancelled')),
scheduled_at timestamptz,
emergency boolean NOT NULL DEFAULT false,
approved_by uuid,
approved_by_2 uuid,
sent_count integer,
failed_count integer,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_broadcast_segment_id ON concierge.broadcast (segment_id);
CREATE INDEX ix_broadcast_approved_by ON concierge.broadcast (approved_by);
CREATE INDEX ix_broadcast_approved_by_2 ON concierge.broadcast (approved_by_2);
-- Delivery record per recipient (frozen at send).
CREATE TABLE concierge.broadcast_recipient (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
broadcast_id uuid NOT NULL,
student_id uuid NOT NULL,
channel text NOT NULL,
status text NOT NULL
CHECK (status IN ('queued', 'sent', 'delivered', 'read', 'failed', 'skipped_no_consent', 'skipped_quiet')),
provider_message_id text,
sent_at timestamptz,
UNIQUE (broadcast_id, student_id),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_broadcast_recipient_broadcast_id ON concierge.broadcast_recipient (broadcast_id);
CREATE INDEX ix_broadcast_recipient_student_id ON concierge.broadcast_recipient (student_id);
-- A survey definition.
CREATE TABLE concierge.survey (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
title text NOT NULL,
kind text NOT NULL
CHECK (kind IN ('csat', 'adhoc')),
segment_id uuid,
identified boolean NOT NULL DEFAULT false,
opens_at timestamptz,
closes_at timestamptz,
status text NOT NULL DEFAULT 'draft'
CHECK (status IN ('draft', 'open', 'closed')),
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_survey_segment_id ON concierge.survey (segment_id);
-- A question in a survey.
CREATE TABLE concierge.survey_question (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
survey_id uuid NOT NULL,
position smallint NOT NULL,
kind text NOT NULL
CHECK (kind IN ('single', 'multi', 'scale', 'text')),
prompt text NOT NULL,
options jsonb,
required boolean NOT NULL DEFAULT false,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_survey_question_survey_id ON concierge.survey_question (survey_id);
-- A response; the student id is stored only for identified surveys.
CREATE TABLE concierge.survey_response (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
survey_id uuid NOT NULL,
student_id uuid,
ticket_id uuid,
answers jsonb NOT NULL,
submitted_at timestamptz NOT NULL,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_survey_response_survey_id ON concierge.survey_response (survey_id);
CREATE INDEX ix_survey_response_student_id ON concierge.survey_response (student_id);
CREATE INDEX ix_survey_response_ticket_id ON concierge.survey_response (ticket_id);
-- A scored review of a bot answer or agent reply.
CREATE TABLE concierge.quality_review (
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
target_type text NOT NULL
CHECK (target_type IN ('message', 'ticket')),
target_id uuid NOT NULL,
reviewer_id uuid NOT NULL,
scores jsonb NOT NULL,
overall smallint NOT NULL,
comment text,
created_at timestamptz NOT NULL DEFAULT now(),
created_by uuid,
updated_at timestamptz NOT NULL DEFAULT now(),
updated_by uuid,
row_version integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_quality_review_reviewer_id ON concierge.quality_review (reviewer_id);
-- Foreign keys are added after all tables exist, so table order does not matter.
ALTER TABLE concierge.channel_identity ADD CONSTRAINT fk_channel_identity_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.otp_challenge ADD CONSTRAINT fk_otp_challenge_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.blocked_address ADD CONSTRAINT fk_blocked_address_blocked_by FOREIGN KEY (blocked_by) REFERENCES core.staff(id);
ALTER TABLE concierge.consent ADD CONSTRAINT fk_consent_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.consent ADD CONSTRAINT fk_consent_consent_text_id FOREIGN KEY (consent_text_id) REFERENCES concierge.consent_text(id);
ALTER TABLE concierge.notification_pref ADD CONSTRAINT fk_notification_pref_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.conversation ADD CONSTRAINT fk_conversation_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.conversation ADD CONSTRAINT fk_conversation_identity_id FOREIGN KEY (identity_id) REFERENCES concierge.channel_identity(id);
ALTER TABLE concierge.conversation ADD CONSTRAINT fk_conversation_assigned_agent_id FOREIGN KEY (assigned_agent_id) REFERENCES core.staff(id);
ALTER TABLE concierge.session ADD CONSTRAINT fk_session_conversation_id FOREIGN KEY (conversation_id) REFERENCES concierge.conversation(id);
ALTER TABLE concierge.message ADD CONSTRAINT fk_message_conversation_id FOREIGN KEY (conversation_id) REFERENCES concierge.conversation(id);
ALTER TABLE concierge.message ADD CONSTRAINT fk_message_session_id FOREIGN KEY (session_id) REFERENCES concierge.session(id);
ALTER TABLE concierge.message_attachment ADD CONSTRAINT fk_message_attachment_message_id FOREIGN KEY (message_id) REFERENCES concierge.message(id);
ALTER TABLE concierge.message_attachment ADD CONSTRAINT fk_message_attachment_file_id FOREIGN KEY (file_id) REFERENCES core.file(id);
ALTER TABLE concierge.flow_run ADD CONSTRAINT fk_flow_run_session_id FOREIGN KEY (session_id) REFERENCES concierge.session(id);
ALTER TABLE concierge.intent_log ADD CONSTRAINT fk_intent_log_message_id FOREIGN KEY (message_id) REFERENCES concierge.message(id);
ALTER TABLE concierge.bot_feedback ADD CONSTRAINT fk_bot_feedback_message_id FOREIGN KEY (message_id) REFERENCES concierge.message(id);
ALTER TABLE concierge.tool_call_log ADD CONSTRAINT fk_tool_call_log_conversation_id FOREIGN KEY (conversation_id) REFERENCES concierge.conversation(id);
ALTER TABLE concierge.tool_call_log ADD CONSTRAINT fk_tool_call_log_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.status_cache ADD CONSTRAINT fk_status_cache_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.article ADD CONSTRAINT fk_article_owner_id FOREIGN KEY (owner_id) REFERENCES core.staff(id);
ALTER TABLE concierge.article_version ADD CONSTRAINT fk_article_version_article_id FOREIGN KEY (article_id) REFERENCES concierge.article(id);
ALTER TABLE concierge.article_version ADD CONSTRAINT fk_article_version_author_id FOREIGN KEY (author_id) REFERENCES core.staff(id);
ALTER TABLE concierge.article_version ADD CONSTRAINT fk_article_version_approved_by FOREIGN KEY (approved_by) REFERENCES core.staff(id);
ALTER TABLE concierge.article_translation ADD CONSTRAINT fk_article_translation_article_version_id FOREIGN KEY (article_version_id) REFERENCES concierge.article_version(id);
ALTER TABLE concierge.article_translation ADD CONSTRAINT fk_article_translation_reviewed_by FOREIGN KEY (reviewed_by) REFERENCES core.staff(id);
ALTER TABLE concierge.article_chunk ADD CONSTRAINT fk_article_chunk_article_version_id FOREIGN KEY (article_version_id) REFERENCES concierge.article_version(id);
ALTER TABLE concierge.queue ADD CONSTRAINT fk_queue_campus_id FOREIGN KEY (campus_id) REFERENCES core.campus(id);
ALTER TABLE concierge.queue ADD CONSTRAINT fk_queue_calendar_id FOREIGN KEY (calendar_id) REFERENCES concierge.business_calendar(id);
ALTER TABLE concierge.queue ADD CONSTRAINT fk_queue_sla_policy_id FOREIGN KEY (sla_policy_id) REFERENCES concierge.sla_policy(id);
ALTER TABLE concierge.queue_member ADD CONSTRAINT fk_queue_member_queue_id FOREIGN KEY (queue_id) REFERENCES concierge.queue(id);
ALTER TABLE concierge.queue_member ADD CONSTRAINT fk_queue_member_staff_id FOREIGN KEY (staff_id) REFERENCES core.staff(id);
ALTER TABLE concierge.routing_rule ADD CONSTRAINT fk_routing_rule_queue_id FOREIGN KEY (queue_id) REFERENCES concierge.queue(id);
ALTER TABLE concierge.calendar_exception ADD CONSTRAINT fk_calendar_exception_calendar_id FOREIGN KEY (calendar_id) REFERENCES concierge.business_calendar(id);
ALTER TABLE concierge.ticket ADD CONSTRAINT fk_ticket_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.ticket ADD CONSTRAINT fk_ticket_conversation_id FOREIGN KEY (conversation_id) REFERENCES concierge.conversation(id);
ALTER TABLE concierge.ticket ADD CONSTRAINT fk_ticket_queue_id FOREIGN KEY (queue_id) REFERENCES concierge.queue(id);
ALTER TABLE concierge.ticket ADD CONSTRAINT fk_ticket_assignee_id FOREIGN KEY (assignee_id) REFERENCES core.staff(id);
ALTER TABLE concierge.ticket_message ADD CONSTRAINT fk_ticket_message_ticket_id FOREIGN KEY (ticket_id) REFERENCES concierge.ticket(id);
ALTER TABLE concierge.ticket_message ADD CONSTRAINT fk_ticket_message_message_id FOREIGN KEY (message_id) REFERENCES concierge.message(id);
ALTER TABLE concierge.ticket_event ADD CONSTRAINT fk_ticket_event_ticket_id FOREIGN KEY (ticket_id) REFERENCES concierge.ticket(id);
ALTER TABLE concierge.ticket_link ADD CONSTRAINT fk_ticket_link_ticket_id FOREIGN KEY (ticket_id) REFERENCES concierge.ticket(id);
ALTER TABLE concierge.ticket_link ADD CONSTRAINT fk_ticket_link_other_ticket_id FOREIGN KEY (other_ticket_id) REFERENCES concierge.ticket(id);
ALTER TABLE concierge.ticket_watcher ADD CONSTRAINT fk_ticket_watcher_ticket_id FOREIGN KEY (ticket_id) REFERENCES concierge.ticket(id);
ALTER TABLE concierge.ticket_watcher ADD CONSTRAINT fk_ticket_watcher_staff_id FOREIGN KEY (staff_id) REFERENCES core.staff(id);
ALTER TABLE concierge.canned_response ADD CONSTRAINT fk_canned_response_owner_id FOREIGN KEY (owner_id) REFERENCES core.staff(id);
ALTER TABLE concierge.agent_presence ADD CONSTRAINT fk_agent_presence_staff_id FOREIGN KEY (staff_id) REFERENCES core.staff(id);
ALTER TABLE concierge.service ADD CONSTRAINT fk_service_campus_id FOREIGN KEY (campus_id) REFERENCES core.campus(id);
ALTER TABLE concierge.service ADD CONSTRAINT fk_service_owner_id FOREIGN KEY (owner_id) REFERENCES core.staff(id);
ALTER TABLE concierge.service_roster ADD CONSTRAINT fk_service_roster_service_id FOREIGN KEY (service_id) REFERENCES concierge.service(id);
ALTER TABLE concierge.service_roster ADD CONSTRAINT fk_service_roster_staff_id FOREIGN KEY (staff_id) REFERENCES core.staff(id);
ALTER TABLE concierge.slot_block ADD CONSTRAINT fk_slot_block_service_id FOREIGN KEY (service_id) REFERENCES concierge.service(id);
ALTER TABLE concierge.slot_block ADD CONSTRAINT fk_slot_block_staff_id FOREIGN KEY (staff_id) REFERENCES core.staff(id);
ALTER TABLE concierge.appointment ADD CONSTRAINT fk_appointment_service_id FOREIGN KEY (service_id) REFERENCES concierge.service(id);
ALTER TABLE concierge.appointment ADD CONSTRAINT fk_appointment_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.appointment ADD CONSTRAINT fk_appointment_staff_id FOREIGN KEY (staff_id) REFERENCES core.staff(id);
ALTER TABLE concierge.checkin ADD CONSTRAINT fk_checkin_appointment_id FOREIGN KEY (appointment_id) REFERENCES concierge.appointment(id);
ALTER TABLE concierge.checkin ADD CONSTRAINT fk_checkin_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.checkin ADD CONSTRAINT fk_checkin_service_id FOREIGN KEY (service_id) REFERENCES concierge.service(id);
ALTER TABLE concierge.document_type ADD CONSTRAINT fk_document_type_owner_id FOREIGN KEY (owner_id) REFERENCES core.staff(id);
ALTER TABLE concierge.document_request ADD CONSTRAINT fk_document_request_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.document_request ADD CONSTRAINT fk_document_request_document_type_id FOREIGN KEY (document_type_id) REFERENCES concierge.document_type(id);
ALTER TABLE concierge.document_request ADD CONSTRAINT fk_document_request_decided_by FOREIGN KEY (decided_by) REFERENCES core.staff(id);
ALTER TABLE concierge.issued_document ADD CONSTRAINT fk_issued_document_request_id FOREIGN KEY (request_id) REFERENCES concierge.document_request(id);
ALTER TABLE concierge.issued_document ADD CONSTRAINT fk_issued_document_file_id FOREIGN KEY (file_id) REFERENCES core.file(id);
ALTER TABLE concierge.segment ADD CONSTRAINT fk_segment_owner_id FOREIGN KEY (owner_id) REFERENCES core.staff(id);
ALTER TABLE concierge.broadcast ADD CONSTRAINT fk_broadcast_segment_id FOREIGN KEY (segment_id) REFERENCES concierge.segment(id);
ALTER TABLE concierge.broadcast ADD CONSTRAINT fk_broadcast_approved_by FOREIGN KEY (approved_by) REFERENCES core.staff(id);
ALTER TABLE concierge.broadcast ADD CONSTRAINT fk_broadcast_approved_by_2 FOREIGN KEY (approved_by_2) REFERENCES core.staff(id);
ALTER TABLE concierge.broadcast_recipient ADD CONSTRAINT fk_broadcast_recipient_broadcast_id FOREIGN KEY (broadcast_id) REFERENCES concierge.broadcast(id);
ALTER TABLE concierge.broadcast_recipient ADD CONSTRAINT fk_broadcast_recipient_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.survey ADD CONSTRAINT fk_survey_segment_id FOREIGN KEY (segment_id) REFERENCES concierge.segment(id);
ALTER TABLE concierge.survey_question ADD CONSTRAINT fk_survey_question_survey_id FOREIGN KEY (survey_id) REFERENCES concierge.survey(id);
ALTER TABLE concierge.survey_response ADD CONSTRAINT fk_survey_response_survey_id FOREIGN KEY (survey_id) REFERENCES concierge.survey(id);
ALTER TABLE concierge.survey_response ADD CONSTRAINT fk_survey_response_student_id FOREIGN KEY (student_id) REFERENCES core.student(id);
ALTER TABLE concierge.survey_response ADD CONSTRAINT fk_survey_response_ticket_id FOREIGN KEY (ticket_id) REFERENCES concierge.ticket(id);
ALTER TABLE concierge.quality_review ADD CONSTRAINT fk_quality_review_reviewer_id FOREIGN KEY (reviewer_id) REFERENCES core.staff(id);
