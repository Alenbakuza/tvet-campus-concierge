# Integration points

Every external system sits behind a port (a Python `Protocol`) in `backend/src/concierge/integrations/`. Each port
has an in-repo fake, so the system runs locally and in tests **without credentials and without calling a real
service**. `container.py` picks the implementation from settings (`CONCIERGE_*` environment variables).

| External system | Port | Local fake | Deployed implementation | Setting that switches it | Status |
|---|---|---|---|---|---|
| WhatsApp Business Platform, SMS aggregator | `messaging.MessagingProvider` (`send`, `fetch_media`) | `FakeMessagingProvider` (in-memory inbox, read by the phone simulator) | `HubMessagingProvider`: calls the integration hub, which holds provider credentials | `CONCIERGE_MESSAGING_PROVIDER=hub`, `CONCIERGE_INTEGRATION_HUB_URL` | Client written; needs the hub's messaging contract confirmed |
| Inbound WhatsApp and SMS | `POST /webhooks/whatsapp`, `POST /webhooks/sms` (signature checked first) | Phone simulator posts signed payloads | Provider webhooks pointed at the API | `CONCIERGE_WHATSAPP_APP_SECRET`, `CONCIERGE_WHATSAPP_VERIFY_TOKEN`, `CONCIERGE_SMS_WEBHOOK_SECRET` (local values are refused outside local and test) | Done |
| Student information system (timetable, results, registration) | `source_systems.StudentInfoSystem` | `FakeSIS` (deterministic per student) | Integration hub adapter | Not switchable yet: `container.py` always uses the fake | **Adapter to write** once the hub API is known |
| Finance (fee account, payments) | `source_systems.FinanceSystem` | `FakeFinance` | Integration hub adapter | As above | **Adapter to write** |
| NSFAS and bursary funders | `source_systems.FunderStatus` | `FakeFunder` | Integration hub adapter | As above | **Adapter to write** |
| Student record (identity check, profile, mobile number) | `student_record.StudentRecordPort` | `FakeStudentRecord` (reads seeded students) | SIS through the hub | As above | **Adapter to write** |
| Finance payment notifications (document fees) | Event `finance.payment.received` consumed in `workers/tasks.py` | `POST /dev/finance/payment` | Event from the finance integration | n/a | Consumer done; producer is the finance team's |
| AI gateway (classify, embed, rerank, answer, summarise, translate) | `ai_gateway.AIGateway` | `FakeAIGateway` (keyword classifier, hashed embeddings, extractive answers) | `HttpAIGateway` | `CONCIERGE_AI_GATEWAY_PROVIDER=gateway`, `CONCIERGE_AI_GATEWAY_URL` | Client written; needs the gateway contract confirmed |
| Staff identity (Keycloak, MFA) | OIDC verifier in `shared/auth.py` | Local token service and `/dev/login` (forced off outside local and test) | Keycloak | `CONCIERGE_OIDC_ISSUER`, `CONCIERGE_OIDC_AUDIENCE`, `CONCIERGE_OIDC_JWKS_URL` | Done |
| Authorisation (Cerbos) | `shared/authz.py` | `LocalAuthorizer` (the same rules in Python) | `CerbosAuthorizer` | `CONCIERGE_AUTHZ_MODE=cerbos`, `CONCIERGE_CERBOS_URL` | Policies must be exported to Cerbos YAML |
| Malware scanning (ClamAV) | `documents.MalwareScanner` | `FakeScanner` (refuses the EICAR test string) | `ClamdScanner` | `CONCIERGE_MALWARE_SCANNER=clamav`, `CONCIERGE_CLAMAV_HOST`, `CONCIERGE_CLAMAV_PORT` | Done |
| Object storage | `documents.ObjectStore` | `LocalObjectStore` (folder `var/objects`) | S3-compatible store | `CONCIERGE_OBJECT_STORE_PATH` | **S3 adapter to write** |
| Cache, rate limits, locks | `shared/kv.py` | `MemoryKV` (single process only) | `RedisKV` | `CONCIERGE_REDIS_URL` | Done |
| Jobs and events | `shared/jobs.py`, outbox | In-process runner | Celery with RabbitMQ (`workers/celery_app.py`) | `CONCIERGE_JOB_MODE=celery`, `CONCIERGE_AMQP_URL` | Done |
| Encryption keys | `shared/crypto.py` | Keys derived at start-up for local use | Vault or KMS-provided keys | `CONCIERGE_DATA_KEY_B64`, `CONCIERGE_BLIND_INDEX_KEY_B64`, `CONCIERGE_AUDIT_HMAC_KEY_B64`, `CONCIERGE_OTP_PEPPER_B64` | Done; key rotation runbook still to write |

Nothing in this repository holds a real credential. Switching any row to its deployed implementation needs
the College's accounts and contracts, which this build has not used.
